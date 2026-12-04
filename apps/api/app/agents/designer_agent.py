"""Designer Agent: stored PRD -> persisted design.

Ports the v1 two-stage designer (``services.designer``) as an
``Agent`` subclass. Input is ids ONLY — the agent loads the PRD
content from the DB itself and never accepts a PRD blob as input.
Persists a ``designs`` row (design_system + screens JSON, prd_version).
"""
from pydantic import BaseModel

from ..core.schemas import DesignRequest
from ..db.models import PRD, Design
from ..services.designer import generate_full_design
from .base import Agent, AgentContext, AgentResult


class DesignerAgentInput(BaseModel):
    project_id: str
    prd_id: str


class DesignerAgentOutput(BaseModel):
    design_id: str
    screen_count: int
    primary_color: str
    generated_by: str
    fallback_reason: str = ""


class DesignerAgent(Agent):
    name = "designer"
    input_schema = DesignerAgentInput
    output_schema = DesignerAgentOutput
    tools: list = []

    async def run(self, state: DesignerAgentInput,
                  ctx: AgentContext) -> AgentResult:
        prd_row = ctx.db.get(PRD, state.prd_id)
        if prd_row is None or prd_row.project_id != state.project_id:
            raise ValueError(
                f"PRD {state.prd_id} not found for project {state.project_id}")
        content = prd_row.content or {}
        full = await generate_full_design(DesignRequest(prd=content),
                                          client_ip=ctx.client_ip)
        row = Design(
            project_id=state.project_id,
            prd_version=prd_row.version,
            design_system=full.design_system.model_dump(),
            # Full per-screen layouts (blocks + navigation), not just the
            # stage-1 plans — this is the artifact Phase 3 builds from.
            screens=[s.model_dump() for s in full.screen_designs],
            generated_by=full.generated_by,
            fallback_reason=full.fallback_reason)
        ctx.db.add(row)
        ctx.db.commit()
        ctx.db.refresh(row)
        output = DesignerAgentOutput(
            design_id=row.id,
            screen_count=len(full.screen_designs),
            primary_color=full.design_system.palette.primary,
            generated_by=full.generated_by,
            fallback_reason=full.fallback_reason)
        return AgentResult(
            output=output, model=full.model or "template", tokens=0,
            summary=(f"Design {row.id[:8]}: {len(full.screen_designs)} screens, "
                     f"primary {full.design_system.palette.primary} "
                     f"({full.generated_by})"))
