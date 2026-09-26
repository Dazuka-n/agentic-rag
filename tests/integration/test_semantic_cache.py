import pytest

pytestmark = pytest.mark.integration

V = [1.0, 0.0, 0.0, 0.0]
V_NEAR = [0.99, 0.01, 0.0, 0.0]
V_ORTHO = [0.0, 1.0, 0.0, 0.0]


@pytest.fixture
async def cache(redis_url):
    import redis.asyncio as aioredis

    from agentic_rag.adapters.cache import RedisSemanticCache

    r = aioredis.from_url(redis_url)
    await r.flushdb()
    yield RedisSemanticCache(r, threshold=0.95, ttl_s=60, max_entries=100)
    await r.aclose()


async def test_identical_vector_hits(cache):
    await cache.put(V, '{"text": "answer"}')
    assert await cache.get(V) == '{"text": "answer"}'


async def test_near_vector_above_threshold_hits(cache):
    await cache.put(V, "a")
    assert await cache.get(V_NEAR) == "a"


async def test_orthogonal_vector_misses(cache):
    await cache.put(V, "a")
    assert await cache.get(V_ORTHO) is None


async def test_empty_cache_misses(cache):
    assert await cache.get(V) is None


async def test_max_entries_evicts_oldest(redis_url):
    import redis.asyncio as aioredis

    from agentic_rag.adapters.cache import RedisSemanticCache

    r = aioredis.from_url(redis_url)
    await r.flushdb()
    small = RedisSemanticCache(r, threshold=0.95, ttl_s=60, max_entries=2)
    await small.put([1.0, 0.0, 0.0], "first")
    await small.put([0.0, 1.0, 0.0], "second")
    await small.put([0.0, 0.0, 1.0], "third")
    assert await small.get([1.0, 0.0, 0.0]) is None
    assert await small.get([0.0, 0.0, 1.0]) == "third"
    await r.aclose()
