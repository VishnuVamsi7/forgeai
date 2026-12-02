"""Phase 4 API surface: /health honesty (Bug 8) and CORS (Bug: the
service itself must not ship allow_origins=["*"], the exact finding
its Security agent flags in generated apps)."""
import os

from fastapi.testclient import TestClient

from app.main import ALLOWED_ORIGINS, app

client = TestClient(app, raise_server_exceptions=False)


def test_health_reports_no_invented_model():
    """This service makes no model calls, so /health must not name one.
    The old unified bug was claiming gpt-oss-120b when the template
    answered; the Phase 4 equivalent is claiming any model at all."""
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["phase"] == 4
    assert body["agents"] == ["qa", "security", "orchestrator"]
    assert "gpt" not in body["model"].lower()
    assert "groq" not in body["model"].lower()
    assert "gemini" not in body["model"].lower()
    assert body["generated_by"] == "static"


def test_cors_is_restricted_not_wildcard():
    """allow_origins must list real origins, never '*'."""
    assert "*" not in ALLOWED_ORIGINS
    assert "https://forgeai-run.netlify.app" in ALLOWED_ORIGINS
    assert "https://forgeai-factory.netlify.app" in ALLOWED_ORIGINS
    # The middleware actually installed must match the list.
    middleware = [m for m in app.user_middleware
                  if m.cls.__name__ == "CORSMiddleware"]
    assert middleware, "no CORSMiddleware installed"
    assert "*" not in middleware[0].kwargs["allow_origins"]


def test_cors_origins_are_env_configurable(monkeypatch):
    """ALLOWED_ORIGINS comes from the environment, not hardcoded."""
    import importlib
    monkeypatch.setenv("ALLOWED_ORIGINS", "https://a.example.com,https://b.example.com")
    import app.main as main_mod
    importlib.reload(main_mod)
    try:
        assert main_mod.ALLOWED_ORIGINS == ["https://a.example.com",
                                            "https://b.example.com"]
    finally:
        monkeypatch.delenv("ALLOWED_ORIGINS")
        importlib.reload(main_mod)


def test_run_qa_and_security_endpoints_smoke():
    from conftest import flawed_build
    build = flawed_build().model_dump()
    r = client.post("/run-qa", json=build)
    assert r.status_code == 200
    assert any(s["name"].startswith("Auth required") for s in r.json())
    r = client.post("/run-security", json=build)
    assert r.status_code == 200
    assert any(f["check"] == "missing-auth" for f in r.json())
