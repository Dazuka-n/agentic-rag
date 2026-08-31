"""Async SQLAlchemy repositories over the tables in ``postgres_models``."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import case, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from agentic_rag.adapters.postgres_models import ChunkRow, DocumentRow
from agentic_rag.core.exceptions import NotFoundError
from agentic_rag.domain.models import Chunk, ChunkStrategy, Document, DocumentStatus

SAVE_BATCH = 500


def _to_chunk(row: ChunkRow) -> Chunk:
    return Chunk(
        id=row.id,
        document_id=row.document_id,
        ordinal=row.ordinal,
        text=row.text,
        heading_path=tuple(row.heading_path),
        page_start=row.page_start,
        page_end=row.page_end,
        is_table=row.is_table,
        strategy=ChunkStrategy(row.strategy),
    )


def _to_document(row: DocumentRow) -> Document:
    return Document(
        id=row.id,
        title=row.title,
        source_uri=row.source_uri,
        content_hash=row.content_hash,
        version=row.version,
        status=DocumentStatus(row.status),
        created_at=row.created_at,
    )


class PostgresChunkRepository:
    """``ChunkRepository``: idempotent upserts keyed by chunk id."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def save_chunks(self, chunks: Sequence[Chunk]) -> None:
        """Upsert chunks in batches; re-ingesting a document overwrites its rows."""
        if not chunks:
            return
        rows = [
            {**c.model_dump(), "heading_path": list(c.heading_path), "strategy": c.strategy.value}
            for c in chunks
        ]
        async with self._sessions() as session, session.begin():
            for i in range(0, len(rows), SAVE_BATCH):
                stmt = insert(ChunkRow).values(rows[i : i + SAVE_BATCH])
                update_cols = {k: stmt.excluded[k] for k in rows[0] if k != "id"}
                await session.execute(
                    stmt.on_conflict_do_update(index_elements=["id"], set_=update_cols)
                )

    async def get_chunks(self, chunk_ids: Sequence[str]) -> list[Chunk]:
        """Fetch chunks by id, in the order requested; unknown ids are skipped."""
        if not chunk_ids:
            return []
        async with self._sessions() as session:
            result = await session.scalars(select(ChunkRow).where(ChunkRow.id.in_(chunk_ids)))
            by_id = {row.id: _to_chunk(row) for row in result}
        return [by_id[cid] for cid in chunk_ids if cid in by_id]


class DocumentRepository:
    """Document lifecycle rows; the worker moves ``status`` through ``DocumentStatus``."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._sessions = async_sessionmaker(engine, expire_on_commit=False)

    async def upsert_document(self, document: Document) -> Document:
        """Insert or update a document by id and return the stored row."""
        values = document.model_dump(exclude={"created_at"})
        values["status"] = document.status.value
        stmt = insert(DocumentRow).values(**values)
        set_: dict[str, Any] = {k: stmt.excluded[k] for k in values if k not in ("id", "version")}
        # A new content_hash is a new version of the same source (ADR-004).
        set_["version"] = case(
            (DocumentRow.content_hash != stmt.excluded.content_hash, DocumentRow.version + 1),
            else_=DocumentRow.version,
        )
        upsert = stmt.on_conflict_do_update(index_elements=["id"], set_=set_).returning(DocumentRow)
        async with self._sessions() as session, session.begin():
            row = (await session.scalars(upsert)).one()
            return _to_document(row)

    async def set_status(self, document_id: str, status: DocumentStatus) -> None:
        """Update the lifecycle status of one document."""
        async with self._sessions() as session, session.begin():
            row = await session.get(DocumentRow, document_id)
            if row is None:
                raise NotFoundError(f"document {document_id} not found")
            row.status = status.value

    async def get(self, document_id: str) -> Document:
        """Fetch one document or raise ``NotFoundError``."""
        async with self._sessions() as session:
            row = await session.get(DocumentRow, document_id)
        if row is None:
            raise NotFoundError(f"document {document_id} not found")
        return _to_document(row)
