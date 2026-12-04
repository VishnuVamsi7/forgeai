"""Phase D budget tests: DB-backed port of v1's budget rules.

Covers: global cap blocks, per-IP cap blocks one IP but not another,
reservation settles to actual usage, date rollover resets, capped
calls return the template fallback with the exact v1 reason and never
reach the provider, failed calls release the reservation, no-key
calls skip the budget, /api/budget shape, X-Forwarded-For as the
budget IP, and a mid-flow test (StreakU with a tiny budget: the PRD
comes from the model, later steps fall back to templates, codegen +
gate still complete).
"""
import asyncio
from datetime import date, timedelta

import pytest

from app.core.schemas import PRDRequest
from app.db.models import UsageDaily, UsageIPDaily
from app.db.session import SessionLocal
from app.services import budget
from app.services.budget import BUDGET_EXHAUSTED_REASON, hash_ip
from app.services.pm import template_prd

STREAKU_IDEA = ("StreakU, a habit tracker that keeps daily streaks alive "
                "with friends and gentle reminders")
IP_A = "203.0.113.7"
IP_B = "198.51.100.23"


@pytest.fixture(autouse=True)
def _clean_budget():
    budget.reset()
    yield
    budget.reset()


def _make_project(client, idea: str = STREAKU_IDEA) -> str:
    r = client.post("/api/projects", json={"idea": idea})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _mock_prd_data(idea: str = STREAKU_IDEA) -> dict:
    """A valid PRD payload as a model would return it."""
    data = template_prd(PRDRequest(idea=idea)).model_dump()
    for key in ("generated_by", "model", "fallback_reason"):
        data.pop(key, None)
    return data


# --- unit: caps -------------------------------------------------------

def test_global_cap_blocks(monkeypatch):
    monkeypatch.setenv("DAILY_TOKEN_BUDGET", "8000")
    assert budget.check(IP_A, 8000) is True
    # Global budget is spent, even for a different visitor.
    assert budget.check(IP_B, 8000) is False
    assert budget.remaining(IP_B)["global_remaining"] == 0


def test_per_ip_cap_blocks_one_ip_but_not_another(monkeypatch):
    monkeypatch.setenv("PER_IP_TOKEN_BUDGET", "8000")
    assert budget.check(IP_A, 8000) is True
    assert budget.check(IP_A, 8000) is False  # same visitor: capped
    assert budget.check(IP_B, 8000) is True   # another visitor: fine
    assert budget.remaining(IP_A)["per_ip_remaining"] == 0
    assert budget.remaining(IP_B)["per_ip_remaining"] == 0
    assert budget.remaining(IP_B)["global_used"] == 16000


def test_reservation_settles_to_actual_usage():
    assert budget.check(IP_A, 8000) is True
    assert budget.remaining(IP_A)["global_used"] == 8000
    budget.record(IP_A, 3200)
    counts = budget.remaining(IP_A)
    assert counts["global_used"] == 3200
    assert counts["per_ip_used"] == 3200
    with SessionLocal() as db:
        row = db.get(UsageDaily, date.today())
        assert row.tokens_used == 3200
        assert row.model_runs == 1


def test_date_rollover_resets():
    yesterday = date.today() - timedelta(days=1)
    with SessionLocal() as db:
        db.add(UsageDaily(date=yesterday, tokens_used=199000,
                          model_runs=9))
        db.add(UsageIPDaily(date=yesterday, ip_hash=hash_ip(IP_A),
                            tokens_used=59000))
        db.commit()
    counts = budget.remaining(IP_A)
    assert counts["global_used"] == 0
    assert counts["per_ip_used"] == 0
    assert budget.check(IP_A, 8000) is True


def test_record_without_reservation_is_noop():
    budget.record(IP_A, 5000)
    counts = budget.remaining(IP_A)
    assert counts["global_used"] == 0
    assert counts["per_ip_used"] == 0


# --- llm_json: budget gating ------------------------------------------

async def _fake_provider_none(system, user):
    return None, "", 0


def test_capped_call_returns_template_fallback_and_never_reaches_provider(monkeypatch):
    from app.services import llm

    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DAILY_TOKEN_BUDGET", "8000")
    assert budget.check(IP_A, 8000) is True  # spend the whole day

    calls = []

    async def _tracking_groq(system, user):
        calls.append("groq")
        return None, "", 0

    async def _tracking_gemini(system, user):
        calls.append("gemini")
        return None, "", 0

    monkeypatch.setattr(llm, "_groq_json", _tracking_groq)
    monkeypatch.setattr(llm, "_gemini_json", _tracking_gemini)
    data, generated_by, model, reason = asyncio.run(llm.llm_json(
        "sys", "user", client_ip=IP_A, endpoint="prd"))
    assert data is None
    assert generated_by == ""
    assert reason == BUDGET_EXHAUSTED_REASON
    assert calls == []  # no provider was contacted
    # The pre-filled reservation is untouched by the blocked call.
    assert budget.remaining(IP_A)["global_used"] == 8000


def test_failed_call_releases_reservation(monkeypatch):
    from app.services import llm

    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setattr(llm, "_groq_json", _fake_provider_none)
    monkeypatch.setattr(llm, "_gemini_json", _fake_provider_none)
    data, _, _, reason = asyncio.run(llm.llm_json(
        "sys", "user", client_ip=IP_A, endpoint="prd"))
    assert data is None
    assert "LLM calls failed" in reason
    counts = budget.remaining(IP_A)
    assert counts["global_used"] == 0
    assert counts["per_ip_used"] == 0


