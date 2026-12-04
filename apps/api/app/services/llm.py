"""Shared model routing for ForgeAI v2 ($0 first).

Order: Groq gpt-oss-120b -> Groq gpt-oss-20b -> Gemini Flash free ->
None (caller falls back to its deterministic template mode).

Keys come only from environment variables (GROQ_API_KEY, GEMINI_API_KEY).
Never put a key in code, config, or any file in this repo.

Gemini model note (verified 2026-12-02): gemini-3.8-flash IS on the
Gemini API free tier — Google's pricing page lists it "Free of charge"
for standard requests, confirmed by multiple independent reads of that
page (Apidog, Lindy, aifreeapi, memetik, Oct-Nov 2026). Per-project
free-tier limits are not published by Google (shown in AI Studio;
~5 RPM / 20 RPD reported). If Google ever removes it from the free
tier, llm_json surfaces that as the fallback reason instead of failing
silently.

No silent fallback (Bug 8): llm_json returns WHY no model answered,
callers put that reason on the PRD/Design (fallback_reason), and
LAST_CALL records the model that actually answered the last call so
/health never claims gpt-oss-120b when the template answered.

Budget (Phase D, DB-backed — ``app.services.budget``): when a key is
configured AND a client_ip is passed, the caller's budget is checked
BEFORE any provider is contacted. A failed check returns the template
fallback with the budget reason and spends nothing. A passed check
reserves ESTIMATE_TOKENS; the actual usage from the provider response
(Groq ``usage.total_tokens``, Gemini ``usageMetadata.totalTokenCount``)
settles it afterwards (0 if the call failed). With no key configured
there is nothing to spend, so the budget is skipped and the existing
no-key reason is returned — exactly like v1.
"""
import json
import logging
import os

import httpx

from .budget import (
    BUDGET_EXHAUSTED_REASON,
    ESTIMATE_TOKENS,
    check as budget_check,
    hash_ip,
    record as budget_record,
)

GROQ_MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
GEMINI_MODEL = "gemini-3.8-flash"

# One stdout line per API-driven model call (Render logs carry it):
# BUDGET date=... endpoint=... ip_hash=... tokens=N status=ok|failed|blocked
# The IP is hashed (first 12 hex of sha256), never raw. Calls made
# without a client IP (internal use, tests) are not logged.
_budget_log = logging.getLogger("forgeai.budget")

# The model that actually answered the most recent LLM call, or
# "template" when the last result came from the deterministic fallback
# (including "nothing has run yet" — honest from the start).
LAST_CALL = {"generated_by": "template", "model": "template",
             "reason": "No model call has run yet."}


def record_outcome(generated_by: str, model: str, reason: str = "") -> None:
    LAST_CALL.update({"generated_by": generated_by, "model": model,
                      "reason": reason})


async def _groq_json(system: str, user: str) -> tuple[dict | None, str, int]:
    """Returns (data, model, tokens_used). tokens is 0 when no model answered."""
    key = os.getenv("GROQ_API_KEY")
    if not key:
        return None, "", 0
    for model in GROQ_MODELS:
        try:
            async with httpx.AsyncClient(timeout=90) as client:
                r = await client.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    headers={"Authorization": f"Bearer {key}"},
                    json={"model": model,
                          "messages": [{"role": "system", "content": system},
                                       {"role": "user", "content": user}],
                          "temperature": 0.4,
                          "response_format": {"type": "json_object"}},
                )
                r.raise_for_status()
                body = r.json()
                usage = body.get("usage") or {}
                tokens = int(usage.get("total_tokens") or
                             usage.get("prompt_tokens", 0)
                             + usage.get("completion_tokens", 0))
                return (json.loads(body["choices"][0]["message"]["content"]),
                        model, tokens)
        except Exception:
            continue
    return None, "", 0


async def _gemini_json(system: str, user: str) -> tuple[dict | None, str, int]:
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return None, "", 0
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            r = await client.post(
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{GEMINI_MODEL}:generateContent?key={key}",
                json={"contents": [{"parts": [{"text": system + "\n\n" + user}]}],
                     "generationConfig": {"responseMimeType": "application/json"}},
            )
            r.raise_for_status()
            body = r.json()
            usage = body.get("usageMetadata") or {}
            tokens = int(usage.get("totalTokenCount") or 0)
            text = body["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text), GEMINI_MODEL, tokens
    except Exception:
        return None, "", 0


def _log_call(endpoint: str, client_ip: str | None, tokens: int,
              status: str) -> None:
    if not client_ip:
        return
    from datetime import datetime, timezone
    _budget_log.info(
        "BUDGET date=%s endpoint=%s ip_hash=%s tokens=%d status=%s",
        datetime.now(timezone.utc).date().isoformat(), endpoint,
        hash_ip(client_ip), tokens, status)


def _has_key() -> bool:
    return bool(os.getenv("GROQ_API_KEY") or os.getenv("GEMINI_API_KEY"))


async def llm_json(system: str, user: str, record: bool = True,
                   client_ip: str | None = None,
                   endpoint: str = "") -> tuple[dict | None, str, str, str]:
    """Returns (data, generated_by, model, fallback_reason).

    generated_by is "groq" | "gemini" | "" (empty = no model answered;
    the caller must use its template fallback). fallback_reason explains
    WHY no model answered — "" when one did.

    record=False is for per-screen Stage 2 calls: they must not
    overwrite LAST_CALL, which tracks the primary (PRD / design-system)
    call that the response's generated_by describes.
    """
    if client_ip and _has_key():
        if not budget_check(client_ip, ESTIMATE_TOKENS):
            if record:
                record_outcome("template", "template", BUDGET_EXHAUSTED_REASON)
            _log_call(endpoint, client_ip, 0, "blocked")
            return None, "", "", BUDGET_EXHAUSTED_REASON
    data, model, tokens = await _groq_json(system, user)
    if data is not None:
        if client_ip:
            budget_record(client_ip, tokens)
            _log_call(endpoint, client_ip, tokens, "ok")
        if record:
            record_outcome("groq", model)
        return data, "groq", model, ""
    data, model, tokens = await _gemini_json(system, user)
    if data is not None:
        if client_ip:
            budget_record(client_ip, tokens)
            _log_call(endpoint, client_ip, tokens, "ok")
        if record:
            record_outcome("gemini", model)
        return data, "gemini", model, ""
    if client_ip:
        # A provider was attempted and none answered: release the
        # reservation (0 actual tokens) and log the failed attempt.
        # With no key there was no reservation, so this is a no-op.
        budget_record(client_ip, 0)
        _log_call(endpoint, client_ip, 0, "failed")
    if not _has_key():
        reason = ("No LLM key configured (no GROQ_API_KEY or GEMINI_API_KEY) "
                  "— template output, not AI-generated.")
    else:
        reason = ("LLM calls failed (rate limit, network, or invalid "
                  "response) — template output, not AI-generated.")
    if record:
        record_outcome("template", "template", reason)
    return None, "", "", reason
