"""Shared router helpers."""
from fastapi import Request


def client_ip(request: Request) -> str:
    """Caller IP for the daily budget — mirrors v1
    (``unified/backend/app/main.py:_client_ip``). Behind Netlify/Render
    the real client is the first entry of X-Forwarded-For; locally it
    is the direct peer. Only ever used for budget accounting (hashed)
    — the raw value is never logged or stored."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"