def test_no_key_calls_skip_budget(monkeypatch):
    from app.services import llm

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    data, _, _, reason = asyncio.run(llm.llm_json(
        "sys", "user", client_ip=IP_A, endpoint="prd"))
    assert data is None
    assert "No LLM key configured" in reason
    assert budget.remaining(IP_A)["global_used"] == 0


# --- HTTP: /api/budget, X-Forwarded-For, no-key skip -------------------

def test_api_budget_shape(client, monkeypatch):
    monkeypatch.setenv("DAILY_TOKEN_BUDGET", "200000")
    monkeypatch.setenv("PER_IP_TOKEN_BUDGET", "60000")
    r = client.get("/api/budget")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"date", "global_budget", "global_used",
                         "global_remaining", "per_ip_budget", "per_ip_used",
                         "per_ip_remaining", "runs_left_estimate"}
    assert body["date"] == date.today().isoformat()
    assert body["global_budget"] == 200000
    assert body["global_used"] == 0
    assert body["global_remaining"] == 200000
    assert body["per_ip_budget"] == 60000
    assert body["per_ip_used"] == 0
    assert body["per_ip_remaining"] == 60000
    assert body["runs_left_estimate"] == 1  # 200000 // 120000


def test_api_budget_runs_left_zero_when_spent(client, monkeypatch):
    monkeypatch.setenv("DAILY_TOKEN_BUDGET", "1000")
    r = client.get("/api/budget")
    assert r.json()["runs_left_estimate"] == 0


def test_forwarded_for_is_the_budget_ip_and_raw_ip_never_stored(
        client, monkeypatch):
    from app.services import llm

    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    prd_data = _mock_prd_data()

    async def _fake_groq(system, user):
        return prd_data, "openai/gpt-oss-120b", 100

    monkeypatch.setattr(llm, "_groq_json", _fake_groq)
    project_id = _make_project(client)
    headers = {"X-Forwarded-For": f"{IP_A}, 10.0.0.1"}
    r = client.post(f"/api/projects/{project_id}/prd", headers=headers)
    assert r.status_code == 201, r.text
    assert r.json()["generated_by"] == "groq"

    # The X-Forwarded-For visitor spent 100 tokens; another IP spent 0.
    assert client.get("/api/budget",
                      headers={"X-Forwarded-For": IP_A}).json()["per_ip_used"] == 100
    assert client.get("/api/budget",
                      headers={"X-Forwarded-For": IP_B}).json()["per_ip_used"] == 0

    # The DB holds only the hash — the raw address appears nowhere.
    with SessionLocal() as db:
        rows = db.query(UsageIPDaily).all()
        assert len(rows) == 1
        assert rows[0].ip_hash == hash_ip(IP_A)
        assert len(rows[0].ip_hash) == 12
        assert IP_A not in str(rows[0].ip_hash)


def test_no_key_prd_call_skips_budget(client):
    project_id = _make_project(client)
    r = client.post(f"/api/projects/{project_id}/prd")
    assert r.status_code == 201, r.text
    assert r.json()["generated_by"] == "template"
    assert client.get("/api/budget").json()["global_used"] == 0


# --- mid-flow: tiny budget, model PRD then template fallback -----------

def test_mid_flow_tiny_budget_falls_back_but_still_ships(client, monkeypatch):
    from app.services import llm

    monkeypatch.setenv("GROQ_API_KEY", "fake-key")
    monkeypatch.setenv("DAILY_TOKEN_BUDGET", "8000")
    monkeypatch.setenv("PER_IP_TOKEN_BUDGET", "8000")
    prd_data = _mock_prd_data()

    async def _fake_groq(system, user):
        # A big PRD call: settles the 8000 reservation at 7900 tokens,
        # leaving 100 — not enough for any later model call.
        return prd_data, "openai/gpt-oss-120b", 7900

    monkeypatch.setattr(llm, "_groq_json", _fake_groq)
    monkeypatch.setattr(llm, "_gemini_json", _fake_provider_none)

    project_id = _make_project(client)
    r = client.post(f"/api/projects/{project_id}/factory/start")
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "awaiting_prd_approval"

    # The PRD came from the model.
    prd = client.get(f"/api/projects/{project_id}/prd").json()
    assert prd["generated_by"] == "groq"
    assert prd["fallback_reason"] == ""

    # The designer is budget-blocked: template design, exact reason.
    r = client.post(f"/api/projects/{project_id}/factory/approve-prd",
                    json={"approved": True})
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "awaiting_design_approval"
    design = client.get(f"/api/projects/{project_id}/design").json()
    assert design["generated_by"] == "template"
    assert design["fallback_reason"] == BUDGET_EXHAUSTED_REASON

    # Codegen + gate are deterministic: they still complete.
    r = client.post(f"/api/projects/{project_id}/factory/approve-design",
                    json={"approved": True})
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "awaiting_ship_approval"
    assert r.json()["gate_verdict"] == "SHIP"
    gate = client.get(f"/api/projects/{project_id}/gate").json()
    assert gate["verdict"] == "SHIP"
    assert len(gate["rounds"]) == 1
    last = gate["rounds"][0]
    assert (last["qa_pass"], last["qa_fail"], last["qa_warn"]) == (11, 0, 2)

    r = client.post(f"/api/projects/{project_id}/factory/approve-ship",
                    json={"approved": True})
    assert r.status_code == 200, r.text
    assert r.json()["stage"] == "done"
    assert client.get(f"/api/budget").json()["global_used"] == 7900
