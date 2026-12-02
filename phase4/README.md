# ForgeAI Phase 4 — QA Dev + Security & Scale Officer + Orchestrator

Status: LIVE (2026-12-02, artifact `forgeai-phase-4-qa-security-orchestrator`)

## What it does

Input: a Phase 3 build (frontend + backend file lists) + max loop rounds.
Output: a SHIP or BLOCKED verdict with a round-by-round log.

Pipeline (the Orchestrator is a LangGraph StateGraph — nodes
`run_checks` → `apply_patches` → `finalize`, with a conditional edge
that loops back while errors remain and rounds are left):

```
run_checks:  QA scenarios + Security scan + contract re-check
             (one scan over the current files)
if no errors: finalize → SHIP
if errors and rounds left: apply_patches → run_checks again
if errors and rounds exhausted: finalize → BLOCKED (blockers listed)
```

LangGraph orchestrates the deterministic checks; it does not generate code.
State (build files, findings, round log, verdict) lives in the graph state.

## QA Dev — scenarios

General, per endpoint: route exists, 404 for unknown id, validation
(missing required field rejected), auth (mutating call without a token
rejected), DB wiring (list/create round-trip shapes match the contract).

Creative: oversized input, negative values, double-tap duplicates,
injection-shaped input, unicode, huge lists (unbounded list must be capped).

Chaos (model-assessed in the artifact; heuristic in this scaffold):
randomised sequences of the above against a staging copy.

Results are pass / fail / warn per scenario — never a single "it works".

## Security & Scale Officer — checks

- Hardcoded / placeholder secrets (scan all files)
- CORS wildcard (`*`)
- Missing auth on mutating routes
- String-built SQL (f-strings / `+` in query text)
- Missing password hashing (password stored or compared in plain text)
- Debug mode on
- No rate limiting (medium advisory — see below)
- Unbounded list queries (no `limit` / pagination)
- Unindexed foreign-key columns

## Orchestrator — deterministic patches first

Patches are applied in this order, per finding:

1. Auth — inject a `get_current_user` JWT dependency and wire it into
   mutating route decorators. (Model file rewrites take ~110s each and
   do not reliably land — do NOT rely on them for the auth blocker.)
2. DB stubs — implement stub handlers that return `[]` / `{}` with the
   contract shape instead of raising.
3. Pagination caps — add `limit: int = 100` (max 100) to list endpoints.
4. CORS — replace `*` with an env-configured origin list.
5. Secrets — replace hardcoded values with `os.getenv(...)`.
6. Indexes — add `index=True` to foreign-key columns.

Model regeneration remains available for anything the deterministic
patches cannot fix, capped and spent only on gate-blockers.

Rate limiting is the honest exception: it is a medium advisory, not a
gate-blocker, because a correct limiter depends on the deployment
(Render/Neon/edge) and cannot be verified from the code alone. A run can
SHIP with this advisory open — the ship report says so explicitly.

## Two defects fixed pre-audit (do not reintroduce)

1. The contract checker false-failed on a route path quoted in page copy
   (a trailing full stop was captured by the path regex) and on
   prefix-split routers — paths are now normalised (strip trailing
   punctuation) before matching.
2. Report numbers must agree: QA stats show pass/fail/warn, tabs count
   only checked scenarios, and fix counts are labelled "fix actions" vs
   "findings closed" — they are different numbers.

## API

- `GET /health` → `{"status": "ok", "phase": 4, "agents": ["qa", "security", "orchestrator"]}`
- `POST /run-gate` `{build, max_rounds}` → GateRun (verdict, rounds, patched files, ship report)
- `POST /run-qa` `{build}` → QA results only
- `POST /run-security` `{build}` → security findings only

## $0 model routing

Same as Phases 1–3: Groq → Gemini Flash free → deterministic template
fallback. The gate itself is deterministic — the model is only used for
chaos-scenario assessment and for capped regeneration of blockers the
deterministic patches cannot fix.

## Next — after all phases

The Phase 1 backlog (`BACKLOG.md`): inline PRD comments, right-side
"changes I want" notes, Refine PRD with versioning, flexible add/remove
features in plain words. Build those only now that the factory runs
end-to-end.
