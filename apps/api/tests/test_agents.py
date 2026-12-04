"""Agent tests: base audit logging (success AND failure), PM agent
persists a versioned PRD, Designer agent persists a design from a
stored PRD. Template mode throughout (no keys in the test env)."""
import asyncio

import pytest
from pydantic import BaseModel

from app.agents.base import Agent, AgentContext, AgentResult
from app.agents.designer_agent import DesignerAgent, DesignerAgentInput
from app.agents.pm_agent import PMAgent, PMAgentInput
from app.db.models import AgentRun, Design, PRD, Project
from app.db.session import SessionLocal

STREAKU_IDEA = ("StreakU, a habit tracker that keeps daily streaks alive "
                "with friends and gentle reminders")


def _make_project(idea: str = STREAKU_IDEA) -> str:
    with SessionLocal() as db:
        project = Project(name="StreakU", idea=idea)
        db.add(project)
        db.commit()
        db.refresh(project)
        return project.id


def _agent_runs(project_id: str, agent: str | None = None) -> list[AgentRun]:
    with SessionLocal() as db:
        q = db.query(AgentRun).filter(AgentRun.project_id == project_id)
        if agent:
            q = q.filter(AgentRun.agent == agent)
        return q.order_by(AgentRun.created_at).all()


def _prd_rows(project_id: str) -> list[PRD]:
    with SessionLocal() as db:
        return (db.query(PRD).filter(PRD.project_id == project_id)
                .order_by(PRD.version).all())


def test_pm_agent_persists_versioned_prd_and_audit_row():
    project_id = _make_project()
    with SessionLocal() as db:
        result = asyncio.run(PMAgent().run_tracked(
            PMAgentInput(project_id=project_id, idea=STREAKU_IDEA),
            AgentContext(db=db)))
    assert result.output.version == 1
    assert result.output.feature_count == 5
    assert result.output.story_count == 2
    assert result.output.generated_by == "template"
    assert result.model == "template"

    rows = _prd_rows(project_id)
    assert len(rows) == 1
    assert rows[0].version == 1
    assert rows[0].status == "draft"
    assert len(rows[0].content["features"]) == 5

    runs = _agent_runs(project_id, "pm")
    assert len(runs) == 1
    assert runs[0].model == "template"
    assert runs[0].duration_ms >= 0
    assert runs[0].input_summary and len(runs[0].input_summary) <= 200
    assert runs[0].output_summary and len(runs[0].output_summary) <= 200
    assert "5 features" in runs[0].output_summary

    # Second run versions up.
    with SessionLocal() as db:
        result2 = asyncio.run(PMAgent().run_tracked(
            PMAgentInput(project_id=project_id, idea=STREAKU_IDEA),
            AgentContext(db=db)))
    assert result2.output.version == 2
    assert len(_agent_runs(project_id, "pm")) == 2


class _BoomOutput(BaseModel):
    ok: bool = False


class _BoomAgent(Agent):
    name = "boom"
    input_schema = PMAgentInput
    output_schema = _BoomOutput
    tools: list = []

    async def run(self, state: PMAgentInput, ctx: AgentContext) -> AgentResult:
        raise RuntimeError("kaboom")


def test_agent_base_writes_row_on_failure():
    project_id = _make_project()
    with SessionLocal() as db:
        with pytest.raises(RuntimeError, match="kaboom"):
            asyncio.run(_BoomAgent().run_tracked(
                PMAgentInput(project_id=project_id, idea=STREAKU_IDEA),
                AgentContext(db=db)))
    runs = _agent_runs(project_id, "boom")
    assert len(runs) == 1
    assert "FAILED" in runs[0].output_summary
    assert "kaboom" in runs[0].output_summary
    assert runs[0].duration_ms >= 0


def test_designer_agent_persists_design_from_stored_prd():
    project_id = _make_project()
    with SessionLocal() as db:
        pm_result = asyncio.run(PMAgent().run_tracked(
            PMAgentInput(project_id=project_id, idea=STREAKU_IDEA),
            AgentContext(db=db)))
    prd_id = pm_result.output.prd_id

    with SessionLocal() as db:
        result = asyncio.run(DesignerAgent().run_tracked(
            DesignerAgentInput(project_id=project_id, prd_id=prd_id),
            AgentContext(db=db)))
    assert result.output.screen_count == 5
    assert result.output.primary_color == "#FF4D24"
    assert result.output.generated_by == "template"
    assert result.model == "template"

    with SessionLocal() as db:
        designs = (db.query(Design)
                   .filter(Design.project_id == project_id).all())
    assert len(designs) == 1
    assert designs[0].prd_version == 1
    assert designs[0].design_system["palette"]["primary"] == "#FF4D24"
    assert len(designs[0].screens) == 5

    runs = _agent_runs(project_id, "designer")
    assert len(runs) == 1
    assert runs[0].model == "template"
    assert "5 screens" in runs[0].output_summary


def test_designer_agent_rejects_unknown_prd_and_still_logs():
    project_id = _make_project()
    with SessionLocal() as db:
        with pytest.raises(ValueError, match="not found"):
            asyncio.run(DesignerAgent().run_tracked(
                DesignerAgentInput(project_id=project_id,
                                   prd_id="00000000-0000-0000-0000-000000000000"),
                AgentContext(db=db)))
    assert len(_agent_runs(project_id, "designer")) == 1
