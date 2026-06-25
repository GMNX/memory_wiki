from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.routes import admin, health, jobs, memory, transcripts
from app.core.config import Settings, get_settings
from app.core.container import build_container
from app.core.errors import AppError
from app.core.logging import configure_logging, request_id_ctx

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, container_builder=build_container) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        container = container_builder(settings)
        container.init_resources()
        app.state.container = container
        yield

    app = FastAPI(title=settings.app_name, lifespan=lifespan)

    @app.middleware("http")
    async def add_request_context(request: Request, call_next):
        request_id = request.headers.get("x-request-id", str(uuid.uuid4()))
        token = request_id_ctx.set(request_id)
        response = await call_next(request)
        response.headers["x-request-id"] = request_id
        request_id_ctx.reset(token)
        return response

    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError):
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message, "details": exc.details},
        )

    @app.exception_handler(ValueError)
    async def handle_value_error(_: Request, exc: ValueError):
        return JSONResponse(
            status_code=400,
            content={"code": "validation_error", "message": str(exc), "details": {}},
        )

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(_: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={"code": "validation_error", "message": "Request validation failed", "details": {"errors": exc.errors()}},
        )

    app.include_router(health.router)
    app.include_router(transcripts.router)
    app.include_router(jobs.router)
    app.include_router(memory.router)
    app.include_router(admin.router)
    return app
