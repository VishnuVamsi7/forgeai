"""Gate subgraph (Phase C): the v1 LangGraph gate as a subgraph of the
factory graph.

Port of ``unified/backend/app/orchestrator.py``. The graph shape and
semantics are unchanged — ``run_checks -> (conditional) apply_patches
-> run_checks ... -> finalize``, max 1–5 patch rounds + ONE
verification scan after the last patches; the verdict always comes
from a re-scan, never from assuming the patches worked (Bug 7).

Two v2 differences, both forced by the ids-only state rule:

1. State carries ``project_id`` + ``codegen_id`` + round state — NOT
   the build blob. Each node rebuilds the ``BuildInput`` from the
   stored ``codegens`` row (``services.codegen.load_build_input``),
   and ``apply_patches`` persists patched backend files back to that
   row, so a re-scan sees the patched code.
2. The QA + Security scans run through the ``QADevAgent`` /
   ``SecurityAgent`` (``run_tracked``), so every scan round writes
   audit rows. The node still owns the contract + compile checks and
   the SHIP/BLOCKED decision, exactly as the v1 ``_node_run_checks``
   did.

``run_gate()`` invokes the subgraph standalone (used by the
``POST /api/projects/{id}/gate`` endpoint and tests). The factory
graph invokes the same compiled graph from its ``gate`` node and
reads back the verdict + ``gate_run_id`` from the persisted
``gate_runs`` row.
"""
from typing import Callable, TypedDict

from langgraph.graph import END, START, StateGraph
from sqlalchemy.orm import Session

from ..agents.base import AgentContext
from ..agents.qa_agent import QADevAgent, QADevAgentInput
from ..agents.security_agent import SecurityAgent, SecurityAgentInput
from ..core.schemas import GateRun, RoundLog
from ..core.structure import compile_failures
from ..db.models import Codegen, GateRun as GateRunRow
from ..db.session import SessionLocal
from ..services.codegen import load_build_input
from ..services.gate_checks import (
    advisories,
    apply_patch,
    build_ship_report,
    contract_failures,
)


class GateState(TypedDict, total=False):
    """Ids + round state. Files live in the DB, never in state."""
    project_id: str
    codegen_id: str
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
    gate_run_id: str | None


def _initial_state(project_id: str, codegen_id: str,
                   max_rounds: int) -> GateState:
    return {
        "project_id": project_id, "codegen_id": codegen_id,
        "max_rounds": max_rounds, "round": 0, "rounds": [],
        "total_closed": 0, "qa_pass": 0, "qa_fail": 0, "qa_warn": 0,
        "errors": [], "blocker_checks": [], "qa_fail_names": [],
        "verdict": "", "remaining": [], "result": None, "gate_run_id": None,
    }


