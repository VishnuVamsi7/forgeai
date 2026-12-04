"""Factory graph (Phases B + C): LangGraph StateGraph for the whole factory.

Flow (ARCHITECTURE_V2.md)::

    pm -> [human approval: PRD] -> designer -> [human approval: screens]
       -> fe_dev + be_dev (parallel, same codegens row)
       -> team_lead (contract check)
       -> gate subgraph (run_checks -> apply_patches -> finalize)
       -> [human approval: SHIP] -> done

State carries ONLY ids (``project_id``, ``prd_id``, ``design_id``,
``codegen_id``, ``gate_run_id``) plus ``stage`` / ``error`` — never a
PRD, design, or code blob; agents load their inputs from the DB.
Human checkpoints are real ``interrupt()`` calls, persisted by a
SQLite checkpointer (``langgraph-checkpoint-sqlite``,
``AsyncSqliteSaver``) in a file next to the app DB, with
``thread_id == project_id`` so a run pauses and resumes per project.

The gate is a subgraph, not a copy of the loop: the ``gate`` node
invokes the compiled gate graph from ``app.graph.gate`` (the ported
v1 gate StateGraph) with the codegen id in its state and reads back
the verdict + ``gate_run_id`` from the persisted ``gate_runs`` row.
A SHIP rejection ends the run as ``rejected``; the gate result stays
in the DB.

Resume: invoke with ``Command(resume={"approved": True/False})``.
A rejection sets stage ``rejected`` and ends the run without running
the next node.
"""
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Callable, TypedDict

from langgraph.checkpoint.sqlite.aio import AsyncSqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from sqlalchemy.orm import Session

from ..agents.base import AgentContext
from ..agents.be_dev_agent import BEDevAgent, BEDevAgentInput
from ..agents.designer_agent import DesignerAgent, DesignerAgentInput
from ..agents.fe_dev_agent import FEDevAgent, FEDevAgentInput
from ..agents.pm_agent import PMAgent, PMAgentInput
from ..agents.team_lead_agent import TeamLeadAgent, TeamLeadAgentInput
from ..config import settings
from ..db.models import PRD, Codegen, GateRun
from ..db.session import SessionLocal
from .gate import _initial_state as _gate_initial_state
from .gate import build_gate_graph


class FactoryState(TypedDict, total=False):
    """Ids only — assert this in tests (no ``content``/``screens`` keys)."""
    project_id: str
    prd_id: str | None
    design_id: str | None
    codegen_id: str | None
    gate_run_id: str | None
    stage: str
    error: str | None


def checkpoint_path() -> Path:
    """Checkpointer file, next to the app DB.

    ``sqlite:///./forgeai_v2.db`` -> ``./forgeai_v2_checkpoints.db``.
    Non-SQLite DATABASE_URLs (Neon in prod) fall back to a local file
    next to the working directory — the checkpointer is SQLite-only.
    """
    url = settings.database_url
    if url.startswith("sqlite:///"):
        db_path = Path(url[len("sqlite:///"):])
        if db_path.name in (":memory:", ""):
            return Path(tempfile.gettempdir()) / "forgeai_v2_checkpoints.db"
        return db_path.with_name(db_path.stem + "_checkpoints.db")
    return Path("forgeai_v2_checkpoints.db")


def initial_state(project_id: str) -> FactoryState:
    return {"project_id": project_id, "prd_id": None, "design_id": None,
            "codegen_id": None, "gate_run_id": None,
            "stage": "started", "error": None}


