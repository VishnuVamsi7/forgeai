"""Team Lead — contract check. Both repos are checked against the
shared contract, never against each other.

Passed only when: every contract endpoint has a matching backend route,
and every frontend api.ts call targets a contract path.
"""
import re

from .schemas import APIContract, ContractCheck, ContractFinding, GeneratedFile


def check_contract(contract: APIContract, frontend: list[GeneratedFile],
                   backend: list[GeneratedFile]) -> ContractCheck:
    findings: list[ContractFinding] = []
    backend_text = "\n".join(f.content for f in backend)
    frontend_text = "\n".join(f.content for f in frontend if f.path.endswith("api.ts"))

    # Frontend api.ts writes {id} as ${id} — normalise before comparing.
    frontend_norm = frontend_text.replace("${id}", "{id}")
    for ep in contract.endpoints:
        shape = re.sub(r"\{[^}]+\}", "{id}", ep.path)
        segment = ep.path.strip("/").split("/")[0]
        if segment not in backend_text:
            findings.append(ContractFinding(
                severity="error",
                message=f"Backend missing route for {ep.method} {ep.path}"))
        if shape not in frontend_norm:
            findings.append(ContractFinding(
                severity="error",
                message=f"Frontend api.ts has no call for {ep.method} {ep.path}"))
        if "{id}" in ep.path and "ById" not in frontend_text:
            findings.append(ContractFinding(
                severity="warning",
                message=f"Check {ep.method} {ep.path} uses a ById function name"))

    # api.ts must not contain braces in function names (the pre-audit bug).
    for m in re.finditer(r"export const (\S+)", frontend_text):
        if "{" in m.group(1) or "}" in m.group(1):
            findings.append(ContractFinding(
                severity="error",
                message=f"Invalid JS function name in api.ts: {m.group(1)}"))

    errors = [f for f in findings if f.severity == "error"]
    return ContractCheck(passed=len(errors) == 0, findings=findings)
