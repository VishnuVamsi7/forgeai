"""BE Dev — generates the FastAPI backend repo from the shared contract.

One router per ENTITY in data_entities. Non-entity routers (e.g. stats)
get aggregate handlers only — never an entity's CRUD code (bug fixed pre-audit).
"""
from .schemas import APIContract, GeneratedFile


def _router_for_entity(entity: str, endpoints: list) -> str:
    slug = entity.lower()
    lines = [f'"""Router for {entity} — CRUD, from the shared contract."""',
             "from fastapi import APIRouter",
             "",
             f"router = APIRouter(prefix='/{slug}', tags=['{slug}'])",
             "",
             f"@router.get('/')\ndef list_{slug}():",
             f"    return []",
             "",
             f"@router.post('/')\ndef create_{slug}(body: dict):",
             f"    return {{**body, 'id': 1}}",
             "",
             f"@router.get('/{{id}}')\ndef get_{slug}(id: int):",
             f"    return {{'id': id}}",
             "",
             f"@router.put('/{{id}}')\ndef update_{slug}(id: int, body: dict):",
             f"    return {{**body, 'id': id}}",
             "",
             f"@router.delete('/{{id}}')\ndef delete_{slug}(id: int):",
             f"    return {{'ok': True}}",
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
    entity_slugs = {e.lower() for e in entities}
    # Non-entity endpoints (auth, /me, ...) get a stub route in main.py so
    # the Team Lead can verify them against the contract. Entity endpoints
    # live in their own router; stats lives in routers/stats.py.
    stubs = []
    for ep in contract.endpoints:
        seg = ep.path.strip("/").split("/")[0].lower()
        if seg in entity_slugs or seg == "stats":
            continue
        fn = contract.fn_name(ep)
        stubs.append(f"@app.{ep.method.lower()}('{ep.path}')\n"
                     f"def {fn}_stub():\n    return {{}}\n")
    main_content = ("from fastapi import FastAPI\n"
                    "from routers import " + ", ".join(
                        [e.lower() for e in entities] + ["stats"]) + "\n\n"
                    "app = FastAPI(title='%s')\n\n" % prd.get("product_name", "App")
                    + "\n".join(stubs))
    files = [
        GeneratedFile(repo="backend", path="main.py", content=main_content),
        GeneratedFile(repo="backend", path="models.py",
                      content="\n".join(
                          [f"class {e}:\n    id: int" for e in entities]) + "\n"),
        GeneratedFile(repo="backend", path="schemas.py",
                      content="\n".join(
                          [f"class {e}Create:\n    pass" for e in entities]) + "\n"),
        GeneratedFile(repo="backend", path="database.py",
                      content="DATABASE_URL = 'postgresql://localhost:5432/app'\n"),
        GeneratedFile(repo="backend", path="requirements.txt",
                      content="fastapi>=0.115\nuvicorn>=0.30\npydantic>=2.9\n"),
        GeneratedFile(repo="backend", path="routers/__init__.py", content=""),
    ]
    for e in entities:
        files.append(GeneratedFile(repo="backend", path=f"routers/{e.lower()}.py",
                                   content=_router_for_entity(e, contract.endpoints)))
    files.append(GeneratedFile(repo="backend", path="routers/stats.py",
                               content=_stats_router()))
    return files
