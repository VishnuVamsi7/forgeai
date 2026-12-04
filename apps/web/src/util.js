// Shared rendering helpers (escaping + the template-mode banner).
export function esc(s) {
  return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;")
    .replace(/>/g, "&gt;").replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

// A palette value is only ever used inside style='...' after passing
// this: anything that is not a plain hex colour becomes neutral grey.
// Escaping quotes alone would still allow CSS injection via ';' or
// 'url('.
export function safeColor(v) {
  return /^#[0-9a-fA-F]{3,8}$/.test(String(v ?? "").trim())
    ? v.trim() : "#888888";
}

// Template-mode banner: when a step fell back, show the reason
// VERBATIM — the API's fallback_reason, not a paraphrase.
export function fallbackBanner(reason) {
  return reason
    ? `<div class="banner">Template mode — ${esc(reason)} `
      + `This is not AI-generated output.</div>`
    : "";
}
