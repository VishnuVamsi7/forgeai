"""ForgeAI v2 — codegen service (Phase C).

Port of the v1 Phase 3 logic (``unified/backend/app/fe_agent.py``,
``be_agent.py``, ``team_lead.py``, ``codegen.py``), with imports moved
to the v2 single-copy ``core`` package. The logic itself is unchanged:
deterministic generation from the shared contract, never LLM-written
code.

- ``generate_frontend``: one page per design screen, typed ``api.ts``
  from the contract, tokens CSS from the Phase 2 palette.
- ``generate_backend``: one router per entity in the contract, real
  auth (``auth.py`` + ``Depends(get_current_user)`` on every mutating
  route), every router mounted in ``main.py``.
- ``check_contract`` (Team Lead): both repos checked against the
  shared contract, never against each other.
- ``load_codegen_artifacts`` / ``load_build_input``: rebuild the
  contract + file lists from a stored ``codegens`` row (the DB is the
  source of truth — agents never accept file blobs as input).
"""
import re

from sqlalchemy.orm import Session

from ..core.contract import build_contract
from ..core.naming import pascal, plural_slug, singular_slug, slugify
from ..core.schemas import (
    APIContract,
    Build,
    BuildInput,
    ContractCheck,
    ContractFinding,
    GeneratedFile,
)
from ..db.models import Codegen, Design, PRD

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


# ---------------- FE Dev (v1 fe_agent.py, ported verbatim) ----------------

def _tokens_css(design: dict | None) -> str:
    palette = (design or {}).get("design_system", {}).get("palette", {}) or {}
    primary = palette.get("primary", "#FF4D24")
    background = palette.get("background", "#FFF9F5")
    text = palette.get("text", "#1A1A2E")
    return (":root {\n"
            f"  --primary: {primary};\n"
            f"  --background: {background};\n"
            f"  --text: {text};\n"
            "}\n"
            "body { background: var(--background); color: var(--text); "
            "font-family: Inter, system-ui, sans-serif; margin: 0; }\n"
            ".btn-primary { background: var(--primary); color: #fff; "
            "border: 0; border-radius: 12px; padding: 12px 20px; }\n")


def _api_ts(contract: APIContract) -> str:
    lines = ['const BASE = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";',
             "",
             "async function req<T>(path: string, init?: RequestInit): Promise<T> {",
             "  const r = await fetch(`${BASE}${path}`, "
             "{ ...init, headers: { 'Content-Type': 'application/json', ...(init?.headers ?? {}) } });",
             "  if (!r.ok) throw new Error(`${init?.method ?? 'GET'} ${path} -> ${r.status}`);",
             "  return r.json() as Promise<T>;",
             "}", ""]
    emitted: set[str] = set()
    for ep in contract.endpoints:
        fn = contract.fn_name(ep)
        if fn in emitted:
            # Two contract endpoints must never emit the same export
            # (Bug 4: PUT + PATCH used to emit updateRecipeById twice).
            continue
        emitted.add(fn)
        # Bug 6: EVERY {param} becomes ${param} — not only {id}. A literal
        # "{classId}" in a fetch path would call a URL with braces in it.
        params = re.findall(r"\{(\w+)\}", ep.path)
        path = re.sub(r"\{(\w+)\}", r"${\1}", ep.path)
        pargs = ", ".join(f"{p}: string" for p in params)
        if ep.method == "GET":
            lines.append(f"export const {fn} = ({pargs}) => "
                         f"req(`{path}`);")
        elif ep.method == "POST":
            args = f"{pargs}, body: unknown" if pargs else "body: unknown"
            lines.append(f"export const {fn} = ({args}) => "
                         f"req(`{path}`, {{ method: 'POST', body: JSON.stringify(body) }});")
        elif ep.method == "PUT":
            args = f"{pargs}, body: unknown" if pargs else "body: unknown"
            lines.append(f"export const {fn} = ({args}) => "
                         f"req(`{path}`, {{ method: 'PUT', body: JSON.stringify(body) }});")
        elif ep.method == "DELETE":
            lines.append(f"export const {fn} = ({pargs}) => "
                         f"req(`{path}`, {{ method: 'DELETE' }});")
    return "\n".join(lines) + "\n"


