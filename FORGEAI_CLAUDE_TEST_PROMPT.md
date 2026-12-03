# ForgeAI — Full Project Brief + Test Plan (paste this into Claude)

> How to use this: copy everything below the line into Claude and ask it to
> test the live application, verify the claims, and report bugs and
> improvements. Claude can open the public URLs and the public GitHub repo.
> It cannot open the four Muse phase apps (they live inside a Muse chat) —
> the testable surface is the unified live app, the API, and the repo.

---

## 1. What ForgeAI is

**ForgeAI — Autonomous Software Factory.** An idea goes in, a working
application comes out. Eight agents run the whole software factory with
no human in the loop between steps — but only two of them call an LLM
(PM Agent, UI Designer). The FE/BE codegen, Team Lead, QA, and Security
are deterministic template/regex code, the Orchestrator runs them
through a LangGraph StateGraph, and the gate is static checks only
(no generated code is executed):

**Idea → PRD → Figma screens → code (two repos) → QA + Security → SHIP.**

The 8 agents: **Orchestrator** (LangGraph StateGraph — nodes
run_checks → apply_patches → finalize, with a conditional loop edge;
owns the loop and declares SHIP or BLOCKED), **PM Agent**,
**UI Designer**, **FE Dev**, **BE Dev**,
**Team Lead** (contract check), **QA Dev**, **Security & Scale
Officer**.

## 2. Live links (test these)

| Piece | URL |
|---|---|
| Working app (test this first) | https://forgeai-run.netlify.app |
| Landing page | https://forgeai-factory.netlify.app |
| Backend API | https://forgeai-api-feza.onrender.com |
| Backend health check | https://forgeai-api-feza.onrender.com/health |
| Code (public repo) | https://github.com/VishnuVamsi7/forgeai |

## 3. What was built — the 4 phases

**Phase 1 — PM Agent.** Idea → full PRD: name/tagline, overview, problem,
2 personas, goals, metrics, 7–8 prioritised features, 6 stories with
acceptance criteria, scope/non-goals, flows, tech, risks, 3-sprint plan,
open questions. Library with approve / copy / download Markdown.

**Phase 2 — UI Designer.** PRD → design system (palette + hex tokens, font
pairing, radius/spacing, components) + 6–8 screens as live phone/browser
frames, mobile-first for web, with a Figma Handoff tab (frame-for-frame
Figma file structure + designer notes for the FE Dev). PRD library dropdown
so you can pick a PRD generated earlier in the session. Generation is
**two-stage** (design system first, then one call per screen) — a single
all-screens call exceeded the inference time limit, so do not collapse it.

**Phase 3 — FE Dev + BE Dev + Team Lead.** The agents agree a **shared API
contract** from the PRD, then generate **two separate repos**: a Next.js
frontend (package.json, typed `src/lib/api.ts`, tokens, one page per screen)
and a FastAPI backend (models, schemas, one router per entity). The Team
Lead checks every FE call against the contract and shows a CONTRACT ✓/✗
badge. Library, per-file code viewer with copy/download, per-file
regeneration, Markdown export of the whole build.

**Phase 4 — QA Dev + Security & Scale Officer + Orchestrator loop.**
Import a Phase 3 build, set max rounds, hit RUN THE GATE. QA runs
**deterministic static checks** per endpoint (route present, auth wired
as `Depends(get_current_user)` on mutating routes, list endpoints capped,
every `.py` file parses, no string-built SQL) plus **creative** ones
(double-tap duplicates, unicode, huge lists — assessed, not executed).
No generated code is executed, so there are no live "chaos runs".
Security scans for hardcoded secrets, CORS wildcard, missing auth,
string-built SQL, missing password hashing, debug mode, no rate limiting,
unbounded list queries, unindexed foreign keys, and unmounted routers.
The Orchestrator patches blockers with deterministic patches only (there
is no model regeneration in the gate) and re-checks each round — plus one
verification scan after the last round's patches — until the verdict is
**SHIP** or **BLOCKED**, with a round-by-round log, patched-file viewer,
and a Markdown ship report. A BLOCKED report lists the remaining blockers.

