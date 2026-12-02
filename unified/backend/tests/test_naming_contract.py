"""Bugs 3, 4, 5, 6 — naming, contract, fn_name, api.ts params.

Every test here FAILS on the pre-fix code (verified by running the suite
before the fix) and PASSES after it.
"""
import re

import pytest

from app.contract import build_contract
from app.fe_agent import _api_ts
from app.schemas import APIContract, APIEndpoint
from app.team_lead import check_contract
from conftest import MEAL_PRD

VALID_FN = re.compile(r"^[A-Za-z_$][\w$]*$")


def _contract():
    return build_contract(MEAL_PRD)


# --- Bug 5: full multi-word entity names -------------------------------

def test_contract_keeps_full_entity_names():
    c = _contract()
    assert "Meal Plan" in c.entities
    assert "Grocery List" in c.entities
    assert "Class" in c.entities
    assert "Meal" not in c.entities
    assert "Grocery" not in c.entities


def test_contract_paths_use_full_slugs():
    c = _contract()
    paths = [e.path for e in c.endpoints]
    assert "/meal-plans" in paths
    assert "/grocery-lists" in paths
    assert "/classes" in paths
    assert "/classes/{classId}/students/{studentId}" in paths


def test_contract_dedupes_patch_into_put():
    prd = dict(MEAL_PRD, api_outline=["PUT /recipes/{id}", "PATCH /recipes/{id}"])
    c = build_contract(prd)
    puts = [(e.method, e.path) for e in c.endpoints if e.method == "PUT"]
    assert puts == [("PUT", "/recipes/{id}")]


# --- Bug 4: fn_name -----------------------------------------------------

@pytest.mark.parametrize("method,path,expected", [
    ("GET", "/entries", "getEntries"),
    ("GET", "/entries/{id}", "getEntryById"),
    ("POST", "/entries", "createEntry"),
    ("PUT", "/entries/{id}", "updateEntryById"),
    ("DELETE", "/entries/{id}", "deleteEntryById"),
    ("GET", "/classes", "getClasses"),
    ("GET", "/classes/{id}", "getClassById"),
    ("GET", "/classes/{classId}/students/{studentId}", "getClassStudentById"),
    ("GET", "/stats/weekly", "getStatsWeekly"),
    ("GET", "/meal-plans", "getMealPlans"),
    ("GET", "/meal-plans/{id}", "getMealPlanById"),
    ("POST", "/auth/signup", "createAuthSignup"),
    ("GET", "/me/progress", "getMeProgress"),
])
def test_fn_name(method, path, expected):
    c = APIContract(entities=[], endpoints=[])
    assert c.fn_name(APIEndpoint(method=method, path=path)) == expected


def test_fn_name_never_mangles_plurals():
    c = APIContract(entities=[], endpoints=[])
    assert c.fn_name(APIEndpoint(method="GET", path="/classes")) == "getClasses"
    assert c.fn_name(APIEndpoint(method="GET", path="/activities")) == "getActivities"
    assert c.fn_name(APIEndpoint(method="GET", path="/recipes")) == "getRecipes"


def test_fn_name_is_always_a_valid_identifier():
    c = _contract()
    for ep in c.endpoints:
        name = c.fn_name(ep)
        assert VALID_FN.match(name), f"{ep.method} {ep.path} -> {name!r}"


# --- Bug 3: entity slugification / Python keywords ----------------------

def test_generated_backend_has_no_bare_keyword_names(meal_build):
    backend = "\n".join(f.content for f in meal_build.backend_files)
    assert "import class" not in backend
    assert "class Class:" not in backend
    assert "class_:" in backend or "Class_" in backend
    paths = [f.path for f in meal_build.backend_files]
    assert "routers/class_.py" in paths
    assert "routers/meal_plan.py" in paths
    assert "routers/grocery_list.py" in paths


def test_generated_backend_compiles(meal_build):
    import ast
    for f in meal_build.backend_files:
        if f.path.endswith(".py"):
            ast.parse(f.content)  # raises SyntaxError on bad code


# --- Bug 6: every {param} becomes ${param} ------------------------------

def test_api_ts_converts_every_param():
    c = _contract()
    ts = _api_ts(c)
    assert "${classId}" in ts
    assert "${studentId}" in ts
    # No literal {param} (brace WITHOUT the $ prefix) may survive in a
    # fetch path — that would call a URL containing literal braces.
    for m in re.finditer(r"req\(`([^`]+)`", ts):
        assert not re.search(r"(?<!\$)\{\w+\}", m.group(1)), \
            f"literal brace in {m.group(1)!r}"


def test_api_ts_has_no_duplicate_exports():
    c = _contract()
    ts = _api_ts(c)
    names = re.findall(r"export const (\w+)", ts)
    assert len(names) == len(set(names)), f"duplicates: {names}"


# --- Team Lead: validate names + mounts ----------------------------------

def test_team_lead_rejects_invalid_function_names():
    from app.schemas import GeneratedFile
    c = APIContract(entities=["Recipe"],
                    endpoints=[APIEndpoint(method="GET", path="/recipes")])
    frontend = [GeneratedFile(repo="frontend", path="src/lib/api.ts",
                              content="export const getMeal-plan = () => req(`/recipes`);\n")]
    backend = [GeneratedFile(repo="backend", path="main.py",
                             content="from fastapi import FastAPI\napp = FastAPI()\n"
                                     "app.include_router(recipe.router)\n"
                                     "@app.get('/recipes')\ndef x():\n    return []\n")]
    check = check_contract(c, frontend, backend)
    assert not check.passed
    assert any("getMeal-plan" in f.message for f in check.findings)


def test_team_lead_requires_include_router(meal_build):
    check = meal_build.check
    assert check.passed, [f.message for f in check.findings]
    main = next(f.content for f in meal_build.backend_files if f.path == "main.py")
    for mod in ("user", "recipe", "meal_plan", "grocery_list", "class_", "stats"):
        assert f"include_router({mod}.router)" in main, f"{mod} not mounted"
