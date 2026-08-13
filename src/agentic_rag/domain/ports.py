"""Interfaces (ports) that services depend on. Adapters implement them.

Services import only from this module and ``models``; they never import an adapter.
"""

from collections.abc import Sequence
from typing import Protocol

from agentic_rag.domain.models import Chunk, Query, ScoredChunk


class Embedder(Protocol):
    """Produces dense vectors for text. Sparse (BM25) vectors are built inside the store."""

    async def embed_query(self, text: str) -> list[float]: ...

    async def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...


class VectorStore(Protocol):
    """Hybrid index over chunks. Index only: Postgres is the source of truth."""

    async def hybrid_search(
        self, query: Query, dense: list[float], limit: int
    ) -> list[ScoredChunk]: ...

    async def dense_search(self, dense: list[float], limit: int) -> list[ScoredChunk]: ...

    async def upsert(self, chunks: Sequence[Chunk], dense: Sequence[list[float]]) -> None: ...

    async def delete_document(self, document_id: str) -> None: ...

    async def ensure_collection(self) -> None: ...


class Reranker(Protocol):
    """Cross-encoder that reorders candidates by relevance to the query."""

    async def rerank(
        self, query: str, candidates: Sequence[ScoredChunk], top_k: int
    ) -> list[ScoredChunk]: ...


class QueryRewriter(Protocol):
    """Turns a conversational question into a retrieval-friendly one."""

    async def rewrite(self, text: str) -> str: ...


class LLMClient(Protocol):
    """Minimal chat completion surface."""

    async def complete(
        self, system: str, user: str, *, model: str | None = None, max_tokens: int = 1024
    ) -> str: ...


class SemanticCache(Protocol):
    """Embedding-keyed cache for finished answers."""

    async def get(self, dense: list[float]) -> str | None: ...

    async def put(self, dense: list[float], answer_json: str) -> None: ...


class ChunkRepository(Protocol):
    """Postgres persistence for documents and chunks."""

    async def save_chunks(self, chunks: Sequence[Chunk]) -> None: ...

    async def get_chunks(self, chunk_ids: Sequence[str]) -> list[Chunk]: ...
