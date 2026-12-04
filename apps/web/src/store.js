// ForgeAI v2 frontend — project state.
//
// The store MIRRORS the database; it is never the only copy of
// anything. Every artifact (PRD, design, codegen, gate run) lives in
// the API's DB and is re-fetched by id; this state just holds what
// the current screen is showing. A reload re-fetches from the API.
const initialState = {
  projectId: null,
  projectName: "",
  idea: "",
  stage: "not_started", // not_started | awaiting_prd_approval |
  // prd_approved | awaiting_design_approval | awaiting_ship_approval |
  // done | rejected
  prd: null,
  design: null,
  codegen: null,
  gate: null,
  gateVerdict: null,
  budget: null,
};

export const store = {
  state: { ...initialState },
  _listeners: new Set(),
  set(patch) {
    Object.assign(this.state, patch);
    for (const fn of this._listeners) fn(this.state);
  },
  reset() {
    this.state = { ...initialState };
    for (const fn of this._listeners) fn(this.state);
  },
  subscribe(fn) {
    this._listeners.add(fn);
    return () => this._listeners.delete(fn);
  },
};
