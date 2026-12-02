# ForgeAI Phase 1 — PM Agent

Status: LIVE (2026-12-01, artifact `forgeai-phase-1-pm-agent`)

## What it does

Input: a 2-line product idea + platform (Web / Mobile / Both) + depth (Quick / Standard / Detailed).

Output: a complete, schema-valid PRD:

1. Product name + tagline
2. Overview + problem statement
3. Target users — 2 personas
4. Goals + success metrics
5. Features — 7–8, prioritised P0 / P1 / P2
6. User stories — 6, each with acceptance criteria
7. Scope / non-goals
8. User flows
9. Tech considerations + data model + API outline (feeds Phase 3)
10. Risks + open questions
11. Sprint plan — 3 sprints (feeds the Sprint/Task agent)

Verified end-to-end with a habit-tracker idea → "StreakU".

## API

- `GET /health` → `{"status": "ok", "model": ...}`
- `POST /generate-prd` `{idea, platform, depth, target_users?, constraints?}` → PRD JSON
- `POST /generate-prd/markdown` → same PRD rendered as Markdown for export

## $0 model routing

1. Groq `openai/gpt-oss-120b` (free, 200k tokens/day), fallback `openai/gpt-oss-20b`
2. Gemini Flash free (if Groq returns 429 / no key)
3. Template mode (no key at all) — structured PRD, clearly marked as template-generated

Never invent a paid model as the default. Paid fallback is cents per run
(Groq $0.15/$0.60 per 1M in/out; GPT-5 mini $0.25/$2.00) — a $5 top-up lasts 25–50 builds.

## Next

Phase 2: UI Designer reads this PRD's `screens` list and builds Figma screens.
The PRD JSON is the contract — do not change field names without updating Phase 2.
