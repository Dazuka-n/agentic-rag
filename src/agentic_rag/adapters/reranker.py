"""Cross-encoder reranker (ADR-006): scores (query, passage) pairs jointly, unlike bi-encoders."""

import asyncio
from collections.abc import Sequence
from typing import Any

from agentic_rag.domain.models import ScoredChunk

# NOTE: 32 pairs keeps peak RAM under ~1.5 GB on a t3.medium; larger batches OOM. ADR-006.
MAX_RERANK_BATCH = 32


class CrossEncoderReranker:
    """``Reranker`` backed by ``sentence_transformers.CrossEncoder``; model loads on first use."""

    def __init__(self, model_name: str) -> None:
        self._model_name = model_name
        self._model: Any | None = None

    def _load(self) -> Any:
        if self._model is None:
            # Lazy import: torch takes seconds to import and the API must start without it.
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(self._model_name)
        return self._model

    def _score(self, query: str, texts: Sequence[str]) -> list[float]:
        model = self._load()
        scores: list[float] = []
        for i in range(0, len(texts), MAX_RERANK_BATCH):
            batch = [(query, t) for t in texts[i : i + MAX_RERANK_BATCH]]
            scores.extend(float(s) for s in model.predict(batch, batch_size=MAX_RERANK_BATCH))
        return scores

    async def rerank(
        self, query: str, candidates: Sequence[ScoredChunk], top_k: int
    ) -> list[ScoredChunk]:
        """Return the ``top_k`` candidates by cross-encoder score, ``source="rerank"``."""
        if not candidates:
            return []
        scores = await asyncio.to_thread(self._score, query, [c.chunk.text for c in candidates])
        rescored = [
            ScoredChunk(chunk=c.chunk, score=s, source="rerank")
            for c, s in zip(candidates, scores, strict=True)
        ]
        rescored.sort(key=lambda sc: sc.score, reverse=True)
        return rescored[:top_k]
