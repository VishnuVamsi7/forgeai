"""ForgeAI v2 API — app factory, middleware, uniform errors, /health.

Phase C scope: projects + versioned PRDs + factory graph with codegen
and gate agents (routers: projects, prd, factory, codegen).
Phase D scope: DB-backed budget (routers: budget) + frontend read
endpoints (latest design / codegen / gate) for the modular web app.
"""
from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from .config import settings
from .db.session import db_reachable
from .routers import budget as budget_router
from .routers import codegen as codegen_router
from .routers import factory as factory_router
from .routers import prd as prd_router
from .routers import projects as projects_router
from .services.llm import LAST_CALL


def _error_body(error: str, code: str, detail) -> dict:
    return {"error": error, "code": code, "detail": detail}


def create_app() -> FastAPI:
    app = FastAPI(title=settings.app_title, version=settings.app_version)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_body(
                error="not_found" if exc.status_code == 404 else "http_error",
                code="NOT_FOUND" if exc.status_code == 404 else "HTTP_ERROR",
                detail=exc.detail,
            ),
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content=_error_body(
                error="validation_error",
                code="VALIDATION_ERROR",
                # exc.errors() embeds ValueError objects in ctx — encode
                # them to plain JSON-safe values first.
                detail=jsonable_encoder(exc.errors()),
            ),
        )

    @app.get("/health")
    def health():
        # The model that ACTUALLY answered the last call — "template"
        # until a model answers, and "template" whenever the last
        # result fell back. Never claim gpt-oss-120b on the strength
        # of a configured key. DB reachability is checked live.
        reachable = db_reachable()
        return {
            "status": "ok" if reachable else "degraded",
            "db": "ok" if reachable else "unreachable",
            "model": LAST_CALL["model"],
            "generated_by": LAST_CALL["generated_by"],
        }

    app.include_router(projects_router.router)
    app.include_router(prd_router.router)
    app.include_router(factory_router.router)
    app.include_router(codegen_router.router)
    app.include_router(budget_router.router)
    return app


app = create_app()
