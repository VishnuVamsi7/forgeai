"""ForgeAI Unified — PM Agent (Phase 1 logic, shared LLM routing).

Idea -> structured PRD JSON. Routing: Groq gpt-oss-120b -> gpt-oss-20b ->
Gemini Flash free -> template mode (no key, demo still works).
"""
import json

from .llm import llm_json, record_outcome
from ..core.schemas import Feature, Persona, PRD, PRDRequest, Sprint, UserStory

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


def template_prd(req: PRDRequest,
                 fallback_reason: str = "No LLM key configured — template output, "
                                        "not AI-generated.") -> PRD:
    """Deterministic fallback. Used when no LLM key is set or a call fails.
    The reason is carried on the PRD (Bug 8) — never silent."""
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
        fallback_reason=fallback_reason,
    )


async def generate_prd(req: PRDRequest, client_ip: str | None = None) -> PRD:
    """Try Groq (120b -> 20b), then Gemini, then template. Never fail the demo.
    A template result always says WHY it is a template (Bug 8).
    client_ip (API callers) enforces the daily free-tier budget."""
    user = (f"Idea: {req.idea}\nPlatform: {req.platform}\nDepth: {req.depth}\n"
            f"Target users: {req.target_users or 'not specified'}\n"
            f"Constraints: {req.constraints or 'none'}")
    data, generated_by, model, reason = await llm_json(
        PM_SYSTEM_PROMPT, user, client_ip=client_ip, endpoint="prd")
    if data is not None:
        try:
            data["generated_by"] = generated_by
            data["model"] = model
            data["fallback_reason"] = ""
            return PRD(**data)
        except Exception:
            # The model answered but its JSON was not a valid PRD — the
            # result on screen is a template, so /health must say so too.
            reason = ("The LLM answered but its JSON was not a valid PRD — "
                      "template output, not AI-generated.")
            record_outcome("template", "template", reason)
    return template_prd(req, fallback_reason=reason)


def prd_markdown(prd: PRD) -> str:
    lines = [f"# {prd.product_name}", "", f"*{prd.tagline}*", "",
             "## Problem", prd.problem_statement, "",
             "## Goals", *[f"- {g}" for g in prd.goals], "",
             "## Features",
             *[f"- [{f.priority}] {f.title} — {f.description}" for f in prd.features], "",
             "## User Stories"]
    for s in prd.user_stories:
        lines += [f"### {s.id} — {s.title}", s.story,
                  *[f"- [ ] {c}" for c in s.acceptance_criteria], ""]
    lines += ["## Sprints",
              *[f"- Sprint {s.number}: {s.goal} ({', '.join(s.stories)})" for s in prd.sprints], "",
              "## Non-goals", *[f"- {x}" for x in prd.non_goals], "",
              "## Open questions", *[f"- {x}" for x in prd.open_questions], ""]
    return "\n".join(lines)
