import random
import uuid

import pytest

from agentic_rag.domain.models import Chunk, Query

pytestmark = pytest.mark.integration

DIM = 8
N = 5


def _chunks(doc: str) -> list[Chunk]:
    words = [
        "liquidity",
        "coverage",
        "ratio",
        "capital",
        "buffer",
        "kyc",
        "lending",
        "tokenisation",
    ]
    return [
        Chunk(
            id=f"{doc}:{i}",
            document_id=doc,
            ordinal=i,
            text=f"RBI circular paragraph {i} about {words[i]} and {words[(i + 3) % N]}",
            page_start=i + 1,
            page_end=i + 1,
        )
        for i in range(N)
    ]


def _vectors(seed: int = 0) -> list[list[float]]:
    rng = random.Random(seed)
    return [[rng.uniform(-1, 1) for _ in range(DIM)] for _ in range(N)]


@pytest.fixture
async def store(qdrant_url):
    from qdrant_client import AsyncQdrantClient

    from agentic_rag.adapters.vector_store import QdrantVectorStore

    client = AsyncQdrantClient(url=qdrant_url)
    s = QdrantVectorStore(client, f"t_{uuid.uuid4().hex[:8]}", dense_dim=DIM, rrf_k=60)
    await s.ensure_collection()
    yield s
    await client.close()


async def test_ensure_collection_is_idempotent(store):
    await store.ensure_collection()
    await store.ensure_collection()


async def test_upsert_then_hybrid_search_returns_chunks(store):
    chunks, vecs = _chunks("lcr"), _vectors()
    await store.upsert(chunks, vecs)

    hits = await store.hybrid_search(Query(text="liquidity coverage ratio"), vecs[0], limit=10)
    ids = {h.chunk.id for h in hits}
    assert ids == {c.id for c in chunks}
    assert all(h.source for h in hits)
    assert all(h.chunk.text for h in hits)  # payload round-trips the chunk


async def test_dense_search_ranks_exact_vector_first(store):
    chunks, vecs = _chunks("basel"), _vectors(seed=1)
    await store.upsert(chunks, vecs)
    hits = await store.dense_search(vecs[2], limit=3)
    assert hits[0].chunk.id == "basel:2"
    assert len(hits) == 3


async def test_delete_document_removes_only_that_document(store):
    await store.upsert(_chunks("a"), _vectors(seed=2))
    await store.upsert(_chunks("b"), _vectors(seed=3))
    await store.delete_document("a")
    hits = await store.dense_search(_vectors(seed=2)[0], limit=20)
    docs = {h.chunk.document_id for h in hits}
    assert docs == {"b"}
    assert len(hits) == N
