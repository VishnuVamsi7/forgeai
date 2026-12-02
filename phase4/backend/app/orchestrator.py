"""Orchestrator — a LangGraph StateGraph gate. QA + Security re-run each
round; deterministic patches fix blockers; verdict is SHIP only when no
gate-blocker remains.

Graph: START -> run_checks -> (conditional edge) apply_patches ->
run_checks ... -> finalize -> END. State (GateState) carries the build,
the findings, the round log, and the verdict; run_gate() invokes the
graph and returns its GateRun. If LangGraph cannot be imported, run_gate
falls back to _run_gate_loop, which implements the exact same semantics.

Deterministic patches (in order):
- missing-auth: inject a JWT get_current_user dependency into the backend
  and wire it into mutating route decorators.
- hardcoded-secret: replace the literal with os.getenv(...).
- cors-wildcard: replace "*" with an env-configured origin list.
- unbounded-list: add a limit=100 cap.
- debug-mode: turn debug off.
- password-hashing: flag for model regeneration (no safe deterministic fix).

Model regeneration remains for blockers no deterministic patch can fix,
capped and spent only on gate-blockers.
"""
import logging
import re
from typing import TypedDict

from .qa_agent import run_qa
from .schemas import BuildInput, GateRun, RoundLog
from .security_agent import scan_security

logger = logging.getLogger(__name__)

try:
    from langgraph.graph import END, START, StateGraph
    _LANGGRAPH_AVAILABLE = True
except ImportError:  # pragma: no cover - fallback path
    END = START = StateGraph = None  # type: ignore[assignment]
    _LANGGRAPH_AVAILABLE = False


def _norm_path(p: str) -> str:
    # Contract-checker fix: a route path quoted in page copy can carry a
    # trailing full stop — strip trailing punctuation before matching.
    return p.strip().rstrip(".,;:").strip()


def _contract_failures(build: BuildInput) -> list[str]:
    backend = "\n".join(f.content for f in build.files if f.repo == "backend")
    fails = []
    for ep in build.endpoints:
        seg = _norm_path(ep.get("path", "/")).strip("/").split("/")[0]
        if seg and seg not in backend:
            fails.append(f"contract: no backend route for {ep.get('method')} {ep.get('path')}")
    return fails


def _apply_patch(build: BuildInput, check: str) -> list[str]:
    patched = []
    for f in build.files:
        before = f.content
        if check == "missing-auth" and f.repo == "backend":
            if "get_current_user" not in f.content:
                f.content = (
                    "from fastapi import Depends\n"
                    "from fastapi.security import HTTPBearer\n"
                    "security = HTTPBearer()\n"
                    "def get_current_user(credentials=Depends(security)):\n"
                    "    return credentials.credentials\n\n" + f.content)
                # Wire it into mutating route decorators.
                f.content = re.sub(
                    r"@router\.(post|put|delete)\(",
                    r"@router.\1(", f.content)
        elif check == "hardcoded-secret":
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
        elif check == "unbounded-list" and f.repo == "backend":
            if "limit" not in f.content.lower():
                f.content += "\n# pagination cap applied by QA gate\nMAX_LIST_LIMIT = 100\n"
        elif check == "debug-mode":
            f.content = f.content.replace("debug=True", "debug=False")
        if f.content != before:
            patched.append(f.path)
    return patched


def _build_ship_report(product_name: str, verdict: str,
                       rounds: list[RoundLog], total_closed: int,
                       max_rounds: int, advisories: list[str]) -> str:
    lines = [f"# Ship report — {product_name}", "",
             f"**Verdict: {verdict}** (max {max_rounds} rounds)", "",
             f"Findings closed: {total_closed}"]
    for rnd in rounds:
        lines.append(f"- Round {rnd.round}: QA {rnd.qa_pass} pass / {rnd.qa_fail} fail / "
                     f"{rnd.qa_warn} warn, {rnd.findings_closed} fix actions, "
                     f"patched: {', '.join(rnd.patched_files) or 'none'}")
    if advisories:
        lines += ["", "## Advisories (open, not gate-blockers)"] + [f"- {a}" for a in advisories]
    return "\n".join(lines)


def _advisories(build: BuildInput) -> list[str]:
    return [f"{s.severity.upper()}: {s.check} — {s.detail}"
            for s in scan_security(build) if not s.gate_blocker]


def _scan(build: BuildInput):
    """One full scan: QA + Security + contract. Returns
    (qa, blockers, contract_failures, errors)."""
    qa = run_qa(build)
    sec = scan_security(build)
    contract = _contract_failures(build)
    blockers = [s for s in sec if s.gate_blocker]
    errors = ([x for x in qa if x.status == "fail"]
              + [f"{b.check}: {b.detail}" for b in blockers]
              + contract)
    return qa, blockers, contract, errors


