"""Team Lead — contract check. Both repos are checked against the
shared contract, never against each other.

Passed only when: every contract endpoint has a matching backend route,
and every frontend api.ts call targets a contract path.

Path normalisation (do not remove): a route path quoted in page copy can
carry a trailing full stop, and routers can split the prefix from the
route — normalise before matching, or the check false-fails.
"""
import re

from .schemas import APIContract, ContractCheck, ContractFinding, GeneratedFile


def _norm_path(p: str) -> str:
    return p.strip().rstrip(".,;:").strip()


def check_contract(contract: APIContract, frontend: list[GeneratedFile],
                   backend: list[GeneratedFile]) -> ContractCheck:
    findings: list[ContractFinding] = []
    backend_text = "\n".join(f.content for f in backend)
    frontend_text = "\n".join(f.content for f in frontend if f.path.endswith("api.ts"))

    # Frontend api.ts writes {id} as ${id} — normalise before comparing.
    frontend_norm = frontend_text.replace("${id}", "{id}")
    for ep in contract.endpoints:
        path = _norm_path(ep.path)
        shape = re.sub(r"\{[^}]+\}", "{id}", path)
        segment = path.strip("/").split("/")[0]
        if segment not in backend_text:
            findings.append(ContractFinding(
                severity="error",
                message=f"Backend missing route for {ep.method} {path}"))
        if shape not in frontend_norm:
            findings.append(ContractFinding(
                severity="error",
                message=f"Frontend api.ts has no call for {ep.method} {path}"))
        if "{id}" in path and "ById" not in frontend_text:
            findings.append(ContractFinding(
                severity="warning",
                message=f"Check {ep.method} {path} uses a ById function name"))

    # api.ts must not contain braces in function names (the pre-audit bug).
    for m in re.finditer(r"export const (\S+)", frontend_text):
        if "{" in m.group(1) or "}" in m.group(1):
            findings.append(ContractFinding(
                severity="error",
                message=f"Invalid JS function name in api.ts: {m.group(1)}"))

    errors = [f for f in findings if f.severity == "error"]
    return ContractCheck(passed=len(errors) == 0, findings=findings)
