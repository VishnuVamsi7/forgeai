# ForgeAI v2 — Concrete Architecture

**Status:** proposed 2026-12-03 by Vishnu's call — "make it a concrete architecture, a solid MNC-worthy application". v1 stays live untouched while v2 is built alongside it; cutover only when v2 passes the same StreakU + meal-planning checks.

**Why v1 is not this:** five copies of the same system (phase 1–4 scaffolds + unified), no database, agents as plain functions called in order, no persistence, "two repos" that return JSON file trees, a Figma step that exports a spec. v1 is a working demo. v2 is the real application.

## Principles

1. **One implementation.** One backend, one copy of every module. The phase scaffolds are archived, not maintained.
2. **Everything persisted.** No artifact exists only in the browser or in memory. The DB is the source of truth; the frontend is a view.
3. **Agents are real components** with declared input/output schemas, tools, and a persisted run log — not functions called in sequence.
4. **LangGraph orchestrates the whole factory**, not just the gate. The gate graph becomes a subgraph.
5. **Honest boundaries.** What is a spec stays a spec. What needs a user action (create a GitHub repo, Figma push) says so.

## Repo layout (single monorepo)

```
forgeai/
  apps/
    api/                 # FastAPI — the ONLY backend
      app/
        main.py          # app factory, routers, middleware
        config.py        # env-only config, no secrets in code
        routers/         # projects, prd, design, codegen, gate, budget, health
        agents/          # one module per agent + base.py (Agent ABC)
        services/        # llm client, budget, github, storage
        core/            # naming, structure, contracts, schemas (SINGLE copy)
        db/              # models, session, migrations (Alembic)
      tests/             # pytest; CI runs on every push
    web/                 # static frontend, modular ES modules, no build step
      src/
        api.js           # typed API client (one place that talks to the API)
        store.js         # project state (mirrors the DB, never the only copy)
        components/      # one module per step: idea, prd, design, code, gate
      index.html         # shell only
  docs/                  # this file, ADRs, runbooks
```

## Data model (PostgreSQL — Neon free tier)

| Table | What it holds |
|---|---|
| `projects` | id (UUID), name, idea, share_key, created_at |
| `prds` | id, project_id, **version**, content (JSONB), status (draft/approved), created_at |
| `designs` | id, project_id, prd_version, design_system (JSONB), screens (JSONB) |
| `codegens` | id, project_id, design_id, frontend_files (JSONB), backend_files (JSONB), contract_result (JSONB) |
| `gate_runs` | id, codegen_id, verdict, rounds (JSONB), findings (JSONB) |
| `agent_runs` | id, project_id, agent, input_summary, output_summary, model, tokens, duration_ms |
| `comments` | id, prd_id, section/sentence ref, text (backlog item 1) |
| `usage_daily` | date, tokens_used, model_runs (budget — DB-backed, survives restarts) |

Versioned PRDs are what make the backlog possible: inline comments attach to a PRD version, Refine PRD creates v2/v3 with a changelog, and the refined PRD is what flows to Phase 2. Projects are addressed by UUID + share key in the URL — no accounts in v2; real auth is a later step, not a v2 blocker.

This kills the v1 paste problem: Phase 2 reads the PRD from the DB by project id. Nothing is re-pasted between steps.

## Agent model

```python
class Agent(ABC):
    name: str
    input_schema: type[BaseModel]
    output_schema: type[BaseModel]
    tools: list[Tool] = []
    def run(self, state: FactoryState, ctx: Ctx) -> AgentResult: ...
```

- Every agent run writes an `agent_runs` row: what went in (summary), what came out (summary), model, tokens, duration. That is the audit trail — the thing that makes the system explainable and debuggable.
- Agents communicate through LangGraph state + the DB, never by calling each other directly. State carries **ids**, not blobs; agents load their inputs from the DB.
- The 8 agents keep their v1 logic where it is correct (deterministic FE/BE/QA/Security/Team Lead, model-backed PM/Designer), now as classes with schemas and tests.

## Factory graph (LangGraph StateGraph — the whole factory)

