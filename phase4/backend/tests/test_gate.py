"""Bugs 1, 2, 3, 7 + observation (b) — the gate itself (Phase 4 port).

Includes the boot test: the gate-shipped backend is started for real and
an unauthenticated mutating call must be rejected while a GET on a
mounted entity route works.

The Phase 4 scaffold has no codegen — the meal-planning build comes
from the conftest fixture generator, which emits exactly what the
FIXED codegen emits.
"""
import ast
import re

import pytest

from app.orchestrator import run_gate
from app.qa_agent import run_qa
from app.schemas import BuildFile, BuildInput, GateRequest
from app.security_agent import scan_security
from conftest import boot_backend, flawed_build, meal_build

AUTH = {"Authorization": "Bearer test-token"}


# --- Bug 1 + 2: auth is real, routes are mounted -------------------------

def test_gate_ships_auth_enforcing_backend(tmp_path):
    """Gate on the flawed build -> SHIP, and the shipped backend really
    rejects unauthenticated mutating calls (Bug 1) with mounted routes
    (Bug 2)."""
    build = flawed_build()
    run = run_gate(build, max_rounds=3)
    assert run.verdict == "SHIP", run.ship_report
    assert [r.round for r in run.rounds] == [1, 2]
    assert (run.rounds[0].qa_pass, run.rounds[0].qa_fail,
            run.rounds[0].qa_warn) == (11, 3, 2)
    assert (run.rounds[1].qa_pass, run.rounds[1].qa_fail,
            run.rounds[1].qa_warn) == (14, 0, 2)
    assert run.findings_closed_total == 5
    client = boot_backend(tmp_path, [f for f in build.files if f.repo == "backend"])
    assert client.get("/entries").status_code == 200
    assert client.get("/entries/").status_code == 200
    assert client.post("/entries", json={"x": 1}).status_code in (401, 403)
    r = client.post("/entries", json={"x": 1}, headers=AUTH)
    assert r.status_code == 200, r.text


def test_booted_meal_enforces_auth_and_mounts(booted_meal):
    """The fixed-codegen-style meal build: routes mounted, auth enforced,
    signup stays open."""
    assert booted_meal.get("/recipes/").status_code == 200
    assert booted_meal.get("/meal-plans/").status_code == 200
    assert booted_meal.get("/classes/").status_code == 200
    assert booted_meal.get("/recipes/1").status_code == 200
    assert booted_meal.post("/recipes/", json={"t": "x"}).status_code in (401, 403)
    assert booted_meal.post("/recipes/", json={"t": "x"}, headers=AUTH).status_code == 200
    assert booted_meal.delete("/recipes/1").status_code in (401, 403)
    assert booted_meal.delete("/recipes/1", headers=AUTH).status_code == 200
    # Signup stays open: auth endpoints must not require a token.
    assert booted_meal.post("/auth/signup", json={}).status_code == 200


def test_auth_patch_actually_rewrites_decorators():
    """The old auth patch regex replaced text with itself (no-op)."""
    from app.orchestrator import _apply_patch
    build = flawed_build()
    patched = _apply_patch(build, "missing-auth")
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


def test_missing_mount_patch_adds_include_router():
    """A router main.py never mounts must be detected and mounted."""
    from app.orchestrator import _apply_patch
    from app.structure import unmounted_routers
    build = flawed_build()
    assert unmounted_routers(build.files) == ["entries"]
    assert any(f.check == "missing-mount" for f in scan_security(build))
    patched = _apply_patch(build, "missing-mount")
    assert patched == ["main.py"]
    main = next(f.content for f in build.files if f.path == "main.py")
    assert "app.include_router(entries.router)" in main
    assert unmounted_routers(build.files) == []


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


