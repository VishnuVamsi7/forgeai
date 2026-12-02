"""ForgeAI Unified API — all 4 phases behind one service.

  POST /api/prd     Phase 1: idea -> PRD (PM Agent)
  POST /api/design Phase 2: PRD -> design system + screens (two-stage)
  POST /api/codegen Phase 3: PRD + design -> FE + BE repos + contract check
  POST /api/gate   Phase 4: build -> QA + Security loop -> SHIP / BLOCKED
  GET  /health

Model routing: Groq gpt-oss-120b -> 20b -> Gemini Flash -> template.
Keys only via env vars (GROQ_API_KEY, GEMINI_API_KEY). No key in code.

The Orchestrator is a deterministic loop today; LangGraph is the
planned state machine, not a dependency yet (see requirements.txt).

When the frontend/ directory sits next to backend/, it is served at /
so the whole app runs from one process locally. On production the
frontend lives on Netlify and calls this API via config.js / ?api=.
"""
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .codegen import run_codegen
from .llm import LAST_CALL
from .designer_agent import generate_design, generate_full_design
from .orchestrator import run_gate
from .pm_agent import generate_prd, prd_markdown
from .qa_agent import run_qa
from .schemas import (
    Build,
    BuildInput,
    BuildRequest,
    Design,
    DesignFull,
    DesignRequest,
    GateRequest,
    GateRun,
    PRD,
    PRDRequest,
)
from .security_agent import scan_security

load_dotenv()

# CORS is restricted, never "*": the two Netlify frontends plus local dev.
# Override with ALLOWED_ORIGINS="https://a.example.com,https://b.example.com".
# (The old allow_origins=["*"] was the exact finding the Security agent
# flags in generated apps.)
ALLOWED_ORIGINS = [o.strip() for o in os.getenv(
    "ALLOWED_ORIGINS",
    "https://forgeai-run.netlify.app,"
    "https://forgeai-factory.netlify.app,"
    "http://localhost:8000,http://localhost:3000").split(",") if o.strip()]

app = FastAPI(title="ForgeAI Unified — Autonomous Software Factory", version="1.0.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS, allow_methods=["*"], allow_headers=["*"],
)


@app.get("/health")
def health():
    # The model that ACTUALLY answered the last call — "template" until
    # a model answers, and "template" whenever the last result fell back
    # (Bug 8). Never claim gpt-oss-120b on the strength of a configured key.
    return {"status": "ok", "phases": [1, 2, 3, 4],
            "agents": ["pm", "designer", "fe", "be", "team-lead",
                       "qa", "security", "orchestrator"],
            "model": LAST_CALL["model"],
            "generated_by": LAST_CALL["generated_by"]}


@app.post("/api/prd", response_model=PRD)
async def api_prd(req: PRDRequest):
    return await generate_prd(req)


@app.post("/api/prd/markdown")
async def api_prd_markdown(req: PRDRequest):
    prd = await generate_prd(req)
    return {"product_name": prd.product_name, "markdown": prd_markdown(prd),
            "generated_by": prd.generated_by, "model": prd.model}


@app.post("/api/design", response_model=DesignFull)
async def api_design(req: DesignRequest):
    """Two-stage by design: system + one layout call per screen."""
    return await generate_full_design(req)


@app.post("/api/design/system", response_model=Design)
async def api_design_system(req: DesignRequest):
    """Stage 1 only: design system + screen plan, no per-screen layouts."""
    return await generate_design(req)


@app.post("/api/codegen", response_model=Build)
async def api_codegen(req: BuildRequest):
    return run_codegen(req)


@app.post("/api/gate", response_model=GateRun)
async def api_gate(req: GateRequest):
    return run_gate(req.build, req.max_rounds)


@app.post("/api/qa")
async def api_qa(build: BuildInput):
    return [r.model_dump() for r in run_qa(build)]


@app.post("/api/security")
async def api_security(build: BuildInput):
    return [f.model_dump() for f in scan_security(build)]


# Serve the static frontend from the same process when it exists
# (local dev + single-process deploys). API routes above take precedence.
_frontend_dir = Path(__file__).resolve().parent.parent.parent / "frontend"
if _frontend_dir.joinpath("index.html").exists():
    from fastapi.staticfiles import StaticFiles
    app.mount("/", StaticFiles(directory=str(_frontend_dir), html=True), name="frontend")
