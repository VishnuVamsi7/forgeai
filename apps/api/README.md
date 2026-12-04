# ForgeAI v2 API — Phase A

FastAPI backend for ForgeAI v2 (see `../ARCHITECTURE_V2.md`). Phase A
scope: monorepo skeleton, one copy of the v1 core modules, SQLAlchemy
models + Alembic migrations for all 8 tables, projects + versioned
PRDs persisted in the DB. Design / codegen / gate / budget arrive in
Phases B–D.

## Run locally

```bash
cd apps/api
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# Create the database (SQLite by default; see DATABASE_URL below)
alembic upgrade head

# Start the API
uvicorn app.main:app --reload
```

- API: http://localhost:8000
- Health: `GET /health` — reports DB reachability plus the model that
  actually answered the last LLM call (`template` until a key answers).
- Docs: http://localhost:8000/docs

## Configuration (env only, no secrets in code)

| Variable | Default | Notes |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./forgeai_v2.db` | Point at a Neon Postgres DSN for prod — same models, no code change |
| `ALLOWED_ORIGINS` | two Netlify frontends + `localhost:8000,3000` | Comma-separated CORS allow-list, never `*` |
| `GROQ_API_KEY` | — | Optional; without it (and without `GEMINI_API_KEY`) PRDs are template mode |
| `GEMINI_API_KEY` | — | Optional fallback after Groq |

## Endpoints (Phase A)

- `POST /api/projects` — `{idea}` → project with UUID id + share_key
- `GET /api/projects/{id}`
- `POST /api/projects/{id}/prd` — runs the PM agent on the project idea, stores the next PRD version
- `GET /api/projects/{id}/prd` — latest version
- `GET /api/projects/{id}/prd/{version}` — a specific version
- `GET /health`

Errors are uniform: `{"error", "code", "detail"}`.

## Run tests

```bash
cd apps/api
pytest tests/ -q
```

Tests use a throwaway SQLite file (set in `conftest.py`) and strip LLM
keys, so PRD tests run deterministically in template mode.
