"""Shared fixtures for the ForgeAI gate regression suite.

The meal-planning PRD is Claude's repro input: entities User, Recipe,
Meal Plan, Grocery List, Class. The flawed StreakU-like build is the
pre-fix gate input: no auth, unbounded lists, CORS wildcard, hardcoded
secret, no router mounting.
"""
import importlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

STREAKU_IDEA = ("A habit tracker app that helps people build streaks: log daily "
                "habits, see streaks and progress, get reminders, and celebrate "
                "milestones.")

MEAL_PRD = {
    "product_name": "Meal Planner",
    "tagline": "Weekly meals, planned in minutes.",
    "overview": "A meal-planning app for busy families.",
    "problem_statement": "Families waste time deciding what to cook.",
    "personas": [],
    "goals": [],
    "success_metrics": [],
    "features": [{"title": "Recipes", "description": "Browse and save recipes.",
                  "priority": "P0", "effort": "M"}],
    "user_stories": [],
    "scope": [],
    "non_goals": [],
    "user_flows": [],
    "screens": ["Home", "Recipes", "Meal Plan", "Grocery List", "Settings"],
    "tech_considerations": [],
    "data_entities": ["User", "Recipe", "Meal Plan", "Grocery List", "Class"],
    "api_outline": [
        "POST /auth/signup",
        "GET /recipes", "POST /recipes",
        "GET /recipes/{id}", "PUT /recipes/{id}", "DELETE /recipes/{id}",
        "GET /meal-plans", "POST /meal-plans",
        "GET /grocery-lists",
        "GET /classes", "GET /classes/{classId}/students/{studentId}",
        "GET /stats/weekly",
    ],
    "risks": [],
    "open_questions": [],
    "sprints": [],
}


def flawed_build():
    """StreakU-like build with deliberate flaws (pre-fix gate input)."""
    from app.schemas import BuildFile, BuildInput
    return BuildInput(product_name="StreakU", endpoints=[
        {"method": "GET", "path": "/entries"},
        {"method": "GET", "path": "/entries/{id}"},
        {"method": "POST", "path": "/entries"},
        {"method": "DELETE", "path": "/entries/{id}"},
    ], files=[
        BuildFile(repo="backend", path="main.py", content=(
            "from fastapi import FastAPI\n"
            "from fastapi.middleware.cors import CORSMiddleware\n"
            'SECRET = "hardcoded123"\n'
            "app = FastAPI()\n"
            "app.add_middleware(CORSMiddleware, allow_origins=[\"*\"], "
            "allow_methods=[\"*\"], allow_headers=[\"*\"])\n")),
        BuildFile(repo="backend", path="routers/entries.py", content=(
            "from fastapi import APIRouter\n"
            "router = APIRouter()\n"
            "@router.get(\"/entries\")\n"
            "def list_entries():\n"
            "    return []\n"
            "@router.get(\"/entries/{id}\")\n"
            "def get_entry(entry_id: str):\n"
            "    return {}\n"
            "@router.post(\"/entries\")\n"
            "def create_entry(data: dict):\n"
            "    return data\n"
            "@router.delete(\"/entries/{id}\")\n"
            "def delete_entry(entry_id: str):\n"
            "    return {\"ok\": True}\n")),
        BuildFile(repo="frontend", path="src/lib/api.ts", content=(
            "export async function listEntries() { return fetch(\"/entries\"); }\n"
            "export async function getEntryById(id: string) { return fetch(\"/entries/\" + id); }\n"
            "export async function createEntry(data: any) { return fetch(\"/entries\", "
            "{method: \"POST\", body: JSON.stringify(data)}); }\n"
            "export async function deleteEntry(id: string) { return fetch(\"/entries/\" + id, "
            "{method: \"DELETE\"}); }\n")),
    ])


@pytest.fixture()
def meal_build():
    from app.codegen import run_codegen
    from app.schemas import BuildRequest
    return run_codegen(BuildRequest(prd=MEAL_PRD, design=None))


def boot_backend(tmp_path, backend_files):
    """Write generated backend files to a temp dir, import, return TestClient.

    Removes any previously imported generated modules first so each test
    boots a fresh copy.
    """
    for f in backend_files:
        p = tmp_path / f.path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f.content)
    sys.path.insert(0, str(tmp_path))
    for mod in [m for m in list(sys.modules)
                if m in ("main", "auth") or m.startswith("routers")]:
        del sys.modules[mod]
    gen_main = importlib.import_module("main")
    from fastapi.testclient import TestClient
    client = TestClient(gen_main.app, raise_server_exceptions=False)
    return client


@pytest.fixture()
def booted_meal(tmp_path, meal_build):
    return boot_backend(tmp_path, meal_build.backend_files)
