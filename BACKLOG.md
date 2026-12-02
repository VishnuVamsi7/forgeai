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

### 4. Flexible add / remove features & user stories
- In the PRD's Features and User Stories sections, the user can add or remove
  items freely — not just accept what the PM Agent generated.
- Add in plain words: the user just types the feature they want in their own
  words (e.g. "let users share a workout with a friend"), no form-filling.
- The PM Agent restructures it into a proper feature: clear title, description,
  priority (P0/P1/P2), effort (S/M/L), and matching user story/stories with
  acceptance criteria.
- Removing a feature also removes (or flags) its linked stories, screens, and
  sprint items — nothing orphaned silently.
- Reordering / re-prioritising features updates priorities, sprints, and the
  screens list that Phase 2 reads, so the change flows downstream.
- This works together with items 1–3: a user-added feature is just another
  revision input to "Refine PRD", and it creates a new PRD version with a changelog.

## How to decide later
- Build these only after Phases 2–4 are done and the factory runs end-to-end.
- First question then: does refining happen inside the PM Agent, or does the
  Orchestrator own revisions across all agents?
