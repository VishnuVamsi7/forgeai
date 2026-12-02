"""Phase 3 orchestration: contract -> FE + BE repos -> Team Lead check."""
from .be_agent import generate_backend
from .contract import build_contract
from .fe_agent import generate_frontend
from .schemas import Build, BuildRequest
from .team_lead import check_contract


def run_codegen(req: BuildRequest) -> Build:
    contract = build_contract(req.prd)
    frontend = generate_frontend(req.prd, req.design, contract)
    backend = generate_backend(req.prd, contract)
    check = check_contract(contract, frontend, backend)
    return Build(product_name=req.prd.get("product_name", "App"),
                 contract=contract,
                 frontend_files=frontend,
                 backend_files=backend,
                 check=check,
                 generated_by="template")
