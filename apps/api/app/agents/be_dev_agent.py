"""BE Dev Agent: stored design + PRD -> backend files.

Wraps ``app.services.codegen.generate_backend`` as an ``Agent``
subclass. Input is ids ONLY — the agent loads the PRD (by the
design's ``prd_version``) from the DB itself and never accepts blobs.
It writes ONLY the ``backend_files`` column of the shared ``codegens``
row (the FE Dev agent owns ``frontend_files``); the row is created
here when it does not exist yet (standalone runs) and is expected to
already exist in the factory flow, where ``approve_design`` creates
it before the fan-out.
"""
from pydantic import BaseModel

from ..core.contract import build_contract
from ..db.models import Codegen, Design
from ..services.codegen import generate_backend
from .base import Agent, AgentContext, AgentResult
from .fe_dev_agent import _get_or_create_codegen, _prd_content


class BEDevAgentInput(BaseModel):
    project_id: str
    design_id: str


class BEDevAgentOutput(BaseModel):
    codegen_id: str
    be_file_count: int


class BEDevAgent(Agent):
    name = "be_dev"
    input_schema = BEDevAgentInput
    output_schema = BEDevAgentOutput
    tools: list = []

    async def run(self, state: BEDevAgentInput,
                  ctx: AgentContext) -> AgentResult:
        design = ctx.db.get(Design, state.design_id)
        if design is None or design.project_id != state.project_id:
            raise ValueError(
                f"Design {state.design_id} not found for project {state.project_id}")
        prd = _prd_content(ctx.db, state.project_id, design)
        contract = build_contract(prd)
        files = generate_backend(prd, contract)
        row = _get_or_create_codegen(ctx.db, state.project_id, state.design_id)
        # Only its own column — never touch frontend_files.
        row.backend_files = [f.model_dump() for f in files]
        ctx.db.commit()
        ctx.db.refresh(row)
        output = BEDevAgentOutput(codegen_id=row.id, be_file_count=len(files))
        return AgentResult(
            output=output, model="template", tokens=0,
            summary=(f"BE codegen {row.id[:8]}: {len(files)} backend files "
                     f"for {prd.get('product_name', 'App')}"))
