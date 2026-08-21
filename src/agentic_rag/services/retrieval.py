"""Retrieval pipeline: rewrite -> embed -> (hybrid) search -> rerank.

Every stage after embedding is switchable so the eval harness can run ablations
(naive dense / +hybrid / +rerank / +rewrite) against the same code path.
"""

import time
from collections.abc import Awaitable, Callable
from typing import TypeVar

from agentic_rag.domain.models import Query, ScoredChunk
from agentic_rag.domain.ports import Embedder, QueryRewriter, Reranker, VectorStore

# Cross-encoders score (query, passage) pairs one by one; 32 keeps a CPU batch well
# under a second on the models we use (ADR-006).
MAX_RERANK_BATCH = 32

T = TypeVar("T")


async def _timed(stage: str, timings: dict[str, float], coro: Awaitable[T]) -> T:
    t0 = time.perf_counter()
    try:
        return await coro
    finally:
        timings[stage] = (time.perf_counter() - t0) * 1000


class RetrievalService:
    """Composes the retrieval stages; owns no I/O clients of its own."""

    def __init__(
        self,
        embedder: Embedder,
        vector_store: VectorStore,
        reranker: Reranker,
        rewriter: QueryRewriter,
        *,
        top_k: int = 50,
        rerank_top_k: int = 8,
        use_hybrid: bool = True,
        use_rerank: bool = True,
        use_rewrite: bool = True,
    ) -> None:
        self._embedder = embedder
        self._vector_store = vector_store
        self._reranker = reranker
        self._rewriter = rewriter
        self._top_k = top_k
        self._rerank_top_k = rerank_top_k
        self._use_hybrid = use_hybrid
        self._use_rerank = use_rerank
        self._use_rewrite = use_rewrite

    async def retrieve(self, query: Query) -> tuple[list[ScoredChunk], dict[str, float]]:
        """Return the top contexts for ``query`` plus per-stage latency in milliseconds.

        Stage keys: ``rewrite``, ``embed``, ``search``, ``rerank`` (only stages that ran).
        Without reranking the candidate list is truncated to ``rerank_top_k`` so callers
        always get a prompt-sized context set.
        """
        timings: dict[str, float] = {}
        search_text = query.text
        if self._use_rewrite and query.rewritten is None:
            search_text = await _timed("rewrite", timings, self._rewriter.rewrite(query.text))
        elif query.rewritten:
            search_text = query.rewritten
        query = query.model_copy(update={"rewritten": search_text})

        dense = await _timed("embed", timings, self._embedder.embed_query(search_text))
        limit = query.top_k or self._top_k
        search: Callable[[], Awaitable[list[ScoredChunk]]] = (
            (lambda: self._vector_store.hybrid_search(query, dense, limit))
            if self._use_hybrid
            else (lambda: self._vector_store.dense_search(dense, limit))
        )
        candidates = await _timed("search", timings, search())

        if not self._use_rerank or not candidates:
            return candidates[: self._rerank_top_k], timings
        reranked = await _timed(
            "rerank",
            timings,
            self._reranker.rerank(search_text, candidates, self._rerank_top_k),
        )
        return reranked, timings
