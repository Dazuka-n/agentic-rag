"""Composition root. The only place that knows concrete adapters and wires them together."""

from dataclasses import dataclass

import redis.asyncio as aioredis
from arq.connections import ArqRedis, RedisSettings, create_pool
from qdrant_client import AsyncQdrantClient
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from agentic_rag.adapters.cache import RedisSemanticCache
from agentic_rag.adapters.embeddings import FastEmbedEmbedder
from agentic_rag.adapters.llm import AnthropicLLMClient
from agentic_rag.adapters.postgres import DocumentRepository, PostgresChunkRepository
from agentic_rag.adapters.reranker import CrossEncoderReranker
from agentic_rag.adapters.vector_store import QdrantVectorStore
from agentic_rag.core.config import Settings, get_settings
from agentic_rag.services.answer import AnswerService
from agentic_rag.services.retrieval import RetrievalService
from agentic_rag.services.rewrite import QueryRewriteService


@dataclass
class Container:
    """Settings, adapters and services for one process. Built once at startup."""

    settings: Settings
    qdrant: AsyncQdrantClient
    redis: aioredis.Redis
    engine: AsyncEngine
    embedder: FastEmbedEmbedder
    vector_store: QdrantVectorStore
    reranker: CrossEncoderReranker
    llm: AnthropicLLMClient
    cache: RedisSemanticCache
    chunks: PostgresChunkRepository
    documents: DocumentRepository
    retrieval: RetrievalService
    answer_service: AnswerService
    _queue: ArqRedis | None = None

    async def queue(self) -> ArqRedis:
        """ARQ connection used to enqueue ingestion jobs (ADR-002), opened on first use."""
        if self._queue is None:
            self._queue = await create_pool(RedisSettings.from_dsn(self.settings.redis_url))
        return self._queue

    async def close(self) -> None:
        """Release every connection pool."""
        if self._queue is not None:
            await self._queue.aclose()
        await self.redis.aclose()
        await self.qdrant.close()
        await self.engine.dispose()
        await self.llm.close()


def build_container(settings: Settings | None = None) -> Container:
    """Wire adapters and services from settings. Opens no connections and loads no models.

    Args:
        settings: Explicit settings; defaults to the process-wide ``get_settings()``.
    """
    settings = settings or get_settings()
    qdrant = AsyncQdrantClient(url=settings.qdrant_url)
    redis = aioredis.from_url(settings.redis_url)  # type: ignore[no-untyped-call]
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)

    embedder = FastEmbedEmbedder(settings.embedding_model)
    vector_store = QdrantVectorStore(
        qdrant, settings.qdrant_collection, embedder.dimension, settings.rrf_k
    )
    reranker = CrossEncoderReranker(settings.reranker_model)
    llm = AnthropicLLMClient(
        settings.anthropic_api_key.get_secret_value(),
        settings.llm_model,
        base_url=settings.anthropic_base_url,
    )
    cache = RedisSemanticCache(redis, settings.semantic_cache_threshold)

    retrieval = RetrievalService(
        embedder,
        vector_store,
        reranker,
        QueryRewriteService(llm, settings.rewriter_model),
        top_k=settings.retrieval_top_k,
        rerank_top_k=settings.rerank_top_k,
    )
    return Container(
        settings=settings,
        qdrant=qdrant,
        redis=redis,
        engine=engine,
        embedder=embedder,
        vector_store=vector_store,
        reranker=reranker,
        llm=llm,
        cache=cache,
        chunks=PostgresChunkRepository(engine),
        documents=DocumentRepository(engine),
        retrieval=retrieval,
        answer_service=AnswerService(retrieval, llm, cache, embedder, settings.llm_model),
    )
