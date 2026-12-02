# ForgeAI Backlog — improvements to consider AFTER all phases are complete

These are Vishnu's ideas, recorded 2026-12-01. Do NOT build them during
Phases 2–4. Revisit them once the full factory (PM → Figma → FE/BE → QA/Security → Orchestrator) is working end-to-end.

## Phase 1 improvements (PM Agent / PRD)

### 1. Inline comments on the PRD
- Highlight any sentence/paragraph in the generated PRD and add a comment on it.
- Comments attach to the exact text span (section + sentence), not just the whole document.
- Show comment count per section; resolving a comment marks it done.
- Comments must survive a PRD regeneration — re-attach by section/sentence, or flag as orphaned if that text changed.

### 2. Right-side "changes I want" notes panel
- A panel on the right side of the PRD view where the user keeps adding notes
  about what they want changed, per section (e.g. "Features — drop payments from v1",
  "Personas — add a student persona").
- The panel asks the user proactively: "Need any changes anywhere? Tell me here."
- Notes are stored per PRD, per section, with timestamps.

### 3. Refine the PRD from comments + notes
- A "Refine PRD" action that feeds the inline comments + right-side notes back
  to the PM Agent as revision instructions.
- The agent produces a new PRD version (v2, v3…) with a changelog: what changed,
  what was kept, what it disagreed with and why.
- Old versions stay viewable — never overwrite v1 silently.
- After refining, the updated PRD is what flows to Phase 2 (Figma), not the draft.

## How to decide later
- Build these only after Phases 2–4 are done and the factory runs end-to-end.
- First question then: does refining happen inside the PM Agent, or does the
  Orchestrator own revisions across all agents?
