"""Orchestrator — a LangGraph StateGraph gate. QA + Security re-run each
round; deterministic patches fix blockers; the verdict comes from a
RE-SCAN after the last round's patches, never from assuming the patches
worked (Bug 7).

Graph: START -> run_checks -> (conditional edge) apply_patches ->
run_checks ... -> finalize -> END. State (GateState) carries the build,
the findings, the round log, and the verdict; run_gate() invokes the
graph and returns its GateRun. If LangGraph cannot be imported, run_gate
falls back to _run_gate_loop, which implements the exact same semantics.


Deterministic patches (each one must actually change the code):
- missing-auth: ensure auth.py exists, import get_current_user, and add
  dependencies=[Depends(get_current_user)] to every mutating route
  decorator that lacks it (the old regex replaced text with itself).
- missing-mount: add app.include_router for routers main.py never mounts.
- hardcoded-secret: replace the literal with os.getenv(...).
- cors-wildcard: replace "*" with an env-configured origin list.
- unbounded-list: add a limit: int = 100 parameter to list handlers.
- debug-mode: turn debug off.
- password-hashing: NO deterministic fix — the gate BLOCKs and names it.

Model regeneration remains for blockers no deterministic patch can fix,
capped and spent only on gate-blockers. (Today the gate has no model
call at all — the docstring used to claim otherwise. Do not re-add that
claim without wiring the call.)

The gate is a STATIC checker: it never executes generated code. The
boot test in tests/test_gate.py is the one place shipped code is started.
"""
import logging
import re
from typing import TypedDict

from .qa_agent import run_qa
from .schemas import BuildFile, BuildInput, GateRun, RoundLog
from .security_agent import scan_security
from .structure import compile_failures, iter_mutating_decorators, unmounted_routers

logger = logging.getLogger(__name__)

try:
    from langgraph.graph import END, START, StateGraph
    _LANGGRAPH_AVAILABLE = True
except ImportError:  # pragma: no cover - exercised by the fallback test
    END = START = StateGraph = None  # type: ignore[assignment]
    _LANGGRAPH_AVAILABLE = False

AUTH_PY = '''"""Shared auth dependency for the generated backend.

get_current_user requires a Bearer token on every mutating route
(HTTPBearer rejects a missing token with 403).

This is a scaffold: it accepts any non-empty Bearer token. A production
app must verify the JWT signature against its auth provider here.
"""
from fastapi import Depends
from fastapi.security import HTTPBearer

security = HTTPBearer(auto_error=True)


def get_current_user(credentials=Depends(security)):
    return credentials.credentials
'''

def _norm_path(p: str) -> str:
    # Contract-checker fix: a route path quoted in page copy can carry a
    # trailing full stop — strip trailing punctuation before matching.
    return p.strip().rstrip(".,;:").strip()


def _contract_failures(build: BuildInput) -> list[str]:
    from .naming import slugify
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


def _apply_patch(build: BuildInput, check: str) -> list[str]:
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


def _scan(build: BuildInput):
    """One full scan: QA + Security + contract + compile. Returns
    (qa, security_blockers, contract_failures, compile_failures, errors)."""
    qa = run_qa(build)
    sec = scan_security(build)
    contract = _contract_failures(build)
    compile_bad = compile_failures(build.files)
    blockers = [s for s in sec if s.gate_blocker]
    errors = ([f"QA: {x.name} — {x.detail}" for x in qa if x.status == "fail"]
              + [f"{b.check}: {b.detail}" for b in blockers]
              + contract
              + [f"compile: {p}: {e}" for p, e in compile_bad])
    return qa, blockers, contract, compile_bad, errors


def _build_ship_report(product_name: str, verdict: str,
                       rounds: list[RoundLog], total_closed: int,
                       remaining: list[str], max_rounds: int,
                       advisories: list[str]) -> str:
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
    if advisories:
        lines += ["", "## Advisories (open, not gate-blockers)"] + [f"- {a}" for a in advisories]
    lines += ["",
              "_How this gate works: static checks only — no generated code "
              "is executed. Auth means a mutating route decorator carries "
              "Depends(get_current_user); compile means every .py file parses._"]
    return "\n".join(lines)


def _advisories(build: BuildInput) -> list[str]:
    return [f"{s.severity.upper()}: {s.check} — {s.detail}"
            for s in scan_security(build) if not s.gate_blocker]


