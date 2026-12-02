"""ForgeAI Phase 1 — PM Agent.

Single-node LangGraph-ready agent: idea -> structured PRD JSON.
Model routing ($0 first):
  1. Groq free  gpt-oss-120b, fallback gpt-oss-20b  (200k tokens/day/model)
  2. Gemini Flash free
  3. Template mode — no key, still returns a valid PRD so the demo works.

The LLM is asked for strict JSON matching schemas.PRD. If parsing fails,
we fall back to template mode rather than returning broken JSON.
"""
import json
import os

import httpx

from .schemas import Feature, Persona, PRD, PRDRequest, Sprint, UserStory

PM_SYSTEM_PROMPT = """You are the Project Manager agent of ForgeAI, an autonomous
software factory. Turn the user's product idea into a complete PRD.
Return STRICT JSON only, matching this shape:
{"product_name": str, "tagline": str, "overview": str,
 "problem_statement": str,
 "personas": [{"name": str, "description": str, "goals": [str], "frustrations": [str]}],
 "goals": [str], "success_metrics": [str],
 "features": [{"title": str, "description": str, "priority": "P0"|"P1"|"P2", "effort": "S"|"M"|"L"}],
 "user_stories": [{"id": "US1", "title": str, "story": "As a ... I want ... so that ...",
   "acceptance_criteria": [str]}],
 "scope": [str], "non_goals": [str], "user_flows": [str], "screens": [str],
 "tech_considerations": [str], "data_entities": [str], "api_outline": [str],
 "risks": [str], "open_questions": [str],
 "sprints": [{"number": 1, "goal": str, "stories": ["US1"]}]}
Rules: 2 personas, 7-8 features, 6 user stories, 3 sprints.
Features P0 = must-have for v1. Screens = the named screens Phase 2 must design in Figma.
Be concrete and honest — no invented metrics, no fake integrations.
"""


def template_prd(req: PRDRequest) -> PRD:
    """Deterministic fallback. Used when no LLM key is set or a call fails."""
    name = " ".join(w.capitalize() for w in req.idea.split()[:2]) or "New Product"
    return PRD(
        product_name=name,
        tagline=f"{req.idea.strip()} — made simple.",
        overview=f"A {req.platform} product built around one idea: {req.idea.strip()}",
        problem_statement=f"Users need a simpler way to do this today: {req.idea.strip()}",
        personas=[
            Persona(name="Primary user", description="The person this product is built for first.",
                    goals=["Get the core job done fast"], frustrations=["Too many steps today"]),
            Persona(name="Returning user", description="Comes back weekly once the habit sticks.",
                    goals=["Track progress over time"], frustrations=["Loses momentum without feedback"]),
        ],
        goals=["Ship a usable v1 in 3 sprints", "Make the core flow work in under 2 minutes"],
        success_metrics=["70% of new users complete the core flow in week 1",
                         "30-day retention above 25%"],
        features=[
            Feature(title="Core flow", description="The one flow the whole product exists for.",
                    priority="P0", effort="M"),
            Feature(title="Onboarding", description="2-minute setup, no tutorial needed.",
                    priority="P0", effort="S"),
            Feature(title="Progress view", description="See streaks / history at a glance.",
                    priority="P1", effort="M"),
            Feature(title="Reminders", description="Gentle nudges, user-controlled.",
                    priority="P1", effort="S"),
            Feature(title="Settings & profile", description="Edit preferences and account.",
                    priority="P2", effort="S"),
        ],
        user_stories=[
            UserStory(id="US1", title="Complete the core flow",
                      story="As a user, I want to complete the core flow quickly so that I get value on day one.",
                      acceptance_criteria=["Core flow finishes in under 2 minutes",
                                           "No step requires help text to understand"]),
            UserStory(id="US2", title="See my progress",
                      story="As a returning user, I want to see my progress so that I stay motivated.",
                      acceptance_criteria=["Progress view loads with current streak",
                                           "History is visible for the last 30 days"]),
        ],
        scope=["Core flow", "Onboarding", "Progress view"],
        non_goals=["Social feed", "Payments in v1", "Native apps in v1 (if web-first)"],
        user_flows=["Sign up → onboarding → core flow → progress view"],
        screens=["Onboarding", "Home / Dashboard", "Core flow", "Progress", "Settings"],
        tech_considerations=["Next.js frontend, FastAPI backend, Neon Postgres",
                             "Auth first; no feature without an authed user"],
        data_entities=["User", "Activity / Entry", "Progress record"],
        api_outline=["POST /auth/signup", "GET /me/progress", "POST /entries"],
        risks=["Scope creep in v1 — hold the P0 line", "Free-tier LLM rate limits during demos"],
        open_questions=["Who exactly is the first 100 users?", "Web-first or mobile-first for launch?"],
        sprints=[
            Sprint(number=1, goal="Core flow + onboarding", stories=["US1"]),
            Sprint(number=2, goal="Progress + reminders", stories=["US2"]),
            Sprint(number=3, goal="Polish, QA pass, launch checklist", stories=["US1", "US2"]),
        ],
        generated_by="template",
        model="template",
    )


async def _groq(req: PRDRequest) -> PRD | None:
    key = os.getenv("GROQ_API_KEY")
    if not key:
        return None
    payload = {
        "model": "openai/gpt-oss-120b",
        "messages": [
            {"role": "system", "content": PM_SYSTEM_PROMPT},
            {"role": "user", "content": (
                f"Idea: {req.idea}\nPlatform: {req.platform}\nDepth: {req.depth}\n"
                f"Target users: {req.target_users or 'not specified'}\n"
                f"Constraints: {req.constraints or 'none'}")},
        ],
        "temperature": 0.4,
        "response_format": {"type": "json_object"},
    }
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            r = await client.post(
                "https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {key}"},
                json=payload,
            )
            r.raise_for_status()
            data = json.loads(r.json()["choices"][0]["message"]["content"])
            data["generated_by"] = "groq"
            data["model"] = "openai/gpt-oss-120b"
            return PRD(**data)
    except Exception:
        return None


async def _gemini(req: PRDRequest) -> PRD | None:
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        return None
    try:
        async with httpx.AsyncClient(timeout=90) as client:
            r = await client.post(
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"gemini-3.8-flash:generateContent?key={key}",
                json={"contents": [{"parts": [{"text": PM_SYSTEM_PROMPT + "\n\nIdea: " + req.idea}]}],
                     "generationConfig": {"responseMimeType": "application/json"}},
            )
            r.raise_for_status()
            text = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            data = json.loads(text)
            data["generated_by"] = "gemini"
            data["model"] = "gemini-3.8-flash"
            return PRD(**data)
    except Exception:
        return None


async def generate_prd(req: PRDRequest) -> PRD:
    """Try Groq, then Gemini, then template. Never fail the demo."""
    for fn in (_groq, _gemini):
        prd = await fn(req)
        if prd is not None:
            return prd
    return template_prd(req)
