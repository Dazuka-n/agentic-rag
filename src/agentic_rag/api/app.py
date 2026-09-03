"""FastAPI application factory."""

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response

from agentic_rag.api.errors import register_exception_handlers
from agentic_rag.api.routes import health, ingest, query
from agentic_rag.core.config import get_settings
from agentic_rag.core.container import build_container
from agentic_rag.core.logging import configure_logging, request_context
from agentic_rag.core.metrics import REQUEST_LATENCY, REQUESTS_TOTAL

REQUEST_ID_HEADER = "X-Request-ID"


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level, json_output=settings.env != "dev")
    app.state.container = build_container(settings)
    try:
        yield
    finally:
        await app.state.container.close()


async def _request_id_middleware(
    request: Request, call_next: Callable[[Request], Awaitable[Response]]
) -> Response:
    """Bind a request id to logs for the whole request and echo it back in the header."""
    # Label with the route template so /documents/{id} is one series, not one per id.
    matched = request.scope.get("route")
    route = getattr(matched, "path", request.url.path)
    t0 = time.perf_counter()
    with request_context(request.headers.get(REQUEST_ID_HEADER)) as rid:
        response = await call_next(request)
        response.headers[REQUEST_ID_HEADER] = rid
    REQUESTS_TOTAL.labels(route=route, status=str(response.status_code)).inc()
    REQUEST_LATENCY.labels(route=route).observe(time.perf_counter() - t0)
    return response


def create_app() -> FastAPI:
    """Build the app. Importing this module loads no models and opens no connections."""
    app = FastAPI(title="agentic-rag", version="0.1.0", lifespan=_lifespan)
    app.middleware("http")(_request_id_middleware)
    register_exception_handlers(app)
    app.include_router(query.router)
    app.include_router(ingest.router)
    app.include_router(health.router)
    return app
