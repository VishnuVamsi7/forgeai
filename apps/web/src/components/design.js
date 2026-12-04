// Step 3 — design system + screens + approve/reject.
// Renders store state only.
import { esc, fallbackBanner, safeColor } from "../util.js";

export function renderDesign(el, state, actions) {
  const d = state.design;
  if (!d) {
    el.innerHTML = `<p class="muted">No design yet — approve the PRD first.</p>`;
    return;
  }
  const ds = d.design_system || {};
  const palette = ds.palette || {};
  const typo = ds.typography || {};
  const screens = d.screens || [];
  el.innerHTML = `
    ${fallbackBanner(d.fallback_reason)}
    <p><span class="muted">via ${esc(d.generated_by || "template")} · PRD v${esc(d.prd_version)}</span></p>
    <h3>Design system — ${esc(typo.headings || "")} / ${esc(typo.body || "")}</h3>
    <div class="swatches">${Object.entries(palette).map(([k, v]) =>
      `<div class="sw" style="background:${safeColor(v)}"><b>${esc(k)}</b>${esc(v)}</div>`).join("")}</div>
    <p class="muted">Components: ${esc((ds.components || []).join(" · "))}</p>
    <h3>Screens (${screens.length})</h3>
    ${screens.map((s) => `<div class="screen"><h4>${esc(s.name)} <span class="route">${esc(s.route || "")}</span></h4>`
      + (s.blocks || []).map((b) => `<div class="block"><b>${esc(b.kind)}</b> — ${esc(b.title)}<br>${esc(b.content || "")}</div>`).join("")
      + `</div>`).join("")}
    <div class="row">
      <button type="button" class="primary" data-approve="true">Approve design — run codegen + gate</button>
      <button type="button" data-approve="false">Reject design</button>
    </div>`;
  el.querySelectorAll("[data-approve]").forEach((btn) => {
    btn.addEventListener("click", () => {
      actions.approveDesign(btn.dataset.approve === "true");
    });
  });
}