def build_factory_graph(checkpointer,
                        session_factory: Callable[[], Session] = SessionLocal):
    """Compile the factory graph against a given checkpointer.

    ``session_factory`` is injectable so tests can point nodes at a
    test DB; it defaults to the app's ``SessionLocal``.
    """
    graph = StateGraph(FactoryState)
    gate_graph = build_gate_graph(session_factory)

    async def _pm_node(state: FactoryState, config=None) -> dict:
        # client_ip rides in the invocation config, NOT in state: the
        # state assertion (ids only) must stay intact, and the config
        # is per-invocation so a resumed run can carry a fresh IP.
        client_ip = ((config or {}).get("configurable") or {}).get("client_ip")
        with session_factory() as db:
            from ..db.models import Project
            project = db.get(Project, state["project_id"])
            if project is None:
                return {"stage": "failed",
                        "error": f"Project {state['project_id']} not found"}
            result = await PMAgent().run_tracked(
                PMAgentInput(project_id=state["project_id"],
                             idea=project.idea),
                AgentContext(db=db, client_ip=client_ip))
        return {"prd_id": result.output.prd_id,
                "stage": "awaiting_prd_approval"}

    async def _approve_prd_node(state: FactoryState) -> dict:
        decision = interrupt({"stage": "awaiting_prd_approval",
                              "prd_id": state.get("prd_id")})
        approved = (decision.get("approved") if isinstance(decision, dict)
                    else bool(decision))
        if not approved:
            return {"stage": "rejected"}
        with session_factory() as db:
            prd = db.get(PRD, state.get("prd_id") or "")
            if prd is not None:
                prd.status = "approved"
                db.commit()
        return {"stage": "prd_approved"}

    async def _designer_node(state: FactoryState, config=None) -> dict:
        client_ip = ((config or {}).get("configurable") or {}).get("client_ip")
        with session_factory() as db:
            result = await DesignerAgent().run_tracked(
                DesignerAgentInput(project_id=state["project_id"],
                                   prd_id=state.get("prd_id") or ""),
                AgentContext(db=db, client_ip=client_ip))
        return {"design_id": result.output.design_id,
                "stage": "awaiting_design_approval"}

    async def _approve_design_node(state: FactoryState) -> dict:
        decision = interrupt({"stage": "awaiting_design_approval",
                              "design_id": state.get("design_id")})
        approved = (decision.get("approved") if isinstance(decision, dict)
                    else bool(decision))
        if not approved:
            return {"stage": "rejected"}
        # Create the shared codegens row BEFORE the fe_dev/be_dev
        # fan-out, so both agents update the same row (each its own
        # columns) instead of racing to create it.
        with session_factory() as db:
            row = Codegen(project_id=state["project_id"],
                          design_id=state.get("design_id"),
                          frontend_files=[], backend_files=[],
                          contract_result={})
            db.add(row)
            db.commit()
            db.refresh(row)
            codegen_id = row.id
        return {"stage": "design_approved", "codegen_id": codegen_id}

    async def _fe_dev_node(state: FactoryState) -> dict:
        with session_factory() as db:
            await FEDevAgent().run_tracked(
                FEDevAgentInput(project_id=state["project_id"],
                                design_id=state.get("design_id") or ""),
                AgentContext(db=db))
        # No state update: codegen_id is already in state (set by
        # approve_design). Returning it here would collide with the
        # be_dev node's identical update in the same step
        # (INVALID_CONCURRENT_GRAPH_UPDATE).
        return {}

    async def _be_dev_node(state: FactoryState) -> dict:
        with session_factory() as db:
            await BEDevAgent().run_tracked(
                BEDevAgentInput(project_id=state["project_id"],
                                design_id=state.get("design_id") or ""),
                AgentContext(db=db))
        return {}

    async def _team_lead_node(state: FactoryState) -> dict:
        with session_factory() as db:
            await TeamLeadAgent().run_tracked(
                TeamLeadAgentInput(project_id=state["project_id"],
                                   codegen_id=state.get("codegen_id") or ""),
                AgentContext(db=db))
        return {}

    async def _gate_node(state: FactoryState) -> dict:
        # The gate graph, invoked as a subgraph: same compiled
        # StateGraph the standalone gate endpoint runs, fed the
        # codegen id; the verdict + gate_run_id come back from the
        # persisted gate_runs row (finalize writes it).
        final = await gate_graph.ainvoke(
            _gate_initial_state(state["project_id"],
                                state.get("codegen_id") or "", 3))
        with session_factory() as db:
            row = (db.query(GateRun)
                   .filter(GateRun.codegen_id == state.get("codegen_id"))
                   .order_by(GateRun.created_at.desc()).first())
            gate_run_id = row.id if row is not None else None
        return {"gate_run_id": gate_run_id or final.get("gate_run_id"),
                "stage": "awaiting_ship_approval"}

    async def _approve_ship_node(state: FactoryState) -> dict:
        decision = interrupt({"stage": "awaiting_ship_approval",
                              "gate_run_id": state.get("gate_run_id")})
        approved = (decision.get("approved") if isinstance(decision, dict)
                    else bool(decision))
        if not approved:
            return {"stage": "rejected"}
        return {"stage": "done"}

    async def _done_node(state: FactoryState) -> dict:
        return {"stage": "done"}

    def _route_after_prd(state: FactoryState) -> str:
        return "end" if state.get("stage") == "rejected" else "designer"

    def _route_after_design(state: FactoryState) -> list[str] | str:
        # Reject ends the run; approve fans out to both dev agents in
        # parallel (LangGraph runs both, then team_lead waits for both).
        if state.get("stage") == "rejected":
            return "end"
        return ["fe_dev", "be_dev"]

    def _route_after_ship(state: FactoryState) -> str:
        return "end" if state.get("stage") == "rejected" else "done"

    graph.add_node("pm", _pm_node)
    graph.add_node("approve_prd", _approve_prd_node)
    graph.add_node("designer", _designer_node)
    graph.add_node("approve_design", _approve_design_node)
    graph.add_node("fe_dev", _fe_dev_node)
    graph.add_node("be_dev", _be_dev_node)
    graph.add_node("team_lead", _team_lead_node)
    graph.add_node("gate", _gate_node)
    graph.add_node("approve_ship", _approve_ship_node)
    graph.add_node("done", _done_node)
    graph.add_edge(START, "pm")
    graph.add_edge("pm", "approve_prd")
    graph.add_conditional_edges("approve_prd", _route_after_prd,
                                {"designer": "designer", "end": END})
    graph.add_edge("designer", "approve_design")
    graph.add_conditional_edges("approve_design", _route_after_design,
                                {"fe_dev": "fe_dev", "be_dev": "be_dev",
                                 "end": END})
    graph.add_edge("fe_dev", "team_lead")
    graph.add_edge("be_dev", "team_lead")
    graph.add_edge("team_lead", "gate")
    graph.add_edge("gate", "approve_ship")
    graph.add_conditional_edges("approve_ship", _route_after_ship,
                                {"done": "done", "end": END})
    graph.add_edge("done", END)
    return graph.compile(checkpointer=checkpointer)


