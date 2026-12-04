// Step 4 — codegen files viewer + contract badge.
// Renders store state only; file contents come from the DB via the API.
import { esc } from "../util.js";

export function renderCode(el, state) {
  const cg = state.codegen;
  if (!cg) {
    el.innerHTML = `<p class="muted">No code yet — approve the design first.</p>`;
    return;
  }
  const contract = cg.contract_result || {};
  const findings = contract.findings || [];
  const fe = cg.frontend_files || [];
  const be = cg.backend_files || [];
  const entities = (contract.entities || []).join(", ");
  el.innerHTML = `
    <p>${contract.passed
      ? `<span class="tag pass">CONTRACT ✓ PASSED</span>`
      : `<span class="tag fail">CONTRACT ✗ FAILED</span>`}
      <span class="muted">Shared contract: ${(contract.endpoints || []).length} endpoints · ${(contract.entities || []).length} entities${entities ? ` (${esc(entities)})` : ""}</span></p>
    ${findings.length
      ? `<h3>Findings</h3>` + findings.map((f) => `<div class="item"><span class="tag ${f.severity === "error" ? "fail" : "warn"}">${esc(f.severity)}</span> ${esc(f.message)}</div>`).join("")
      : `<p class="muted">No findings.</p>`}
    <div class="cols">
      <div><h3>Frontend (${fe.length} files)</h3><ul class="filelist" id="feList"></ul></div>
      <div><h3>Backend (${be.length} files)</h3><ul class="filelist" id="beList"></ul></div>
    </div>
    <h3>File viewer</h3><pre id="fileView">Click a file above to view it.</pre>`;
  const fill = (listId, files) => {
    const ul = el.querySelector(listId);
    ul.innerHTML = files.map((f, i) => `<li data-i="${i}">${esc(f.path)}</li>`).join("");
    ul.querySelectorAll("li").forEach((li) => {
      li.addEventListener("click", () => {
        ul.querySelectorAll("li").forEach((x) => x.classList.remove("sel"));
        li.classList.add("sel");
        el.querySelector("#fileView").textContent = files[+li.dataset.i].content;
      });
    });
  };
  fill("#feList", fe);
  fill("#beList", be);
}
