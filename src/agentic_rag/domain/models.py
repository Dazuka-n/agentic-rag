"""Immutable domain entities. No I/O here, ever."""

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class ChunkStrategy(StrEnum):
    """How a document is split. Ablation row in README compares these."""

    FIXED = "fixed"
    STRUCTURE_AWARE = "structure_aware"


class DocumentStatus(StrEnum):
    """Lifecycle of a document through the ingestion worker."""

    PENDING = "pending"
    PROCESSING = "processing"
    INDEXED = "indexed"
    FAILED = "failed"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Document(_Frozen):
    """A source file (one RBI circular). Postgres is the source of truth for these."""

    id: str
    title: str
    source_uri: str
    content_hash: str
    version: int = 1
    status: DocumentStatus = DocumentStatus.PENDING
    created_at: datetime | None = None


class PageText(_Frozen):
    """Raw text of one PDF page, the input to chunking (1-based page number)."""

    page: int
    text: str


class Chunk(_Frozen):
    """A retrievable unit of text with its position in the source."""

    id: str
    document_id: str
    ordinal: int
    text: str
    heading_path: tuple[str, ...] = ()
    page_start: int | None = None
    page_end: int | None = None
    is_table: bool = False
    strategy: ChunkStrategy = ChunkStrategy.STRUCTURE_AWARE


class ScoredChunk(_Frozen):
    """A chunk plus the score a retrieval stage assigned to it."""

    chunk: Chunk
    score: float
    source: str = Field(description="Stage that produced the score: dense|sparse|rrf|rerank")


class Citation(_Frozen):
    """A claim in the answer mapped back to the chunk that supports it."""

    chunk_id: str
    document_id: str
    quote: str
    page: int | None = None


class Query(_Frozen):
    """A user question, optionally rewritten for retrieval."""

    text: str
    rewritten: str | None = None
    top_k: int | None = None


class Answer(_Frozen):
    """Final response returned to the client."""

    text: str
    citations: tuple[Citation, ...]
    contexts: tuple[ScoredChunk, ...]
    query: Query
    latency_ms: dict[str, float] = Field(default_factory=dict)
    is_cached: bool = False
