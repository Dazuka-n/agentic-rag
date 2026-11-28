"""Request/response schemas. Separate from domain models so the wire format can evolve alone."""

from pydantic import BaseModel, Field

from agentic_rag.domain.models import Answer, ChunkStrategy, Citation


class QueryRequest(BaseModel):
    """POST /query body."""

    question: str = Field(min_length=1, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=500)
    use_rewrite: bool = True


class ContextOut(BaseModel):
    """One retrieved passage as shown to the LLM."""

    id: str
    document_id: str
    score: float
    heading_path: tuple[str, ...]
    page: int | None


class QueryResponse(BaseModel):
    """POST /query response."""

    answer: str
    citations: tuple[Citation, ...]
    contexts: list[ContextOut]
    latency_ms: dict[str, float]
    is_cached: bool
    request_id: str | None

    @classmethod
    def from_answer(cls, answer: Answer, request_id: str | None) -> "QueryResponse":
        """Flatten a domain ``Answer`` into the wire shape."""
        return cls(
            answer=answer.text,
            citations=answer.citations,
            contexts=[
                ContextOut(
                    id=sc.chunk.id,
                    document_id=sc.chunk.document_id,
                    score=sc.score,
                    heading_path=sc.chunk.heading_path,
                    page=sc.chunk.page_start,
                )
                for sc in answer.contexts
            ],
            latency_ms=answer.latency_ms,
            is_cached=answer.is_cached,
            request_id=request_id,
        )


class IngestRequest(BaseModel):
    """POST /ingest body. ``source_uri`` is a local path or file:// URI the worker can read."""

    source_uri: str = Field(min_length=1, max_length=2000)
    title: str | None = None
    strategy: ChunkStrategy = ChunkStrategy.STRUCTURE_AWARE


class IngestResponse(BaseModel):
    """POST /ingest response."""

    job_id: str
    document_id: str


class DocumentResponse(BaseModel):
    """GET /documents/{id} response."""

    id: str
    title: str
    source_uri: str
    status: str
    version: int


class HealthResponse(BaseModel):
    """GET /health response; ``status`` is ``ok`` only if every dependency is up."""

    status: str
    dependencies: dict[str, str]
