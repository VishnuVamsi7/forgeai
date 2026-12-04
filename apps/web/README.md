# ForgeAI v2 — web frontend

Modular ES modules, no build step. Static hosting (Netlify, publish
directory: `apps/web`).

## Layout

- `index.html` — shell only (mount points, styles, loads `config.js`
  then `src/main.js` as a module).
- `config.js` — API base URL. Defaults to the local API
  (`http://localhost:8000`); set it to the Render URL for deployment.
  A `?api=<url>` query parameter overrides it at runtime.
- `src/api.js` — the ONLY module that calls the network (fetch wrapper
  + one function per endpoint).
- `src/store.js` — project state. It mirrors the database; it is never
  the only copy of anything (reload re-fetches every artifact by id).
- `src/util.js` — escaping + the verbatim template-mode banner.
- `src/components/` — one module per step: `idea.js` (project creation
  + StreakU sample), `prd.js` (PRD + approve/reject), `design.js`
  (design system + screens + approve/reject), `code.js` (codegen files
  + contract badge), `gate.js` (gate results + SHIP approve/reject +
  the "what was actually checked" panel), `budget.js` (the budget pill).
- `src/main.js` — wiring only: progress indicator, status line, and the
  action functions the components dispatch. No business logic in
  components: they render store state and dispatch actions.

## Flow

Create project → factory/start → approve-prd → approve-design
(codegen + gate run in the graph) → approve-ship → done, with a
progress indicator across the steps. The budget pill
("≈N free runs left today", or "Free budget used up for today —
template mode" at 0) is fetched on load and after the PRD and design
steps — the two model steps. When a step falls back to its template,
its banner shows the API's `fallback_reason` verbatim.

## Serve locally

```bash
cd apps/web
python -m http.server 3000
# open http://localhost:3000 — the API must be running on :8000
# (or pass ?api=http://localhost:8000 explicitly)
```

## Deploy (Netlify)

Publish directory: `apps/web`. No build command. Set `config.js`'
`window.FORGEAI_API_BASE` to the Render API URL before deploying,
or serve with `?api=<render-url>`.
