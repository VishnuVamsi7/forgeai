"""Security & Scale Officer — static scans over the build's files.

Auth and list-cap checks are STRUCTURAL (see structure.py): a mutating
route passes only when its own decorator carries
dependencies=[Depends(get_current_user)], and a list endpoint passes
only when its handler takes a limit parameter. The old substring checks
passed code that was demonstrably unauthenticated.
"""
import re

from .schemas import BuildInput, SecurityFinding
from .structure import (
    list_endpoints_without_limit,
    mutating_routes_without_auth,
    unmounted_routers,
)

_SECRET_RE = re.compile(
    r"(SECRET|PASSWORD|API_KEY|TOKEN)\s*=\s*['\"][^'\"]{4,}['\"]", re.IGNORECASE)


def scan_security(build: BuildInput) -> list[SecurityFinding]:
    findings: list[SecurityFinding] = []
    for f in build.files:
        text, path = f.content, f.path
        # Hardcoded secret (skip lines that already read from env).
        for line in text.splitlines():
            if _SECRET_RE.search(line) and "getenv" not in line and "os.environ" not in line:
                findings.append(SecurityFinding(
                    id="hardcoded-secret", severity="high",
                    check="hardcoded-secret", file=path,
                    detail=f"Hardcoded secret in {path}: {line.strip()[:80]}"))
                break
        # CORS wildcard means allow_origins="*" — allow_methods/headers "*"
        # are normal and must NOT trip this check.
        if re.search(r"allow_origins\s*=\s*(\[?\s*['\"]\*['\"])", text):
            findings.append(SecurityFinding(
                id="cors-wildcard", severity="medium", check="cors-wildcard",
                file=path, detail="CORS allows all origins (*)"))
        if "debug=True" in text or "debug = True" in text:
            findings.append(SecurityFinding(
                id="debug-mode", severity="medium", check="debug-mode",
                file=path, detail="Debug mode enabled"))
        if "password" in text.lower() and "hash" not in text.lower() \
                and "hashed" not in text.lower():
            findings.append(SecurityFinding(
                id="password-hashing", severity="high", check="password-hashing",
                file=path, detail="Password handling without hashing seen"))
    # Structural auth: one finding per mutating route without the dependency.
    for path, method, route in mutating_routes_without_auth(build.files):
        findings.append(SecurityFinding(
            id="missing-auth", severity="high", check="missing-auth",
            file=path, detail=f"{method} {route} has no Depends(get_current_user)"))
    # Structural list cap: one finding per uncapped list endpoint.
    for path in list_endpoints_without_limit(build):
        findings.append(SecurityFinding(
            id="unbounded-list", severity="medium", check="unbounded-list",
            file="backend", detail=f"List endpoint {path} has no limit/pagination"))
    # Unmounted routers: generated but never reachable (Bug 2).
    for mod in unmounted_routers(build.files):
        findings.append(SecurityFinding(
            id="missing-mount", severity="high", check="missing-mount",
            file="backend/main.py",
            detail=f"Router {mod} is generated but never mounted "
                   f"(no app.include_router in main.py)"))
    backend = "\n".join(f.content for f in build.files if f.repo == "backend")
    # Rate limiting: medium ADVISORY, not a gate-blocker — a correct limiter
    # depends on the deployment and cannot be verified from code alone.
    # Look for a real mechanism (slowapi / rate_limit / throttle), NOT
    # the substring "rate": the word "generated" contains "rate", and
    # the old check silently passed every generated backend.
    if not re.search(r"slowapi|rate.?limit|throttl", backend, re.IGNORECASE):
        findings.append(SecurityFinding(
            id="no-rate-limit", severity="medium", check="no-rate-limit",
            file="backend", detail="No rate limiting configured",
            gate_blocker=False))
    return findings