**Unified app (the live one).** All four phases chained in one flow on one
page: idea box → Step 1 PRD → Step 2 screens → Step 3 code (two repos +
CONTRACT badge + file viewer) → Step 4 gate (SHIP/BLOCKED, rounds, ship
report), with a 4-phase progress bar, a one-click StreakU sample, and
PRD/ship-report downloads. Frontend is a static single page on Netlify;
backend is one FastAPI service on Render merging all four phase scaffolds.

## 4. Tech stack and cost

FastAPI · Next.js · PostgreSQL (Neon free) · Groq
`openai/gpt-oss-120b` (free tier, 200k tokens/day, no card) → fallback
`gpt-oss-20b` → Gemini Flash free → deterministic template fallback. The
live backend runs on the Groq key. `/health` reports the model that
actually answered the last call (or `template` when the fallback ran) —
never a configured-model claim. The orchestrator is a LangGraph
StateGraph (`langgraph` is a real dependency in
`unified/backend/requirements.txt`); the checks it runs are
deterministic, and the graph only sequences them.
When the template fallback runs, the response carries a `fallback_reason`
and the UI shows a "Template mode" banner.
**Daily budget (public use):** the factory stays $0 with a hard cap —
global 200k tokens/day (the Groq free-tier limit) and 60k/day per
visitor IP, enforced in `unified/backend/app/budget.py` (in-memory
counters, reset at UTC midnight and on a Render restart — fail-open).
Only the PM Agent and the UI Designer call an LLM, so only those steps
spend budget; codegen and the gate are deterministic and free. When the
budget is used up, PRD/design steps return the template fallback with
`fallback_reason` = "Daily free budget used up — the factory runs on
Groq's free tier (200k tokens/day). Try again tomorrow, or keep exploring
in template mode." `GET /api/budget` exposes the counts (including a
`runs_left_estimate` = global remaining ÷ 120k) and the frontend shows
it as a "≈N free runs left today" pill. Template runs are unlimited.
**Total cost: $0.** Nothing paid, no paid seats. The one real bottleneck is
Figma Starter MCP at 20 tool calls/month — and note: the app produces a
Figma *handoff spec*, it does not create a live Figma file.

## 5. Repo layout

```
forgeai/
  site/            Landing page (Netlify site forgeai-factory, publish "site")
  unified/         The live app
    backend/       FastAPI — app/{main,pm_agent,designer_agent,contract,
                   fe_agent,be_agent,team_lead,codegen,qa_agent,
                   security_agent,orchestrator,llm,schemas}.py
    frontend/      index.html + config.js (API base = Render URL)
                   + netlify.toml (publish ".", base dir unified/frontend)
    render.yaml    Render free web service
  phase1/ phase2/ phase3/ phase4/   The per-phase backend scaffolds
  BACKLOG.md       Phase 1 improvements — NOT built yet (see §7)
```

Deploy topology: Netlify auto-deploys from GitHub on push (two sites, each
with its own publish dir — the repo-root `netlify.toml` publishes `site`
for the landing page and would override the app site's UI setting, which is
why the app site has its own `netlify.toml` and base directory).
Render auto-deploys the backend from `render.yaml` (free plan).

Run locally: `cd unified/backend && python3 -m venv .venv &&
.venv/bin/pip install -r requirements.txt && cp .env.example .env`
(optional: add `GROQ_API_KEY`) `&& .venv/bin/uvicorn app.main:app
--reload --port 8000` — open http://localhost:8000 (backend also serves
the frontend at `/`).

API: `GET /health` · `POST /api/prd` · `POST /api/design` (two-stage) ·
`POST /api/codegen` · `POST /api/gate` · `POST /api/qa` · `POST /api/security`.

## 6. How to test it (do this in order)

**Step 0 — Backend check.** Open
`https://forgeai-api-feza.onrender.com/health`. Expect `status: ok`,
`phases: [1,2,3,4]`, all 8 agents listed, and `model` naming the model
that actually answered the last call — or `template` if no call has run
yet / the fallback ran. It must never claim `openai/gpt-oss-120b` when
the template answered.
Note: free Render sleeps after 15 min idle, so the first load can take
30–60 seconds to wake up. That is expected, not a bug — but flag it if it
takes far longer or never wakes.

