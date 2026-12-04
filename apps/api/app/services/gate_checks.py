"""ForgeAI v2 — gate checks service (Phase C).

Port of the v1 gate's pure logic (``unified/backend/app/qa_agent.py``,
``security_agent.py``, and the scan/patch helpers of
``orchestrator.py``), with imports moved to the v2 single-copy
``core`` package. The logic itself is unchanged:

- QA: per-endpoint scenarios (route exists, frontend calls it, auth
  on mutating routes, list capped) + build-wide compile / creative
  scenarios. All STATIC — no generated code is executed by the gate.
- Security: structural scans (auth is per-decorator, list caps are
  per-handler, rate limiting needs a real mechanism, not the substring
  "rate"). ``no-rate-limit`` is an advisory, never a blocker.
- Patches: deterministic fixes (missing-auth, missing-mount,
  hardcoded-secret, cors-wildcard, unbounded-list, debug-mode).
  ``password-hashing`` has NO deterministic fix — the gate BLOCKs.

The LangGraph orchestration (run_checks -> apply_patches -> finalize)
lives in ``app/graph/gate.py``; this module is the pure logic it calls.
"""
import re

from ..core.naming import slugify
from ..core.schemas import (
    BuildFile,
    BuildInput,
    GateRun,
    RoundLog,
    ScenarioResult,
    SecurityFinding,
)
from ..core.structure import (
    compile_failures,
    has_string_built_sql,
    iter_mutating_decorators,
    list_endpoints_without_limit,
    mutating_routes_without_auth,
    unmounted_routers,
)
from .codegen import AUTH_PY

MUTATING = {"POST", "PUT", "PATCH", "DELETE"}


# ---------------- QA Dev (v1 qa_agent.py, ported verbatim) ---------------

def _backend_text(build: BuildInput) -> str:
    return "\n".join(f.content for f in build.files if f.repo == "backend")


def _frontend_text(build: BuildInput) -> str:
    return "\n".join(f.content for f in build.files if f.repo == "frontend")


def run_qa(build: BuildInput) -> list[ScenarioResult]:
    backend = _backend_text(build)
    frontend = _frontend_text(build)
    results: list[ScenarioResult] = []

    unauth = mutating_routes_without_auth(build.files)
    uncapped = set(list_endpoints_without_limit(build))
    compile_bad = {p for p, _ in compile_failures(build.files)}

    # Build-wide: generated code must parse (Bug 3).
    if compile_bad:
        results.append(ScenarioResult(
            name="Generated code compiles", kind="general",
            status="fail",
            detail="SyntaxError in: " + ", ".join(sorted(compile_bad))))
    else:
        results.append(ScenarioResult(
            name="Generated code compiles", kind="general",
            status="pass", detail="every generated .py file parses"))

    for ep in build.endpoints:
        method, path = ep.get("method", "GET"), ep.get("path", "/")
        seg = path.strip("/").split("/")[0]
        # Paths use hyphens ("/meal-plans"); generated code uses slugs
        # ("meal_plans"). Either form counts as the route existing.
        exists = seg in backend or slugify(seg) in backend
        # General: route exists in the backend.
        results.append(ScenarioResult(
            name=f"Route exists: {method} {path}", kind="general", endpoint=path,
            status="pass" if exists else "fail",
            detail="route segment found in backend" if exists
                   else "no backend route for this path"))
        # General: frontend calls it — normalise EVERY ${param} -> {id}.
        norm = re.sub(r"\$\{[^}]+\}", "{id}", frontend)
        shape = re.sub(r"\{[^}]+\}", "{id}", path)
        base = shape.replace("/{id}", "/")
        called = shape in norm or ("/{id}" in shape and f'"{base}"' in frontend)
        results.append(ScenarioResult(
            name=f"Frontend calls: {method} {path}", kind="general", endpoint=path,
            status="pass" if called else "fail",
            detail="api.ts call matches contract path" if called
                   else "no frontend call for this endpoint"))
        if method in MUTATING:
            # Structural auth check: the route's own decorator must carry
            # Depends(get_current_user) (prefix-resolved, per route).
            norm = re.sub(r"\{[^}]+\}", "{id}", path).rstrip("/") or "/"
            m = "PUT" if method.upper() == "PATCH" else method.upper()
            bad = any(u_method == m and u_path == norm
                      for _, u_method, u_path in unauth)
            results.append(ScenarioResult(
                name=f"Auth required: {method} {path}", kind="general", endpoint=path,
                status="fail" if bad else "pass",
                detail=("mutating route has no Depends(get_current_user)"
                        if bad else
                        "mutating route carries Depends(get_current_user)")))
        # Creative: oversized input — list endpoints must cap results.
        if method == "GET" and "{id}" not in path and seg.lower() != "stats":
            results.append(ScenarioResult(
                name=f"List capped: {method} {path}", kind="creative", endpoint=path,
                status="fail" if path in uncapped else "pass",
                detail=("unbounded list — huge-list scenario would flood the client"
                        if path in uncapped else
                        "list handler takes a limit parameter")))

    # Creative, build-wide.
    results.append(ScenarioResult(
        name="Double-tap duplicate", kind="creative",
        status="warn" if "idempot" not in backend.lower() else "pass",
        detail="no idempotency key seen — duplicate POSTs may create duplicates"))
    results.append(ScenarioResult(
        name="Injection-shaped input", kind="creative",
        status="fail" if has_string_built_sql(backend) else "pass",
        detail=("string-built SQL found — injection risk"
                if has_string_built_sql(backend) else
                "no string-built SQL in backend")))
    results.append(ScenarioResult(
        name="Unicode / oversized input", kind="creative",
        status="warn",
        detail="static check only — no code is executed; Pydantic "
               "max_length on generated models is assumed, not verified"))
    return results


