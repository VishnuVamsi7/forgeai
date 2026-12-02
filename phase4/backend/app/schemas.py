"""Schemas for ForgeAI Phase 4 — QA, Security, Orchestrator."""
from pydantic import BaseModel, Field


class BuildFile(BaseModel):
    repo: str  # frontend | backend
    path: str
    content: str


class BuildInput(BaseModel):
    product_name: str
    files: list[BuildFile] = []
    endpoints: list[dict] = []  # {method, path} from the Phase 3 contract


class ScenarioResult(BaseModel):
    name: str
    kind: str  # general | creative | chaos
    endpoint: str = ""
    status: str  # pass | fail | warn
    detail: str = ""


class SecurityFinding(BaseModel):
    id: str
    severity: str  # high | medium | low
    check: str
    file: str
    detail: str
    gate_blocker: bool = True  # rate limiting is the exception (advisory)


class RoundLog(BaseModel):
    round: int
    qa_pass: int
    qa_fail: int
    qa_warn: int
    findings_closed: int
    patched_files: list[str] = []


class GateRun(BaseModel):
    product_name: str
    verdict: str  # SHIP | BLOCKED
    rounds: list[RoundLog] = []
    findings_closed_total: int = 0
    advisories: list[str] = []
    ship_report: str = ""
    # Remaining blockers when the verdict is BLOCKED (empty on SHIP).
    blockers: list[str] = []


class GateRequest(BaseModel):
    build: BuildInput
    # Validated here (not in run_gate) so the API returns 422 for
    # max_rounds of -1, 0 or 10000 instead of BLOCKED with zero rounds.
    max_rounds: int = Field(3, ge=1, le=5)
