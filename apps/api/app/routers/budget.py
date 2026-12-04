"""Budget router: GET /api/budget — free-tier usage today.

Counts only — no auth, no content, no IPs. ``runs_left_estimate`` is
the global remainder divided by a rough full-run cost (~120k
tokens), floored at 0. Same shape as v1."""
from fastapi import APIRouter, Request

from ..services.budget import RUN_COST_ESTIMATE, remaining as budget_remaining
from .common import client_ip

router = APIRouter(tags=["budget"])


@router.get("/api/budget")
def api_budget(request: Request):
    counts = budget_remaining(client_ip(request))
    counts["runs_left_estimate"] = max(
        0, counts["global_remaining"] // RUN_COST_ESTIMATE)
    return counts
