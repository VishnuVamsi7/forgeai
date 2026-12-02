"""Shared API contract — derived from the Phase 1 PRD before any code.

Both devs generate from this contract. The Team Lead checks against it.
"""
import re

from .schemas import APIContract, APIEndpoint

_METHOD_RE = re.compile(r"^(GET|POST|PUT|PATCH|DELETE)\s+(\S+)", re.IGNORECASE)


def build_contract(prd: dict) -> APIContract:
    entities = list(prd.get("data_entities") or [])
    # data_entities may be prose ("User", "Activity / Entry"); normalise to names.
    clean: list[str] = []
    for e in entities:
        name = e.split("/")[0].strip().split()[0]
        if name and name not in clean:
            clean.append(name)
    endpoints: list[APIEndpoint] = []
    for line in prd.get("api_outline") or []:
        m = _METHOD_RE.match(line.strip())
        if not m:
            continue
        method, path = m.group(1).upper(), m.group(2)
        if method == "PATCH":
            method = "PUT"
        endpoints.append(APIEndpoint(method=method, path=path, summary=line.strip()))
    if not endpoints:
        endpoints = [
            APIEndpoint(method="GET", path="/me/progress", summary="GET /me/progress"),
            APIEndpoint(method="POST", path="/entries", summary="POST /entries"),
        ]
    return APIContract(entities=clean, endpoints=endpoints)
