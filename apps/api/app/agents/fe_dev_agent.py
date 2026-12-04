"""FE Dev Agent: stored design + PRD -> frontend files.

Wraps ``app.services.codegen.generate_frontend`` as an ``Agent``
subclass. Input is ids ONLY — the agent loads the design and the PRD
it was built from (by ``prd_version``) from the DB itself and never
accepts blobs. It writes ONLY the ``frontend_files`` column of the
shared ``codegens`` row (the BE Dev agent owns ``backend_files``);
the row is created here when it does not exist yet (standalone runs)
and is expected to already exist in the factory flow, where
``approve_design`` creates it before the fan-out.
"""
from pydantic import BaseModel

from ..core.contract import build_contract
from ..db.models import Codegen, Design, PRD
from ..services.codegen import generate_frontend
from .base import Agent, AgentContext, AgentResult


class FEDevAgentInput(BaseModel):
    project_id: str
    design_id: str


class FEDevAgentOutput(BaseModel):
    codegen_id: str
    fe_file_count: int


def _design_dict(design: Design) -> dict:
    return {"design_system": design.design_system or {},
            "screens": design.screens or []}


def _prd_content(db, project_id: str, design: Design) -> dict:
    prd = (db.query(PRD)
           .filter(PRD.project_id == project_id,
                   PRD.version == design.prd_version).first())
    if prd is None:
        prd = (db.query(PRD).filter(PRD.project_id == project_id)
               .order_by(PRD.version.desc()).first())
    if prd is None:
        raise ValueError(f"No PRD found for project {project_id}")
    return prd.content or {}


def _get_or_create_codegen(db, project_id: str, design_id: str) -> Codegen:
    row = (db.query(Codegen)
           .filter(Codegen.project_id == project_id,
                   Codegen.design_id == design_id)
           .order_by(Codegen.created_at.desc()).first())
    if row is None:
        row = Codegen(project_id=project_id, design_id=design_id,
                      frontend_files=[], backend_files=[],
                      contract_result={})
        db.add(row)
        db.flush()
    return row


class FEDevAgent(Agent):
    name = "fe_dev"
    input_schema = FEDevAgentInput
    output_schema = FEDevAgentOutput
    tools: list = []

    async def run(self, state: FEDevAgentInput,
                  ctx: AgentContext) -> AgentResult:
        design = ctx.db.get(Design, state.design_id)
        if design is None or design.project_id != state.project_id:
            raise ValueError(
                f"Design {state.design_id} not found for project {state.project_id}")
        prd = _prd_content(ctx.db, state.project_id, design)
        contract = build_contract(prd)
        files = generate_frontend(prd, _design_dict(design), contract)
        row = _get_or_create_codegen(ctx.db, state.project_id, state.design_id)
        # Only its own column — never touch backend_files.
        row.frontend_files = [f.model_dump() for f in files]
        ctx.db.commit()
        ctx.db.refresh(row)
        output = FEDevAgentOutput(codegen_id=row.id, fe_file_count=len(files))
        return AgentResult(
            output=output, model="template", tokens=0,
            summary=(f"FE codegen {row.id[:8]}: {len(files)} frontend files "
                     f"for {prd.get('product_name', 'App')}"))
