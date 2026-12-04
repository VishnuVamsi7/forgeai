"""ForgeAI daily free-tier budget — DB-backed port of v1
(``unified/backend/app/budget.py``). Same numbers, same rules, new
persistence: counters live in ``usage_daily`` (global) and
``usage_ip_daily`` (per hashed IP) instead of process memory, so a
restart no longer restores the full day's budget.

Rules (unchanged from v1)
- Global cap: DAILY_TOKEN_BUDGET (default 200000 = the Groq free-tier
  limit for one model). Per-visitor cap: PER_IP_TOKEN_BUDGET
  (default 60000 — about one full run per visitor per day).
- Counters are keyed by UTC date, so midnight rollover is automatic:
  a new date simply has no rows yet.
- ``check()`` reserves: when it returns True it has already debited
  the estimate from both counters, so concurrent calls cannot all
  pass on the same remaining budget. ``record()`` then settles the
  reservation to the actual provider usage. A failed call records 0
  and releases the whole reservation.
- IPs are never stored or logged raw. Only a truncated sha256 hash
  (first 12 chars) is stored (``usage_ip_daily.ip_hash``) and logged.

Concurrency: a threading lock serialises check+record, which is what
keeps the reserve/settle pair atomic on SQLite. Postgres deployments
should replace the read-modify-write here with a single
``UPDATE ... SET tokens_used = ... WHERE ...`` guarded by the cap, so
the check stays atomic under concurrent writers — the lock only
protects a single process.

Env knobs (read fresh on every call so tests can override them):
  DAILY_TOKEN_BUDGET    default 200000
  PER_IP_TOKEN_BUDGET   default 60000
"""
import hashlib
import os
import threading
from contextlib import contextmanager
from datetime import date as _date
from datetime import datetime, timezone

from ..db.models import UsageDaily, UsageIPDaily
from ..db.session import SessionLocal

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


def _today_utc() -> _date:
    return datetime.now(timezone.utc).date()


def _today_str() -> str:
    return _today_utc().isoformat()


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
    """Truncated sha256 — the only form of an IP that is ever stored."""
    return hashlib.sha256((ip or "unknown").encode()).hexdigest()[:12]


_LOCK = threading.Lock()
# Pending (unsettled) reservations, keyed by (UTC date, ip_hash):
# the estimate debited by check() and not yet settled by record().
# Kept in memory — a restart drops pending reservations, which is
# fail-open in the same direction as v1 (the DB counters keep the
# debited estimate, so usage is never under-counted; only the
# settle-back of a crashed call is lost).
_PENDING: dict[tuple[str, str], list[int]] = {}


@contextmanager
def _session(db=None):
    if db is not None:
        yield db
    else:
        session = SessionLocal()
        try:
            yield session
        finally:
            session.close()


def _global_row(db, today):
    row = db.get(UsageDaily, today)
    if row is None:
        row = UsageDaily(date=today, tokens_used=0, model_runs=0)
        db.add(row)
        db.flush()
    return row


def _ip_row(db, today, key):
    row = db.get(UsageIPDaily, {"date": today, "ip_hash": key})
    if row is None:
        row = UsageIPDaily(date=today, ip_hash=key, tokens_used=0)
        db.add(row)
        db.flush()
    return row


def _prune_pending_locked(today_str: str) -> None:
    for key in [k for k in _PENDING if k[0] != today_str]:
        del _PENDING[key]


def reset(db=None) -> None:
    """Clear all counters and pending reservations. Tests use this;
    production never calls it (a new UTC date resets implicitly)."""
    with _LOCK:
        _PENDING.clear()
        with _session(db) as session:
            session.query(UsageIPDaily).delete()
            session.query(UsageDaily).delete()
            session.commit()


def check(ip: str, estimated_tokens: int = ESTIMATE_TOKENS,
          db=None) -> bool:
    """True if this call fits both caps — and reserve the estimate.

    Reservation is atomic under the lock: a True return means the
    estimate is debited from both counters. Callers MUST settle with
    record(ip, actual) afterwards (actual 0 if the call never ran).
    """
    key = hash_ip(ip)
    today = _today_utc()
    with _LOCK:
        _prune_pending_locked(today.isoformat())
        with _session(db) as session:
            grow = _global_row(session, today)
            irow = _ip_row(session, today, key)
            if (grow.tokens_used + estimated_tokens > daily_budget()
                    or irow.tokens_used + estimated_tokens > per_ip_budget()):
                session.rollback()
                return False
            grow.tokens_used += estimated_tokens
            irow.tokens_used += estimated_tokens
            _PENDING.setdefault((today.isoformat(), key), []).append(
                estimated_tokens)
            session.commit()
            return True


def record(ip: str, actual_tokens: int, db=None) -> None:
    """Settle the most recent reservation for this IP to actual usage.

    The counters move by (actual - reserved): an 8000-token
    reservation that really used 3200 tokens frees 4800 back. A failed
    call records 0 and releases the whole reservation. Counters never
    go negative. A settled reservation also counts one model run on
    the global row; a record() with no pending reservation is a no-op.
    """
    key = hash_ip(ip)
    today = _today_utc()
    with _LOCK:
        _prune_pending_locked(today.isoformat())
        pending = _PENDING.get((today.isoformat(), key), [])
        if not pending:
            return
        reserved = pending.pop(0)
        delta = actual_tokens - reserved
        with _session(db) as session:
            grow = _global_row(session, today)
            irow = _ip_row(session, today, key)
            grow.tokens_used = max(0, grow.tokens_used + delta)
            irow.tokens_used = max(0, irow.tokens_used + delta)
            grow.model_runs += 1
            session.commit()


def remaining(ip: str, db=None) -> dict:
    """Current counts for the caller and the day (no reservation)."""
    key = hash_ip(ip)
    today = _today_utc()
    with _LOCK:
        _prune_pending_locked(today.isoformat())
        with _session(db) as session:
            grow = session.get(UsageDaily, today)
            irow = session.get(UsageIPDaily,
                               {"date": today, "ip_hash": key})
            gb, pb = daily_budget(), per_ip_budget()
            gu = grow.tokens_used if grow is not None else 0
            pu = irow.tokens_used if irow is not None else 0
            return {
                "date": today.isoformat(),
                "global_budget": gb,
                "global_used": gu,
                "global_remaining": max(0, gb - gu),
                "per_ip_budget": pb,
                "per_ip_used": pu,
                "per_ip_remaining": max(0, pb - pu),
            }
