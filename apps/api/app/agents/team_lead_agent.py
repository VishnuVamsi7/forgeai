"""Team Lead Agent: stored codegen files -> contract check.

Wraps ``app.services.codegen.check_contract`` as an ``Agent``
subclass. Input is ids ONLY — the agent rebuilds the contract from
the stored PRD and loads the frontend/backend files from the
``codegens`` row itself. It persists the check as ``contract_result``
on the codegens row. A failed contract check does NOT stop the
factory: the gate re-checks the contract and BLOCKs on it, so the
failure is surfaced there with the full report.
"""
from pydantic import BaseModel

from ..services.codegen import (
    check_contract,
    get_codegen_row,
    load_codegen_artifacts,
)
from .base import Agent, AgentContext, AgentResult


class TeamLeadAgentInput(BaseModel):
    project_id: str
    codegen_id: str


class TeamLeadAgentOutput(BaseModel):
    contract_passed: bool
    finding_count: int


class TeamLeadAgent(Agent):
    name = "team_lead"
    input_schema = TeamLeadAgentInput
    output_schema = TeamLeadAgentOutput
    tools: list = []

    async def run(self, state: TeamLeadAgentInput,
                  ctx: AgentContext) -> AgentResult:
        contract, frontend, backend, _ = load_codegen_artifacts(
            ctx.db, state.project_id, state.codegen_id)
        check = check_contract(contract, frontend, backend)
        row = get_codegen_row(ctx.db, state.project_id, state.codegen_id)
        row.contract_result = check.model_dump()
        ctx.db.commit()
        output = TeamLeadAgentOutput(
            contract_passed=check.passed,
            finding_count=len(check.findings))
        return AgentResult(
            output=output, model="template", tokens=0,
            summary=(f"Contract check {state.codegen_id[:8]}: "
                     f"{'passed' if check.passed else 'FAILED'} "
                     f"({len(check.findings)} findings)"))
