"""ARQ ingestion worker. Runs as its own process (ADR-002).

Run with ``uv run arq agentic_rag.workers.ingest.WorkerSettings``.
"""

import hashlib
from collections.abc import Callable, Coroutine
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urlparse

from arq.connections import RedisSettings

from agentic_rag.adapters.pdf import extract_pages
from agentic_rag.core.config import get_settings
from agentic_rag.core.container import Container, build_container
from agentic_rag.core.exceptions import IngestionError
from agentic_rag.core.logging import configure_logging, get_logger, request_context
from agentic_rag.domain.models import ChunkStrategy, DocumentStatus
from agentic_rag.services.chunking import split_fixed, split_structure_aware

log = get_logger(__name__)


def _local_path(source_uri: str) -> Path:
    parsed = urlparse(source_uri)
    if parsed.scheme in ("", "file"):
        return Path(parsed.path if parsed.scheme == "file" else source_uri)
    # ponytail: local files only; add an httpx download here when the corpus moves to S3/HTTP.
    raise IngestionError(f"unsupported source scheme: {parsed.scheme}")


async def ingest_document(
    ctx: dict[str, Any], source_uri: str, document_id: str, strategy: str = "structure_aware"
) -> int:
    """Extract, chunk, embed and index one document; returns the chunk count.

    Postgres is written after Qdrant so a crash in between leaves the document FAILED
    rather than half-indexed yet INDEXED (ADR-004).
    """
    container: Container = ctx["container"]
    chunk_strategy = ChunkStrategy(strategy)
    with request_context(ctx.get("job_id")):
        log.info("ingest_start", document_id=document_id, source_uri=source_uri)
        await container.documents.set_status(document_id, DocumentStatus.PROCESSING)
        try:
            path = _local_path(source_uri)
            pages = extract_pages(path)
            splitter = (
                split_structure_aware
                if chunk_strategy is ChunkStrategy.STRUCTURE_AWARE
                else split_fixed
            )
            chunks = splitter(pages, document_id)
            if not chunks:
                raise IngestionError(f"no text extracted from {source_uri}")

            doc = await container.documents.get(document_id)
            await container.documents.upsert_document(
                doc.model_copy(
                    update={"content_hash": hashlib.sha256(path.read_bytes()).hexdigest()}
                )
            )
            dense = await container.embedder.embed_documents([c.text for c in chunks])
            await container.vector_store.ensure_collection()
            await container.vector_store.delete_document(document_id)
            await container.vector_store.upsert(chunks, dense)
            await container.chunks.save_chunks(chunks)
            await container.documents.set_status(document_id, DocumentStatus.INDEXED)
        except Exception:
            log.exception("ingest_failed", document_id=document_id)
            await container.documents.set_status(document_id, DocumentStatus.FAILED)
            raise
        log.info("ingest_done", document_id=document_id, chunks=len(chunks))
        return len(chunks)


async def startup(ctx: dict[str, Any]) -> None:
    """Build the container once per worker process."""
    settings = get_settings()
    configure_logging(settings.log_level, json_output=settings.env != "dev")
    ctx["container"] = build_container(settings)


async def shutdown(ctx: dict[str, Any]) -> None:
    """Close pools."""
    await ctx["container"].close()


class WorkerSettings:
    """ARQ entry point."""

    functions: ClassVar[list[Callable[..., Coroutine[Any, Any, Any]]]] = [ingest_document]
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = RedisSettings.from_dsn(get_settings().redis_url)
    max_jobs = 2  # embedding is CPU-bound; more concurrency only thrashes
    job_timeout = 1800
