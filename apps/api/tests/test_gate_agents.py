"""Phase C gate tests: adapt the key v1 gate behaviours (Bugs 1, 2, 3,
7 + observation b) to the v2 agents + gate subgraph, plus the
standalone /gate endpoint and the meal-planning boot test.

The gate is STATIC — it never executes generated code. The boot tests
below are the one place shipped code is started for real.
"""
import ast
import asyncio
import importlib
import sys

import pytest
from fastapi.testclient import TestClient

from app.agents.base import AgentContext
from app.agents.be_dev_agent import BEDevAgent, BEDevAgentInput
from app.agents.designer_agent import DesignerAgent, DesignerAgentInput
from app.agents.fe_dev_agent import FEDevAgent, FEDevAgentInput
from app.agents.pm_agent import PMAgent, PMAgentInput
from app.agents.qa_agent import QADevAgent, QADevAgentInput
from app.agents.security_agent import SecurityAgent, SecurityAgentInput
from app.agents.team_lead_agent import TeamLeadAgent, TeamLeadAgentInput
from app.core.schemas import BuildFile, BuildInput
from app.db.models import Codegen, GateRun, PRD
from app.db.session import SessionLocal
from app.graph.gate import run_gate
from app.services.codegen import run_codegen
from app.services.gate_checks import apply_patch, run_qa, scan_security

AUTH = {"Authorization": "Bearer test-token"}

STREAKU_IDEA = ("StreakU, a habit tracker that keeps daily streaks alive "
                "with friends and gentle reminders")

# Claude's repro input: entities User, Recipe, Meal Plan, Grocery List,
# Class (same PRD as the v1 gate suite).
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

FLAWED_PRD = {
    "product_name": "StreakU",
    "tagline": "Streaks, kept alive.",
    "overview": "A habit tracker.",
    "problem_statement": "Streaks die.",
    "personas": [], "goals": [], "success_metrics": [],
    "features": [{"title": "Entries", "description": "Log entries.",
                  "priority": "P0", "effort": "M"}],
    "user_stories": [], "scope": [], "non_goals": [], "user_flows": [],
    "screens": ["Home"],
    "tech_considerations": [],
    "data_entities": ["Entry"],
    "api_outline": ["GET /entries", "GET /entries/{id}",
                    "POST /entries", "DELETE /entries/{id}"],
    "risks": [], "open_questions": [], "sprints": [],
}


def flawed_build():
    """StreakU-like build with deliberate flaws (pre-fix gate input):
    no auth, unbounded lists, CORS wildcard, hardcoded secret, no
    router mounting."""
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


def _make_project(client, idea: str = STREAKU_IDEA) -> str:
    r = client.post("/api/projects", json={"idea": idea})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def _store_codegen(project_id: str, prd_content: dict, files) -> str:
    """Store a PRD + codegen row directly (synthetic builds)."""
    with SessionLocal() as db:
        db.add(PRD(project_id=project_id, version=1,
                   content=prd_content, status="approved"))
        row = Codegen(
            project_id=project_id, design_id=None,
            frontend_files=[f.model_dump() for f in files
                            if f.repo == "frontend"],
            backend_files=[f.model_dump() for f in files
                           if f.repo == "backend"],
            contract_result={})
        db.add(row)
        db.commit()
        db.refresh(row)
        return row.id


def _gate_rows(codegen_id: str):
    with SessionLocal() as db:
        return (db.query(GateRun)
                .filter(GateRun.codegen_id == codegen_id)
                .order_by(GateRun.created_at).all())


def _codegen_row(codegen_id: str):
    with SessionLocal() as db:
        return db.get(Codegen, codegen_id)


def _streaku_codegen_via_agents(project_id: str) -> str:
    """PM -> Designer -> FE + BE agents; returns the codegen id."""
    with SessionLocal() as db:
        pm = asyncio.run(PMAgent().run_tracked(
            PMAgentInput(project_id=project_id, idea=STREAKU_IDEA),
            AgentContext(db=db)))
    with SessionLocal() as db:
        designer = asyncio.run(DesignerAgent().run_tracked(
            DesignerAgentInput(project_id=project_id, prd_id=pm.output.prd_id),
            AgentContext(db=db)))
    with SessionLocal() as db:
        fe = asyncio.run(FEDevAgent().run_tracked(
            FEDevAgentInput(project_id=project_id,
                            design_id=designer.output.design_id),
            AgentContext(db=db)))
        asyncio.run(BEDevAgent().run_tracked(
            BEDevAgentInput(project_id=project_id,
                            design_id=designer.output.design_id),
            AgentContext(db=db)))
    return fe.output.codegen_id


