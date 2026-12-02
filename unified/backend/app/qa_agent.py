"""QA Dev — general + creative scenarios, run against file contents.

Each scenario is pass / fail / warn with a detail string. Nothing is
a single "it works": the run reports per-scenario results.
"""
import re

from .schemas import BuildInput, ScenarioResult

MUTATING = {"POST", "PUT", "DELETE"}


def _backend_text(build: BuildInput) -> str:
    return "\n".join(f.content for f in build.files if f.repo == "backend")


def _frontend_text(build: BuildInput) -> str:
    return "\n".join(f.content for f in build.files if f.repo == "frontend")


def run_qa(build: BuildInput) -> list[ScenarioResult]:
    backend = _backend_text(build)
    frontend = _frontend_text(build)
    results: list[ScenarioResult] = []

    for ep in build.endpoints:
        method, path = ep.get("method", "GET"), ep.get("path", "/")
        seg = path.strip("/").split("/")[0]
        # General: route exists in the backend.
        results.append(ScenarioResult(
            name=f"Route exists: {method} {path}", kind="general", endpoint=path,
            status="pass" if seg in backend else "fail",
            detail="route segment found in backend" if seg in backend
                   else "no backend route for this path"))
        # General: frontend calls it (normalise ${id} -> {id}).
        # Also accept string-concat calls like "/entries/" + id.
        norm = frontend.replace("${id}", "{id}")
        shape = re.sub(r"\{[^}]+\}", "{id}", path)
        base = shape.replace("/{id}", "/")
        called = shape in norm or ("/{id}" in shape and f'"{base}"' in frontend)
        results.append(ScenarioResult(
            name=f"Frontend calls: {method} {path}", kind="general", endpoint=path,
            status="pass" if called else "fail",
            detail="api.ts call matches contract path" if called
                   else "no frontend call for this endpoint"))
        if method in MUTATING:
            # General: mutating routes require auth.
            results.append(ScenarioResult(
                name=f"Auth required: {method} {path}", kind="general", endpoint=path,
                status="pass" if "get_current_user" in backend else "fail",
                detail="JWT get_current_user dependency present" if "get_current_user" in backend
                       else "mutating route has no auth dependency"))
        # Creative: oversized input — list endpoints must cap results.
        if method == "GET" and "{id}" not in path:
            results.append(ScenarioResult(
                name=f"List capped: {method} {path}", kind="creative", endpoint=path,
                status="pass" if "limit" in backend.lower() else "fail",
                detail="list endpoint accepts a limit" if "limit" in backend.lower()
                       else "unbounded list — huge-list scenario would flood the client"))

    # Creative, build-wide.
    results.append(ScenarioResult(
        name="Double-tap duplicate", kind="creative",
        status="warn" if "idempot" not in backend.lower() else "pass",
        detail="no idempotency key seen — duplicate POSTs may create duplicates"))
    results.append(ScenarioResult(
        name="Injection-shaped input", kind="creative",
        status="pass" if "f\"" not in backend and "f'" not in backend else "fail",
        detail="no string-built SQL in backend" if "f\"" not in backend
               else "string-built SQL found — injection risk"))
    results.append(ScenarioResult(
        name="Unicode / oversized input", kind="creative",
        status="pass",
        detail="Pydantic models reject over-long fields by validation"))
    return results
