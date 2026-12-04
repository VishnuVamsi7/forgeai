"""Security Agent: stored codegen -> security findings.

Wraps ``app.services.gate_checks.scan_security`` as an ``Agent``
subclass. Input is ids ONLY — the agent rebuilds the ``BuildInput``
from the stored ``codegens`` row itself. Output carries the full
finding list (the gate subgraph patches the ``gate_blocker`` ones)
plus blocker/advisory counts. Static scans only.
"""
from pydantic import BaseModel

from ..core.schemas import SecurityFinding
from ..services.codegen import load_build_input
from ..services.gate_checks import scan_security
from .base import Agent, AgentContext, AgentResult


class SecurityAgentInput(BaseModel):
    project_id: str
    codegen_id: str


class SecurityAgentOutput(BaseModel):
    blocker_count: int
    advisory_count: int
    findings: list[SecurityFinding]


class SecurityAgent(Agent):
    name = "security"
    input_schema = SecurityAgentInput
    output_schema = SecurityAgentOutput
    tools: list = []

    async def run(self, state: SecurityAgentInput,
                  ctx: AgentContext) -> AgentResult:
        build = load_build_input(ctx.db, state.project_id, state.codegen_id)
        findings = scan_security(build)
        blockers = [f for f in findings if f.gate_blocker]
        output = SecurityAgentOutput(
            blocker_count=len(blockers),
            advisory_count=len(findings) - len(blockers),
            findings=findings)
        return AgentResult(
            output=output, model="template", tokens=0,
            summary=(f"Security {state.codegen_id[:8]}: "
                     f"{output.blocker_count} blockers, "
                     f"{output.advisory_count} advisories"))
