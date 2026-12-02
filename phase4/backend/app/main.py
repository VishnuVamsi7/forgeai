"""ForgeAI Phase 4 API — QA Dev + Security & Scale Officer + Orchestrator."""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .orchestrator import run_gate
from .qa_agent import run_qa
from .schemas import BuildInput, GateRequest, GateRun
from .security_agent import scan_security

app = FastAPI(title="ForgeAI Phase 4 — QA, Security & Orchestrator")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
def health():
    return {"status": "ok", "phase": 4,
            "agents": ["qa", "security", "orchestrator"]}


@app.post("/run-gate", response_model=GateRun)
def run_gate_endpoint(req: GateRequest):
    return run_gate(req.build, req.max_rounds)


@app.post("/run-qa")
def run_qa_endpoint(build: BuildInput):
    return [r.model_dump() for r in run_qa(build)]


@app.post("/run-security")
def run_security_endpoint(build: BuildInput):
    return [f.model_dump() for f in scan_security(build)]
