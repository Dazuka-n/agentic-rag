"""GET /health and GET /metrics."""

import asyncio
from collections.abc import Awaitable
from typing import Annotated

from fastapi import APIRouter, Depends, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from sqlalchemy import text

from agentic_rag.api.deps import get_container
from agentic_rag.api.schemas import HealthResponse
from agentic_rag.core.container import Container

router = APIRouter()
HEALTH_TIMEOUT_S = 2.0


async def _probe(check: Awaitable[object]) -> str:
    try:
        await asyncio.wait_for(check, HEALTH_TIMEOUT_S)
    except Exception as exc:
        return f"down: {type(exc).__name__}"
    return "ok"


async def _postgres(container: Container) -> None:
    async with container.engine.connect() as conn:
        await conn.execute(text("SELECT 1"))


@router.get("/health", response_model=HealthResponse)
async def get_health(
    response: Response, container: Annotated[Container, Depends(get_container)]
) -> HealthResponse:
    """Probe each backing store; 503 if any is unreachable."""
    qdrant, postgres, redis = await asyncio.gather(
        _probe(container.qdrant.get_collections()),
        _probe(_postgres(container)),
        _probe(container.redis.ping()),
    )
    deps = {"qdrant": qdrant, "postgres": postgres, "redis": redis}
    healthy = all(v == "ok" for v in deps.values())
    response.status_code = 200 if healthy else 503
    return HealthResponse(status="ok" if healthy else "degraded", dependencies=deps)


@router.get("/metrics")
async def get_metrics() -> Response:
    """Prometheus exposition format."""
    return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)
