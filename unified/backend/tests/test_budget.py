"""Free-tier daily budget — cap enforcement, rollover, /api/budget, mid-flow.

Budgets are overridden with tiny env values per test (never real Groq):
the fake provider below returns canned JSON + canned token usage, so
no network call is ever made.
"""
import asyncio
import logging

import pytest
from fastapi.testclient import TestClient

from app import budget
from app.budget import BUDGET_EXHAUSTED_REASON
from app.llm import llm_json
from app.main import app
from app.schemas import PRDRequest

client = TestClient(app, raise_server_exceptions=False)

BUDGET_REASON_LITERAL = (
    "Daily free budget used up — the factory runs on Groq's free tier "
    "(200k tokens/day). Try again tomorrow, or keep exploring in "
    "template mode."
)

IP_A = "1.2.3.4"
IP_B = "5.6.7.8"


@pytest.fixture(autouse=True)
def _clean_budget(monkeypatch):
    budget.reset()
    monkeypatch.delenv("DAILY_TOKEN_BUDGET", raising=False)
    monkeypatch.delenv("PER_IP_TOKEN_BUDGET", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    yield
    budget.reset()


def _set_budgets(monkeypatch, daily, per_ip):
    monkeypatch.setenv("DAILY_TOKEN_BUDGET", str(daily))
    monkeypatch.setenv("PER_IP_TOKEN_BUDGET", str(per_ip))


# --- budget module ----------------------------------------------------------

def test_exact_reason_text():
    assert BUDGET_EXHAUSTED_REASON == BUDGET_REASON_LITERAL


def test_global_cap_blocks_after_budget_used(monkeypatch):
    _set_budgets(monkeypatch, daily=10000, per_ip=60000)
    assert budget.check(IP_A, 8000) is True
    assert budget.check(IP_A, 8000) is False  # 8000 + 8000 > 10000
    counts = budget.remaining(IP_A)
    assert counts["global_used"] == 8000
    assert counts["global_remaining"] == 2000
    assert counts["global_budget"] == 10000


def test_per_ip_cap_blocks_one_ip_not_another(monkeypatch):
    _set_budgets(monkeypatch, daily=200000, per_ip=9000)
    assert budget.check(IP_A, 8000) is True
    assert budget.check(IP_A, 8000) is False  # per-IP 8000 + 8000 > 9000
    assert budget.check(IP_B, 8000) is True   # a different IP is unaffected
    assert budget.remaining(IP_B)["per_ip_used"] == 8000


def test_record_settles_reservation_to_actual(monkeypatch):
    _set_budgets(monkeypatch, daily=200000, per_ip=60000)
    assert budget.check(IP_A, 8000) is True
    budget.record(IP_A, 3200)  # really used 3200, not the 8000 estimate
    assert budget.remaining(IP_A)["global_used"] == 3200
    assert budget.remaining(IP_A)["per_ip_used"] == 3200
    # A failed call records 0 and releases the whole reservation.
    assert budget.check(IP_A, 8000) is True
    budget.record(IP_A, 0)
    assert budget.remaining(IP_A)["global_used"] == 3200


def test_date_rollover_resets(monkeypatch):
    _set_budgets(monkeypatch, daily=10000, per_ip=60000)
    monkeypatch.setattr(budget, "_today_utc", lambda: "2026-12-02")
    assert budget.check(IP_A, 8000) is True
    assert budget.remaining(IP_A)["global_used"] == 8000
    monkeypatch.setattr(budget, "_today_utc", lambda: "2026-12-03")
    counts = budget.remaining(IP_A)
    assert counts["date"] == "2026-12-03"
    assert counts["global_used"] == 0
    assert counts["per_ip_used"] == 0
    assert budget.check(IP_A, 8000) is True  # full budget again


def test_hash_ip_is_stable_truncated_and_not_the_ip():
    h1, h2 = budget.hash_ip(IP_A), budget.hash_ip(IP_A)
    assert h1 == h2 and len(h1) == 12 and h1 != IP_A
    assert budget.hash_ip(IP_B) != h1


# --- llm_json budget path (fake provider, no network) ------------------------

def _fake_provider_factory(monkeypatch, prd_data, design_data, screen_data,
                           usage=6000):
    async def fake_groq(system, user):
        if "stage2" in user:
            return screen_data, "openai/gpt-oss-120b", usage
        if "Stage: stage1" in user or "stage1" in user:
            return design_data, "openai/gpt-oss-120b", usage
        return prd_data, "openai/gpt-oss-120b", usage

    async def fake_gemini(system, user):
        return None, "", 0

    monkeypatch.setattr("app.llm._groq_json", fake_groq)
    monkeypatch.setattr("app.llm._gemini_json", fake_gemini)


def _prd_data():
    return {
        "product_name": "StreakU", "tagline": "Keep your habits alive, together",
        "overview": "A habit tracker.", "problem_statement": "Streaks die.",
        "personas": [{"name": "A", "description": "d", "goals": [], "frustrations": []},
                     {"name": "B", "description": "d", "goals": [], "frustrations": []}],
        "goals": ["Ship v1"], "success_metrics": ["Retention"],
        "features": [{"title": "Core flow", "description": "d",
                      "priority": "P0", "effort": "M"}],
        "user_stories": [{"id": "US1", "title": "Core",
                          "story": "As a user I want x so that y",
                          "acceptance_criteria": ["Works"]}],
        "scope": [], "non_goals": [], "user_flows": [],
        "screens": ["Home", "Core flow", "Progress", "Settings"],
        "tech_considerations": [], "data_entities": ["User"],
        "api_outline": ["GET /entries"], "risks": [], "open_questions": [],
        "sprints": [{"number": 1, "goal": "Core", "stories": ["US1"]}],
    }


def _design_data():
    return {
        "palette": {"primary": "#FF4D24", "secondary": "#1A1A2E",
                    "accent": "#FFB800", "background": "#FFF9F5",
                    "surface": "#FFFFFF", "text": "#1A1A2E", "muted": "#6B7280"},
        "typography": {"headings": "Archivo", "body": "Inter"},
        "radius": "16px", "spacing": "8px base", "components": ["Button"],
        "screens": [{"name": "Home", "route": "/home", "purpose": "p",
                     "features": ["Core flow"]},
                    {"name": "Core flow", "route": "/core-flow", "purpose": "p",
                     "features": ["Core flow"]},
                    {"name": "Progress", "route": "/progress", "purpose": "p",
                     "features": ["Core flow"]},
                    {"name": "Settings", "route": "/settings", "purpose": "p",
                     "features": ["Core flow"]}],
        "designer_notes": ["Use the primary colour for the CTA only."],
    }


def _screen_data():
    return {
        "blocks": [{"kind": "header", "title": "Home", "content": "StreakU — Home"}],
        "navigation": {"Primary action": "Core flow"},
    }


def test_capped_call_returns_template_with_exact_reason(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "fake-test-key")
    _set_budgets(monkeypatch, daily=100, per_ip=60000)  # 100 < 8000 estimate
    calls = []

    async def never_called(system, user):
        calls.append(1)
        raise AssertionError("budget-blocked call must not reach the provider")

    monkeypatch.setattr("app.llm._groq_json", never_called)
    monkeypatch.setattr("app.llm._gemini_json", never_called)
    data, generated_by, model, reason = asyncio.run(
        llm_json("sys", "user", client_ip=IP_A, endpoint="prd"))
    assert data is None and generated_by == "" and model == ""
    assert reason == BUDGET_REASON_LITERAL
    assert calls == []


def test_successful_call_records_actual_usage(monkeypatch, caplog):
    monkeypatch.setenv("GROQ_API_KEY", "fake-test-key")
    _set_budgets(monkeypatch, daily=200000, per_ip=60000)
    _fake_provider_factory(monkeypatch, _prd_data(), _design_data(),
                           _screen_data(), usage=3200)
    with caplog.at_level(logging.INFO, logger="forgeai.budget"):
        data, generated_by, model, reason = asyncio.run(
            llm_json("sys", "user", client_ip=IP_A, endpoint="prd"))
    assert data is not None and generated_by == "groq"
    assert reason == ""
    counts = budget.remaining(IP_A)
    assert counts["per_ip_used"] == 3200
    assert counts["global_used"] == 3200
    assert "BUDGET" in caplog.text and "status=ok" in caplog.text
    assert IP_A not in caplog.text  # raw IP never logged
    assert budget.hash_ip(IP_A) in caplog.text


def test_failed_call_releases_reservation(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "fake-test-key")
    _set_budgets(monkeypatch, daily=200000, per_ip=60000)

    async def fail_groq(system, user):
        return None, "", 0

    async def fail_gemini(system, user):
        return None, "", 0

    monkeypatch.setattr("app.llm._groq_json", fail_groq)
    monkeypatch.setattr("app.llm._gemini_json", fail_gemini)
    data, _, _, reason = asyncio.run(
        llm_json("sys", "user", client_ip=IP_A, endpoint="prd"))
    assert data is None and "LLM calls failed" in reason
    assert budget.remaining(IP_A)["global_used"] == 0


def test_no_key_skips_budget(monkeypatch):
    # No key configured: nothing can be spent, so the budget does not
    # block — the no-key reason is the honest one.
    _set_budgets(monkeypatch, daily=100, per_ip=100)
    data, _, _, reason = asyncio.run(
        llm_json("sys", "user", client_ip=IP_A, endpoint="prd"))
    assert data is None
    assert "No LLM key configured" in reason


# --- API ---------------------------------------------------------------------

def test_budget_endpoint_shape():
    r = client.get("/api/budget")
    assert r.status_code == 200
    j = r.json()
    assert set(j) == {"date", "global_budget", "global_used",
                      "global_remaining", "per_ip_budget", "per_ip_used",
                      "per_ip_remaining", "runs_left_estimate"}
    assert j["global_budget"] == 200000
    assert j["per_ip_budget"] == 60000
    assert j["global_remaining"] == j["global_budget"] - j["global_used"]
    assert j["runs_left_estimate"] == j["global_remaining"] // 120000


def test_prd_budget_block_carries_exact_reason(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "fake-test-key")
    _set_budgets(monkeypatch, daily=100, per_ip=60000)
    r = client.post("/api/prd", json={"idea": "A habit tracker for streaks"})
    assert r.status_code == 200
    j = r.json()
    assert j["generated_by"] == "template"
    assert j["fallback_reason"] == BUDGET_REASON_LITERAL


def test_x_forwarded_for_is_the_budget_ip(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "fake-test-key")
    _set_budgets(monkeypatch, daily=200000, per_ip=100)  # 100 < 8000
    r = client.post("/api/prd", json={"idea": "A habit tracker for streaks"},
                    headers={"X-Forwarded-For": "9.9.9.9, 10.0.0.1"})
    assert r.json()["fallback_reason"] == BUDGET_REASON_LITERAL
    # The block is per-IP: another visitor is untouched.
    other = client.get("/api/budget",
                       headers={"X-Forwarded-For": "8.8.8.8"}).json()
    assert other["per_ip_remaining"] == 100
    assert other["per_ip_used"] == 0


def test_cap_engages_mid_flow_and_flow_still_completes(monkeypatch):
    """StreakU over real HTTP with a small budget: the PRD + design
    system come from the (fake) model, the per-screen calls hit the cap
    and fall back to templates — and codegen + gate still complete."""
    monkeypatch.setenv("GROQ_API_KEY", "fake-test-key")
    _set_budgets(monkeypatch, daily=20000, per_ip=20000)
    _fake_provider_factory(monkeypatch, _prd_data(), _design_data(),
                           _screen_data(), usage=6000)

    prd = client.post("/api/prd",
                      json={"idea": "A habit tracker for streaks"}).json()
    assert prd["generated_by"] == "groq", prd.get("fallback_reason")

    design = client.post("/api/design",
                         json={"prd": prd, "frame": "Mobile",
                               "style": "Modern"}).json()
    assert design["generated_by"] == "groq"
    assert design["fallback_reason"] == ""
    assert len(design["screen_designs"]) == 4

    build = client.post("/api/codegen",
                        json={"prd": prd, "design": design}).json()
    assert build["check"]["passed"] is True
    gate = client.post("/api/gate", json={
        "build": {"product_name": build["product_name"],
                  "files": build["frontend_files"] + build["backend_files"],
                  "endpoints": build["contract"]["endpoints"]},
        "max_rounds": 3}).json()
    assert gate["verdict"] in ("SHIP", "BLOCKED")

    counts = client.get("/api/budget").json()
    # PRD 6000 + design system 6000 + one screen 6000 (each settled
    # from its 8000 reservation) = 18000; later screens were capped.
    assert counts["global_used"] == 18000
    assert counts["runs_left_estimate"] == 0  # 2000 left < one ~120k run
