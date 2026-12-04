"""Phase C codegen tests: FE/BE agents share one codegens row, Team
Lead contract check passes on StreakU and fails on a broken build,
standalone /codegen endpoint. Template mode throughout (no keys)."""
import asyncio

import pytest

from app.agents.be_dev_agent import BEDevAgent, BEDevAgentInput
from app.agents.designer_agent import DesignerAgent, DesignerAgentInput
from app.agents.fe_dev_agent import FEDevAgent, FEDevAgentInput
from app.agents.pm_agent import PMAgent, PMAgentInput
from app.agents.team_lead_agent import TeamLeadAgent, TeamLeadAgentInput
from app.agents.base import AgentContext
from app.db.models import AgentRun, Codegen, Design, PRD
from app.db.session import SessionLocal

STREAKU_IDEA = ("StreakU, a habit tracker that keeps daily streaks alive "
                "with friends and gentle reminders")


def _make_project(client, idea: str = STREAKU_IDEA) -> str:
    r = client.post("/api/projects", json={"idea": idea})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _run_pm_and_designer(project_id: str):
    with SessionLocal() as db:
        pm = asyncio.run(PMAgent().run_tracked(
            PMAgentInput(project_id=project_id, idea=STREAKU_IDEA),
            AgentContext(db=db)))
    with SessionLocal() as db:
        designer = asyncio.run(DesignerAgent().run_tracked(
            DesignerAgentInput(project_id=project_id, prd_id=pm.output.prd_id),
            AgentContext(db=db)))
    return pm.output.prd_id, designer.output.design_id


def _codegen_rows(project_id: str):
    with SessionLocal() as db:
        return (db.query(Codegen)
                .filter(Codegen.project_id == project_id).all())


def _agent_runs(project_id: str, agent: str):
    with SessionLocal() as db:
        return (db.query(AgentRun)
                .filter(AgentRun.project_id == project_id,
                        AgentRun.agent == agent).all())


def test_fe_and_be_agents_share_one_codegen_row(client):
    project_id = _make_project(client)
    _, design_id = _run_pm_and_designer(project_id)

    with SessionLocal() as db:
        fe = asyncio.run(FEDevAgent().run_tracked(
            FEDevAgentInput(project_id=project_id, design_id=design_id),
            AgentContext(db=db)))
    assert fe.output.fe_file_count == 9

    # After FE only: one row, frontend filled, backend still empty.
    rows = _codegen_rows(project_id)
    assert len(rows) == 1
    assert len(rows[0].frontend_files) == 9
    assert rows[0].backend_files == []
    codegen_id = rows[0].id
    assert fe.output.codegen_id == codegen_id

    with SessionLocal() as db:
        be = asyncio.run(BEDevAgent().run_tracked(
            BEDevAgentInput(project_id=project_id, design_id=design_id),
            AgentContext(db=db)))
    assert be.output.be_file_count == 11
    assert be.output.codegen_id == codegen_id

    # Still one row; BE filled only its own columns, FE files intact.
    rows = _codegen_rows(project_id)
    assert len(rows) == 1
    assert len(rows[0].frontend_files) == 9
    assert len(rows[0].backend_files) == 11
    assert rows[0].design_id == design_id

    for agent in ("fe_dev", "be_dev"):
        runs = _agent_runs(project_id, agent)
        assert len(runs) == 1
        assert runs[0].model == "template"


def test_team_lead_contract_passes_on_streaku(client):
    project_id = _make_project(client)
    _, design_id = _run_pm_and_designer(project_id)

    with SessionLocal() as db:
        fe = asyncio.run(FEDevAgent().run_tracked(
            FEDevAgentInput(project_id=project_id, design_id=design_id),
            AgentContext(db=db)))
        be = asyncio.run(BEDevAgent().run_tracked(
            BEDevAgentInput(project_id=project_id, design_id=design_id),
            AgentContext(db=db)))
    assert fe.output.codegen_id == be.output.codegen_id
    codegen_id = fe.output.codegen_id

    with SessionLocal() as db:
        result = asyncio.run(TeamLeadAgent().run_tracked(
            TeamLeadAgentInput(project_id=project_id, codegen_id=codegen_id),
            AgentContext(db=db)))
    assert result.output.contract_passed is True
    assert result.output.finding_count == 0

    rows = _codegen_rows(project_id)
    assert rows[0].contract_result["passed"] is True
    assert rows[0].contract_result["findings"] == []
    assert len(_agent_runs(project_id, "team_lead")) == 1