# ---------------- Security (v1 security_agent.py, ported verbatim) -------

_SECRET_RE = re.compile(
    r"(SECRET|PASSWORD|API_KEY|TOKEN)\s*=\s*['\"][^'\"]{4,}['\"]", re.IGNORECASE)


def scan_security(build: BuildInput) -> list[SecurityFinding]:
    findings: list[SecurityFinding] = []
    for f in build.files:
        text, path = f.content, f.path
        # Hardcoded secret (skip lines that already read from env).
        for line in text.splitlines():
            if _SECRET_RE.search(line) and "getenv" not in line and "os.environ" not in line:
                findings.append(SecurityFinding(
                    id="hardcoded-secret", severity="high",
                    check="hardcoded-secret", file=path,
                    detail=f"Hardcoded secret in {path}: {line.strip()[:80]}"))
                break
        # CORS wildcard means allow_origins="*" — allow_methods/headers "*"
        # are normal and must NOT trip this check.
        if re.search(r"allow_origins\s*=\s*(\[?\s*['\"]\*['\"])", text):
            findings.append(SecurityFinding(
                id="cors-wildcard", severity="medium", check="cors-wildcard",
                file=path, detail="CORS allows all origins (*)"))
        if "debug=True" in text or "debug = True" in text:
            findings.append(SecurityFinding(
                id="debug-mode", severity="medium", check="debug-mode",
                file=path, detail="Debug mode enabled"))
        if "password" in text.lower() and "hash" not in text.lower() \
                and "hashed" not in text.lower():
            findings.append(SecurityFinding(
                id="password-hashing", severity="high", check="password-hashing",
                file=path, detail="Password handling without hashing seen"))
    # Structural auth: one finding per mutating route without the dependency.
    for path, method, route in mutating_routes_without_auth(build.files):
        findings.append(SecurityFinding(
            id="missing-auth", severity="high", check="missing-auth",
            file=path, detail=f"{method} {route} has no Depends(get_current_user)"))
    # Structural list cap: one finding per uncapped list endpoint.
    for path in list_endpoints_without_limit(build):
        findings.append(SecurityFinding(
            id="unbounded-list", severity="medium", check="unbounded-list",
            file="backend", detail=f"List endpoint {path} has no limit/pagination"))
    # Unmounted routers: generated but never reachable (Bug 2).
    for mod in unmounted_routers(build.files):
        findings.append(SecurityFinding(
            id="missing-mount", severity="high", check="missing-mount",
            file="backend/main.py",
            detail=f"Router {mod} is generated but never mounted "
                   f"(no app.include_router in main.py)"))
    backend = "\n".join(f.content for f in build.files if f.repo == "backend")
    # Rate limiting: medium ADVISORY, not a gate-blocker — a correct limiter
    # depends on the deployment and cannot be verified from code alone.
    # Look for a real mechanism (slowapi / rate_limit / throttle), NOT
    # the substring "rate": the word "generated" contains "rate", and
    # the old check silently passed every generated backend.
    if not re.search(r"slowapi|rate.?limit|throttl", backend, re.IGNORECASE):
        findings.append(SecurityFinding(
            id="no-rate-limit", severity="medium", check="no-rate-limit",
            file="backend", detail="No rate limiting configured",
            gate_blocker=False))
    return findings


