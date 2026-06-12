"""FastAPI app (§15) — single trusted user, no auth layer; access control is
network-level (§22): the tailnet is the perimeter."""
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api import alerts, companies, portfolio, review, system, tripwires
from app.config import get_settings

logger = logging.getLogger(__name__)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title=settings.APP_NAME, docs_url="/api/docs", openapi_url="/api/openapi.json")

    if settings.APP_ENV == "dev":
        from fastapi.middleware.cors import CORSMiddleware

        app.add_middleware(
            CORSMiddleware,
            allow_origins=["http://localhost:5173"],  # Vite dev server only
            allow_methods=["*"],
            allow_headers=["*"],
        )

    # errors: {"error": {"code": "...", "message": "..."}} (§15)
    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": str(exc.status_code), "message": str(exc.detail)}},
        )

    @app.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "422", "message": str(exc.errors())}},
        )

    app.include_router(companies.router)
    app.include_router(tripwires.router)
    app.include_router(alerts.router)
    app.include_router(portfolio.router)
    app.include_router(review.router)
    app.include_router(system.router)

    # prod: the built SPA is served by FastAPI itself — only one port matters (§6)
    dist = Path("frontend/dist")
    if settings.APP_ENV == "prod" and dist.exists():
        from fastapi.staticfiles import StaticFiles

        app.mount("/", StaticFiles(directory=dist, html=True), name="spa")

    return app


app = create_app()