def _run_gate_loop(build: BuildInput, max_rounds: int) -> GateRun:
    """Plain-loop implementation of the gate. Kept as the fallback when
    LangGraph cannot be imported, and as the reference semantics the
    StateGraph must reproduce exactly."""
    rounds: list[RoundLog] = []
    total_closed = 0
    verdict = "BLOCKED"
    remaining: list[str] = []

    # max_rounds patch rounds + ONE verification scan after the last
    # patches. The verdict always comes from a scan, never from assuming
    # the patches worked (Bug 7).
    for scan_no in range(1, max_rounds + 2):
        qa, blockers, contract, compile_bad, errors = _scan(build)
        remaining = errors
        if not errors:
            rounds.append(RoundLog(round=scan_no,
                                   qa_pass=sum(1 for x in qa if x.status == "pass"),
                                   qa_fail=0,
                                   qa_warn=sum(1 for x in qa if x.status == "warn"),
                                   findings_closed=0, patched_files=[]))
            verdict = "SHIP"
            remaining = []
            break
        if scan_no > max_rounds:
            # Verification scan still shows errors: BLOCKED, with the
            # blockers listed (see ship report below).
            rounds.append(RoundLog(round=scan_no,
                                   qa_pass=sum(1 for x in qa if x.status == "pass"),
                                   qa_fail=sum(1 for x in qa if x.status == "fail"),
                                   qa_warn=sum(1 for x in qa if x.status == "warn"),
                                   findings_closed=0, patched_files=[]))
            verdict = "BLOCKED"
            break
        # Patch every distinct blocker once, then re-scan next round.
        patched: list[str] = []
        closed = 0
        for check in sorted({b.check for b in blockers}):
            p = _apply_patch(build, check)
            patched.extend(p)
            if p:
                closed += 1
        # QA failures not covered by a security finding get the patch
        # for their own scenario (compile failures are not patchable).
        qa_fail_names = [x.name for x in qa if x.status == "fail"]
        if any(n.startswith("Auth required") for n in qa_fail_names):
            patched.extend(_apply_patch(build, "missing-auth"))
        if any(n.startswith("Route exists") for n in qa_fail_names):
            patched.extend(_apply_patch(build, "missing-mount"))
        if any(n.startswith("List capped") for n in qa_fail_names):
            patched.extend(_apply_patch(build, "unbounded-list"))
        patched = sorted(set(patched))
        # "findings closed" counts blockers actually patched — NOT the number
        # of files touched. Those are different numbers; keep them separate.
        total_closed += closed
        rounds.append(RoundLog(round=scan_no,
                               qa_pass=sum(1 for x in qa if x.status == "pass"),
                               qa_fail=sum(1 for x in qa if x.status == "fail"),
                               qa_warn=sum(1 for x in qa if x.status == "warn"),
                               findings_closed=closed, patched_files=patched))

    advisories = _advisories(build)
    return GateRun(product_name=build.product_name, verdict=verdict,
                   rounds=rounds, findings_closed_total=total_closed,
                   advisories=advisories,
                   ship_report=_build_ship_report(build.product_name, verdict,
                                                  rounds, total_closed,
                                                  remaining, max_rounds, advisories),
                   blockers=remaining if verdict == "BLOCKED" else [])


# ---------------- LangGraph StateGraph ----------------
# The gate is orchestrated by a real StateGraph. Nodes do the same work
# the plain loop did (same _scan / _apply_patch calls, same RoundLogs,
# same verdict rule); the graph owns the sequencing and the loop edge.

class GateState(TypedDict):
    """State carried by the LangGraph gate.

    build is mutated in place by _apply_patch (the same object travels
    the graph); every other field is replaced by the node that updates it.
    """
    build: BuildInput
    max_rounds: int
    round: int  # scans completed so far (scan_no of the last scan)
    rounds: list[RoundLog]
    total_closed: int
    qa_pass: int  # last scan's QA counts (used by the patch node's log)
    qa_fail: int
    qa_warn: int
    errors: list[str]  # last scan's error strings
    blocker_checks: list[str]  # distinct security checks to patch
    qa_fail_names: list[str]  # names of the last scan's failing scenarios
    verdict: str  # "" until a scan decides it
    remaining: list[str]
    result: GateRun | None


def _node_run_checks(state: GateState) -> dict:
    """One scan: QA + Security + contract + compile. Records the scan and
    lets the conditional edge route — it decides nothing on its own."""
    build = state["build"]
    scan_no = state["round"] + 1
    qa, blockers, contract, compile_bad, errors = _scan(build)
    qa_pass = sum(1 for x in qa if x.status == "pass")
    qa_fail = sum(1 for x in qa if x.status == "fail")
    qa_warn = sum(1 for x in qa if x.status == "warn")
    update: dict = {
        "build": build,
        "round": scan_no,
        "qa_pass": qa_pass,
        "qa_fail": qa_fail,
        "qa_warn": qa_warn,
        "errors": errors,
        "blocker_checks": sorted({b.check for b in blockers}),
        "qa_fail_names": [x.name for x in qa if x.status == "fail"],
    }
    if not errors:
        update["verdict"] = "SHIP"
        update["remaining"] = []
        update["rounds"] = state["rounds"] + [RoundLog(
            round=scan_no, qa_pass=qa_pass, qa_fail=0, qa_warn=qa_warn,
            findings_closed=0, patched_files=[])]
    elif scan_no > state["max_rounds"]:
        # Verification scan still shows errors: BLOCKED.
        update["verdict"] = "BLOCKED"
        update["remaining"] = errors
        update["rounds"] = state["rounds"] + [RoundLog(
            round=scan_no, qa_pass=qa_pass, qa_fail=qa_fail, qa_warn=qa_warn,
            findings_closed=0, patched_files=[])]
    return update


