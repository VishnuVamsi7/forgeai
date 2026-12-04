// Step 5 — gate results + SHIP approve/reject + the honest
// "what was actually checked" panel. Renders store state only.
import { esc } from "../util.js";

// Static checks the gate runs — listed honestly, because the panel
// is a claim about what happened, not marketing.
const CHECKS = [
  "QA scenarios — every user story's acceptance criteria, run as checks against the generated files (pass / fail / warn counts per round).",
  "Security scans — auth on mutating routes, no hard-coded secrets, CORS allow-list, input limits.",
  "Contract re-check — the Team Lead's shared contract (endpoints + entities) is verified against the generated frontend and backend after every patch.",
  "Compile check — every generated backend .py file must parse, and the frontend files must be well-formed; a SyntaxError blocks the ship.",
];

export function renderGate(el, state, actions) {
  const g = state.gate;
  if (!g) {
    el.innerHTML = `<p class="muted">No gate run yet — approve the design first.</p>`;
    return;
  }
  const rounds = g.rounds || [];
  const last = rounds[rounds.length - 1] || {};
  const isShip = g.verdict === "SHIP";
  el.innerHTML = `
    <div class="verdict ${isShip ? "ship" : "blocked"}">${isShip ? "✓ SHIP" : "✗ BLOCKED"}</div>
    <div class="kv"><span>QA <b>${last.qa_pass ?? 0}</b> pass</span><span><b>${last.qa_fail ?? 0}</b> fail</span><span><b>${last.qa_warn ?? 0}</b> warn</span><span>Rounds <b>${rounds.length}</b></span></div>
    ${rounds.map((r) => `<div class="item"><b>Round ${esc(r.round)}:</b> QA ${esc(r.qa_pass)} pass / ${esc(r.qa_fail)} fail / ${esc(r.qa_warn)} warn · ${esc(r.findings_closed)} fix actions · patched: ${esc((r.patched_files || []).join(", ") || "none")}</div>`).join("")}
    ${(g.findings || []).length ? `<h3>Findings still open</h3>` + g.findings.map((f) => `<div class="item">${esc(f)}</div>`).join("") : ""}
    <h3>What was actually checked</h3>
    <ul>${CHECKS.map((c) => `<li>${esc(c)}</li>`).join("")}</ul>
    <p class="banner">No code is executed. The gate is static: it reads the
    generated files, runs the checks above, and patches by rewriting files.
    Booting the shipped backend and hitting its routes is a separate,
    manual verification step — a SHIP verdict does not mean the app was run.</p>
    <div class="row">
      <button type="button" class="primary" data-approve="true">Approve SHIP — done</button>
      <button type="button" data-approve="false">Reject SHIP</button>
    </div>`;
  el.querySelectorAll("[data-approve]").forEach((btn) => {
    btn.addEventListener("click", () => {
      actions.approveShip(btn.dataset.approve === "true");
    });
  });
}
