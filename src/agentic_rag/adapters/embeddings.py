"""Local dense embeddings via fastembed (ONNX, CPU). No API key, no per-token cost: ADR-005."""

import asyncio
from collections.abc import Sequence
from typing import Any

from agentic_rag.core.logging import get_logger

# bge-m3 is the configured default but fastembed ships only a subset of HF models; this is
# the closest supported English model when the configured one is missing.
FALLBACK_MODEL = "BAAI/bge-base-en-v1.5"
EMBED_BATCH_SIZE = 64

log = get_logger(__name__)


class FastEmbedEmbedder:
    """Dense ``Embedder`` backed by ``fastembed.TextEmbedding``; model loads on first use."""

    def __init__(self, model_name: str) -> None:
        self._requested = model_name
        self._model: Any | None = None
        self._dim: int | None = None

    def _resolve(self) -> tuple[str, int]:
        """Pick the supported model name and its dimension from fastembed metadata (no download)."""
        from fastembed import TextEmbedding

        by_name = {m["model"]: m for m in TextEmbedding.list_supported_models()}
        name = self._requested
        if name not in by_name:
            log.warning("embedding_model_unsupported", requested=name, using=FALLBACK_MODEL)
            name = FALLBACK_MODEL
        return name, int(by_name[name]["dim"])

    def _load(self) -> Any:
        if self._model is None:
            from fastembed import TextEmbedding

            name, _ = self._resolve()
            self._model = TextEmbedding(model_name=name)
        return self._model

    @property
    def dimension(self) -> int:
        """Vector size, read from model metadata so no weights are downloaded."""
        if self._dim is None:
            self._dim = self._resolve()[1]
        return self._dim

    def _embed(self, texts: Sequence[str]) -> list[list[float]]:
        model = self._load()
        return [vec.tolist() for vec in model.embed(list(texts), batch_size=EMBED_BATCH_SIZE)]

    async def embed_query(self, text: str) -> list[float]:
        """Embed one query string off the event loop."""
        model = await asyncio.to_thread(self._load)
        return await asyncio.to_thread(lambda: next(iter(model.query_embed(text))).tolist())

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        """Embed passages in batches off the event loop."""
        return await asyncio.to_thread(self._embed, texts)
