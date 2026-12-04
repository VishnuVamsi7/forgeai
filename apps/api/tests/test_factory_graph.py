"""Factory graph tests: real LangGraph interrupts, resume/approve and
reject paths, ids-only state, per-project isolation — plus the HTTP
factory endpoints end to end (template mode, no keys)."""
import asyncio

from app.db.models import AgentRun, Codegen, Design, GateRun, PRD
from app.db.session import SessionLocal
from app.graph.factory import (
    get_factory_snapshot,
    resume_factory_run,
    start_factory_run,
)

STREAKU_IDEA = ("StreakU, a habit tracker that keeps daily streaks alive "
                "with friends and gentle reminders")

_ALLOWED_STATE_KEYS = {"project_id", "prd_id", "design_id", "codegen_id",
                       "gate_run_id", "stage", "error"}


def _make_project(client, idea: str = STREAKU_IDEA) -> str:
    r = client.post("/api/projects", json={"idea": idea})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _prd_rows(project_id: str):
    with SessionLocal() as db:
        return (db.query(PRD).filter(PRD.project_id == project_id).all())


def _design_rows(project_id: str):
    with SessionLocal() as db:
        return (db.query(Design).filter(Design.project_id == project_id).all())


def _assert_ids_only(state: dict) -> None:
    keys = set(state) - {"__interrupt__"}
    assert keys <= _ALLOWED_STATE_KEYS, f"blob keys in state: {keys}"
    assert "content" not in state and "screens" not in state


def test_graph_interrupts_after_pm_and_state_is_ids_only(client):
    project_id = _make_project(client)
    state = asyncio.run(start_factory_run(project_id))
    _assert_ids_only(state)
    assert state["stage"] == "awaiting_prd_approval"
    assert state["prd_id"]
    assert state["design_id"] is None
    assert len(_prd_rows(project_id)) == 1
    assert _prd_rows(project_id)[0].version == 1
    assert len(_design_rows(project_id)) == 0  # designer has not run yet


def test_graph_reject_prd_ends_without_design(client):
    project_id = _make_project(client)
    asyncio.run(start_factory_run(project_id))
    state = asyncio.run(resume_factory_run(project_id, approved=False))
    _assert_ids_only(state)
    assert state["stage"] == "rejected"
    assert len(_design_rows(project_id)) == 0
    with SessionLocal() as db:
        runs = (db.query(AgentRun)
                .filter(AgentRun.project_id == project_id).all())
    assert [r.agent for r in runs] == ["pm"]


def test_graph_approve_prd_runs_designer_and_interrupts_again(client):
    project_id = _make_project(client)
    asyncio.run(start_factory_run(project_id))
    state = asyncio.run(resume_factory_run(project_id, approved=True))
    _assert_ids_only(state)
    assert state["stage"] == "awaiting_design_approval"
    assert state["design_id"]
    designs = _design_rows(project_id)
    assert len(designs) == 1
    assert designs[0].prd_version == 1
    assert len(designs[0].screens) == 5
    assert designs[0].design_system["palette"]["primary"] == "#FF4D24"
    with SessionLocal() as db:
        prd = (db.query(PRD).filter(PRD.project_id == project_id).first())
    assert prd.status == "approved"


def _codegen_rows(project_id: str):
    with SessionLocal() as db:
        return (db.query(Codegen)
                .filter(Codegen.project_id == project_id).all())


def _gate_rows(project_id: str):
    with SessionLocal() as db:
        codegens = _codegen_rows(project_id)
        ids = [c.id for c in codegens]
        if not ids:
            return []
        return (db.query(GateRun)
                .filter(GateRun.codegen_id.in_(ids)).all())


def _agent_names(project_id: str):
    with SessionLocal() as db:
        runs = (db.query(AgentRun)
                .filter(AgentRun.project_id == project_id)
                .order_by(AgentRun.created_at).all())
    return [r.agent for r in runs]


