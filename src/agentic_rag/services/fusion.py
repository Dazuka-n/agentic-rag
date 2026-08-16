"""Reciprocal Rank Fusion of several rankings over the same chunk space."""

from collections.abc import Sequence

from agentic_rag.domain.models import ScoredChunk

# RRF, not weighted score sum: dense cosine and BM25 live on different scales and a
# weight tuned for one corpus breaks on the next. k=60 is the value from the original
# paper and works well without tuning. See ADR-001.
RRF_K = 60


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[ScoredChunk]], *, k: int = RRF_K
) -> list[ScoredChunk]:
    """Fuse rankings into one list by summing ``1 / (k + rank)`` per chunk id.

    Args:
        rankings: One ranked list per retriever, best first. Scores are ignored, only
            rank matters, which is what makes the method scale-free.
        k: Smoothing constant; larger values flatten the advantage of top ranks.

    Returns:
        Chunks deduplicated by id, ``source="rrf"``, sorted by fused score descending.
        Ties keep first-seen order.
    """
    fused: dict[str, float] = {}
    chunks: dict[str, ScoredChunk] = {}
    for ranking in rankings:
        for rank, scored in enumerate(ranking, start=1):
            cid = scored.chunk.id
            fused[cid] = fused.get(cid, 0.0) + 1.0 / (k + rank)
            chunks.setdefault(cid, scored)
    return [
        ScoredChunk(chunk=chunks[cid].chunk, score=score, source="rrf")
        for cid, score in sorted(fused.items(), key=lambda kv: kv[1], reverse=True)
    ]