# ---------------- Gate scan + patch helpers (v1 orchestrator.py) ---------

def _norm_path(p: str) -> str:
    # Contract-checker fix: a route path quoted in page copy can carry a
    # trailing full stop — strip trailing punctuation before matching.
    return p.strip().rstrip(".,;:").strip()


def contract_failures(build: BuildInput) -> list[str]:
    backend = "\n".join(f.content for f in build.files if f.repo == "backend")
    fails = []
    for ep in build.endpoints:
        seg = _norm_path(ep.get("path", "/")).strip("/").split("/")[0]
        # Paths use hyphens ("/meal-plans"); code uses slugs ("meal_plans").
        if seg and seg not in backend and slugify(seg) not in backend:
            fails.append(f"contract: no backend route for {ep.get('method')} {ep.get('path')}")
    return fails


def _is_routable(f) -> bool:
    """Only Python files that actually define routes may receive the
    auth / pagination patches. Patching models.py, database.py — or
    requirements.txt, which is not Python at all — with FastAPI imports
    would corrupt those files (bug found in unified verification)."""
    return (f.path.endswith(".py")
            and ("APIRouter" in f.content or "FastAPI(" in f.content))


def _ensure_auth_module(build: BuildInput) -> list[str]:
    """The auth patch imports get_current_user from auth.py — make sure
    that module exists in the build first."""
    if not any(f.repo == "backend" and f.path == "auth.py" for f in build.files):
        build.files.append(BuildFile(repo="backend", path="auth.py", content=AUTH_PY))
        return ["auth.py"]
    return []


def _patch_auth_in_file(content: str) -> str:
    """Add the auth import and wire dependencies=[Depends(get_current_user)]
    onto every mutating decorator that lacks it. /auth/* routes are exempt."""
    if "from auth import get_current_user" not in content:
        content = "from auth import get_current_user\n" + content
    if "Depends" not in content:
        if "from fastapi import APIRouter" in content:
            content = content.replace("from fastapi import APIRouter",
                                      "from fastapi import APIRouter, Depends", 1)
        elif "from fastapi import FastAPI" in content:
            content = content.replace("from fastapi import FastAPI",
                                      "from fastapi import FastAPI, Depends", 1)
        else:
            content = "from fastapi import Depends\n" + content

    # Rebuild the file, splicing the dependency into each mutating
    # decorator that lacks it. (A regex sub with [^)]* cannot do this:
    # Depends(get_current_user) nests parens — see structure.py.)
    out, last = [], 0
    for _method, args, start, end in iter_mutating_decorators(content):
        if "/auth" in args or "dependencies" in args:
            continue
        sep = ", " if args.strip() else ""
        out.append(content[last:start])
        # content[start:end] is the whole decorator, e.g.
        # "@router.post('/entries')". Insert before the final ")".
        out.append(content[start:end - 1] + sep +
                   "dependencies=[Depends(get_current_user)])")
        last = end
    out.append(content[last:])
    return "".join(out)


def _patch_mounts_in_main(content: str, modules: list[str]) -> str:
    """Add missing `app.include_router(<mod>.router)` lines (and the
    `from routers import ...` import) to main.py."""
    missing = [m for m in modules
               if f"include_router({m}.router)" not in content]
    if not missing:
        return content
    if "from routers import" in content:
        content = re.sub(
            r"from routers import ([^\n]+)",
            lambda m: "from routers import " + ", ".join(
                dict.fromkeys([x.strip() for x in m.group(1).split(",")] + missing)),
            content, count=1)
    else:
        content = content.replace("from fastapi import",
                                  "from routers import " + ", ".join(missing) +
                                  "\nfrom fastapi import", 1)
    anchor = re.search(r"app\s*=\s*FastAPI\([^)]*\)\s*\n", content)
    lines = "".join(f"app.include_router({m}.router)\n" for m in missing)
    if anchor:
        content = content[:anchor.end()] + lines + content[anchor.end():]
    else:
        content = content.rstrip("\n") + "\n" + lines
    return content


