"""Contracts for ForgeAI Phase 3.

The API contract is the single source of truth shared by both repos.
The Team Lead checks both repos against it — never against each other.
"""
from pydantic import BaseModel, Field


class BuildRequest(BaseModel):
    prd: dict = Field(..., description="Phase 1 PRD JSON")
    design: dict | None = Field(None, description="Phase 2 design JSON (optional)")


class APIEndpoint(BaseModel):
    method: str  # GET | POST | PUT | DELETE
    path: str  # e.g. /entries/{id}
    summary: str = ""


class APIContract(BaseModel):
    entities: list[str] = []
    endpoints: list[APIEndpoint] = []

    def fn_name(self, ep: "APIEndpoint") -> str:
        """Safe JS/TS function name for an endpoint.

        BUG (fixed pre-audit): a route like GET /entries/{id} must become
        getEntryById — never a name containing '{id}' or other braces.
        """
        method_map = {"GET": "get", "POST": "create", "PUT": "update", "DELETE": "delete"}
        parts = [p for p in ep.path.strip("/").split("/") if p and not p.startswith("{")]
        resource = parts[0] if parts else "item"
        if resource.endswith("ies") and len(resource) > 3:
            singular = resource[:-3] + "y"  # entries -> entry
        elif resource.endswith("s") and len(resource) > 1:
            singular = resource[:-1]
        else:
            singular = resource
        base = f"{method_map.get(ep.method, 'call')}{singular.capitalize()}"
        if "{id}" in ep.path or "{Id}" in ep.path.lower():
            base += "ById"
        if ep.method == "POST" and len(parts) > 1:
            base = f"{method_map['POST']}{singular.capitalize()}{parts[1].capitalize()}"
        return base


class GeneratedFile(BaseModel):
    repo: str  # frontend | backend
    path: str
    content: str


class ContractFinding(BaseModel):
    severity: str  # error | warning
    message: str


class ContractCheck(BaseModel):
    passed: bool
    findings: list[ContractFinding] = []


class Build(BaseModel):
    product_name: str
    contract: APIContract
    frontend_files: list[GeneratedFile] = []
    backend_files: list[GeneratedFile] = []
    check: ContractCheck
    generated_by: str = "template"