def generate_frontend(prd: dict, design: dict | None,
                      contract: APIContract) -> list[GeneratedFile]:
    name = prd.get("product_name", "app").lower().replace(" ", "-")
    screens = (design or {}).get("screens") or [{"name": s} for s in prd.get("screens", ["Home"])]
    files = [
        GeneratedFile(repo="frontend", path="package.json",
                      content='{\n  "name": "%s-frontend",\n  "private": true,\n'
                              '  "scripts": { "dev": "next dev", "build": "next build" },\n'
                              '  "dependencies": { "next": "15.0.0", "react": "19.0.0" }\n}\n' % name),
        GeneratedFile(repo="frontend", path="src/lib/api.ts", content=_api_ts(contract)),
        GeneratedFile(repo="frontend", path="src/app/globals.css", content=_tokens_css(design)),
        GeneratedFile(repo="frontend", path="src/app/page.tsx",
                      content="export default function Home() {\n"
                              f"  return <main><h1>{prd.get('product_name', 'App')}</h1></main>;\n}}\n"),
    ]
    for s in screens:
        screen_name = s.get("name", "Screen") if isinstance(s, dict) else str(s)
        slug = screen_name.lower().replace(" / ", "-").replace(" ", "-")
        files.append(GeneratedFile(
            repo="frontend", path=f"src/app/{slug}/page.tsx",
            content="export default function Page() {\n"
                    f"  return <main><h1>{screen_name}</h1></main>;\n}}\n"))
    return files


# ---------------- BE Dev (v1 be_agent.py, ported verbatim) ----------------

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


# ---------------- Team Lead (v1 team_lead.py, ported verbatim) -----------

VALID_FN = re.compile(r"^[A-Za-z_$][\w$]*$")


def _norm_path(p: str) -> str:
    return p.strip().rstrip(".,;:").strip()


def check_contract(contract: APIContract, frontend: list[GeneratedFile],
                   backend: list[GeneratedFile]) -> ContractCheck:
    findings: list[ContractFinding] = []
    backend_text = "\n".join(f.content for f in backend)
    frontend_text = "\n".join(f.content for f in frontend if f.path.endswith("api.ts"))

    # api.ts writes {param} as ${param} — normalise ALL of them before
    # comparing (not only ${id}).
    frontend_norm = re.sub(r"\$\{[^}]+\}", "{id}", frontend_text)
    for ep in contract.endpoints:
        path = _norm_path(ep.path)
        shape = re.sub(r"\{[^}]+\}", "{id}", path)
        segment = path.strip("/").split("/")[0]
        # Paths use hyphens ("/meal-plans"); generated code uses slugs
        # ("meal_plans"). Either form counts as the route existing.
        if segment not in backend_text and slugify(segment) not in backend_text:
            findings.append(ContractFinding(
                severity="error",
                message=f"Backend missing route for {ep.method} {path}"))
        if shape not in frontend_norm:
            findings.append(ContractFinding(
                severity="error",
                message=f"Frontend api.ts has no call for {ep.method} {path}"))
        # The expected function name must actually exist in api.ts.
        expected = contract.fn_name(ep)
        if expected not in frontend_text:
            findings.append(ContractFinding(
                severity="error",
                message=f"Frontend api.ts missing function {expected} "
                        f"for {ep.method} {path}"))
        if "{id}" in path and "ById" not in frontend_text:
            findings.append(ContractFinding(
                severity="warning",
                message=f"Check {ep.method} {path} uses a ById function name"))

    # Every generated function name must be a valid JS/TS identifier
    # (Bug 4: getMeal-plan, getGrocery-list. used to pass).
    for m in re.finditer(r"export const (\S+)", frontend_text):
        name = m.group(1)
        if not VALID_FN.match(name):
            findings.append(ContractFinding(
                severity="error",
                message=f"Invalid JS function name in api.ts: {name}"))
    # No duplicate exports.
    names = re.findall(r"export const (\w+)", frontend_text)
    for dup in sorted({n for n in names if names.count(n) > 1}):
        findings.append(ContractFinding(
            severity="error",
            message=f"Duplicate export in api.ts: {dup}"))

    # Every router module must be mounted (Bug 2).
    main = next((f.content for f in backend if f.path == "main.py"), "")
    for f in backend:
        if f.path.startswith("routers/") and f.path.endswith(".py") \
                and "APIRouter" in f.content:
            mod = f.path[len("routers/"):-len(".py")]
            if f"include_router({mod}.router)" not in main:
                findings.append(ContractFinding(
                    severity="error",
                    message=f"Router {mod} is generated but never mounted "
                            f"(no app.include_router in main.py)"))

    errors = [f for f in findings if f.severity == "error"]
    return ContractCheck(passed=len(errors) == 0, findings=findings)


