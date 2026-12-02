# ForgeAI — Autonomous Software Factory

One idea in, a working product out.

ForgeAI is Vishnu's multi-agent software factory:

- **Orchestrator** — deterministic loop today (LangGraph state machine is the planned upgrade), routes work, handles retries, asks for approval at gates
- **PM Agent (Phase 1 — LIVE)** — idea → full PRD
- **UI Designer (Phase 2 — LIVE)** — PRD → Figma screens + live prototypes
- **Frontend Dev (Phase 3)** — Figma → Next.js app, separate repo
- **Backend Dev (Phase 3)** — FastAPI + PostgreSQL APIs, separate repo
- **Team Lead** — reviews FE + BE, resolves API contract mismatches
- **QA Dev (Phase 4)** — happy path, edge cases, creative misuse
- **Security & Scale Officer (Phase 4)** — OWASP, secrets, auth, load

## Live demo — Phase 1

Artifact: `forgeai-phase-1-pm-agent` in Muse.
Type an idea, pick platform + depth, get a full PRD: name/tagline, problem,
personas, goals, metrics, prioritised features, user stories with acceptance
criteria, scope/non-goals, flows, tech notes, risks, 3-sprint plan, open questions.
Export as Markdown. No API key needed for the demo.

## Cost — $0

- LLMs: Groq free (`openai/gpt-oss-120b` / `openai/gpt-oss-20b`, 200k tokens/day/model) + Gemini Flash free as backup + local Ollama
- DB: Neon Free Postgres (1 GB, permanent — not Render free, which expires in 30 days)
- Frontend: Netlify Free / Vercel Hobby
- Backend: Render Free (sleeps after 15 min idle)
- Orchestration: deterministic loop (LangGraph planned), GitHub free

First paid upgrade only if needed: Figma Pro Dev $12/mo (MCP 20 calls/mo on Starter → 200/day).
Then Render always-on $7 + $6/mo. Nothing else.

## Repo layout

```
forgeai/
  phase1/   PM Agent — PRD generator (FastAPI; LangGraph planned for the orchestrator)
  phase2/   UI Designer — Figma screens + live prototypes (FastAPI, two-stage generation)
  phase3/   FE + BE codegen + Team Lead contract check (FastAPI codegen)
  phase4/   QA + Security + Orchestrator loop (FastAPI gate: SHIP/BLOCKED)
  unified/  One live app chaining all 4 phases (static frontend + one FastAPI backend; frontend on Netlify, backend on Render)
```

## Phase 1 — run locally ($0)

```bash
cd phase1/backend
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # add GROQ_API_KEY (free, no card) and/or GEMINI_API_KEY
uvicorn app.main:app --reload --port 8000
# POST http://localhost:8000/generate-prd
# GET  http://localhost:8000/health
```

Without a key, `/generate-prd` returns a structured template PRD so the
dashboard still works end-to-end for demo/recruiter use.
