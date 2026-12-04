// ForgeAI v2 frontend — wiring only. No business logic here:
// components render store state and dispatch these actions; the API
// owns the factory flow and the DB owns the artifacts.
import { api } from "./api.js";
import { store } from "./store.js";
import { mountIdea } from "./components/idea.js";
import { renderPrd } from "./components/prd.js";
import { renderDesign } from "./components/design.js";
import { renderCode } from "./components/code.js";
import { renderGate } from "./components/gate.js";
import { fetchBudget, renderBudget } from "./components/budget.js";

const $ = (id) => document.getElementById(id);

// Progress steps, in factory order.
const STEPS = [
  { n: 1, label: "Idea" },
  { n: 2, label: "PRD" },
  { n: 3, label: "Design" },
  { n: 4, label: "Code" },
  { n: 5, label: "Gate" },
  { n: 6, label: "Ship" },
];

function stageToStep(stage) {
  return {
    not_started: 1,
    awaiting_prd_approval: 2,
    prd_approved: 3,
    awaiting_design_approval: 3,
    design_approved: 4,
    awaiting_ship_approval: 5,
    done: 6,
    rejected: 0,
  }[stage] ?? 1;
}

function setStatus(msg, isErr = false) {
  const s = $("status");
  s.textContent = msg;
  s.className = "status" + (isErr ? " err" : "");
}

function markProgress(stage) {
  const current = stageToStep(stage);
  document.querySelectorAll(".pstep").forEach((el) => {
    const n = +el.dataset.step;
    el.className = "pstep" + (stage === "rejected" ? " rejected"
      : n < current ? " done" : n === current ? " active" : "");
  });
}

function renderAll(state) {
  renderBudget($("budgetPill"), state);
  renderPrd($("prdOut"), state, actions);
  renderDesign($("designOut"), state, actions);
  renderCode($("codeOut"), state);
  renderGate($("gateOut"), state, actions);
  markProgress(state.stage);
}

async function refreshArtifacts() {
  const { projectId } = store.state;
  if (!projectId) return;
  try {
    const [prd, design, codegen, gate] = await Promise.allSettled([
      api.getPrd(projectId), api.getDesign(projectId),
      api.getCodegen(projectId), api.getGate(projectId),
    ]);
    store.set({
      prd: prd.status === "fulfilled" ? prd.value : null,
      design: design.status === "fulfilled" ? design.value : null,
      codegen: codegen.status === "fulfilled" ? codegen.value : null,
      gate: gate.status === "fulfilled" ? gate.value : null,
    });
  } catch (e) {
    setStatus(`Could not refresh artifacts: ${e.message}`, true);
  }
}

const actions = {
  setStatus,
  async createAndStart(idea) {
    setStatus("Creating project…");
    try {
      const project = await api.createProject(idea);
      store.set({ projectId: project.id, projectName: project.name, idea });
      setStatus("PM Agent is writing the PRD…");
      const started = await api.factoryStart(project.id);
      store.set({ stage: started.stage || "awaiting_prd_approval" });
      await refreshArtifacts();
      await fetchBudget(api, store); // the PRD call spent budget
      setStatus("PRD ready — review it below, then approve or reject.");
    } catch (e) {
      setStatus(e.message, true);
    }
  },
  async approvePrd(approved) {
    const { projectId } = store.state;
    setStatus(approved ? "Designer is drawing the screens…" : "PRD rejected.");
    try {
      const res = await api.approvePrd(projectId, approved);
      store.set({ stage: res.stage });
      if (!approved) { setStatus("Run rejected at the PRD step."); return; }
      await refreshArtifacts();
      await fetchBudget(api, store); // the design calls spent budget
      setStatus("Design ready — review it below, then approve or reject.");
    } catch (e) {
      setStatus(e.message, true);
    }
  },
  async approveDesign(approved) {
    const { projectId } = store.state;
    setStatus(approved ? "Codegen + gate are running…" : "Design rejected.");
    try {
      const res = await api.approveDesign(projectId, approved);
      store.set({ stage: res.stage, gateVerdict: res.gate_verdict || null });
      if (!approved) { setStatus("Run rejected at the design step."); return; }
      await refreshArtifacts();
      setStatus(res.gate_verdict === "SHIP"
        ? "Gate says SHIP — review the checks below, then approve the ship."
        : "Gate did not ship — see the findings below.");
    } catch (e) {
      setStatus(e.message, true);
    }
  },
  async approveShip(approved) {
    const { projectId } = store.state;
    try {
      const res = await api.approveShip(projectId, approved);
      store.set({ stage: res.stage });
      setStatus(approved ? "Done — shipped." : "Ship rejected. The gate result stays in the DB.");
    } catch (e) {
      setStatus(e.message, true);
    }
  },
};

async function checkApi() {
  try {
    const h = await api.health();
    $("apiPill").textContent = `API: ${h.status} · ${h.model || "template"}`;
    $("apiPill").className = "pill ok";
  } catch (e) {
    $("apiPill").textContent = "API: unreachable — set config.js or ?api=";
    $("apiPill").className = "pill bad";
  }
}

function init() {
  $("progress").innerHTML = STEPS.map((s) =>
    `<span class="pstep" data-step="${s.n}">${s.n}. ${s.label}</span>`).join("");
  mountIdea($("ideaOut"), actions);
  store.subscribe(renderAll);
  renderAll(store.state);
  checkApi();
  fetchBudget(api, store);
}

init();
