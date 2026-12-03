"""ForgeAI daily free-tier budget — Groq free tier, 200k tokens/day.

The factory stays $0 by capping model usage, not by hoping nobody
finds it. Only the PM Agent (PRD) and the UI Designer (design system +
one call per screen) call an LLM; codegen and the gate are deterministic
and never touch this module.

Rules
- Global cap: DAILY_TOKEN_BUDGET (default 200000 = the Groq free-tier
  limit for one model). One full factory run is ~100-250k tokens, so
  the free tier holds ~1-2 full runs a day across ALL visitors.
- Per-visitor cap: PER_IP_TOKEN_BUDGET (default 60000 — about one full
  run, or several PRDs, per visitor per day), so one heavy user cannot
  eat the whole day's budget.
- Counters are IN-MEMORY and keyed by UTC date. A Render restart wipes
  them — that is fail-open by design: a restart restores the full day's
  budget rather than locking everyone out. Counters also reset at UTC
  midnight (date rollover). This is documented in unified/README.md.
- `check()` reserves: when it returns True it has already debited the
  estimate, so concurrent calls cannot all pass on the same remaining
  budget. `record()` then settles the reservation to the actual usage.
  If the model call failed outright, record 0 tokens and the
  reservation is released.
- IPs are never stored or logged raw. Only a truncated sha256 hash
  (first 12 chars) appears in the run log, and the counters key on the
  hash, not the address.

Env knobs (read fresh on every call so tests can override them):
  DAILY_TOKEN_BUDGET    default 200000
  PER_IP_TOKEN_BUDGET   default 60000
"""
import hashlib
import os
import threading
from datetime import datetime, timezone

# Conservative reservation per model call. A PRD or design-system
# response is a few thousand tokens; 8000 covers one call with room.
ESTIMATE_TOKENS = 8000

# Rough cost of one full factory run (PRD + design system + ~5 screens).
# Used for the "runs left" estimate on GET /api/budget.
RUN_COST_ESTIMATE = 120000

BUDGET_EXHAUSTED_REASON = (
    "Daily free budget used up — the factory runs on Groq's free tier "
    "(200k tokens/day). Try again tomorrow, or keep exploring in "
    "template mode."
)


def _today_utc() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def daily_budget() -> int:
    return _env_int("DAILY_TOKEN_BUDGET", 200000)


def per_ip_budget() -> int:
    return _env_int("PER_IP_TOKEN_BUDGET", 60000)


def hash_ip(ip: str) -> str:
    """Truncated sha256 — the only form of an IP that is ever logged."""
    return hashlib.sha256((ip or "unknown").encode()).hexdigest()[:12]


_LOCK = threading.Lock()
_STATE = {
    "date": None,        # UTC date string the counters belong to
    "global_used": 0,    # tokens reserved+settled today, all visitors
    "per_ip": {},        # hashed ip -> tokens used today
    "pending": {},       # hashed ip -> [reserved estimates, oldest first]
}


def reset() -> None:
    """Clear all counters. Tests use this; production never calls it
    directly (rollover handles midnight, restarts handle themselves)."""
    with _LOCK:
        _STATE["date"] = _today_utc()
        _STATE["global_used"] = 0
        _STATE["per_ip"] = {}
        _STATE["pending"] = {}


def _rollover_locked() -> None:
    today = _today_utc()
    if _STATE["date"] != today:
        _STATE["date"] = today
        _STATE["global_used"] = 0
        _STATE["per_ip"] = {}
        _STATE["pending"] = {}


def check(ip: str, estimated_tokens: int = ESTIMATE_TOKENS) -> bool:
    """True if this call fits both caps — and reserve the estimate.

    Reservation is atomic under the lock: a True return means the
    estimate is debited from both counters. Callers MUST settle with
    record(ip, actual) afterwards (actual 0 if the call never ran).
    """
    key = hash_ip(ip)
    with _LOCK:
        _rollover_locked()
        if (_STATE["global_used"] + estimated_tokens > daily_budget()
                or _STATE["per_ip"].get(key, 0) + estimated_tokens
                > per_ip_budget()):
            return False
        _STATE["global_used"] += estimated_tokens
        _STATE["per_ip"][key] = _STATE["per_ip"].get(key, 0) + estimated_tokens
        _STATE["pending"].setdefault(key, []).append(estimated_tokens)
        return True


def record(ip: str, actual_tokens: int) -> None:
    """Settle the most recent reservation for this IP to actual usage.

    The counters move by (actual - reserved): a 8000-token reservation
    that really used 3200 tokens frees 4800 back. A failed call records
    0 and releases the whole reservation. Counters never go negative.
    """
    key = hash_ip(ip)
    with _LOCK:
        _rollover_locked()
        pending = _STATE["pending"].get(key, [])
        reserved = pending.pop(0) if pending else 0
        delta = actual_tokens - reserved
        _STATE["global_used"] = max(0, _STATE["global_used"] + delta)
        _STATE["per_ip"][key] = max(0, _STATE["per_ip"].get(key, 0) + delta)


def remaining(ip: str) -> dict:
    """Current counts for the caller and the day (no reservation)."""
    key = hash_ip(ip)
    with _LOCK:
        _rollover_locked()
        gb, pb = daily_budget(), per_ip_budget()
        gu = _STATE["global_used"]
        pu = _STATE["per_ip"].get(key, 0)
        return {
            "date": _STATE["date"],
            "global_budget": gb,
            "global_used": gu,
            "global_remaining": max(0, gb - gu),
            "per_ip_budget": pb,
            "per_ip_used": pu,
            "per_ip_remaining": max(0, pb - pu),
        }