def _node_apply_patches(state: GateState) -> dict:
    """Patch every distinct blocker once with the deterministic patches.
    Appends this round's RoundLog (scan counts come from the run_checks
    node that preceded it)."""
    build = state["build"]
    patched: list[str] = []
    closed = 0
    for check in state["blocker_checks"]:
        p = _apply_patch(build, check)
        patched.extend(p)
        if p:
            closed += 1
    # QA failures not covered by a security finding get the patch
    # for their own scenario (compile failures are not patchable).
    if any(n.startswith("Auth required") for n in state["qa_fail_names"]):
        patched.extend(_apply_patch(build, "missing-auth"))
    if any(n.startswith("Route exists") for n in state["qa_fail_names"]):
        patched.extend(_apply_patch(build, "missing-mount"))
    if any(n.startswith("List capped") for n in state["qa_fail_names"]):
        patched.extend(_apply_patch(build, "unbounded-list"))
    patched = sorted(set(patched))
    log = RoundLog(round=state["round"], qa_pass=state["qa_pass"],
                   qa_fail=state["qa_fail"], qa_warn=state["qa_warn"],
                   findings_closed=closed, patched_files=patched)
    return {"build": build,
            "rounds": state["rounds"] + [log],
            "total_closed": state["total_closed"] + closed}


def _route_after_checks(state: GateState) -> str:
    """Conditional edge: clean scan -> finalize (SHIP); errors left after
    the verification scan -> finalize (BLOCKED); otherwise loop back
    through apply_patches for another round."""
    if not state["errors"]:
        return "finalize"
    if state["round"] > state["max_rounds"]:
        return "finalize"
    return "apply_patches"


def _node_finalize(state: GateState) -> dict:
    """Build the GateRun + ship report from the accumulated state."""
    advisories = _advisories(state["build"])
    verdict = state["verdict"]
    remaining = state["remaining"] if verdict == "BLOCKED" else []
    return {"result": GateRun(
        product_name=state["build"].product_name, verdict=verdict,
        rounds=state["rounds"], findings_closed_total=state["total_closed"],
        advisories=advisories,
        ship_report=_build_ship_report(state["build"].product_name, verdict,
                                       state["rounds"], state["total_closed"],
                                       remaining, state["max_rounds"], advisories),
        blockers=remaining)}


_gate_graph = None


def get_gate_graph():
    """The compiled LangGraph StateGraph for the gate (cached).

    Nodes: run_checks -> (conditional) apply_patches -> run_checks ...
    -> finalize. Raises ImportError when LangGraph is unavailable.
    """
    global _gate_graph
    if _gate_graph is not None:
        return _gate_graph
    if not _LANGGRAPH_AVAILABLE:
        raise ImportError("langgraph is not installed")
    graph = StateGraph(GateState)
    graph.add_node("run_checks", _node_run_checks)
    graph.add_node("apply_patches", _node_apply_patches)
    graph.add_node("finalize", _node_finalize)
    graph.add_edge(START, "run_checks")
    graph.add_conditional_edges("run_checks", _route_after_checks,
                                {"apply_patches": "apply_patches",
                                 "finalize": "finalize"})
    graph.add_edge("apply_patches", "run_checks")
    graph.add_edge("finalize", END)
    _gate_graph = graph.compile()
    return _gate_graph


def _initial_state(build: BuildInput, max_rounds: int) -> GateState:
    return {
        "build": build, "max_rounds": max_rounds, "round": 0, "rounds": [],
        "total_closed": 0, "qa_pass": 0, "qa_fail": 0, "qa_warn": 0,
        "errors": [], "blocker_checks": [], "qa_fail_names": [],
        "verdict": "", "remaining": [], "result": None,
    }


def run_gate(build: BuildInput, max_rounds: int = 3) -> GateRun:
    """Run the gate. Same signature and return type as before; the work
    is now orchestrated by the LangGraph StateGraph (see get_gate_graph).
    Falls back to the plain loop only when LangGraph cannot be imported."""
    if not 1 <= max_rounds <= 5:
        raise ValueError("max_rounds must be between 1 and 5")
    if not _LANGGRAPH_AVAILABLE:
        logger.warning("langgraph unavailable; running the gate as a plain loop")
        return _run_gate_loop(build, max_rounds)
    final = get_gate_graph().invoke(_initial_state(build, max_rounds))
    result = final["result"]
    assert result is not None, "gate graph finished without a verdict"
    return result
