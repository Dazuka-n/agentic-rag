"""Error mapping at the API boundary: AppError -> JSON body + status, request id echoed."""

from types import SimpleNamespace

import httpx
import pytest

from agentic_rag.core.exceptions import RetrievalError

REQUEST_ID = "test-req-abc123"


class _BoomAnswerService:
    async def answer(self, query):
        raise RetrievalError("qdrant unreachable: boom")


@pytest.fixture
def app(monkeypatch):
    import agentic_rag.core.container as container_mod

    stub = SimpleNamespace(answer_service=_BoomAnswerService(), settings=None)
    monkeypatch.setattr(container_mod, "build_container", lambda *_a, **_k: stub)
    import agentic_rag.api.app as app_mod

    if hasattr(app_mod, "build_container"):
        monkeypatch.setattr(app_mod, "build_container", lambda *_a, **_k: stub)
    app = app_mod.create_app()

    # A route that raises directly, independent of container wiring: proves the
    # exception handler itself maps RetrievalError -> 503.
    async def boom() -> None:
        raise RetrievalError("qdrant unreachable: boom")

    app.add_api_route("/__boom", boom, methods=["GET"])
    return app


@pytest.fixture
async def client(app):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_retrieval_error_maps_to_503_json(client):
    r = await client.get("/__boom", headers={"X-Request-ID": REQUEST_ID})
    assert r.status_code == 503
    assert r.headers["content-type"].startswith("application/json")
    body = r.json()
    assert body == {
        "error": "qdrant unreachable: boom",
        "type": "RetrievalError",
        "request_id": REQUEST_ID,
    }
    assert r.headers.get("X-Request-ID") == REQUEST_ID


async def test_request_id_is_generated_when_absent(client):
    r = await client.get("/__boom")
    assert r.status_code == 503
    rid = r.headers.get("X-Request-ID")
    assert rid
    assert r.json()["request_id"] == rid


async def test_metrics_is_200_without_container(client):
    r = await client.get("/metrics")
    assert r.status_code == 200


async def test_query_route_surfaces_retrieval_error(client):
    r = await client.post(
        "/query", json={"question": "What is the LCR floor?"}, headers={"X-Request-ID": REQUEST_ID}
    )
    assert r.status_code == 503, r.text
    assert r.headers.get("X-Request-ID") == REQUEST_ID