**Step 1 — Open the app.** Go to https://forgeai-run.netlify.app. Check:
the "Your product idea" textarea, Platform / Design frame / Style / Gate
rounds controls, "Run the factory" and "Try StreakU sample" buttons, the
4-phase progress bar, and the API status pill (should read "API: ok ·"
plus the model that actually answered, or "template" in fallback mode).
Check the page on a phone-width viewport too.

**Step 2 — Run the StreakU sample.** Click "Try StreakU sample", then
"Run the factory". Watch all four phases complete. Expected: PRD
generated, screens designed, two repos generated with the CONTRACT badge
showing passed, gate ending in **SHIP**. (Reference numbers from the
post-fix verification, template mode: PRD 5 features / 2 stories / 2
personas / 3 sprints; design 5 screens; codegen 9 frontend + 11 backend
files (the 11th is auth.py), contract passed with 0 findings; gate SHIP
in 1 round, QA 11 pass / 0 fail / 2 warn, 0 findings closed (auth,
router mounts, and list limits are now built into codegen), 1 medium
advisory open for no rate limiting. The live Groq run will produce
richer text and different counts — what must hold is the *shape*:
contract passed, gate SHIP, numbers consistent across the summary, tabs,
and round log.)

**Step 3 — Run your own idea.** Type a different product idea (e.g. "a
meal-planning app for busy families that builds a weekly grocery list from
recipes"). Run the full factory again. Check: does the PRD match the idea?
Do the screens match the PRD's features? Does the generated code reference
the PRD's entities and endpoints, or generic placeholders? Does the gate
still reach a verdict?

**Step 4 — Edge cases.** Try: (a) an empty idea, (b) a one-word idea,
(c) a deliberately weird/off-topic idea, (d) max gate rounds set to 1.
Report exactly what happens in each case — silent failure, a clear error,
or a sensible result.

**Step 5 — Code review.** Read the generated frontend/backend files in the
app's file viewer and the repo's `unified/backend/app/`. Check: is the
`api.ts` valid (no bad function names for `{id}` paths)? Do non-entity
routers (e.g. stats) contain the wrong entity's CRUD? Are secrets, CORS
wildcards, or string-built SQL present in the generated code? Does the
contract checker handle a route path quoted with a trailing full stop?

**Step 6 — Consistency check.** Compare every number the app shows
(summary, tabs, round trace, ship report). They must agree. Flag any
number that appears in one place but contradicts another.

## 7. Known limitations — verify these, don't assume them

1. Rate limiting is a **medium advisory, not a gate-blocker** — a run can
   SHIP with it open. Confirm the ship report says so explicitly.
2. No user accounts, no login, no saved history across visits — runs are
   per-session in the browser. Confirm whether anything persists.
3. The Figma output is a handoff spec, not a real Figma file.
4. The Phase 1 backlog is **not built yet**: inline PRD comments, a
   right-side "changes I want" notes panel, Refine PRD with versioning, and
   flexible add/remove features in plain words (see `BACKLOG.md`).
5. Free-tier hosting quirks: Render sleeps after 15 min idle; Netlify
   free tier. No custom domain — the app is `forgeai-run.netlify.app`
   (`forgeai` and `forgeai-app` were taken).

## 8. What I want from Claude

Act as an independent QA tester and reviewer. Run the test plan in §6
against the live URLs, then give me:

1. **Bugs found** — each with exact repro steps, what you expected, what
   actually happened, and the URL/API call where it happened.
2. **Claim verification** — for each claim in §§3–4 (SHIP verdict,
   contract passed, phase counts, $0 stack, live model), say VERIFIED or
   NOT VERIFIED, with the evidence (a quote, a screenshot description, or
   an API response).
3. **Prioritised fixes** — ordered by user impact, with the smallest fix
   first where possible (file and function to change, not just "fix the
   gate").
4. **Product/UX suggestions** — what would make a recruiter or a first-time
   visitor understand and trust the factory faster (max 5, concrete).
5. **What you could not test** and why (e.g. anything needing a login,
   a key, or a Muse-only surface).

Do not invent results: if a step fails, times out, or you cannot reach a
URL, say so and move on to the next step. Do not modify the repo, the
Render service, or the Netlify sites — report only.