def apply_patch(build: BuildInput, check: str) -> list[str]:
    """Apply one deterministic patch; return the touched file paths."""
    patched = []
    if check == "missing-auth":
        patched.extend(_ensure_auth_module(build))
        for f in build.files:
            if f.repo != "backend" or not _is_routable(f):
                continue
            new = _patch_auth_in_file(f.content)
            if new != f.content:
                f.content = new
                patched.append(f.path)
        return sorted(set(patched))
    if check == "missing-mount":
        main = next((f for f in build.files
                     if f.repo == "backend" and f.path == "main.py"), None)
        if main is not None:
            new = _patch_mounts_in_main(main.content, unmounted_routers(build.files))
            if new != main.content:
                main.content = new
                patched.append(main.path)
        return patched
    for f in build.files:
        before = f.content
        if check == "hardcoded-secret":
            new = re.sub(
                r"(SECRET|PASSWORD|API_KEY|TOKEN)\s*=\s*['\"][^'\"]+['\"]",
                lambda m: f"{m.group(1)} = os.getenv('{m.group(1)}', '')",
                f.content)
            # Only touch the file (and add the import) if a secret was replaced.
            if new != f.content:
                f.content = new
                if "import os" not in f.content:
                    f.content = "import os\n" + f.content
        elif check == "cors-wildcard":
            f.content = f.content.replace('allow_origins=["*"]',
                                          'allow_origins=os.getenv("ALLOWED_ORIGINS", "").split(",")')
            f.content = f.content.replace('allow_origins="*"',
                                          'allow_origins=os.getenv("ALLOWED_ORIGINS", "").split(",")')
        elif check == "unbounded-list" and f.repo == "backend" and _is_routable(f):
            # Add a real limit parameter to list handlers — appending a
            # constant no route reads fixed nothing (Claude Bug 1).
            f.content = re.sub(
                r"def (list_\w+)\(\):",
                r"def \1(limit: int = 100):\n    limit = min(limit, 100)",
                f.content)
        elif check == "debug-mode":
            f.content = f.content.replace("debug=True", "debug=False")
        if f.content != before:
            patched.append(f.path)
    return sorted(set(patched))


def scan_build(build: BuildInput):
    """One full scan: QA + Security + contract + compile. Returns
    (qa, security_blockers, contract_failures, compile_failures, errors)."""
    qa = run_qa(build)
    sec = scan_security(build)
    contract = contract_failures(build)
    compile_bad = compile_failures(build.files)
    blockers = [s for s in sec if s.gate_blocker]
    errors = ([f"QA: {x.name} — {x.detail}" for x in qa if x.status == "fail"]
              + [f"{b.check}: {b.detail}" for b in blockers]
              + contract
              + [f"compile: {p}: {e}" for p, e in compile_bad])
    return qa, blockers, contract, compile_bad, errors


def advisories(build: BuildInput) -> list[str]:
    return [f"{s.severity.upper()}: {s.check} — {s.detail}"
            for s in scan_security(build) if not s.gate_blocker]


def build_ship_report(product_name: str, verdict: str,
                      rounds: list[RoundLog], total_closed: int,
                      remaining: list[str], max_rounds: int,
                      advisories_list: list[str]) -> str:
    lines = [f"# Ship report — {product_name}", "",
             f"**Verdict: {verdict}** (max {max_rounds} patch rounds + "
             f"verification scan)", "",
             f"Findings closed: {total_closed}"]
    for rnd in rounds:
        tag = " (verification scan)" if rnd.round == max_rounds + 1 else ""
        lines.append(f"- Round {rnd.round}{tag}: QA {rnd.qa_pass} pass / {rnd.qa_fail} fail / "
                     f"{rnd.qa_warn} warn, {rnd.findings_closed} fix actions, "
                     f"patched: {', '.join(rnd.patched_files) or 'none'}")
    if verdict == "BLOCKED":
        lines += ["", "## Still blocking",
                  "The final verification scan still found these — the gate "
                  "cannot ship until they are fixed by hand:"] + \
                 [f"- {b}" for b in remaining]
    if advisories_list:
        lines += ["", "## Advisories (open, not gate-blockers)"] + [f"- {a}" for a in advisories_list]
    lines += ["",
              "_How this gate works: static checks only — no generated code "
              "is executed. Auth means a mutating route decorator carries "
              "Depends(get_current_user); compile means every .py file parses._"]
    return "\n".join(lines)
