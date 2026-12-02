"""ForgeAI Phase 2 — UI Designer API ($0 stack).

Two-stage generation: /generate-design first, then /generate-screen
once per screen. Do not collapse into one call (inference timeout).
"""
import os

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .designer_agent import generate_design, generate_screen, handoff_markdown, tokens_json
from .schemas import Design, DesignRequest, ScreenDesign

load_dotenv()

app = FastAPI(title="ForgeAI Phase 2 — UI Designer", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)


@app.get("/health")
def health():
    model = "openai/gpt-oss-120b" if os.getenv("GROQ_API_KEY") else "template"
    return {"status": "ok", "phase": 2, "agent": "designer", "model": model}


@app.post("/generate-design", response_model=Design)
async def generate(req: DesignRequest):
    return await generate_design(req)


@app.post("/generate-screen", response_model=ScreenDesign)
async def generate_one(design: Design, screen_name: str):
    return await generate_screen(design, screen_name)


@app.post("/export/tokens")
async def export_tokens(design: Design):
    return tokens_json(design)


@app.post("/export/markdown")
async def export_markdown(design: Design):
    return {"product_name": design.product_name,
            "markdown": handoff_markdown(design)}