def build_gate_graph(session_factory: Callable[[], Session] = SessionLocal):
    """Compile the gate subgraph against a given session factory."""
    graph = StateGraph(GateState)

    async def _run_checks(state: GateState) -> dict:
        scan_no = state["round"] + 1
        with session_factory() as db:
            build = load_build_input(db, state["project_id"],
                                     state["codegen_id"])
            ctx = AgentContext(db=db)
            qa_result = await QADevAgent().run_tracked(
                QADevAgentInput(project_id=state["project_id"],
                                codegen_id=state["codegen_id"]), ctx)
            sec_result = await SecurityAgent().run_tracked(
                SecurityAgentInput(project_id=state["project_id"],
                                   codegen_id=state["codegen_id"]), ctx)
            # Contract + compile are the gate's own checks (v1 _scan).
            contract = contract_failures(build)
            compile_bad = compile_failures(build.files)
        qa = qa_result.output
        sec = sec_result.output
        blockers = [f for f in sec.findings if f.gate_blocker]
        errors = ([f"QA: {x.name} — {x.detail}" for x in qa.findings
                   if x.status == "fail"]
                  + [f"{b.check}: {b.detail}" for b in blockers]
                  + contract
                  + [f"compile: {p}: {e}" for p, e in compile_bad])
        update: dict = {
            "round": scan_no,
            "qa_pass": qa.qa_pass,
            "qa_fail": qa.qa_fail,
            "qa_warn": qa.qa_warn,
            "errors": errors,
            "blocker_checks": sorted({b.check for b in blockers}),
            "qa_fail_names": [x.name for x in qa.findings
                              if x.status == "fail"],
        }
        if not errors:
            update["verdict"] = "SHIP"
            update["remaining"] = []
            update["rounds"] = state["rounds"] + [RoundLog(
                round=scan_no, qa_pass=qa.qa_pass, qa_fail=0,
                qa_warn=qa.qa_warn, findings_closed=0, patched_files=[])]
        elif scan_no > state["max_rounds"]:
            # Verification scan still shows errors: BLOCKED.
            update["verdict"] = "BLOCKED"
            update["remaining"] = errors
            update["rounds"] = state["rounds"] + [RoundLog(
                round=scan_no, qa_pass=qa.qa_pass, qa_fail=qa.qa_fail,
                qa_warn=qa.qa_warn, findings_closed=0, patched_files=[])]
        return update

    async def _apply_patches(state: GateState) -> dict:
        with session_factory() as db:
            build = load_build_input(db, state["project_id"],
                                     state["codegen_id"])
            patched: list[str] = []
            closed = 0
            for check in state["blocker_checks"]:
                p = apply_patch(build, check)
                patched.extend(p)
                if p:
                    closed += 1
            # QA failures not covered by a security finding get the patch
            # for their own scenario (compile failures are not patchable).
            if any(n.startswith("Auth required")
                   for n in state["qa_fail_names"]):
                patched.extend(apply_patch(build, "missing-auth"))
            if any(n.startswith("Route exists")
                   for n in state["qa_fail_names"]):
                patched.extend(apply_patch(build, "missing-mount"))
            if any(n.startswith("List capped")
                   for n in state["qa_fail_names"]):
                patched.extend(apply_patch(build, "unbounded-list"))
            patched = sorted(set(patched))
            # Persist the patched backend files — the next scan reads
            # them back from the DB. Frontend files are never patched.
            row = db.get(Codegen, state["codegen_id"])
            if row is not None:
                from ..core.schemas import BuildFile
                row.backend_files = [
                    BuildFile(repo=f.repo, path=f.path,
                              content=f.content).model_dump()
                    for f in build.files if f.repo == "backend"]
                db.commit()
        log = RoundLog(round=state["round"], qa_pass=state["qa_pass"],
                       qa_fail=state["qa_fail"], qa_warn=state["qa_warn"],
                       findings_closed=closed, patched_files=patched)
        return {"rounds": state["rounds"] + [log],
                "total_closed": state["total_closed"] + closed}

    def _route_after_checks(state: GateState) -> str:
        """Conditional edge: clean scan -> finalize (SHIP); errors left
        after the verification scan -> finalize (BLOCKED); otherwise
        loop back through apply_patches for another round."""
        if not state["errors"]:
            return "finalize"
        if state["round"] > state["max_rounds"]:
            return "finalize"
        return "apply_patches"

    async def _finalize(state: GateState) -> dict:
        with session_factory() as db:
            build = load_build_input(db, state["project_id"],
                                     state["codegen_id"])
            adv = advisories(build)
        verdict = state["verdict"]
        remaining = state["remaining"] if verdict == "BLOCKED" else []
        result = GateRun(
            product_name=build.product_name, verdict=verdict,
            rounds=state["rounds"],
            findings_closed_total=state["total_closed"],
            advisories=adv,
            ship_report=build_ship_report(
                build.product_name, verdict, state["rounds"],
                state["total_closed"], remaining, state["max_rounds"], adv),
            blockers=remaining)
        with session_factory() as db:
            row = GateRunRow(
                codegen_id=state["codegen_id"], verdict=verdict,
                rounds=[r.model_dump() for r in state["rounds"]],
                findings=list(remaining) + [f"advisory: {a}" for a in adv])
            db.add(row)
            db.commit()
            db.refresh(row)
            gate_run_id = row.id
        return {"result": result, "gate_run_id": gate_run_id}

    graph.add_node("run_checks", _run_checks)
    graph.add_node("apply_patches", _apply_patches)
    graph.add_node("finalize", _finalize)
    graph.add_edge(START, "run_checks")
    graph.add_conditional_edges("run_checks", _route_after_checks,
                                {"apply_patches": "apply_patches",
                                 "finalize": "finalize"})
    graph.add_edge("apply_patches", "run_checks")
    graph.add_edge("finalize", END)
    return graph.compile()


async def run_gate(project_id: str, codegen_id: str, max_rounds: int = 3,
                   session_factory: Callable[[], Session] = SessionLocal) -> GateRun:
    """Run the gate subgraph standalone; returns the ``GateRun``.

    Persists a ``gate_runs`` row (via the finalize node). Raises
    ``ValueError`` for ``max_rounds`` outside 1–5 (same rule as v1)
    and for an unknown codegen.
    """
    if not 1 <= max_rounds <= 5:
        raise ValueError("max_rounds must be between 1 and 5")
    with session_factory() as db:
        # Fail fast on an unknown codegen, before the graph runs.
        load_build_input(db, project_id, codegen_id)
    graph = build_gate_graph(session_factory)
    final = await graph.ainvoke(
        _initial_state(project_id, codegen_id, max_rounds))
    result = final["result"]
    assert result is not None, "gate graph finished without a verdict"
    return result