```
idea → pm_agent → [human approval: PRD] → designer → [human approval: screens]
     → fe_dev + be_dev (parallel) → team_lead (contract check)
     → gate subgraph (run_checks → apply_patches → finalize)
     → [human approval: SHIP] → finalize
```

- Human-in-the-loop checkpoints are real graph interrupts (`interrupt()`), not UI flags: the run pauses in the DB and resumes on approval.
- The v1 gate graph is reused as a subgraph, unchanged in logic.
- A failed node retries with backoff; a failed run is resumable from its last checkpoint because state is in the DB.

## API

REST, one router per resource. Every response returns artifact **ids**; the frontend fetches by id. Uniform error shape `{error, code, detail}`. Validation at the boundary (Pydantic), not inside agents. Endpoints (v1 names kept where they fit):

- `POST /api/projects`, `GET /api/projects/{id}`
- `POST /api/projects/{id}/prd`, `POST /api/projects/{id}/prd/{v}/approve`, `POST .../refine`
- `POST /api/projects/{id}/design`, `POST /api/projects/{id}/codegen`, `POST /api/projects/{id}/gate`
- `GET /api/budget` (DB-backed usage), `GET /health` (checks DB + Groq, not just "ok")

## Frontend

- Modular ES modules, no build step (stays $0 on Netlify static). `api.js` is the only module that calls the network; `store.js` holds project state; one component per step.
- No business logic in components: they render state and dispatch actions.
- Budget pill, template-mode banner, and "what was actually checked" panel are first-class components, not afterthoughts.

## Quality gates (the MNC part)

- pytest suite carried over (57 unified + 49 phase-4 tests, extended for agents/DB/graph) — must stay green.
- **GitHub Actions CI on every push** (free for a public repo): install, lint, pytest, migration check.
- Alembic migrations — schema changes are versioned, never hand-edited in prod.
- Structured logging (JSON, one line per agent run / API call) — Render logs become queryable.
- `/health` reports DB + Groq reachability; a daily uptime check pings it.
- Security baseline: env-only secrets, CORS allow-list, input limits (already in v1), no raw IPs in logs (hashed), Depend-based auth on mutating generated code stays.

## What v2 honestly does NOT do (yet)

- **GitHub repos:** codegen still produces file trees. One-click push to a repo is a v2-follow-up: it needs a repo the user creates (the GitHub App cannot create repos) or a user OAuth token. The API will expose `POST /api/projects/{id}/export` (zip download) in v2; GitHub push after.
- **Figma files:** the Designer exports tokens + a handoff spec. A real Figma push via MCP (20 calls/mo free) is an opt-in step, documented as such.
- **Accounts/auth:** share-key URLs in v2. Real sign-in is a later milestone, not a v2 blocker.

## Deployment ($0, same stack)

- API: Render free (same service, root dir moves to `apps/api`) — cold-start caveat stays, documented on the site.
- DB: Neon free Postgres.
- Web: Netlify static (publish `apps/web`).
- CI: GitHub Actions.

## Migration plan (live v1 untouched until cutover)

- **Phase A — skeleton + DB:** monorepo layout, `core` single copy, Alembic, projects + versioned PRDs persisted. Kills the paste problem.
- **Phase B — agents + factory graph:** Agent base, PM + Designer as agents, approval checkpoints, `agent_runs` audit log.
- **Phase C — codegen + gate as agents:** port v1 codegen/gate logic into Agent classes; gate graph becomes a subgraph.
- **Phase D — frontend modules + budget on DB + CI + cutover:** modular web, budget reads `usage_daily`, GitHub Actions, full StreakU + meal-planning verification on v2, then Render/Netlify repoint.
- The in-progress budget-cap work (in-memory counters in v1) still ships first — it protects the live app now, and its endpoint/shape carries into v2's DB-backed version.

## Cost

$0 to build and run v2 (Groq free + Neon free + Render free + Netlify free + GitHub Actions free for public repos). The only paid step on the horizon is the same as v1: Render always-on $7/mo if cold starts hurt, and a paid Groq budget if the free daily cap is ever lifted — both are decisions, not requirements.
