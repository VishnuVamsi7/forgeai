"""ForgeAI Phase 1 — PM Agent API ($0 stack)."""
import os

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .pm_agent import generate_prd
from .schemas import PRD, PRDRequest

load_dotenv()

app = FastAPI(title="ForgeAI Phase 1 — PM Agent", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)


@app.get("/health")
def health():
    model = "openai/gpt-oss-120b" if os.getenv("GROQ_API_KEY") else "template"
    return {"status": "ok", "phase": 1, "agent": "pm", "model": model}


@app.post("/generate-prd", response_model=PRD)
async def generate(req: PRDRequest):
    return await generate_prd(req)


@app.post("/generate-prd/markdown")
async def generate_markdown(req: PRDRequest):
    prd = await generate_prd(req)
    lines = [f"# {prd.product_name}", "", f"*{prd.tagline}*", "",
             "## Problem", prd.problem_statement, "",
             "## Goals", *[f"- {g}" for g in prd.goals], "",
             "## Features",
             *[f"- [{f.priority}] {f.title} — {f.description}" for f in prd.features], "",
             "## User Stories"]
    for s in prd.user_stories:
        lines += [f"### {s.id} — {s.title}", s.story,
                  *[f"- [ ] {c}" for c in s.acceptance_criteria], ""]
    lines += ["## Sprints",
              *[f"- Sprint {s.number}: {s.goal} ({', '.join(s.stories)})" for s in prd.sprints], "",
              "## Non-goals", *[f"- {x}" for x in prd.non_goals], "",
              "## Open questions", *[f"- {x}" for x in prd.open_questions], ""]
    return {"product_name": prd.product_name, "markdown": "\n".join(lines),
            "generated_by": prd.generated_by, "model": prd.model}
