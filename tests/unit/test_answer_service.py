from collections.abc import Sequence

from tests.unit.conftest import make_chunk, make_scored

from agentic_rag.domain.models import Query, ScoredChunk
from agentic_rag.services.answer import AnswerService


class FakeRetrieval:
    def __init__(self, contexts: list[ScoredChunk]) -> None:
        self._contexts = contexts
        self.calls = 0

    async def retrieve(self, query: Query) -> tuple[list[ScoredChunk], dict[str, float]]:
        self.calls += 1
        return self._contexts, {"embed": 1.0, "search": 2.0}


class FakeLLM:
    def __init__(self, text: str) -> None:
        self._text = text
        self.calls = 0

    async def complete(
        self, system: str, user: str, *, model: str | None = None, max_tokens: int = 1024
    ) -> str:
        self.calls += 1
        self.last_user = user
        return self._text


class FakeEmbedder:
    async def embed_query(self, text: str) -> list[float]:
        return [0.5, 0.5]

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [[0.5, 0.5] for _ in texts]


class FakeCache:
    def __init__(self) -> None:
        self.store: dict[tuple[float, ...], str] = {}

    async def get(self, dense: list[float]) -> str | None:
        return self.store.get(tuple(dense))

    async def put(self, dense: list[float], answer_json: str) -> None:
        self.store[tuple(dense)] = answer_json


CONTEXTS = [
    make_scored(make_chunk("kyc:0", text="Periodic updation once in two years for high risk.")),
    make_scored(make_chunk("kyc:1", text="Once in eight years for medium risk customers.")),
]


def _svc(llm_text: str, cache: FakeCache | None):
    retrieval = FakeRetrieval(CONTEXTS)
    llm = FakeLLM(llm_text)
    svc = AnswerService(retrieval, llm, cache, FakeEmbedder(), model="test-model")
    return svc, retrieval, llm


async def test_citations_are_built_from_markers():
    svc, _, llm = _svc("High risk: two years [1]. Medium risk: eight years [2].", None)
    ans = await svc.answer(Query(text="How often is KYC updated?"))
    assert [c.chunk_id for c in ans.citations] == ["kyc:0", "kyc:1"]
    assert ans.citations[0].quote.startswith("Periodic updation")
    assert ans.is_cached is False
    assert len(ans.contexts) == 2
    assert "generate" in ans.latency_ms
    assert "search" in ans.latency_ms
    assert "[1]" in llm.last_user  # contexts were numbered in the prompt


async def test_unsupported_markers_are_stripped_from_text():
    svc, _, _ = _svc("Claim [1]. Hallucinated [9].", None)
    ans = await svc.answer(Query(text="q"))
    assert "[9]" not in ans.text
    assert "[1]" in ans.text
    assert len(ans.citations) == 1


async def test_cache_hit_path_sets_is_cached_and_skips_llm():
    cache = FakeCache()
    svc, retrieval, llm = _svc("Answer [1].", cache)
    first = await svc.answer(Query(text="q"))
    assert first.is_cached is False
    assert len(cache.store) == 1

    second = await svc.answer(Query(text="q paraphrased"))
    assert second.is_cached is True
    assert second.text == first.text
    assert second.citations == first.citations
    assert second.query.text == "q paraphrased"
    assert llm.calls == 1
    assert retrieval.calls == 1


async def test_no_cache_means_every_call_hits_llm():
    svc, _, llm = _svc("Answer [1].", None)
    await svc.answer(Query(text="q"))
    await svc.answer(Query(text="q"))
    assert llm.calls == 2
