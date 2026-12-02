"""ForgeAI Phase 4 API — QA Dev + Security & Scale Officer + Orchestrator."""
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .orchestrator import run_gate
from .qa_agent import run_qa
from .schemas import BuildInput, GateRequest, GateRun
from .security_agent import scan_security

# CORS is restricted, never "*": the two Netlify frontends plus local dev.
# Override with ALLOWED_ORIGINS="https://a.example.com,https://b.example.com".
# (The old allow_origins=["*"] was the exact finding the Security agent
# flags in generated apps.)
ALLOWED_ORIGINS = [o.strip() for o in os.getenv(
    "ALLOWED_ORIGINS",
    "https://forgeai-run.netlify.app,"
    "https://forgeai-factory.netlify.app,"
    "http://localhost:8000,http://localhost:3000").split(",") if o.strip()]

app = FastAPI(title="ForgeAI Phase 4 — QA, Security & Orchestrator")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
def health():
    # This service makes NO model calls — the gate is static checks only
    # (QA/security/compile/structure). Report that honestly instead of
    # naming a model: there is no model that answered anything here, and
    # /health must never claim one (Bug 8: no silent fallback, no
    # invented model). The unified backend reports LAST_CALL's model
    # because it does call models; this scaffold does not.
    return {"status": "ok", "phase": 4,
            "agents": ["qa", "security", "orchestrator"],
            "model": "static-checks-only",
            "generated_by": "static"}


@app.post("/run-gate", response_model=GateRun)
def run_gate_endpoint(req: GateRequest):
    return run_gate(req.build, req.max_rounds)


@app.post("/run-qa")
def run_qa_endpoint(build: BuildInput):
    return [r.model_dump() for r in run_qa(build)]


@app.post("/run-security")
def run_security_endpoint(build: BuildInput):
    return [f.model_dump() for f in scan_security(build)]
