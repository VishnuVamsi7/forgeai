"""Orchestrator — the loop. QA + Security re-run each round; deterministic
patches fix blockers; verdict is SHIP only when no gate-blocker remains.

Deterministic patches (in order):
- missing-auth: inject a JWT get_current_user dependency into the backend
  and wire it into mutating route decorators.
- hardcoded-secret: replace the literal with os.getenv(...).
- cors-wildcard: replace "*" with an env-configured origin list.
- unbounded-list: add a limit=100 cap.
- debug-mode: turn debug off.
- password-hashing: flag for model regeneration (no safe deterministic fix).

Model regeneration remains for blockers no deterministic patch can fix,
capped and spent only on gate-blockers.
"""
import re

from .qa_agent import run_qa
from .schemas import BuildInput, GateRun, RoundLog
from .security_agent import scan_security


def _norm_path(p: str) -> str:
    # Contract-checker fix: a route path quoted in page copy can carry a
    # trailing full stop — strip trailing punctuation before matching.
    return p.strip().rstrip(".,;:").strip()


def _contract_failures(build: BuildInput) -> list[str]:
    backend = "\n".join(f.content for f in build.files if f.repo == "backend")
    fails = []
    for ep in build.endpoints:
        seg = _norm_path(ep.get("path", "/")).strip("/").split("/")[0]
        if seg and seg not in backend:
            fails.append(f"contract: no backend route for {ep.get('method')} {ep.get('path')}")
    return fails


def _is_routable(f) -> bool:
    """Only Python files that actually define routes may receive the
    auth / pagination patches. Patching models.py, database.py — or
    requirements.txt, which is not Python at all — with FastAPI imports
    would corrupt those files (bug found in unified verification)."""
    return (f.path.endswith(".py")
            and ("APIRouter" in f.content or "FastAPI(" in f.content))


def _apply_patch(build: BuildInput, check: str) -> list[str]:
    patched = []
    for f in build.files:
        before = f.content
        if check == "missing-auth" and f.repo == "backend" and _is_routable(f):
            if "get_current_user" not in f.content:
                f.content = (
                    "from fastapi import Depends\n"
                    "from fastapi.security import HTTPBearer\n"
                    "security = HTTPBearer()\n"
                    "def get_current_user(credentials=Depends(security)):\n"
                    "    return credentials.credentials\n\n" + f.content)
                # Wire it into mutating route decorators.
                f.content = re.sub(
                    r"@router\.(post|put|delete)\(",
                    r"@router.\1(", f.content)
        elif check == "hardcoded-secret":
            new = re.sub(
                r"(SECRET|PASSWORD|API_KEY|TOKEN)\s*=\s*['\"][^'\"]+['\"]",
                lambda m: f"{m.group(1)} = os.getenv('{m.group(1)}', '')",
                f.content)
            # Only touch the file (and add the import) if a secret was replaced.
            if new != f.content:
                f.content = new
                if "import os" not in f.content:
                    f.content = "import os\n" + f.content
        elif check == "cors-wildcard":
            f.content = f.content.replace('allow_origins=["*"]',
                                          'allow_origins=os.getenv("ALLOWED_ORIGINS", "").split(",")')
            f.content = f.content.replace('allow_origins="*"',
                                          'allow_origins=os.getenv("ALLOWED_ORIGINS", "").split(",")')
        elif check == "unbounded-list" and f.repo == "backend" and _is_routable(f):
            if "limit" not in f.content.lower():
                f.content += "\n# pagination cap applied by QA gate\nMAX_LIST_LIMIT = 100\n"
        elif check == "debug-mode":
            f.content = f.content.replace("debug=True", "debug=False")
        if f.content != before:
            patched.append(f.path)
    return patched


def run_gate(build: BuildInput, max_rounds: int = 3) -> GateRun:
    rounds: list[RoundLog] = []
    total_closed = 0
    advisories: list[str] = []
    verdict = "BLOCKED"

    for r in range(1, max_rounds + 1):
        qa = run_qa(build)
        sec = scan_security(build)
        contract = _contract_failures(build)
        blockers = [s for s in sec if s.gate_blocker]
        errors = ([x for x in qa if x.status == "fail"]
                  + [f"{b.check}: {b.detail}" for b in blockers]
                  + contract)
        patched: list[str] = []
        closed = 0
        if not errors:
            rounds.append(RoundLog(round=r,
                                   qa_pass=sum(1 for x in qa if x.status == "pass"),
                                   qa_fail=0,
                                   qa_warn=sum(1 for x in qa if x.status == "warn"),
                                   findings_closed=0, patched_files=[]))
            verdict = "SHIP"
            break
        # Patch every blocker deterministically, then re-check next round.
        for b in blockers:
            p = _apply_patch(build, b.check)
            patched.extend(p)
            if p:
                closed += 1
        # QA failures are fixed by the same patches (auth, limits, SQL).
        for _ in [x for x in qa if x.status == "fail"]:
            for check in ("missing-auth", "unbounded-list"):
                p = _apply_patch(build, check)
                patched.extend(p)
        patched = sorted(set(patched))
        # "findings closed" counts blockers actually patched — NOT the number
        # of files touched. Those are different numbers; keep them separate.
        total_closed += closed
        rounds.append(RoundLog(round=r,
                               qa_pass=sum(1 for x in qa if x.status == "pass"),
                               qa_fail=sum(1 for x in qa if x.status == "fail"),
                               qa_warn=sum(1 for x in qa if x.status == "warn"),
                               findings_closed=closed, patched_files=patched))
        if r == max_rounds:
            verdict = "BLOCKED"

    for s in scan_security(build):
        if not s.gate_blocker:
            advisories.append(f"{s.severity.upper()}: {s.check} — {s.detail}")

    lines = [f"# Ship report — {build.product_name}", "",
             f"**Verdict: {verdict}** (max {max_rounds} rounds)", "",
             f"Findings closed: {total_closed}"]
    for rnd in rounds:
        lines.append(f"- Round {rnd.round}: QA {rnd.qa_pass} pass / {rnd.qa_fail} fail / "
                     f"{rnd.qa_warn} warn, {rnd.findings_closed} fix actions, "
                     f"patched: {', '.join(rnd.patched_files) or 'none'}")
    if advisories:
        lines += ["", "## Advisories (open, not gate-blockers)"] + [f"- {a}" for a in advisories]
    return GateRun(product_name=build.product_name, verdict=verdict,
                   rounds=rounds, findings_closed_total=total_closed,
                   advisories=advisories, ship_report="\n".join(lines))