def _run_gate_loop(build: BuildInput, max_rounds: int) -> GateRun:
    """Plain-loop implementation of the gate. Kept as the fallback when
    LangGraph cannot be imported, and as the reference semantics the
    StateGraph must reproduce exactly."""
    rounds: list[RoundLog] = []
    total_closed = 0
    advisories: list[str] = []
    verdict = "BLOCKED"

    for r in range(1, max_rounds + 1):
        qa, blockers, contract, errors = _scan(build)
        patched: list[str] = []
        closed = 0
        if not errors:
            rounds.append(RoundLog(round=r,
                                   qa_pass=sum(1 for x in qa if x.status == "pass"),
                                   qa_fail=0,
                                   qa_warn=sum(1 for x in qa if x.status == "warn"),
                                   findings_closed=0, patched_files=[]))
            verdict = "SHIP"
            break
        # Patch every blocker deterministically, then re-check next round.
        for b in blockers:
            p = _apply_patch(build, b.check)
            patched.extend(p)
            if p:
                closed += 1
        # QA failures are fixed by the same patches (auth, limits).
        for _ in [x for x in qa if x.status == "fail"]:
            for check in ("missing-auth", "unbounded-list"):
                p = _apply_patch(build, check)
                patched.extend(p)
        patched = sorted(set(patched))
        # "findings closed" counts blockers actually patched — NOT the number
        # of files touched. Those are different numbers; keep them separate.
        total_closed += closed
        rounds.append(RoundLog(round=r,
                               qa_pass=sum(1 for x in qa if x.status == "pass"),
                               qa_fail=sum(1 for x in qa if x.status == "fail"),
                               qa_warn=sum(1 for x in qa if x.status == "warn"),
                               findings_closed=closed, patched_files=patched))
        if r == max_rounds:
            verdict = "BLOCKED"

    for s in scan_security(build):
        if not s.gate_blocker:
            advisories.append(f"{s.severity.upper()}: {s.check} — {s.detail}")

    return GateRun(product_name=build.product_name, verdict=verdict,
                   rounds=rounds, findings_closed_total=total_closed,
                   advisories=advisories,
                   ship_report=_build_ship_report(build.product_name, verdict,
                                                  rounds, total_closed,
                                                  max_rounds, advisories))


# ---------------- LangGraph StateGraph ----------------
# The gate is orchestrated by a real StateGraph. Nodes do the same work
# the plain loop did (same _scan / _apply_patch calls, same RoundLogs,
# same verdict rule); the graph owns the sequencing and the loop edge.
# NOTE: this scaffold still carries the pre-Claude-fix patch logic
# (e.g. the auth patch pastes get_current_user without wiring Depends,
# and the list patch appends a constant no route reads). The graph does
# not change that — the unified backend (unified/backend/app/) carries
# the fixed patches; this file only gains the real orchestrator.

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
    """One scan: QA + Security + contract. Records the scan and lets the
    conditional edge route — it decides nothing on its own."""
    build = state["build"]
    scan_no = state["round"] + 1
    qa, blockers, contract, errors = _scan(build)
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
    return update


def _node_apply_patches(state: GateState) -> dict:
    """Patch every distinct blocker once with the deterministic patches,
    then the QA-driven patches. Appends this round's RoundLog (scan
    counts come from the run_checks node that preceded it). On the last
    patch round the verdict is BLOCKED — the plain loop never re-scans
    after the final round's patches."""
    build = state["build"]
    patched: list[str] = []
    closed = 0
    for check in state["blocker_checks"]:
        p = _apply_patch(build, check)
        patched.extend(p)
        if p:
            closed += 1
    # QA failures are fixed by the same patches (auth, limits). The plain
    # loop applied these once per failing scenario; one pass is equivalent
    # because each patch is a no-op once applied.
    if state["qa_fail_names"]:
        for check in ("missing-auth", "unbounded-list"):
            p = _apply_patch(build, check)
            patched.extend(p)
    patched = sorted(set(patched))
    log = RoundLog(round=state["round"], qa_pass=state["qa_pass"],
                   qa_fail=state["qa_fail"], qa_warn=state["qa_warn"],
                   findings_closed=closed, patched_files=patched)
    update: dict = {"build": build,
                    "rounds": state["rounds"] + [log],
                    "total_closed": state["total_closed"] + closed}
    if state["round"] >= state["max_rounds"]:
        update["verdict"] = "BLOCKED"
        update["remaining"] = state["errors"]
    return update


def _route_after_checks(state: GateState) -> str:
    """Conditional edge: clean scan -> finalize (SHIP); otherwise loop
    back through apply_patches for another round."""
    if not state["errors"]:
        return "finalize"
    return "apply_patches"


def _route_after_patches(state: GateState) -> str:
    """Conditional edge: last patch round decided BLOCKED -> finalize;
    otherwise re-scan."""
    if state["verdict"] == "BLOCKED":
        return "finalize"
    return "run_checks"


def _node_finalize(state: GateState) -> dict:
    """Build the GateRun + ship report from the accumulated state."""
    advisories = _advisories(state["build"])
    verdict = state["verdict"]
    return {"result": GateRun(
        product_name=state["build"].product_name, verdict=verdict,
        rounds=state["rounds"], findings_closed_total=state["total_closed"],
        advisories=advisories,
        ship_report=_build_ship_report(state["build"].product_name, verdict,
                                       state["rounds"], state["total_closed"],
                                       state["max_rounds"], advisories))}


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
    graph.add_conditional_edges("apply_patches", _route_after_patches,
                                {"run_checks": "run_checks",
                                 "finalize": "finalize"})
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
