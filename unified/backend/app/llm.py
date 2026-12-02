"""Shared model routing for the ForgeAI unified app ($0 first).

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
"""
import json
import os

import httpx

GROQ_MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
GEMINI_MODEL = "gemini-3.8-flash"

# The model that actually answered the most recent LLM call, or
# "template" when the last result came from the deterministic fallback
# (including "nothing has run yet" — honest from the start).
LAST_CALL = {"generated_by": "template", "model": "template",
             "reason": "No model call has run yet."}


def record_outcome(generated_by: str, model: str, reason: str = "") -> None:
    LAST_CALL.update({"generated_by": generated_by, "model": model,
                      "reason": reason})


async def _groq_json(system: str, user: str) -> tuple[dict | None, str]:
    key = os.getenv("GROQ_API_KEY")
    if not key:
        return None, ""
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
                return json.loads(r.json()["choices"][0]["message"]["content"]), model
        except Exception:
            continue
    return None, ""


async def _gemini_json(system: str, user: str) -> tuple[dict | None, str]:
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return None, ""
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            r = await client.post(
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{GEMINI_MODEL}:generateContent?key={key}",
                json={"contents": [{"parts": [{"text": system + "\n\n" + user}]}],
                     "generationConfig": {"responseMimeType": "application/json"}},
            )
            r.raise_for_status()
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            return json.loads(text), GEMINI_MODEL
    except Exception:
        return None, ""


async def llm_json(system: str, user: str, record: bool = True) \
        -> tuple[dict | None, str, str, str]:
    """Returns (data, generated_by, model, fallback_reason).

    generated_by is "groq" | "gemini" | "" (empty = no model answered;
    the caller must use its template fallback). fallback_reason explains
    WHY no model answered — "" when one did.

    record=False is for the per-screen Stage 2 calls: they must not
    overwrite LAST_CALL, which tracks the primary (PRD / design-system)
    call that the response's generated_by describes.
    """
    data, model = await _groq_json(system, user)
    if data is not None:
        if record:
            record_outcome("groq", model)
        return data, "groq", model, ""
    data, model = await _gemini_json(system, user)
    if data is not None:
        if record:
            record_outcome("gemini", model)
        return data, "gemini", model, ""
    if not os.getenv("GROQ_API_KEY") and not os.getenv("GEMINI_API_KEY"):
        reason = ("No LLM key configured (no GROQ_API_KEY or GEMINI_API_KEY) "
                  "— template output, not AI-generated.")
    else:
        reason = ("LLM calls failed (rate limit, network, or invalid "
                  "response) — template output, not AI-generated.")
    if record:
        record_outcome("template", "template", reason)
    return None, "", "", reason