def test_nested_depends_parens_are_parsed():
    """iter_mutating_decorators must survive Depends(get_current_user):
    the old [^)]* regex truncated at the first ')' and missed it."""
    from app.structure import iter_mutating_decorators, mutating_routes_without_auth
    content = ("@router.post('/entries', "
               "dependencies=[Depends(get_current_user)])\n"
               "def create_entry():\n    return {}\n")
    decs = list(iter_mutating_decorators(content))
    assert len(decs) == 1
    method, args, _, _ = decs[0]
    assert method == "POST"
    assert "Depends(get_current_user)" in args
    assert "dependencies" in args
    build = BuildInput(product_name="x", endpoints=[], files=[
        BuildFile(repo="backend", path="routers/entries.py", content=content)])
    assert mutating_routes_without_auth(build.files) == []


# --- Bug 3: compile check -------------------------------------------------

def test_gate_fails_uncompilable_code():
    build = BuildInput(product_name="Bad", endpoints=[], files=[
        BuildFile(repo="backend", path="main.py",
                  content="from routers import class\n"),  # SyntaxError
    ])
    run = run_gate(build, max_rounds=2)
    assert run.verdict == "BLOCKED"
    assert "compile" in run.ship_report.lower()


def test_meal_planning_build_compiles_and_ships():
    build = meal_build()
    for f in build.files:
        if f.path.endswith(".py"):
            ast.parse(f.content)
    run = run_gate(build, max_rounds=3)
    assert run.verdict == "SHIP", run.ship_report
    assert len(run.rounds) == 1  # clean on the first scan
    # 37, not the unified 36: Phase 4's QA has one extra scenario
    # ("api.ts exports are valid identifiers", Bug 4 check side).
    assert (run.rounds[0].qa_pass, run.rounds[0].qa_fail,
            run.rounds[0].qa_warn) == (37, 0, 2)


# --- Bug 4 (check side): invalid api.ts names must fail the gate ----------

def test_gate_flags_invalid_api_ts_names():
    """A build whose api.ts has an invalid export cannot ship — the gate
    catches it (it cannot auto-fix a bad function name)."""
    build = meal_build()
    api = next(f for f in build.files if f.path == "src/lib/api.ts")
    api.content = ("export const getMeal-plan = () => req(`/recipes`);\n"
                   "export const getRecipes = () => req(`/recipes`);\n")
    qa = run_qa(build)
    bad = [r for r in qa if r.name == "api.ts exports are valid identifiers"]
    assert bad and bad[0].status == "fail" and "getMeal-plan" in bad[0].detail
    run = run_gate(build, max_rounds=1)
    assert run.verdict == "BLOCKED"
    assert any("api.ts exports" in b for b in run.blockers)


def test_gate_flags_duplicate_api_ts_exports():
    build = meal_build()
    api = next(f for f in build.files if f.path == "src/lib/api.ts")
    api.content = ("export const getRecipes = () => req(`/recipes`);\n"
                   "export const getRecipes = () => req(`/recipes`);\n")
    qa = run_qa(build)
    dup = [r for r in qa if r.name == "api.ts exports are valid identifiers"]
    assert dup and dup[0].status == "fail" and "Duplicate" in dup[0].detail


# --- Bug 5/6 (check side): slug-aware contract, ${param} paths ------------

def test_contract_failures_accept_slug_and_hyphen_forms():
    """'/meal-plans' must match backend code using 'meal_plans'."""
    from app.orchestrator import _contract_failures
    build = meal_build()
    assert _contract_failures(build) == []
    build2 = BuildInput(product_name="x", endpoints=[
        {"method": "GET", "path": "/entries/."}], files=[
        BuildFile(repo="backend", path="main.py",
                  content="@app.get('/entries')\ndef x():\n    return []\n")])
    assert _contract_failures(build2) == []  # trailing full stop stripped


def test_frontend_call_check_normalises_every_param():
    """api.ts with ${classId}/${studentId} must match the contract path
    with {classId}/{studentId} (Bug 6, check side)."""
    build = meal_build()
    qa = run_qa(build)
    call = [r for r in qa
            if r.name == "Frontend calls: GET /classes/{classId}/students/{studentId}"]
    assert call and call[0].status == "pass", call