@asynccontextmanager
async def open_factory_graph(session_factory=SessionLocal):
    """Yield a compiled factory graph backed by the SQLite checkpointer."""
    path = checkpoint_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    async with AsyncSqliteSaver.from_conn_string(str(path)) as checkpointer:
        yield build_factory_graph(checkpointer,
                                  session_factory=session_factory)


def _config(project_id: str, client_ip: str | None = None) -> dict:
    configurable = {"thread_id": project_id}
    if client_ip is not None:
        configurable["client_ip"] = client_ip
    return {"configurable": configurable}


async def start_factory_run(project_id: str,
                            client_ip: str | None = None) -> dict:
    """Invoke the graph from the start; returns the state at the first
    interrupt (PM done, awaiting PRD approval)."""
    async with open_factory_graph() as graph:
        return await graph.ainvoke(initial_state(project_id),
                                   _config(project_id, client_ip))


async def resume_factory_run(project_id: str, approved: bool,
                             client_ip: str | None = None) -> dict:
    """Resume a paused run with the human's decision."""
    async with open_factory_graph() as graph:
        return await graph.ainvoke(Command(resume={"approved": approved}),
                                   _config(project_id, client_ip))


async def get_factory_snapshot(project_id: str) -> dict | None:
    """Current checkpointed state values for a project, or None when no
    factory run exists. Reads the checkpointer only — no graph invocation."""
    path = checkpoint_path()
    if not path.exists():
        return None
    async with AsyncSqliteSaver.from_conn_string(str(path)) as checkpointer:
        graph = build_factory_graph(checkpointer)
        snapshot = await graph.aget_state(_config(project_id))
    if snapshot is None or not snapshot.values:
        return None
    return dict(snapshot.values)
