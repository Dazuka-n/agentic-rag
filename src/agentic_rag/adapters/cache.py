"""Semantic cache in Redis: answers keyed by query embedding, matched by cosine similarity."""

import json
import math
import uuid
from collections.abc import Awaitable, Sequence
from typing import cast

import redis.asyncio as aioredis

CACHE_KEY = "rag:cache"
DEFAULT_TTL_S = 3600
DEFAULT_MAX_ENTRIES = 2000


def cosine(a: Sequence[float], b: Sequence[float]) -> float:
    """Cosine similarity; 0.0 when either vector is all zeros."""
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


class RedisSemanticCache:
    """``SemanticCache`` over one Redis hash ``{entry_id: json{vec, answer}}``.

    # ponytail: linear scan over every entry per lookup. Fine to ~5k entries; move to
    # Redis vector search or a small Qdrant collection when the hash grows past that.
    """

    def __init__(
        self,
        redis: aioredis.Redis,
        threshold: float,
        ttl_s: int = DEFAULT_TTL_S,
        max_entries: int = DEFAULT_MAX_ENTRIES,
    ) -> None:
        self._redis = redis
        self._threshold = threshold
        self._ttl_s = ttl_s
        self._max_entries = max_entries

    async def get(self, dense: list[float]) -> str | None:
        """Return the cached answer JSON whose key is most similar, if above threshold."""
        # redis-py's async stubs return ``Awaitable[T] | T``; the async client always awaits.
        entries = await cast("Awaitable[dict[bytes, bytes]]", self._redis.hgetall(CACHE_KEY))
        best: str | None = None
        best_score = self._threshold
        for raw in entries.values():
            entry = json.loads(raw)
            score = cosine(dense, entry["vec"])
            if score >= best_score:
                best, best_score = entry["answer"], score
        return best

    async def put(self, dense: list[float], answer_json: str) -> None:
        """Store an answer under its query embedding; evicts arbitrarily when full."""
        if await cast("Awaitable[int]", self._redis.hlen(CACHE_KEY)) >= self._max_entries:
            # Hash fields have no per-field TTL; dropping the whole hash is the cheap
            # eviction. The TTL below bounds staleness between evictions.
            await self._redis.delete(CACHE_KEY)
        payload = json.dumps({"vec": dense, "answer": answer_json})
        await cast("Awaitable[int]", self._redis.hset(CACHE_KEY, uuid.uuid4().hex, payload))
        await self._redis.expire(CACHE_KEY, self._ttl_s)
