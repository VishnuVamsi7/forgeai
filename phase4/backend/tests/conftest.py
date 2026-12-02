"""Shared fixtures for the ForgeAI Phase 4 gate regression suite.

The Phase 4 scaffold has no codegen of its own — it verifies builds
produced by Phase 3 / the unified backend. So the meal-planning build
here is assembled by a fixture generator that emits exactly what the
FIXED codegen emits (slugified entities, real auth Depends, mounted
routers, valid api.ts names, ${param} paths). The flawed StreakU-like
build is the pre-fix gate input: no auth, unbounded lists, CORS
wildcard, hardcoded secret, no router mounting.
"""
import importlib
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

MEAL_ENTITIES = ["User", "Recipe", "Meal Plan", "Grocery List", "Class"]

MEAL_ENDPOINTS = [
    {"method": "POST", "path": "/auth/signup"},
    {"method": "GET", "path": "/recipes"},
    {"method": "POST", "path": "/recipes"},
    {"method": "GET", "path": "/recipes/{id}"},
    {"method": "PUT", "path": "/recipes/{id}"},
    {"method": "DELETE", "path": "/recipes/{id}"},
    {"method": "GET", "path": "/meal-plans"},
    {"method": "POST", "path": "/meal-plans"},
    {"method": "GET", "path": "/grocery-lists"},
    {"method": "GET", "path": "/classes"},
    {"method": "GET", "path": "/classes/{classId}/students/{studentId}"},
    {"method": "GET", "path": "/stats/weekly"},
]


def _fn_name(method: str, path: str) -> str:
    """Mirror of unified APIContract.fn_name (same rules, same outputs)."""
    from app.naming import camel, is_non_resource, plural_slug, singular_slug
    method_map = {"GET": "get", "POST": "create", "PUT": "update",
                  "PATCH": "update", "DELETE": "delete"}
    prefix = method_map.get(method.upper(), "call")
    segments = [p for p in path.strip("/").split("/") if p]
    resources = [s for s in segments if not s.startswith("{")]
    has_param = any(s.startswith("{") for s in segments)
    if not resources:
        return prefix + "Item"

    def part(seg: str, plural: bool) -> str:
        if is_non_resource(seg):
            return camel(seg)
        slug = seg.replace("-", "_")
        return camel(plural_slug(slug) if plural else singular_slug(slug))

    if method.upper() == "GET" and not has_param:
        name = prefix + part(resources[0], plural=True)
        name += "".join(part(s, plural=False) for s in resources[1:])
        return name
    name = prefix + "".join(part(s, plural=False) for s in resources)
    if has_param:
        name += "ById"
    return name


def _router_for_entity(entity: str) -> str:
    from app.naming import pascal, plural_slug, singular_slug, slugify
    slug = slugify(entity)
    plural = plural_slug(slug)
    singular = singular_slug(plural)
    url_prefix = "/" + plural.replace("_", "-")
    lines = [f'"""Router for {entity} — CRUD, from the shared contract."""',
             "from fastapi import APIRouter, Depends",
             "from auth import get_current_user",
             "",
             f"router = APIRouter(prefix='{url_prefix}', tags=['{plural}'])",
             "",
             "@router.get('/')",
             f"def list_{plural}(limit: int = 100):",
             "    limit = min(limit, 100)",
             "    return []",
             "",
             "@router.post('/', dependencies=[Depends(get_current_user)])",
             f"def create_{singular}(body: dict):",
             "    return {**body, 'id': 1}",
             "",
             "@router.get('/{id}')",
             f"def get_{singular}(id: int):",
             "    return {'id': id}",
             "",
             "@router.put('/{id}', dependencies=[Depends(get_current_user)])",
             f"def update_{singular}(id: int, body: dict):",
             "    return {**body, 'id': id}",
             "",
             "@router.delete('/{id}', dependencies=[Depends(get_current_user)])",
             f"def delete_{singular}(id: int):",
             "    return {'ok': True}",
             ""]
    return "\n".join(lines)


def _stats_router() -> str:
    return ('"""Aggregate stats router — summaries only, no entity CRUD."""\n'
            "from fastapi import APIRouter\n"
            "\n"
            "router = APIRouter(prefix='/stats', tags=['stats'])\n"
            "\n"
            "@router.get('/summary')\n"
            "def summary():\n"
            "    return {'totals': {}}\n"
            "\n"
            "@router.get('/weekly')\n"
            "def weekly():\n"
            "    return {'week': []}\n")


