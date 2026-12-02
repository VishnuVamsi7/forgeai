"""BE Dev — generates the FastAPI backend repo from the shared contract.

One router per ENTITY in data_entities. Non-entity routers (e.g. stats)
get aggregate handlers only — never an entity's CRUD code (bug fixed pre-audit).

Auth is real, not a comment (Claude Bug 1): auth.py defines
get_current_user (HTTPBearer — a missing token is rejected with 403),
every mutating route carries dependencies=[Depends(get_current_user)],
and main.py mounts every router with app.include_router (Bug 2).
Multi-word entities are slugified and Python keywords get a trailing
underscore (Bug 3): "Meal Plan" -> routers/meal_plan.py, class MealPlan;
"Class" -> routers/class_.py, class Class_.
"""
from .naming import pascal, plural_slug, singular_slug, slugify
from .schemas import APIContract, GeneratedFile

AUTH_PY = '''"""Shared auth dependency for the generated backend.

get_current_user requires a Bearer token on every mutating route
(HTTPBearer rejects a missing token with 403).

This is a scaffold: it accepts any non-empty Bearer token. A production
app must verify the JWT signature against its auth provider here.
"""
from fastapi import Depends
from fastapi.security import HTTPBearer

security = HTTPBearer(auto_error=True)


def get_current_user(credentials=Depends(security)):
    return credentials.credentials
'''


def _router_for_entity(entity: str) -> str:
    slug = slugify(entity)            # meal_plan, class_
    plural = plural_slug(slug)        # meal_plans, classes
    singular = singular_slug(plural)  # meal_plan, class_
    # URL paths use hyphens (the contract says /meal-plans); Python
    # identifiers use underscores. The prefix is the URL, not the slug.
    url_prefix = "/" + plural.replace("_", "-")
    lines = [f'"""Router for {entity} — CRUD, from the shared contract."""',
             "from fastapi import APIRouter, Depends",
             "from auth import get_current_user",
             "",
             f"router = APIRouter(prefix='{url_prefix}', tags=['{plural}'])",
             "",
             f"@router.get('/')",
             f"def list_{plural}(limit: int = 100):",
             "    limit = min(limit, 100)",
             "    return []",
             "",
             f"@router.post('/', dependencies=[Depends(get_current_user)])",
             f"def create_{singular}(body: dict):",
             "    return {**body, 'id': 1}",
             "",
             f"@router.get('/{{id}}')",
             f"def get_{singular}(id: int):",
             "    return {'id': id}",
             "",
             f"@router.put('/{{id}}', dependencies=[Depends(get_current_user)])",
             f"def update_{singular}(id: int, body: dict):",
             "    return {**body, 'id': id}",
             "",
             f"@router.delete('/{{id}}', dependencies=[Depends(get_current_user)])",
             f"def delete_{singular}(id: int):",
             "    return {'ok': True}",
             ""]
    return "\n".join(lines)


def _stats_router() -> str:
    # Aggregate endpoints only. No entity CRUD here.
    return ('"""Aggregate stats router — summaries only, no entity CRUD."""\n'
            "from fastapi import APIRouter\n"
            "\n"
            "router = APIRouter(prefix='/stats', tags=['stats'])\n"
            "\n"
            "@router.get('/summary')\n"
            "def summary():\n"
            "    return {'totals': {}}\n")


def generate_backend(prd: dict, contract: APIContract) -> list[GeneratedFile]:
    name = prd.get("product_name", "app").lower().replace(" ", "-")
    entities = contract.entities or ["Item"]
    modules = [slugify(e) for e in entities] + ["stats"]
    entity_slugs = {slugify(e) for e in entities}
    # Non-entity endpoints (auth, /me, ...) get a stub route in main.py so
    # the Team Lead can verify them against the contract. Entity endpoints
    # live in their own router; stats lives in routers/stats.py.
    stubs = []
    for ep in contract.endpoints:
        seg = ep.path.strip("/").split("/")[0].lower()
        # Path segments are plural ("meal-plans") while entity slugs are
        # singular ("meal_plan") — compare singular to singular.
        if singular_slug(slugify(seg)) in entity_slugs or seg == "stats":
            continue
        fn = contract.fn_name(ep)
        needs_auth = ep.method.upper() in ("POST", "PUT", "PATCH", "DELETE") \
            and not ep.path.startswith("/auth")
        deps = ", dependencies=[Depends(get_current_user)]" if needs_auth else ""
        stubs.append(f"@app.{ep.method.lower()}('{ep.path}'{deps})\n"
                     f"def {fn}_stub():\n    return {{}}\n")
    main_content = ("from fastapi import FastAPI, Depends\n"
                    "from auth import get_current_user\n"
                    "from routers import " + ", ".join(modules) + "\n\n"
                    "app = FastAPI(title='%s')\n\n" % prd.get("product_name", "App")
                    + "\n".join(f"app.include_router({m}.router)" for m in modules)
                    + "\n\n"
                    + "\n".join(stubs))
    files = [
        GeneratedFile(repo="backend", path="main.py", content=main_content),
        GeneratedFile(repo="backend", path="auth.py", content=AUTH_PY),
        GeneratedFile(repo="backend", path="models.py",
                      content="\n".join(
                          [f"class {pascal(slugify(e))}:\n    id: int"
                           for e in entities]) + "\n"),
        GeneratedFile(repo="backend", path="schemas.py",
                      content="\n".join(
                          [f"class {pascal(slugify(e))}Create:\n    pass"
                           for e in entities]) + "\n"),
        GeneratedFile(repo="backend", path="database.py",
                      content="DATABASE_URL = 'postgresql://localhost:5432/app'\n"),
        GeneratedFile(repo="backend", path="requirements.txt",
                      content="fastapi>=0.115\nuvicorn>=0.30\npydantic>=2.9\n"),
        GeneratedFile(repo="backend", path="routers/__init__.py", content=""),
    ]
    for e in entities:
        files.append(GeneratedFile(repo="backend", path=f"routers/{slugify(e)}.py",
                                   content=_router_for_entity(e)))
    files.append(GeneratedFile(repo="backend", path="routers/stats.py",
                               content=_stats_router()))
    return files