def test_graph_approve_design_runs_codegen_and_gate_then_waits_for_ship(client):
    """Phase C: approving the design no longer ends the run. It fans
    out to FE + BE dev (one shared codegens row), runs the Team Lead
    contract check and the gate subgraph, then pauses at the SHIP
    interrupt — no ``done`` stage until approve-ship."""
    project_id = _make_project(client)
    asyncio.run(start_factory_run(project_id))
    asyncio.run(resume_factory_run(project_id, approved=True))
    state = asyncio.run(resume_factory_run(project_id, approved=True))
    _assert_ids_only(state)
    assert state["stage"] == "awaiting_ship_approval"
    assert state["codegen_id"]
    assert state["gate_run_id"]

    rows = _codegen_rows(project_id)
    assert len(rows) == 1
    assert len(rows[0].frontend_files) == 9
    assert len(rows[0].backend_files) == 11
    assert rows[0].contract_result["passed"] is True

    gates = _gate_rows(project_id)
    assert len(gates) == 1
    assert gates[0].verdict == "SHIP"
    assert len(gates[0].rounds) == 1
    assert (gates[0].rounds[0]["qa_pass"], gates[0].rounds[0]["qa_fail"],
            gates[0].rounds[0]["qa_warn"]) == (11, 0, 2)

    # The SHIP interrupt actually pauses: the snapshot shows the wait.
    snapshot = asyncio.run(get_factory_snapshot(project_id))
    assert snapshot["stage"] == "awaiting_ship_approval"
    assert snapshot["codegen_id"] and snapshot["gate_run_id"]

    # Approve SHIP -> done.
    state = asyncio.run(resume_factory_run(project_id, approved=True))
    _assert_ids_only(state)
    assert state["stage"] == "done"
    snapshot = asyncio.run(get_factory_snapshot(project_id))
    assert snapshot["stage"] == "done"

    names = _agent_names(project_id)
    assert names[:2] == ["pm", "designer"]
    assert set(names[2:4]) == {"fe_dev", "be_dev"}
    assert names[4:] == ["team_lead", "qa", "security"]


def test_graph_reject_ship_ends_as_rejected_with_gate_kept(client):
    """A SHIP rejection ends the run as ``rejected``; the gate result
    stays in the DB."""
    project_id = _make_project(client)
    asyncio.run(start_factory_run(project_id))
    asyncio.run(resume_factory_run(project_id, approved=True))
    state = asyncio.run(resume_factory_run(project_id, approved=True))
    assert state["stage"] == "awaiting_ship_approval"
    state = asyncio.run(resume_factory_run(project_id, approved=False))
    _assert_ids_only(state)
    assert state["stage"] == "rejected"
    gates = _gate_rows(project_id)
    assert len(gates) == 1
    assert gates[0].verdict == "SHIP"
    snapshot = asyncio.run(get_factory_snapshot(project_id))
    assert snapshot["stage"] == "rejected"


def test_graph_reject_design_ends_without_codegen(client):
    project_id = _make_project(client)
    asyncio.run(start_factory_run(project_id))
    asyncio.run(resume_factory_run(project_id, approved=True))
    state = asyncio.run(resume_factory_run(project_id, approved=False))
    _assert_ids_only(state)
    assert state["stage"] == "rejected"
    assert len(_codegen_rows(project_id)) == 0
    assert len(_gate_rows(project_id)) == 0
    assert _agent_names(project_id) == ["pm", "designer"]


def test_graph_two_projects_do_not_interfere(client):
    p1 = _make_project(client)
    p2 = _make_project(client, idea="MealPlanner, a weekly meal planning app")
    asyncio.run(start_factory_run(p1))
    asyncio.run(start_factory_run(p2))
    # Approve only p1's PRD.
    asyncio.run(resume_factory_run(p1, approved=True))
    s1 = asyncio.run(get_factory_snapshot(p1))
    s2 = asyncio.run(get_factory_snapshot(p2))
    assert s1["stage"] == "awaiting_design_approval"
    assert s2["stage"] == "awaiting_prd_approval"
    assert len(_design_rows(p1)) == 1
    assert len(_design_rows(p2)) == 0
    assert s1["prd_id"] != s2["prd_id"]


