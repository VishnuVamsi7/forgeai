"""PRD contract for ForgeAI Phase 1.

This is the contract Phase 2 (Figma) and Phase 3 (FE/BE) read.
Do not rename fields without updating those phases.
"""
from pydantic import BaseModel, Field


class PRDRequest(BaseModel):
    idea: str = Field(..., min_length=3, description="2-line product idea")
    platform: str = "Both"  # Web | Mobile | Both
    depth: str = "Standard"  # Quick | Standard | Detailed
    target_users: str | None = None
    constraints: str | None = None


class Persona(BaseModel):
    name: str
    description: str
    goals: list[str] = []
    frustrations: list[str] = []


class Feature(BaseModel):
    title: str
    description: str
    priority: str = "P1"  # P0 | P1 | P2
    effort: str = "M"  # S | M | L


class UserStory(BaseModel):
    id: str
    title: str
    story: str  # As a ... I want ... so that ...
    acceptance_criteria: list[str] = []


class Sprint(BaseModel):
    number: int
    goal: str
    stories: list[str] = []  # story ids


class PRD(BaseModel):
    product_name: str
    tagline: str
    overview: str
    problem_statement: str
    personas: list[Persona] = []
    goals: list[str] = []
    success_metrics: list[str] = []
    features: list[Feature] = []
    user_stories: list[UserStory] = []
    scope: list[str] = []
    non_goals: list[str] = []
    user_flows: list[str] = []
    screens: list[str] = []  # feeds Phase 2 Figma
    tech_considerations: list[str] = []
    data_entities: list[str] = []
    api_outline: list[str] = []  # feeds Phase 3 BE
    risks: list[str] = []
    open_questions: list[str] = []
    sprints: list[Sprint] = []
    generated_by: str = "template"  # groq | gemini | template
    model: str = ""
