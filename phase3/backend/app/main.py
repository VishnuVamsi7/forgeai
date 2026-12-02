"""ForgeAI Phase 3 — FE Dev + BE Dev + Team Lead API ($0 stack).

Contract first, then both repos, then the Team Lead check.
"""
import os

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .be_agent import generate_backend
from .contract import build_contract
from .fe_agent import generate_frontend
from .schemas import Build, BuildRequest
from .team_lead import check_contract

load_dotenv()

app = FastAPI(title="ForgeAI Phase 3 — FE + BE Devs", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok", "phase": 3,
            "agents": ["fe", "be", "team-lead"],
            "model": "openai/gpt-oss-120b" if os.getenv("GROQ_API_KEY") else "template"}


@app.post("/generate-build", response_model=Build)
async def generate_build(req: BuildRequest):
    contract = build_contract(req.prd)
    frontend = generate_frontend(req.prd, req.design, contract)
    backend = generate_backend(req.prd, contract)
    check = check_contract(contract, frontend, backend)
    return Build(product_name=req.prd.get("product_name", "App"),
                 contract=contract, frontend_files=frontend,
                 backend_files=backend, check=check,
                 generated_by="template")
