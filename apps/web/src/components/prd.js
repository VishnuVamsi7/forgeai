// Step 2 — PRD view + approve/reject. Renders store state only.
import { esc, fallbackBanner } from "../util.js";

export function renderPrd(el, state, actions) {
  const prd = state.prd;
  if (!prd) {
    el.innerHTML = `<p class="muted">No PRD yet — start the factory above.</p>`;
    return;
  }
  const c = prd.content || {};
  const features = c.features || [];
  const stories = c.user_stories || [];
  const sprints = c.sprints || [];
  el.innerHTML = `
    ${fallbackBanner(prd.fallback_reason)}
    <p><b>${esc(c.product_name || "")}</b> · ${esc(c.tagline || "")}
      <span class="muted">· via ${esc(prd.generated_by || "template")} · v${prd.version}</span></p>
    <p class="muted">${esc(c.overview || "")}</p>
    <h3>Features (${features.length})</h3>
    ${features.map((f) => `<div class="item"><span class="tag ${esc((f.priority || "").toLowerCase())}">${esc(f.priority || "")}</span> <b>${esc(f.title)}</b> <span class="muted">· ${esc(f.effort || "")} · ${esc(f.description || "")}</span></div>`).join("")}
    <h3>User stories (${stories.length})</h3>
    ${stories.map((s) => `<div class="item"><b>${esc(s.id)} — ${esc(s.title)}</b><br><span class="muted">${esc(s.story)}</span></div>`).join("")}
    <h3>Sprints (${sprints.length})</h3>
    ${sprints.map((s) => `<div class="item"><b>Sprint ${esc(s.number)}:</b> ${esc(s.goal)} <span class="muted">(${(s.stories || []).map(esc).join(", ")})</span></div>`).join("")}
    <div class="row">
      <button type="button" class="primary" data-approve="true">Approve PRD — run the Designer</button>
      <button type="button" data-approve="false">Reject PRD</button>
    </div>`;
  el.querySelectorAll("[data-approve]").forEach((btn) => {
    btn.addEventListener("click", () => {
      actions.approvePrd(btn.dataset.approve === "true");
    });
  });
}
