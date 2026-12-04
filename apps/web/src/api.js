// ForgeAI v2 frontend — the ONLY module that calls the network.
//
// API base: `?api=<url>` wins, else window.FORGEAI_API_BASE from
// ../config.js, else the local API. Same convention as v1.
function apiBase() {
  const override = new URLSearchParams(window.location.search).get("api");
  const base = override || window.FORGEAI_API_BASE || "http://localhost:8000";
  return String(base).replace(/\/$/, "");
}

export function apiUrl(path) {
  return apiBase() + path;
}

async function request(path, { method = "GET", body } = {}) {
  const res = await fetch(apiUrl(path), {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let data = null;
  try { data = await res.json(); } catch (e) { /* non-JSON body */ }
  if (!res.ok) {
    const detail = (data && (data.detail || data.error)) || res.statusText;
    throw new Error(`${path} -> ${res.status} ${detail}`);
  }
  return data;
}

export const api = {
  get: (path) => request(path),
  post: (path, body = {}) => request(path, { method: "POST", body }),
  health: () => request("/health"),
  budget: () => request("/api/budget"),
  createProject: (idea) => request("/api/projects", {
    method: "POST", body: { idea },
  }),
  factoryStart: (id) => request(`/api/projects/${id}/factory/start`, {
    method: "POST", body: {},
  }),
  approvePrd: (id, approved) => request(
    `/api/projects/${id}/factory/approve-prd`,
    { method: "POST", body: { approved } }),
  approveDesign: (id, approved) => request(
    `/api/projects/${id}/factory/approve-design`,
    { method: "POST", body: { approved } }),
  approveShip: (id, approved) => request(
    `/api/projects/${id}/factory/approve-ship`,
    { method: "POST", body: { approved } }),
  factoryStatus: (id) => request(`/api/projects/${id}/factory/status`),
  getPrd: (id) => request(`/api/projects/${id}/prd`),
  getDesign: (id) => request(`/api/projects/${id}/design`),
  getCodegen: (id) => request(`/api/projects/${id}/codegen`),
  getGate: (id) => request(`/api/projects/${id}/gate`),
};