def boot_backend(tmp_path, backend_files):
    """Write generated backend files to a temp dir, import, return
    TestClient. Removes previously imported generated modules first so
    each test boots a fresh copy."""
    for f in backend_files:
        p = tmp_path / f["path"]
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(f["content"])
    sys.path.insert(0, str(tmp_path))
    for mod in [m for m in list(sys.modules)
                if m in ("main", "auth") or m.startswith("routers")]:
        del sys.modules[mod]
    gen_main = importlib.import_module("main")
    return TestClient(gen_main.app, raise_server_exceptions=False)


# --- Gate subgraph: SHIP paths -------------------------------------------

def test_gate_ships_streaku_in_one_round_qa_11_0_2(client):
    project_id = _make_project(client)
    codegen_id = _streaku_codegen_via_agents(project_id)
    result = asyncio.run(run_gate(project_id, codegen_id, max_rounds=3))
    assert result.verdict == "SHIP", result.ship_report
    assert len(result.rounds) == 1
    assert result.rounds[0].round == 1
    assert (result.rounds[0].qa_pass,
            result.rounds[0].qa_fail,
            result.rounds[0].qa_warn) == (11, 0, 2)
    assert result.blockers == []

    rows = _gate_rows(codegen_id)
    assert len(rows) == 1
    assert rows[0].verdict == "SHIP"
    assert len(rows[0].rounds) == 1
    assert rows[0].rounds[0]["qa_pass"] == 11
    assert rows[0].rounds[0]["qa_warn"] == 2
    assert isinstance(rows[0].findings, list)


def test_gate_ships_flawed_build_after_patching(client):
    """Gate on the flawed build -> SHIP, with the patches persisted
    back to the stored codegen row."""
    project_id = _make_project(client)
    codegen_id = _store_codegen(project_id, FLAWED_PRD, flawed_build().files)
    result = asyncio.run(run_gate(project_id, codegen_id, max_rounds=3))
    assert result.verdict == "SHIP", result.ship_report
    assert len(result.rounds) == 2  # patch round + verification scan
    assert result.findings_closed_total >= 1

    row = _codegen_row(codegen_id)
    router = next(f["content"] for f in row.backend_files
                  if f["path"] == "routers/entries.py")
    assert "dependencies=[Depends(get_current_user)]" in router
    assert any(f["path"] == "auth.py" for f in row.backend_files)
    main = next(f["content"] for f in row.backend_files
                if f["path"] == "main.py")
    assert "include_router(entries.router)" in main
    assert 'SECRET = os.getenv' in main
    for f in row.backend_files:
        if f["path"].endswith(".py"):
            ast.parse(f["content"])


def test_gate_ships_auth_enforcing_backend(client, tmp_path):
    """Gate on the flawed build -> SHIP, and the shipped backend really
    rejects unauthenticated mutating calls (Bug 1) with mounted routes
    (Bug 2)."""
    project_id = _make_project(client)
    codegen_id = _store_codegen(project_id, FLAWED_PRD, flawed_build().files)
    result = asyncio.run(run_gate(project_id, codegen_id, max_rounds=3))
    assert result.verdict == "SHIP", result.ship_report
    row = _codegen_row(codegen_id)
    booted = boot_backend(tmp_path, row.backend_files)
    assert booted.get("/entries").status_code == 200
    assert booted.get("/entries/").status_code == 200
    assert booted.post("/entries", json={"x": 1}).status_code in (401, 403)
    r = booted.post("/entries", json={"x": 1}, headers=AUTH)
    assert r.status_code == 200, r.text


def test_meal_planning_build_compiles_and_ships(client):
    build = run_codegen(MEAL_PRD, None)
    assert len(build.frontend_files) == 9
    assert len(build.backend_files) == 13
    for f in build.backend_files:
        if f.path.endswith(".py"):
            ast.parse(f.content)
    project_id = _make_project(client)
    codegen_id = _store_codegen(
        project_id, MEAL_PRD, build.frontend_files + build.backend_files)
    result = asyncio.run(run_gate(project_id, codegen_id, max_rounds=3))
    assert result.verdict == "SHIP", result.ship_report
    assert len(result.rounds) == 1


def test_codegen_output_already_enforces_auth(client, tmp_path):
    """The codegen output itself (not just the gate patch) must mount
    routes and enforce auth on mutating calls."""
    build = run_codegen(MEAL_PRD, None)
    project_id = _make_project(client)
    codegen_id = _store_codegen(
        project_id, MEAL_PRD, build.frontend_files + build.backend_files)
    result = asyncio.run(run_gate(project_id, codegen_id, max_rounds=3))
    assert result.verdict == "SHIP", result.ship_report
    row = _codegen_row(codegen_id)
    booted = boot_backend(tmp_path, row.backend_files)
    assert booted.get("/recipes/").status_code == 200
    assert booted.get("/meal-plans/").status_code == 200
    assert booted.get("/classes/").status_code == 200
    assert booted.get("/recipes/1").status_code == 200
    assert booted.post("/recipes/", json={"t": "x"}).status_code in (401, 403)
    assert booted.post("/recipes/", json={"t": "x"}, headers=AUTH).status_code == 200
    assert booted.delete("/recipes/1").status_code in (401, 403)
    assert booted.delete("/recipes/1", headers=AUTH).status_code == 200
    # Signup stays open: auth endpoints must not require a token.
    assert booted.post("/auth/signup", json={}).status_code == 200


