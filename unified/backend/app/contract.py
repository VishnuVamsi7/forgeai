"""Shared API contract — derived from the Phase 1 PRD before any code.

Both devs generate from this contract. The Team Lead checks against it.
"""
import re

from .schemas import APIContract, APIEndpoint

_METHOD_RE = re.compile(r"^(GET|POST|PUT|PATCH|DELETE)\s+(\S+)", re.IGNORECASE)


def _clean_entity(raw: str) -> str:
    """Keep the FULL entity name. "Meal Plan" stays "Meal Plan" (Bug 5) —
    only the "A / B" alternative form is split ("Activity / Entry" ->
    "Activity"). Slugification happens in naming.py, never here."""
    name = raw.split("/")[0].strip()
    return re.sub(r"\s+", " ", name)


def _norm_path(path: str) -> str:
    return path.strip().rstrip(".,;:").strip()


def build_contract(prd: dict) -> APIContract:
    entities = list(prd.get("data_entities") or [])
    clean: list[str] = []
    for e in entities:
        name = _clean_entity(str(e))
        if name and name not in clean:
            clean.append(name)
    endpoints: list[APIEndpoint] = []
    seen: set[tuple[str, str]] = set()
    for line in prd.get("api_outline") or []:
        m = _METHOD_RE.match(line.strip())
        if not m:
            continue
        method, path = m.group(1).upper(), _norm_path(m.group(2))
        if method == "PATCH":
            method = "PUT"
        # PUT + PATCH on the same path is one endpoint (Bug 4: duplicate
        # exports). De-duplicate identical (method, path) pairs.
        if (method, path) in seen:
            continue
        seen.add((method, path))
        endpoints.append(APIEndpoint(method=method, path=path, summary=line.strip()))
    if not endpoints:
        endpoints = [
            APIEndpoint(method="GET", path="/me/progress", summary="GET /me/progress"),
            APIEndpoint(method="POST", path="/entries", summary="POST /entries"),
        ]
    return APIContract(entities=clean, endpoints=endpoints)
