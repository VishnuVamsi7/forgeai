// ForgeAI Unified — API base URL.
// "" = relative /api (works when this page is served by the backend itself,
// e.g. local `uvicorn app.main:app` which mounts this folder at /).
// For the Netlify deployment, set this to the Render API URL.
// Live backend: https://forgeai-api-feza.onrender.com (Render, free tier).
// A ?api=<url> query parameter overrides this file at runtime.
window.FORGEAI_API_BASE = "https://forgeai-api-feza.onrender.com";
