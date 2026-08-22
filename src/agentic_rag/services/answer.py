"""Answer generation: retrieve contexts, prompt the LLM, map citations, cache."""

import time
from collections.abc import Sequence

from agentic_rag.core.logging import get_logger
from agentic_rag.core.metrics import CACHE_HITS, observe_stages
from agentic_rag.domain.models import Answer, Query, ScoredChunk
from agentic_rag.domain.ports import Embedder, LLMClient, SemanticCache
from agentic_rag.services.citations import build_citation_map, strip_unsupported_markers
from agentic_rag.services.retrieval import RetrievalService

MAX_ANSWER_TOKENS = 1024

SYSTEM_PROMPT = (
    "You answer questions about Reserve Bank of India circulars using ONLY the numbered "
    "context passages provided. After every sentence that relies on a passage, cite it "
    "inline as [n] where n is the passage number. Use several markers like [1][3] when "
    "more than one passage supports a sentence. If the passages do not contain the answer, "
    "say so plainly instead of guessing. Be concise and keep regulatory wording exact."
)

log = get_logger(__name__)


def _format_contexts(contexts: Sequence[ScoredChunk]) -> str:
    parts = []
    for i, sc in enumerate(contexts, start=1):
        path = " > ".join(sc.chunk.heading_path) or "(no heading)"
        page = f", page {sc.chunk.page_start}" if sc.chunk.page_start is not None else ""
        parts.append(f"[{i}] ({sc.chunk.document_id}{page}; {path})\n{sc.chunk.text}")
    return "\n\n".join(parts)


class AnswerService:
    """End-to-end question answering with citations and a semantic cache."""

    def __init__(
        self,
        retrieval: RetrievalService,
        llm: LLMClient,
        cache: SemanticCache | None,
        embedder: Embedder,
        model: str,
    ) -> None:
        self._retrieval = retrieval
        self._llm = llm
        self._cache = cache
        self._embedder = embedder
        self._model = model

    async def answer(self, query: Query) -> Answer:
        """Answer ``query`` with inline ``[n]`` citations resolved to chunks.

        The cache key is the embedding of the raw question, so paraphrases above the
        similarity threshold share one answer. Cached answers are returned with
        ``is_cached=True`` and the current query attached.
        """
        timings: dict[str, float] = {}
        key: list[float] | None = None
        if self._cache is not None:
            t0 = time.perf_counter()
            key = await self._embedder.embed_query(query.text)
            timings["embed"] = (time.perf_counter() - t0) * 1000
            if (hit := await self._cache.get(key)) is not None:
                CACHE_HITS.inc()
                cached = Answer.model_validate_json(hit)
                return cached.model_copy(update={"query": query, "is_cached": True})

        contexts, retrieval_timings = await self._retrieval.retrieve(query)
        timings.update(retrieval_timings)

        t0 = time.perf_counter()
        raw = await self._llm.complete(
            SYSTEM_PROMPT,
            f"Context passages:\n\n{_format_contexts(contexts)}\n\nQuestion: {query.text}",
            model=self._model,
            max_tokens=MAX_ANSWER_TOKENS,
        )
        timings["generate"] = (time.perf_counter() - t0) * 1000
        observe_stages(timings)

        answer = Answer(
            text=strip_unsupported_markers(raw, len(contexts)).strip(),
            citations=build_citation_map(raw, contexts),
            contexts=tuple(contexts),
            query=query,
            latency_ms=timings,
        )
        if self._cache is not None and key is not None:
            await self._cache.put(key, answer.model_dump_json())
        return answer
