"""Team Lead — contract check. Both repos are checked against the
shared contract, never against each other.

Passed only when: every contract endpoint has a matching backend route,
every router is mounted with app.include_router, every frontend api.ts
call targets a contract path, and every generated function name is a
valid JS/TS identifier.

Path normalisation (do not remove): a route path quoted in page copy can
carry a trailing full stop, and routers can split the prefix from the
route — normalise before matching, or the check false-fails.
"""
import re

from .schemas import APIContract, ContractCheck, ContractFinding, GeneratedFile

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
        from .naming import slugify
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
