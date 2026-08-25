"""Qdrant hybrid index: named dense vector + BM25 sparse vector, fused with RRF (ADR-001).

Qdrant is an index only. Postgres holds the canonical chunks (ADR-004), so the collection
can be dropped and rebuilt from the database at any time.
"""

import asyncio
import uuid
from collections.abc import Sequence
from typing import Any

from qdrant_client import AsyncQdrantClient, models

from agentic_rag.core.exceptions import RetrievalError
from agentic_rag.domain.models import Chunk, ChunkStrategy, Query, ScoredChunk

DENSE_VECTOR = "dense"
SPARSE_VECTOR = "bm25"
SPARSE_MODEL = "Qdrant/bm25"
UPSERT_BATCH = 128


def _point_id(chunk_id: str) -> str:
    # Qdrant ids must be ints or UUIDs; derive a stable UUID from the chunk id.
    return str(uuid.uuid5(uuid.NAMESPACE_URL, chunk_id))


def _payload(chunk: Chunk) -> dict[str, Any]:
    data = chunk.model_dump()
    data["heading_path"] = list(chunk.heading_path)
    return data


def _chunk(payload: dict[str, Any]) -> Chunk:
    return Chunk(
        id=payload["id"],
        document_id=payload["document_id"],
        ordinal=payload["ordinal"],
        text=payload["text"],
        heading_path=tuple(payload.get("heading_path", ())),
        page_start=payload.get("page_start"),
        page_end=payload.get("page_end"),
        is_table=payload.get("is_table", False),
        strategy=ChunkStrategy(payload.get("strategy", ChunkStrategy.STRUCTURE_AWARE)),
    )


class QdrantVectorStore:
    """``VectorStore`` over one Qdrant collection with ``dense`` and ``bm25`` named vectors."""

    def __init__(
        self, client: AsyncQdrantClient, collection: str, dense_dim: int, rrf_k: int
    ) -> None:
        self._client = client
        self._collection = collection
        self._dense_dim = dense_dim
        # NOTE: Qdrant's server-side RRF uses its own fixed constant; ``rrf_k`` is kept so
        # the Python fallback (services.fusion) and this adapter report the same config.
        self._rrf_k = rrf_k
        self._sparse: Any | None = None

    def _sparse_model(self) -> Any:
        if self._sparse is None:
            from fastembed import SparseTextEmbedding

            self._sparse = SparseTextEmbedding(model_name=SPARSE_MODEL)
        return self._sparse

    def _sparse_docs(self, texts: Sequence[str]) -> list[models.SparseVector]:
        return [
            models.SparseVector(indices=e.indices.tolist(), values=e.values.tolist())
            for e in self._sparse_model().embed(list(texts))
        ]

    def _sparse_query(self, text: str) -> models.SparseVector:
        e = next(iter(self._sparse_model().query_embed(text)))
        return models.SparseVector(indices=e.indices.tolist(), values=e.values.tolist())

    async def ensure_collection(self) -> None:
        """Create the collection and payload index if missing; no-op otherwise."""
        try:
            if not await self._client.collection_exists(self._collection):
                await self._client.create_collection(
                    collection_name=self._collection,
                    vectors_config={
                        DENSE_VECTOR: models.VectorParams(
                            size=self._dense_dim, distance=models.Distance.COSINE
                        )
                    },
                    sparse_vectors_config={
                        SPARSE_VECTOR: models.SparseVectorParams(modifier=models.Modifier.IDF)
                    },
                )
                await self._client.create_payload_index(
                    collection_name=self._collection,
                    field_name="document_id",
                    field_schema=models.PayloadSchemaType.KEYWORD,
                )
        except Exception as exc:
            raise RetrievalError(f"qdrant ensure_collection failed: {exc}") from exc

    async def upsert(self, chunks: Sequence[Chunk], dense: Sequence[list[float]]) -> None:
        """Index chunks with their dense vectors; sparse vectors are computed here."""
        if len(chunks) != len(dense):
            msg = "chunks and dense vectors must align"
            raise ValueError(msg)
        sparse = await asyncio.to_thread(self._sparse_docs, [c.text for c in chunks])
        points = [
            models.PointStruct(
                id=_point_id(c.id),
                vector={DENSE_VECTOR: d, SPARSE_VECTOR: s},
                payload=_payload(c),
            )
            for c, d, s in zip(chunks, dense, sparse, strict=True)
        ]
        try:
            for i in range(0, len(points), UPSERT_BATCH):
                await self._client.upsert(
                    collection_name=self._collection, points=points[i : i + UPSERT_BATCH]
                )
        except Exception as exc:
            raise RetrievalError(f"qdrant upsert failed: {exc}") from exc

    async def delete_document(self, document_id: str) -> None:
        """Remove every point belonging to ``document_id``."""
        await self._client.delete(
            collection_name=self._collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="document_id", match=models.MatchValue(value=document_id)
                        )
                    ]
                )
            ),
        )

    async def _query(
        self,
        *,
        limit: int,
        query: Any = None,
        using: str | None = None,
        prefetch: list[models.Prefetch] | None = None,
        source: str = "dense",
    ) -> list[ScoredChunk]:
        try:
            response = await self._client.query_points(
                collection_name=self._collection,
                query=query,
                using=using,
                prefetch=prefetch,
                limit=limit,
                with_payload=True,
            )
        except Exception as exc:
            raise RetrievalError(f"qdrant query failed: {exc}") from exc
        return [
            ScoredChunk(chunk=_chunk(p.payload or {}), score=p.score, source=source)
            for p in response.points
        ]

    async def dense_search(self, dense: list[float], limit: int) -> list[ScoredChunk]:
        """Pure dense nearest-neighbour search (the ablation baseline)."""
        return await self._query(query=dense, using=DENSE_VECTOR, limit=limit)

    async def hybrid_search(
        self, query: Query, dense: list[float], limit: int
    ) -> list[ScoredChunk]:
        """Dense + BM25 prefetch fused server-side with RRF."""
        sparse = await asyncio.to_thread(self._sparse_query, query.rewritten or query.text)
        return await self._query(
            prefetch=[
                models.Prefetch(query=dense, using=DENSE_VECTOR, limit=limit),
                models.Prefetch(query=sparse, using=SPARSE_VECTOR, limit=limit),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=limit,
            source="rrf",
        )