# --- QA / Security agents -------------------------------------------------

def test_qa_and_security_agents_on_meal_build(client):
    build = run_codegen(MEAL_PRD, None)
    project_id = _make_project(client)
    codegen_id = _store_codegen(
        project_id, MEAL_PRD, build.frontend_files + build.backend_files)
    with SessionLocal() as db:
        qa = asyncio.run(QADevAgent().run_tracked(
            QADevAgentInput(project_id=project_id, codegen_id=codegen_id),
            AgentContext(db=db)))
        sec = asyncio.run(SecurityAgent().run_tracked(
            SecurityAgentInput(project_id=project_id, codegen_id=codegen_id),
            AgentContext(db=db)))
    assert (qa.output.qa_pass, qa.output.qa_fail,
            qa.output.qa_warn) == (36, 0, 2)
    assert qa.output.scenario_count == 38
    assert sec.output.blocker_count == 0
    assert sec.output.advisory_count == 1  # no-rate-limit only
    assert sec.output.findings[0].id == "no-rate-limit"
    assert sec.output.findings[0].gate_blocker is False


def test_auth_patch_actually_rewrites_decorators():
    """The old auth patch regex replaced text with itself (no-op)."""
    import re
    build = flawed_build()
    patched = apply_patch(build, "missing-auth")
    assert patched, "patch changed nothing"
    router = next(f.content for f in build.files
                  if f.path == "routers/entries.py")
    assert "dependencies=[Depends(get_current_user)]" in router
    assert re.search(r"@router\.post\(['\"]/entries['\"], "
                     r"dependencies=\[Depends\(get_current_user\)\]\)", router), router
    assert "from auth import get_current_user" in router
    # And the patched file still parses.
    ast.parse(router)
    assert any(f.path == "auth.py" for f in build.files)


def test_qa_and_security_use_structure_not_substrings():
    """A file that merely mentions get_current_user must NOT pass."""
    build = flawed_build()
    # Add a decoy: the string appears in a comment, no real wiring.
    build.files[1].content += "\n# TODO: get_current_user someday\n"
    qa = run_qa(build)
    auth_results = [r for r in qa if r.name.startswith("Auth required")]
    assert auth_results and all(r.status == "fail" for r in auth_results)
    findings = scan_security(build)
    assert any(f.check == "missing-auth" for f in findings)


# --- Bug 3: compile check -------------------------------------------------

def test_gate_blocks_uncompilable_code(client):
    project_id = _make_project(client)
    codegen_id = _store_codegen(project_id, FLAWED_PRD, [
        BuildFile(repo="backend", path="main.py",
                  content="from routers import class\n"),  # SyntaxError
    ])
    result = asyncio.run(run_gate(project_id, codegen_id, max_rounds=2))
    assert result.verdict == "BLOCKED"
    assert "compile" in result.ship_report.lower()
    assert result.blockers, "BLOCKED run must list its blockers"
    assert any("compile" in b for b in result.blockers)
    assert len(_gate_rows(codegen_id)) == 1


# --- Bug 7: max_rounds validation, re-scan, BLOCKED lists blockers --------

def test_gate_rejects_bad_max_rounds(client):
    project_id = _make_project(client)
    assert client.post(f"/api/projects/{project_id}/factory/start").status_code == 200
    assert client.post(f"/api/projects/{project_id}/factory/approve-prd",
                       json={"approved": True}).status_code == 200
    assert client.post(f"/api/projects/{project_id}/codegen",
                       json={}).status_code == 200
    for bad in (-1, 0, 10000):
        r = client.post(f"/api/projects/{project_id}/gate",
                        json={"max_rounds": bad})
        assert r.status_code == 422, (bad, r.status_code, r.text)
    for ok in (1, 5):
        r = client.post(f"/api/projects/{project_id}/gate",
                        json={"max_rounds": ok})
        assert r.status_code == 200, (ok, r.status_code, r.text)
        assert r.json()["verdict"] == "SHIP"


def test_gate_rescans_after_last_round(client):
    """max_rounds=1 on the flawed build used to say BLOCKED even though
    the patches fixed everything. Now the final scan decides."""
    project_id = _make_project(client)
    codegen_id = _store_codegen(project_id, FLAWED_PRD, flawed_build().files)
    result = asyncio.run(run_gate(project_id, codegen_id, max_rounds=1))
    assert result.verdict == "SHIP", result.ship_report