def test_team_lead_contract_fails_on_broken_build(client):
    """Delete the /entries stub from main.py: the backend no longer
    has the POST /entries route, so the contract check must fail."""
    project_id = _make_project(client)
    _, design_id = _run_pm_and_designer(project_id)

    with SessionLocal() as db:
        fe = asyncio.run(FEDevAgent().run_tracked(
            FEDevAgentInput(project_id=project_id, design_id=design_id),
            AgentContext(db=db)))
        asyncio.run(BEDevAgent().run_tracked(
            BEDevAgentInput(project_id=project_id, design_id=design_id),
            AgentContext(db=db)))
    codegen_id = fe.output.codegen_id

    with SessionLocal() as db:
        row = db.get(Codegen, codegen_id)
        backend = [dict(f) for f in row.backend_files]
        main = next(f for f in backend if f["path"] == "main.py")
        assert "/entries" in main["content"]
        main["content"] = main["content"].replace(
            "@app.post('/entries', dependencies=[Depends(get_current_user)])\n"
            "def createEntry_stub():\n    return {}\n",
            "")
        assert "/entries" not in main["content"]
        row.backend_files = backend
        db.commit()

    with SessionLocal() as db:
        result = asyncio.run(TeamLeadAgent().run_tracked(
            TeamLeadAgentInput(project_id=project_id, codegen_id=codegen_id),
            AgentContext(db=db)))
    assert result.output.contract_passed is False
    assert result.output.finding_count >= 1
    with SessionLocal() as db:
        row = db.get(Codegen, codegen_id)
    assert row.contract_result["passed"] is False
    assert any("POST /entries" in f["message"]
               for f in row.contract_result["findings"])


def test_fe_agent_rejects_unknown_design_and_still_logs(client):
    project_id = _make_project(client)
    with SessionLocal() as db:
        with pytest.raises(ValueError, match="not found"):
            asyncio.run(FEDevAgent().run_tracked(
                FEDevAgentInput(
                    project_id=project_id,
                    design_id="00000000-0000-0000-0000-000000000000"),
                AgentContext(db=db)))
    assert len(_agent_runs(project_id, "fe_dev")) == 1


def test_codegen_http_endpoint_end_to_end(client):
    project_id = _make_project(client)
    assert client.post(f"/api/projects/{project_id}/factory/start").status_code == 200
    assert client.post(f"/api/projects/{project_id}/factory/approve-prd",
                       json={"approved": True}).status_code == 200

    r = client.post(f"/api/projects/{project_id}/codegen", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["fe_file_count"] == 9
    assert body["be_file_count"] == 11
    assert body["contract_passed"] is True
    assert body["finding_count"] == 0
    assert body["codegen_id"]

    rows = _codegen_rows(project_id)
    assert len(rows) == 1
    assert rows[0].id == body["codegen_id"]

    # Re-run overwrites the same row (latest design), not a second row.
    r2 = client.post(f"/api/projects/{project_id}/codegen", json={})
    assert r2.status_code == 200, r2.text
    assert r2.json()["codegen_id"] == body["codegen_id"]
    assert len(_codegen_rows(project_id)) == 1


def test_codegen_http_endpoint_without_design_is_409(client):
    project_id = _make_project(client)
    r = client.post(f"/api/projects/{project_id}/codegen", json={})
    assert r.status_code == 409
    assert client.post(f"/api/projects/{project_id}/gate",
                       json={}).status_code == 409


def test_codegen_http_endpoint_missing_project_404(client):
    import uuid
    missing = str(uuid.uuid4())
    assert client.post(f"/api/projects/{missing}/codegen",
                       json={}).status_code == 404
    assert client.post(f"/api/projects/{missing}/gate",
                       json={}).status_code == 404
