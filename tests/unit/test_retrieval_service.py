from collections.abc import Sequence

from tests.unit.conftest import make_chunk, make_scored

from agentic_rag.domain.models import Chunk, Query, ScoredChunk
from agentic_rag.services.retrieval import RetrievalService


class FakeEmbedder:
    def __init__(self) -> None:
        self.seen: list[str] = []

    async def embed_query(self, text: str) -> list[float]:
        self.seen.append(text)
        return [1.0, 0.0]

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]


class FakeVectorStore:
    def __init__(self, n: int = 20) -> None:
        self.calls: list[str] = []
        self._chunks = [make_scored(make_chunk(f"d:{i}", text=f"t{i}")) for i in range(n)]

    async def hybrid_search(
        self, query: Query, dense: list[float], limit: int
    ) -> list[ScoredChunk]:
        self.calls.append("hybrid")
        return self._chunks[:limit]

    async def dense_search(self, dense: list[float], limit: int) -> list[ScoredChunk]:
        self.calls.append("dense")
        return self._chunks[:limit]

    async def upsert(self, chunks: Sequence[Chunk], dense: Sequence[list[float]]) -> None:
        pass

    async def delete_document(self, document_id: str) -> None:
        pass

    async def ensure_collection(self) -> None:
        pass


class FakeReranker:
    def __init__(self) -> None:
        self.calls = 0

    async def rerank(
        self, query: str, candidates: Sequence[ScoredChunk], top_k: int
    ) -> list[ScoredChunk]:
        self.calls += 1
        # reverse order so a test can tell reranking happened
        return [
            ScoredChunk(chunk=c.chunk, score=1.0, source="rerank")
            for c in list(reversed(candidates))[:top_k]
        ]


class FakeRewriter:
    def __init__(self) -> None:
        self.calls = 0

    async def rewrite(self, text: str) -> str:
        self.calls += 1
        return f"rewritten: {text}"


def _build(**flags):
    emb, store, rr, rw = FakeEmbedder(), FakeVectorStore(), FakeReranker(), FakeRewriter()
    svc = RetrievalService(emb, store, rr, rw, top_k=10, rerank_top_k=3, **flags)
    return svc, emb, store, rr, rw


async def test_full_pipeline_runs_every_stage_and_reports_latencies():
    svc, emb, store, rr, rw = _build()
    contexts, lat = await svc.retrieve(Query(text="what is the kyc periodic update timeline"))
    assert set(lat) == {"rewrite", "embed", "search", "rerank"}
    assert all(v >= 0 for v in lat.values())
    assert rw.calls == 1
    assert emb.seen == ["rewritten: what is the kyc periodic update timeline"]
    assert store.calls == ["hybrid"]
    assert rr.calls == 1
    assert len(contexts) == 3
    assert contexts[0].source == "rerank"


async def test_use_rewrite_false_skips_rewriter():
    svc, emb, _, _, rw = _build(use_rewrite=False)
    _, lat = await svc.retrieve(Query(text="q"))
    assert rw.calls == 0
    assert "rewrite" not in lat
    assert emb.seen == ["q"]


async def test_use_hybrid_false_uses_dense_search():
    svc, _, store, _, _ = _build(use_hybrid=False)
    await svc.retrieve(Query(text="q"))
    assert store.calls == ["dense"]


async def test_use_rerank_false_truncates_to_rerank_top_k_in_search_order():
    svc, _, _, rr, _ = _build(use_rerank=False)
    contexts, lat = await svc.retrieve(Query(text="q"))
    assert rr.calls == 0
    assert "rerank" not in lat
    assert [c.chunk.id for c in contexts] == ["d:0", "d:1", "d:2"]


async def test_naive_config_only_embeds_and_searches():
    svc, _, store, rr, rw = _build(use_hybrid=False, use_rerank=False, use_rewrite=False)
    _, lat = await svc.retrieve(Query(text="q"))
    assert set(lat) == {"embed", "search"}
    assert store.calls == ["dense"]
    assert rr.calls == rw.calls == 0


async def test_query_top_k_overrides_default():
    svc, _, _store, _, _ = _build(use_rerank=False)
    contexts, _ = await svc.retrieve(Query(text="q", top_k=2))
    assert len(contexts) == 2


async def test_prerewritten_query_is_not_rewritten_again():
    svc, emb, _, _, rw = _build()
    await svc.retrieve(Query(text="orig", rewritten="already"))
    assert rw.calls == 0
    assert emb.seen == ["already"]


async def test_empty_search_results_skip_reranker():
    emb, rr, rw = FakeEmbedder(), FakeReranker(), FakeRewriter()
    svc = RetrievalService(emb, FakeVectorStore(n=0), rr, rw)
    contexts, _lat = await svc.retrieve(Query(text="q"))
    assert contexts == []
    assert rr.calls == 0