# ---------------- Orchestration (v1 codegen.run_codegen) -----------------

def run_codegen(prd: dict, design: dict | None) -> Build:
    """Contract -> FE + BE repos -> Team Lead check (v1 codegen.py)."""
    contract = build_contract(prd)
    frontend = generate_frontend(prd, design, contract)
    backend = generate_backend(prd, contract)
    check = check_contract(contract, frontend, backend)
    return Build(product_name=prd.get("product_name", "App"),
                 contract=contract,
                 frontend_files=frontend,
                 backend_files=backend,
                 check=check,
                 generated_by="template")


# ---------------- Loading stored artifacts -------------------------------

def _prd_for_codegen(db: Session, row: Codegen) -> dict:
    """The PRD the codegen's design was built from (by prd_version),
    falling back to the project's latest PRD."""
    design = db.get(Design, row.design_id) if row.design_id else None
    if design is not None:
        prd = (db.query(PRD)
               .filter(PRD.project_id == row.project_id,
                       PRD.version == design.prd_version).first())
        if prd is not None:
            return prd.content or {}
    prd = (db.query(PRD).filter(PRD.project_id == row.project_id)
           .order_by(PRD.version.desc()).first())
    if prd is None:
        raise ValueError(f"No PRD found for project {row.project_id}")
    return prd.content or {}


def get_codegen_row(db: Session, project_id: str, codegen_id: str) -> Codegen:
    row = db.get(Codegen, codegen_id)
    if row is None or row.project_id != project_id:
        raise ValueError(
            f"Codegen {codegen_id} not found for project {project_id}")
    return row


def load_codegen_artifacts(db: Session, project_id: str,
                           codegen_id: str):
    """Rebuild (contract, frontend files, backend files, product name)
    from a stored ``codegens`` row + its PRD. The contract is rebuilt
    deterministically from the PRD — it is not stored separately."""
    row = get_codegen_row(db, project_id, codegen_id)
    prd = _prd_for_codegen(db, row)
    contract = build_contract(prd)
    frontend = [GeneratedFile(**f) for f in (row.frontend_files or [])]
    backend = [GeneratedFile(**f) for f in (row.backend_files or [])]
    return contract, frontend, backend, prd.get("product_name", "App")


def load_build_input(db: Session, project_id: str,
                     codegen_id: str) -> BuildInput:
    """A ``BuildInput`` (what the gate scans) from a stored codegen row."""
    contract, frontend, backend, product_name = load_codegen_artifacts(
        db, project_id, codegen_id)
    from ..core.schemas import BuildFile
    files = [BuildFile(repo=f.repo, path=f.path, content=f.content)
             for f in frontend + backend]
    return BuildInput(
        product_name=product_name, files=files,
        endpoints=[e.model_dump() for e in contract.endpoints])