def _api_ts(endpoints) -> str:
    lines = ['const BASE = "http://localhost:8000";', "",
             "async function req<T>(path: string, init?: RequestInit): Promise<T> {",
             "  const r = await fetch(`${BASE}${path}`, init);",
             "  return r.json() as Promise<T>;",
             "}", ""]
    emitted: set[str] = set()
    for ep in endpoints:
        fn = _fn_name(ep["method"], ep["path"])
        if fn in emitted:
            continue
        emitted.add(fn)
        params = re.findall(r"\{(\w+)\}", ep["path"])
        path = re.sub(r"\{(\w+)\}", r"${\1}", ep["path"])
        pargs = ", ".join(f"{p}: string" for p in params)
        if ep["method"] == "GET":
            lines.append(f"export const {fn} = ({pargs}) => req(`{path}`);")
        elif ep["method"] == "POST":
            args = f"{pargs}, body: unknown" if pargs else "body: unknown"
            lines.append(f"export const {fn} = ({args}) => "
                         f"req(`{path}`, {{ method: 'POST', body: JSON.stringify(body) }});")
        elif ep["method"] == "PUT":
            args = f"{pargs}, body: unknown" if pargs else "body: unknown"
            lines.append(f"export const {fn} = ({args}) => "
                         f"req(`{path}`, {{ method: 'PUT', body: JSON.stringify(body) }});")
        elif ep["method"] == "DELETE":
            lines.append(f"export const {fn} = ({pargs}) => "
                         f"req(`{path}`, {{ method: 'DELETE' }});")
    return "\n".join(lines) + "\n"


def meal_build():
    """A Meal Planner build exactly as the FIXED codegen emits it."""
    from app.naming import pascal, slugify
    from app.orchestrator import AUTH_PY
    from app.schemas import BuildFile, BuildInput
    modules = [slugify(e) for e in MEAL_ENTITIES] + ["stats"]
    main_content = ('"""Generated backend for Meal Planner."""\n'
                    "from fastapi import FastAPI, Depends\n"
                    "from auth import get_current_user\n"
                    "from routers import " + ", ".join(modules) + "\n\n"
                    "app = FastAPI(title='Meal Planner')\n\n"
                    + "\n".join(f"app.include_router({m}.router)" for m in modules)
                    + "\n\n"
                    "@app.post('/auth/signup')\n"
                    "def createAuthSignup_stub():\n"
                    "    return {}\n")
    files = [
        BuildFile(repo="backend", path="main.py", content=main_content),
        BuildFile(repo="backend", path="auth.py", content=AUTH_PY),
        BuildFile(repo="backend", path="models.py",
                  content="\n".join(
                      [f"class {pascal(slugify(e))}:\n    id: int"
                       for e in MEAL_ENTITIES]) + "\n"),
        BuildFile(repo="backend", path="schemas.py",
                  content="\n".join(
                      [f"class {pascal(slugify(e))}Create:\n    pass"
                       for e in MEAL_ENTITIES]) + "\n"),
        BuildFile(repo="backend", path="database.py",
                  content="DATABASE_URL = 'postgresql://localhost:5432/app'\n"),
        BuildFile(repo="backend", path="requirements.txt",
                  content="fastapi>=0.115\nuvicorn>=0.30\npydantic>=2.9\n"),
        BuildFile(repo="backend", path="routers/__init__.py", content=""),
        BuildFile(repo="backend", path="routers/stats.py", content=_stats_router()),
        BuildFile(repo="frontend", path="src/lib/api.ts",
                  content=_api_ts(MEAL_ENDPOINTS)),
    ]
    for e in MEAL_ENTITIES:
        files.append(BuildFile(repo="backend", path=f"routers/{slugify(e)}.py",
                               content=_router_for_entity(e)))
    return BuildInput(product_name="Meal Planner", files=files,
                      endpoints=[dict(ep) for ep in MEAL_ENDPOINTS])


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
def booted_meal(tmp_path):
    return boot_backend(tmp_path, [f for f in meal_build().files
                                  if f.repo == "backend"])
