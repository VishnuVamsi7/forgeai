"""Bugs 8, 10 + observation (a) — fallback surfacing, validation, CORS."""
import asyncio

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.pm_agent import generate_prd, template_prd
from app.schemas import PRDRequest

client = TestClient(app, raise_server_exceptions=False)


def _prd_no_keys():
    """generate_prd with no LLM keys in env (template mode)."""
    import os
    os.environ.pop("GROQ_API_KEY", None)
    os.environ.pop("GEMINI_API_KEY", None)
    return asyncio.run(generate_prd(PRDRequest(idea="A habit tracker for streaks")))


# --- Bug 8: no silent fallback --------------------------------------------

def test_template_prd_says_why():
    prd = _prd_no_keys()
    assert prd.generated_by == "template"
    assert prd.model == "template"
    assert prd.fallback_reason, "template PRD must say why it is a template"
    assert "key" in prd.fallback_reason.lower() or "llm" in prd.fallback_reason.lower()


def test_health_reports_model_that_actually_answered():
    # No model call has run in this process yet: health must NOT claim Groq.
    import os
    os.environ.pop("GROQ_API_KEY", None)
    os.environ.pop("GEMINI_API_KEY", None)
    _prd_no_keys()
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["model"] == "template", r.json()


def test_design_fallback_reason():
    import asyncio
    from app.designer_agent import generate_full_design
    from app.schemas import DesignRequest
    prd = _prd_no_keys().model_dump()
    design = asyncio.run(generate_full_design(
        DesignRequest(prd=prd, frame="Mobile", style="Modern")))
    assert design.generated_by == "template"
    assert design.fallback_reason, "template design must say why"


# --- Bug 10: idea validation ------------------------------------------------

@pytest.mark.parametrize("bad_idea", [
    "   ",           # whitespace-only
    "",              # empty
    "ab",            # too short
    "x" * 2001,      # over the maximum
])
def test_bad_ideas_are_rejected(bad_idea):
    r = client.post("/api/prd", json={"idea": bad_idea})
    assert r.status_code == 422, (repr(bad_idea)[:30], r.status_code)


def test_good_idea_accepted():
    r = client.post("/api/prd", json={"idea": "A habit tracker for streaks"})
    assert r.status_code == 200, r.text


# --- Observation (a): unified backend CORS ----------------------------------

def test_cors_rejects_unknown_origins():
    r = client.get("/health", headers={"Origin": "https://evil.example.com"})
    assert r.headers.get("access-control-allow-origin") != "*"
    assert r.headers.get("access-control-allow-origin") in (None, ""), r.headers


def test_cors_allows_netlify_origins():
    for origin in ("https://forgeai-run.netlify.app",
                   "https://forgeai-factory.netlify.app"):
        r = client.options("/health", headers={
            "Origin": origin, "Access-Control-Request-Method": "POST"})
        assert r.headers.get("access-control-allow-origin") == origin, r.headers
