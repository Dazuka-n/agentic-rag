"""Prometheus metrics. Module-level singletons registered on the default registry."""

from prometheus_client import Counter, Histogram

STAGES = ("rewrite", "embed", "search", "rerank", "generate")

REQUESTS_TOTAL = Counter(
    "rag_requests_total", "HTTP requests handled", labelnames=("route", "status")
)
REQUEST_LATENCY = Histogram(
    "rag_request_latency_seconds", "End-to-end request latency", labelnames=("route",)
)
STAGE_LATENCY = Histogram(
    "rag_stage_latency_seconds",
    "Latency of one pipeline stage",
    labelnames=("stage",),
    # Embedding is ~10ms, generation is seconds: default buckets would lose both ends.
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
CACHE_HITS = Counter("rag_cache_hits_total", "Semantic cache hits")


def observe_stages(latency_ms: dict[str, float]) -> None:
    """Record per-stage timings (milliseconds, as produced by the services)."""
    for stage, ms in latency_ms.items():
        STAGE_LATENCY.labels(stage=stage).observe(ms / 1000)
