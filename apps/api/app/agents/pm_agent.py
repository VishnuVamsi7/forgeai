"""PM Agent: idea -> versioned PRD, persisted in the DB.

Wraps the Phase A ``app.services.pm.generate_prd`` as an ``Agent``
subclass. Input is ids + the idea; the agent loads the project from
the DB, generates the PRD, and persists it as the next version
(status ``draft``).
"""
from pydantic import BaseModel, Field
from sqlalchemy import func

from ..core.schemas import PRDRequest
from ..db.models import PRD, Project
from ..services.pm import generate_prd
from .base import Agent, AgentContext, AgentResult


class PMAgentInput(BaseModel):
    project_id: str
    idea: str = ""  # empty = use the project's stored idea


class PMAgentOutput(BaseModel):
    prd_id: str
    version: int
    feature_count: int
    story_count: int
    generated_by: str


class PMAgent(Agent):
    name = "pm"
    input_schema = PMAgentInput
    output_schema = PMAgentOutput
    tools: list = []

    async def run(self, state: PMAgentInput, ctx: AgentContext) -> AgentResult:
        project = ctx.db.get(Project, state.project_id)
        if project is None:
            raise ValueError(f"Project {state.project_id} not found")
        idea = state.idea.strip() or project.idea
        prd = await generate_prd(PRDRequest(idea=idea),
                                client_ip=ctx.client_ip)
        max_version = ctx.db.query(func.max(PRD.version)).filter(
            PRD.project_id == state.project_id).scalar()
        version = (max_version or 0) + 1
        row = PRD(project_id=state.project_id, version=version,
                  content=prd.model_dump(), status="draft")
        ctx.db.add(row)
        ctx.db.commit()
        ctx.db.refresh(row)
        output = PMAgentOutput(
            prd_id=row.id, version=version,
            feature_count=len(prd.features),
            story_count=len(prd.user_stories),
            generated_by=prd.generated_by)
        return AgentResult(
            output=output, model=prd.model or "template", tokens=0,
            summary=(f"PRD v{version}: {len(prd.features)} features, "
                     f"{len(prd.user_stories)} stories ({prd.generated_by})"))
