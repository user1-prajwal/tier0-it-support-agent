from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import RedirectResponse

from app.api.approvals import router as approvals_router
from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.api.documents import router as documents_router
from app.api.health import router as health_router
from app.api.runs import router as runs_router
from app.api.tickets import router as tickets_router
from app.auth.deps import get_settings
from app.auth.tokens import require_secret
from app.db.session import get_engine
from app.housekeeping import build_sweeper
from app.observability.logging import configure_logging
from app.observability.middleware import RequestContextMiddleware
from app.ui import STATIC_DIR, UiFiles


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    # Refuse to start with a missing or weak signing secret, not fail later at the first login.
    require_secret(settings.jwt_secret)

    sweeper = None
    if settings.background_sweeper:
        sweeper = build_sweeper(settings, get_engine())
        sweeper.run_once()  # before serving: nothing overdue or stuck is left from the last run
        sweeper.start()
    try:
        yield
    finally:
        if sweeper is not None:
            sweeper.stop()


def create_app() -> FastAPI:
    app = FastAPI(title="Tier0 - Permission-Aware IT Support Agent (demo)", lifespan=lifespan)
    app.add_middleware(RequestContextMiddleware)
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(chat_router)
    app.include_router(documents_router)
    app.include_router(tickets_router)
    app.include_router(approvals_router)
    app.include_router(runs_router)

    @app.get("/", include_in_schema=False)
    def home() -> RedirectResponse:
        return RedirectResponse("/ui/")

    # Mounted last. The API routes above are matched first.
    app.mount("/ui", UiFiles(directory=STATIC_DIR, html=True), name="ui")
    return app


app = create_app()