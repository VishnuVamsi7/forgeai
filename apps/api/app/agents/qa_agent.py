"""QA Dev Agent: stored codegen -> per-scenario QA results.

Wraps ``app.services.gate_checks.run_qa`` as an ``Agent`` subclass.
Input is ids ONLY — the agent rebuilds the ``BuildInput`` from the
stored ``codegens`` row itself. Output carries the full scenario
list (the gate subgraph decides from it) plus the pass/fail/warn
counts. Static checks only — no generated code is executed.
"""
from pydantic import BaseModel

from ..core.schemas import ScenarioResult
from ..services.codegen import load_build_input
from ..services.gate_checks import run_qa
from .base import Agent, AgentContext, AgentResult


class QADevAgentInput(BaseModel):
    project_id: str
    codegen_id: str


class QADevAgentOutput(BaseModel):
    qa_pass: int
    qa_fail: int
    qa_warn: int
    scenario_count: int
    findings: list[ScenarioResult]


class QADevAgent(Agent):
    name = "qa"
    input_schema = QADevAgentInput
    output_schema = QADevAgentOutput
    tools: list = []

    async def run(self, state: QADevAgentInput,
                  ctx: AgentContext) -> AgentResult:
        build = load_build_input(ctx.db, state.project_id, state.codegen_id)
        results = run_qa(build)
        output = QADevAgentOutput(
            qa_pass=sum(1 for r in results if r.status == "pass"),
            qa_fail=sum(1 for r in results if r.status == "fail"),
            qa_warn=sum(1 for r in results if r.status == "warn"),
            scenario_count=len(results),
            findings=results)
        return AgentResult(
            output=output, model="template", tokens=0,
            summary=(f"QA {state.codegen_id[:8]}: {output.qa_pass} pass / "
                     f"{output.qa_fail} fail / {output.qa_warn} warn "
                     f"({output.scenario_count} scenarios)"))
