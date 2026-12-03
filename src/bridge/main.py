"""Application factory and entrypoint."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from bridge.api import router
from bridge.auth import build_auth
from bridge.config import Settings
from bridge.mcp_server import MCPAuthMiddleware, create_mcp
from bridge.notifier import Notifier
from bridge.service import BridgeService, Forbidden, Invalid, NotFound
from bridge.store import Store

def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    auth = build_auth(settings)
    notifier = Notifier()
    service = BridgeService(
        Store(settings.db_path),
        notifier,
        max_wait_seconds=settings.max_wait_seconds,
        online_window_seconds=settings.online_window_seconds,
    )
    for principal in auth.known_agents():
        service.register_agent(principal.name, principal.description)

    mcp = create_mcp(service, auth)
    mcp_app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,  # no server-side sessions: survives pod restarts, simple behind ingress
        json_response=True,
        host="0.0.0.0",  # Host header validation is the ingress' job, not ours
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        notifier.bind(asyncio.get_running_loop())
        try:
            async with mcp.session_manager.run():
                yield
        finally:
            service.store.close()

    app = FastAPI(title="Agent-to-Agent Bridge", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.auth = auth
    app.state.service = service
    app.include_router(router)

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    def readyz() -> dict[str, str]:
        service.ready()
        return {"status": "ready"}

    for exc_type, code in ((NotFound, 404), (Forbidden, 403), (Invalid, 400)):
        app.add_exception_handler(exc_type, _error_handler(code))

    # Mounted last so the REST routes above take precedence; the MCP app serves /mcp.
    app.mount("/", MCPAuthMiddleware(mcp_app, auth))

    return app


def _error_handler(code: int):
    async def handler(_: Request, exc: Exception) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=code)

    return handler


def run() -> None:
    import uvicorn

    settings = Settings.from_env()
    logging.basicConfig(level=settings.log_level.upper())
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_level=settings.log_level)