def test_factory_http_end_to_end_streaku(client):
    project_id = _make_project(client)

    start = client.post(f"/api/projects/{project_id}/factory/start")
    assert start.status_code == 200, start.text
    body = start.json()
    assert body["stage"] == "awaiting_prd_approval"
    assert body["version"] == 1
    prd_id = body["prd_id"]

    # The graph actually pauses: status shows the wait and no design
    # row exists yet.
    status = client.get(f"/api/projects/{project_id}/factory/status")
    assert status.status_code == 200, status.text
    assert status.json()["stage"] == "awaiting_prd_approval"
    assert status.json()["prd_id"] == prd_id
    assert status.json()["design_id"] is None
    assert len(_design_rows(project_id)) == 0

    approve_prd = client.post(
        f"/api/projects/{project_id}/factory/approve-prd",
        json={"approved": True})
    assert approve_prd.status_code == 200, approve_prd.text
    assert approve_prd.json()["stage"] == "awaiting_design_approval"
    assert approve_prd.json()["screen_count"] == 5
    design_id = approve_prd.json()["design_id"]

    status = client.get(f"/api/projects/{project_id}/factory/status")
    assert status.json()["stage"] == "awaiting_design_approval"
    assert status.json()["design_id"] == design_id

    approve_design = client.post(
        f"/api/projects/{project_id}/factory/approve-design",
        json={"approved": True})
    assert approve_design.status_code == 200, approve_design.text
    # Codegen + gate ran, and the run now pauses at the SHIP interrupt.
    assert approve_design.json()["stage"] == "awaiting_ship_approval"
    assert approve_design.json()["design_id"] == design_id
    assert approve_design.json()["codegen_id"]
    assert approve_design.json()["gate_verdict"] == "SHIP"
    assert approve_design.json()["fe_file_count"] == 9
    assert approve_design.json()["be_file_count"] == 11
    assert approve_design.json()["contract_passed"] is True
    codegen_id = approve_design.json()["codegen_id"]
    gate_run_id = approve_design.json()["gate_run_id"]

    status = client.get(f"/api/projects/{project_id}/factory/status")
    assert status.json()["stage"] == "awaiting_ship_approval"
    assert status.json()["codegen_id"] == codegen_id
    assert status.json()["gate_run_id"] == gate_run_id
    assert status.json()["gate_verdict"] == "SHIP"

    with SessionLocal() as db:
        codegens = (db.query(Codegen)
                    .filter(Codegen.project_id == project_id).all())
        gates = (db.query(GateRun)
                 .filter(GateRun.codegen_id == codegen_id).all())
    assert len(codegens) == 1
    assert len(codegens[0].frontend_files) == 9
    assert len(codegens[0].backend_files) == 11
    assert codegens[0].contract_result["passed"] is True
    assert len(gates) == 1
    assert gates[0].verdict == "SHIP"
    assert len(gates[0].rounds) == 1
    assert (gates[0].rounds[0]["qa_pass"], gates[0].rounds[0]["qa_fail"],
            gates[0].rounds[0]["qa_warn"]) == (11, 0, 2)

    approve_ship = client.post(
        f"/api/projects/{project_id}/factory/approve-ship",
        json={"approved": True})
    assert approve_ship.status_code == 200, approve_ship.text
    assert approve_ship.json()["stage"] == "done"
    assert approve_ship.json()["gate_verdict"] == "SHIP"

    status = client.get(f"/api/projects/{project_id}/factory/status")
    assert status.json()["stage"] == "done"

    names = _agent_names(project_id)
    assert names[:2] == ["pm", "designer"]
    assert set(names[2:4]) == {"fe_dev", "be_dev"}
    assert names[4:] == ["team_lead", "qa", "security"]
    with SessionLocal() as db:
        runs = (db.query(AgentRun)
                .filter(AgentRun.project_id == project_id)
                .order_by(AgentRun.created_at).all())
    assert all(r.model == "template" for r in runs)


def test_factory_http_reject_prd(client):
    project_id = _make_project(client)
    assert client.post(f"/api/projects/{project_id}/factory/start").status_code == 200
    r = client.post(f"/api/projects/{project_id}/factory/approve-prd",
                    json={"approved": False})
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "rejected"
    assert len(_design_rows(project_id)) == 0
    status = client.get(f"/api/projects/{project_id}/factory/status")
    assert status.json()["stage"] == "rejected"


def test_factory_http_reject_ship(client):
    project_id = _make_project(client)
    assert client.post(f"/api/projects/{project_id}/factory/start").status_code == 200
    assert client.post(f"/api/projects/{project_id}/factory/approve-prd",
                       json={"approved": True}).status_code == 200
    r = client.post(f"/api/projects/{project_id}/factory/approve-design",
                    json={"approved": True})
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "awaiting_ship_approval"
    r = client.post(f"/api/projects/{project_id}/factory/approve-ship",
                    json={"approved": False})
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "rejected"
    assert r.json()["gate_verdict"] == "SHIP"  # gate result kept in the DB
    status = client.get(f"/api/projects/{project_id}/factory/status")
    assert status.json()["stage"] == "rejected"


def test_factory_http_approve_without_start_is_409(client):
    project_id = _make_project(client)
    r = client.post(f"/api/projects/{project_id}/factory/approve-prd",
                    json={"approved": True})
    assert r.status_code == 409
    assert r.json()["code"] == "HTTP_ERROR"
    r = client.post(f"/api/projects/{project_id}/factory/approve-design",
                    json={"approved": True})
    assert r.status_code == 409
    r = client.post(f"/api/projects/{project_id}/factory/approve-ship",
                    json={"approved": True})
    assert r.status_code == 409


def test_factory_http_start_twice_is_409(client):
    project_id = _make_project(client)
    assert client.post(f"/api/projects/{project_id}/factory/start").status_code == 200
    r = client.post(f"/api/projects/{project_id}/factory/start")
    assert r.status_code == 409


def test_factory_http_missing_project_404(client):
    import uuid
    missing = str(uuid.uuid4())
    assert client.post(f"/api/projects/{missing}/factory/start").status_code == 404
    assert client.get(f"/api/projects/{missing}/factory/status").status_code == 404
