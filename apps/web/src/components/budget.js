// Budget pill — "≈N free runs left today", or the used-up line at 0.
// Fetched on load and after steps 1–2 (the model steps). Renders state only.
export function renderBudget(el, state) {
  const b = state.budget;
  if (!b) {
    el.textContent = "Free budget: checking…";
    el.className = "pill";
    return;
  }
  const n = b.runs_left_estimate;
  if (n > 0) {
    el.textContent = `≈${n} free run${n === 1 ? "" : "s"} left today`;
    el.className = "pill ok";
  } else {
    el.textContent = "Free budget used up for today — template mode";
    el.className = "pill warn";
  }
  el.title = `Global ${b.global_used}/${b.global_budget} tokens · `
    + `you ${b.per_ip_used}/${b.per_ip_budget} tokens today`;
}

export async function fetchBudget(api, store) {
  try {
    store.set({ budget: await api.budget() });
  } catch (e) {
    store.set({ budget: null });
    const el = document.getElementById("budgetPill");
    if (el) { el.textContent = "Free budget: unknown"; el.className = "pill"; }
  }
}