def test_blocked_report_lists_remaining_blockers(client):
    """A build with a password-hashing finding cannot be patched
    deterministically, so the gate must BLOCK and name the blocker."""
    project_id = _make_project(client)
    codegen_id = _store_codegen(project_id, FLAWED_PRD, [
        BuildFile(repo="backend", path="main.py", content=(
            "from fastapi import FastAPI\n"
            "app = FastAPI()\n"
            "password = request.form['password']\n"
            "db.save(password)\n")),
    ])
    result = asyncio.run(run_gate(project_id, codegen_id, max_rounds=2))
    assert result.verdict == "BLOCKED"
    assert result.blockers, "BLOCKED run must list its blockers"
    assert any("password-hashing" in b for b in result.blockers)
    assert "password-hashing" in result.ship_report


def test_gate_run_gate_rejects_bad_max_rounds_directly(client):
    project_id = _make_project(client)
    codegen_id = _streaku_codegen_via_agents(project_id)
    with pytest.raises(ValueError, match="max_rounds must be between 1 and 5"):
        asyncio.run(run_gate(project_id, codegen_id, max_rounds=0))
    with pytest.raises(ValueError, match="max_rounds must be between 1 and 5"):
        asyncio.run(run_gate(project_id, codegen_id, max_rounds=6))


# --- Observation (b): real string-built-SQL check --------------------------

def test_injection_check_flags_real_sql_building():
    from app.core.structure import has_string_built_sql
    assert has_string_built_sql('query = f"SELECT * FROM users WHERE id={uid}"')
    assert has_string_built_sql('cursor.execute("SELECT * FROM t WHERE x=" + str(x))')
    assert has_string_built_sql('db.execute(f"DELETE FROM t WHERE id={i}")')


def test_injection_check_ignores_benign_fstrings():
    from app.core.structure import has_string_built_sql
    assert not has_string_built_sql('msg = f"hello {name}, welcome back"')
    assert not has_string_built_sql('label = "staff"')
    assert not has_string_built_sql('q = "SELECT * FROM t WHERE id = %s"  # parameterised')


def test_rate_limit_check_is_not_fooled_by_generated_word(client):
    """Observation (a)-adjacent: the old substring test for "rate" passed
    every generated backend because the word "generated" contains "rate".
    The check must look for a real mechanism, not a substring."""
    build = run_codegen(MEAL_PRD, None)
    backend = "\n".join(f.content for f in build.backend_files)
    assert "generated" in backend.lower()  # the trap is present
    build_input = BuildInput(
        product_name=build.product_name,
        files=[BuildFile(repo=f.repo, path=f.path, content=f.content)
               for f in build.frontend_files + build.backend_files],
        endpoints=[e.model_dump() for e in build.contract.endpoints])
    rate = [f for f in scan_security(build_input) if f.id == "no-rate-limit"]
    assert len(rate) == 1 and rate[0].severity == "medium"
    assert not rate[0].gate_blocker  # advisory, never a blocker


def test_me_progress_is_not_an_unbounded_list():
    """GET /me/progress is a singleton (one progress object), not a list —
    it must not be flagged as unbounded. (Found by the HTTP verification:
    the StreakU gate BLOCKED on it with zero patches possible.)"""
    from app.core.structure import list_endpoints_without_limit
    build = BuildInput(product_name="x", files=[
        BuildFile(repo="backend", path="main.py",
                  content="@app.get('/me/progress')\ndef get_me_progress():\n    return {}\n"),
    ], endpoints=[{"method": "GET", "path": "/me/progress"},
                  {"method": "GET", "path": "/entries"}])
    uncapped = list_endpoints_without_limit(build)
    assert "/me/progress" not in uncapped
    assert "/entries" in uncapped  # a real uncapped collection still flags


# --- Standalone /gate endpoint --------------------------------------------

def test_gate_http_endpoint_persists_row_every_run(client):
    project_id = _make_project(client)
    codegen_id = _streaku_codegen_via_agents(project_id)
    r = client.post(f"/api/projects/{project_id}/gate", json={})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["verdict"] == "SHIP"
    assert body["codegen_id"] == codegen_id
    assert body["gate_run_id"]
    assert len(body["rounds"]) == 1
    assert (body["rounds"][0]["qa_pass"], body["rounds"][0]["qa_fail"],
            body["rounds"][0]["qa_warn"]) == (11, 0, 2)
    assert body["blockers"] == []
    assert len(_gate_rows(codegen_id)) == 1

    # A re-run persists a second row.
    r2 = client.post(f"/api/projects/{project_id}/gate", json={})
    assert r2.status_code == 200, r2.text
    assert r2.json()["gate_run_id"] != body["gate_run_id"]
    assert len(_gate_rows(codegen_id)) == 2
