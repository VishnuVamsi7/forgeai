"""Shared model routing for the ForgeAI unified app ($0 first).

Order: Groq gpt-oss-120b -> Groq gpt-oss-20b -> Gemini Flash free ->
None (caller falls back to its deterministic template mode).

Keys come only from environment variables (GROQ_API_KEY, GEMINI_API_KEY).
Never put a key in code, config, or any file in this repo.
"""
import json
import os

import httpx

GROQ_MODELS = ["openai/gpt-oss-120b", "openai/gpt-oss-20b"]
GEMINI_MODEL = "gemini-3.8-flash"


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


async def llm_json(system: str, user: str) -> tuple[dict | None, str, str]:
    """Returns (data, generated_by, model).

    generated_by is "groq" | "gemini" | "" (empty = no model answered;
    the caller must use its template fallback).
    """
    data, model = await _groq_json(system, user)
    if data is not None:
        return data, "groq", model
    data, model = await _gemini_json(system, user)
    if data is not None:
        return data, "gemini", model
    return None, "", ""