# --- Bug 7: max_rounds validation, re-scan, BLOCKED lists blockers --------

def test_gate_rejects_bad_max_rounds():
    from fastapi.testclient import TestClient
    from app.main import app
    client = TestClient(app, raise_server_exceptions=False)
    build = flawed_build().model_dump()
    for bad in (-1, 0, 10000):
        r = client.post("/run-gate", json={"build": build, "max_rounds": bad})
        assert r.status_code == 422, (bad, r.status_code, r.text)
    for ok in (1, 5):
        r = client.post("/run-gate", json={"build": build, "max_rounds": ok})
        assert r.status_code == 200, (ok, r.status_code)


def test_gate_rescans_after_last_round():
    """max_rounds=1 on the flawed build used to say BLOCKED even though
    the patches fixed everything. Now the final scan decides."""
    run = run_gate(flawed_build(), max_rounds=1)
    assert run.verdict == "SHIP", run.ship_report


def test_blocked_report_lists_remaining_blockers():
    """A build with a password-hashing finding cannot be patched
    deterministically, so the gate must BLOCK and name the blocker."""
    build = BuildInput(product_name="Pw", endpoints=[], files=[
        BuildFile(repo="backend", path="main.py", content=(
            "from fastapi import FastAPI\n"
            "app = FastAPI()\n"
            "password = request.form['password']\n"
            "db.save(password)\n")),
    ])
    run = run_gate(build, max_rounds=2)
    assert run.verdict == "BLOCKED"
    assert run.blockers, "BLOCKED run must list its blockers"
    assert any("password-hashing" in b for b in run.blockers)
    assert "password-hashing" in run.ship_report


# --- Observation (b): real string-built-SQL check --------------------------

def test_injection_check_flags_real_sql_building():
    from app.structure import has_string_built_sql
    assert has_string_built_sql('query = f"SELECT * FROM users WHERE id={uid}"')
    assert has_string_built_sql('cursor.execute("SELECT * FROM t WHERE x=" + str(x))')
    assert has_string_built_sql('db.execute(f"DELETE FROM t WHERE id={i}")')


def test_injection_check_ignores_benign_fstrings():
    from app.structure import has_string_built_sql
    assert not has_string_built_sql('msg = f"hello {name}, welcome back"')
    assert not has_string_built_sql('label = "staff"')
    assert not has_string_built_sql('q = "SELECT * FROM t WHERE id = %s"  # parameterised')


def test_rate_limit_check_is_not_fooled_by_generated_word():
    """The old substring test for "rate" passed every generated backend
    because the word "generated" contains "rate". The check must look
    for a real mechanism, not a substring."""
    build = meal_build()
    backend = "\n".join(f.content for f in build.files if f.repo == "backend")
    assert "generated" in backend.lower()  # the trap is present
    rate = [f for f in scan_security(build) if f.id == "no-rate-limit"]
    assert len(rate) == 1 and rate[0].severity == "medium"
    assert not rate[0].gate_blocker  # advisory, never a blocker


def test_me_progress_is_not_an_unbounded_list():
    """GET /me/progress is a singleton (one progress object), not a list —
    it must not be flagged as unbounded."""
    from app.structure import list_endpoints_without_limit
    build = BuildInput(product_name="x", files=[
        BuildFile(repo="backend", path="main.py",
                  content="@app.get('/me/progress')\ndef get_me_progress():\n    return {}\n"),
    ], endpoints=[{"method": "GET", "path": "/me/progress"},
                  {"method": "GET", "path": "/entries"}])
    uncapped = list_endpoints_without_limit(build)
    assert "/me/progress" not in uncapped
    assert "/entries" in uncapped  # a real uncapped collection still flags
