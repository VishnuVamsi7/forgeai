# ForgeAI Unified — one live running application

All 4 phases chained in a single flow: idea → PRD → screens → code
(two repos) → QA + Security gate → SHIP / BLOCKED.

## Layout

```
unified/
  backend/          FastAPI service — all 4 phases, one API
    app/
      main.py       /health, /api/prd, /api/design, /api/codegen, /api/gate
      pm_agent.py   Phase 1 — PM Agent (PRD)
      designer_agent.py  Phase 2 — UI Designer (two-stage, see below)
      contract.py / fe_agent.py / be_agent.py / team_lead.py / codegen.py
                    Phase 3 — shared contract, FE + BE repos, contract check
      qa_agent.py / security_agent.py / orchestrator.py
                    Phase 4 — QA scenarios, security scans, SHIP/BLOCKED loop
      llm.py        Shared routing: Groq 120b -> 20b -> Gemini Flash -> template
      schemas.py    Merged Phase 1-4 contracts (field names unchanged)
    requirements.txt
    .env.example    GROQ_API_KEY= / GEMINI_API_KEY= placeholders only
  frontend/         Static single-page app (no build step)
    index.html      The factory flow + progress bar + file viewer
    config.js       API base URL ("" = relative /api; ?api= overrides)
  render.yaml       Render free web service for the backend
```

## Run locally (one command)

```bash
cd backend
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env   # optional: fill in GROQ_API_KEY for real AI output
.venv/bin/uvicorn app.main:app --reload --port 8000
# open http://localhost:8000 — the frontend is served from the same process
```

Without keys the app still works: every agent falls back to its
deterministic template mode (simpler text, same structure).

## Deploy

- **Backend → Render:** import the repo, Render reads `render.yaml`
  (free web service). Set `GROQ_API_KEY` in the Render dashboard under
  Environment → Environment Variables. Never commit a key.
  Free tier sleeps after 15 min idle — first visit takes ~30–60s to wake.
- **Frontend → Netlify:** publish directory `unified/frontend`, no build
  command. Set `window.FORGEAI_API_BASE` in `frontend/config.js` to the
  Render API URL (or pass `?api=<render-url>`).

## API

- `GET /health` → status, phases, agents, active model
- `POST /api/prd` `{idea, platform, depth, ...}` → PRD
- `POST /api/design` `{prd, frame, style}` → DesignFull (system + per-screen layouts)
- `POST /api/design/system` → stage 1 only
- `POST /api/codegen` `{prd, design?}` → Build (contract + FE/BE files + check)
- `POST /api/gate` `{build, max_rounds}` → GateRun (verdict, rounds, ship report)

## Honest limits (preserved from the phase builds)

1. **Phase 2 is two-stage** (design system, then one call per screen).
   A single all-screens call exceeded the inference time limit — do not collapse it.
2. **Contract paths are normalised** (trailing punctuation stripped) in the
   Team Lead check — the quoted-path false-fail bug must not come back.
3. **Gate auth fix is a deterministic JWT patch**, not model regeneration —
   model file rewrites are slow (~110s each) and unreliable.
4. **Rate limiting is a medium advisory**, not a gate-blocker — a correct
   limiter depends on the deployment and cannot be verified from code alone.
5. **"Findings closed" counts blockers patched**, not files touched.
6. **Only the PM Agent and the UI Designer call an LLM.** FE/BE codegen,
   Team Lead, QA, and Security are deterministic template/regex code,
   and the Orchestrator runs them through a LangGraph StateGraph. Say
   "AI-generated" only for the PRD/design; say "deterministic checks"
   for everything else.
7. **Free-tier daily budget (public use).** Global cap 200k tokens/day
   (Groq's free-tier limit) and 60k/day per visitor IP — about one full
   run per visitor, ~1–2 full runs a day across everyone. When the
   budget is used up, PRD/design steps fall back to template mode with
   the reason shown in the banner; template runs are unlimited and free.
   Knobs: `DAILY_TOKEN_BUDGET`, `PER_IP_TOKEN_BUDGET`. Counts are at
   `GET /api/budget` (counts only — no content, no IPs).
8. **Budget counters are in-memory** (see `app/budget.py`). They reset
   at UTC midnight and on a Render restart — fail-open by design: a
   restart restores the full day's budget instead of locking everyone
   out. A restart can therefore overshoot Groq's 200k/day limit; the
   provider's own rate limit is the backstop.
9. **IPs are never stored or logged raw.** Budget accounting keys on a
   truncated sha256 hash (first 12 chars), and that hash is the only
   form that ever appears in the run log.
7. **The gate is static checks only** — no generated code is executed.
   SHIP means "passed the static checks", not "tested".
8. **The Orchestrator is a LangGraph StateGraph** — nodes `run_checks`
   → `apply_patches` → `finalize`, with a conditional edge that loops
   back while errors remain and rounds are left. State holds the build,
   the findings, the round log, and the verdict; `run_gate()` invokes
   the graph (plain-loop fallback only if the import fails). LangGraph
   orchestrates the deterministic checks; it does not generate code.
9. **`/health` reports the model that actually answered** the last call
   (or "template"); `fallback_reason` is surfaced on PRD/design
   responses whenever the template ran, and the UI shows a "Template
   mode" banner.
