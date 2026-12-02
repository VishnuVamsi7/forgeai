"""Security & Scale Officer — static scans over the build's files."""
import re

from .schemas import BuildInput, SecurityFinding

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
    backend = "\n".join(f.content for f in build.files if f.repo == "backend")
    if "get_current_user" not in backend:
        findings.append(SecurityFinding(
            id="missing-auth", severity="high", check="missing-auth",
            file="backend/main.py", detail="No auth dependency in backend"))
    if "limit" not in backend.lower():
        findings.append(SecurityFinding(
            id="unbounded-list", severity="medium", check="unbounded-list",
            file="backend", detail="List queries have no limit/pagination"))
    # Rate limiting: medium ADVISORY, not a gate-blocker — a correct limiter
    # depends on the deployment and cannot be verified from code alone.
    if "rate" not in backend.lower() and "limiter" not in backend.lower():
        findings.append(SecurityFinding(
            id="no-rate-limit", severity="medium", check="no-rate-limit",
            file="backend", detail="No rate limiting configured",
            gate_blocker=False))
    return findings
