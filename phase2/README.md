# ForgeAI Phase 2 — UI Designer Agent

Status: LIVE (2026-12-01, artifact `forgeai-phase-2-ui-designer`)

## What it does

Input: a Phase 1 PRD (JSON — `product_name`, `screens`, `features`,
`user_stories`, `personas`) + frame (Mobile / Web) + style direction.

PRD selection (added 2026-12-02, pre-push fix): no copy-paste every time.
Phase 2 keeps its own PRD library — a "Select a PRD" dropdown lists every
PRD used in the session plus the samples; picking one loads its full text,
frame and source label instantly. A pasted PRD is auto-saved to the library
(deduped) and can also be saved explicitly or removed. Paste is only the
first-import path. Honest limit: Phase 1 and Phase 2 are separate apps with
separate databases and no cross-app read, so a brand-new Phase 1 PRD still
needs one first paste before it lives in the dropdown.

Output: a complete design package:

1. **Design system** — palette with hex tokens, font pairing, radius/spacing
   scale, component library (buttons, cards, inputs, nav)
2. **Screens** — 6–8 screens, each with:
   - name, route, purpose, PRD feature tracing (which features/stories it serves)
   - block-by-block layout spec (header, hero, cards, CTAs, nav)
   - tap-through navigation map (which screen each tap goes to)
3. **Figma Handoff** — frame-for-frame Figma file structure (3 pages:
   Cover / Design System / Screens), designer notes for the Phase 3
   Frontend Dev, exportable Markdown spec + design-tokens JSON

Verified end-to-end with StreakU (flame-orange `#FF4D24`, Archivo/Inter,
8 screens, 3-page Figma structure).

## Two-stage generation (important)

Generation runs in two stages because a single all-screens call exceeded
the inference time limit:

1. `POST /generate-design` — design system + screen plan (names, routes, tracing)
2. `POST /generate-screen` per screen — one layout call per screen, with live progress

The artifact does this in-UI; the API mirrors it. Do not collapse back into
one call without re-testing the timeout.

## API

- `GET /health` → `{"status": "ok", "phase": 2, "agent": "designer", "model": ...}`
- `POST /generate-design` `{prd, frame, style}` → DesignSystem + screen plan
- `POST /generate-screen` `{design, screen_name}` → ScreenBlocks
- `POST /export/tokens` → design-tokens JSON (Figma Variables format)
- `POST /export/markdown` → full handoff spec as Markdown

## $0 model routing

Same as Phase 1: Groq `openai/gpt-oss-120b` → `openai/gpt-oss-20b` →
Gemini Flash free → template mode (deterministic design from the PRD's own
screens/features, no key needed).

## Mobile-first web (added 2026-12-02, pre-push fix)

When frame is Web, design mobile-first: every screen is designed at 375px
first (single column, thumb-reach actions, bottom nav), with tablet (768px)
and desktop (1280px) as scale-ups — never desktop-first. This runs through
the generation prompts, the preview (375px default, 375/768/1280 viewport
switcher), the Figma frame naming, and the exported spec/tokens
(`breakpoints: 375 / 768 / 1280` in tokens JSON).

## Figma — the $0 workaround

Figma Starter allows only 20 Figma MCP tool calls/month. So screens live in
the app first (live phone/browser frames) and push to Figma only for the final
version, via the Figma MCP server (`https://mcp.figma.com/mcp`) or the Figma
REST API. The tokens JSON + handoff Markdown are the bridge — a Dev/Full seat
on Professional ($12/mo) raises MCP to 200 calls/day, only if/when needed.

## Next

Phase 3: Frontend Dev reads this design's screens + tokens and builds the
Next.js app; Backend Dev reads the Phase 1 PRD's `api_outline` + `data_entities`.
The design JSON is the contract — do not change field names without updating Phase 3.
