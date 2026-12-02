"""QA Dev — general + creative scenarios, run against file contents.

Each scenario is pass / fail / warn with a detail string. Nothing is
a single "it works": the run reports per-scenario results.

These are STATIC checks — no generated code is executed by the gate.
Auth is verified structurally (a mutating route decorator carrying
dependencies=[Depends(get_current_user)]), not by the mere presence of
the string "get_current_user" in a file (Claude Bug 1). Say so in the
ship report; the boot test in tests/test_gate.py is the one place the
shipped code is actually started.

The api.ts export check (Bug 4) lives here because the Phase 4 scaffold
has no Team Lead module — the unified backend checks it in team_lead.py.
"""
import re

from .naming import slugify
from .schemas import BuildInput, ScenarioResult
from .structure import (
    compile_failures,
    has_string_built_sql,
    list_endpoints_without_limit,
    mutating_routes_without_auth,
)

MUTATING = {"POST", "PUT", "PATCH", "DELETE"}

VALID_FN = re.compile(r"^[A-Za-z_$][\w$]*$")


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

    # Build-wide: every api.ts export must be a valid JS/TS identifier
    # (Bug 4: getMeal-plan, getGrocery-list. used to pass the gate).
    if frontend:
        bad_names = [m.group(1) for m in re.finditer(r"export const (\S+)", frontend)
                     if not VALID_FN.match(m.group(1))]
        seen: dict[str, int] = {}
        for m in re.finditer(r"export const (\w+)", frontend):
            seen[m.group(1)] = seen.get(m.group(1), 0) + 1
        dup_names = sorted(n for n, c in seen.items() if c > 1)
        if bad_names:
            results.append(ScenarioResult(
                name="api.ts exports are valid identifiers", kind="general",
                status="fail",
                detail="Invalid JS function name(s) in api.ts: " + ", ".join(bad_names)))
        elif dup_names:
            results.append(ScenarioResult(
                name="api.ts exports are valid identifiers", kind="general",
                status="fail",
                detail="Duplicate export(s) in api.ts: " + ", ".join(dup_names)))
        else:
            results.append(ScenarioResult(
                name="api.ts exports are valid identifiers", kind="general",
                status="pass", detail="every api.ts export is a valid identifier"))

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
            norm_path = re.sub(r"\{[^}]+\}", "{id}", path).rstrip("/") or "/"
            m = "PUT" if method.upper() == "PATCH" else method.upper()
            bad = any(u_method == m and u_path == norm_path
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
