import pytest
from tests.unit.conftest import make_chunk, make_scored

from agentic_rag.services.fusion import RRF_K, reciprocal_rank_fusion


def _ranking(ids: list[str], source: str):
    return [
        make_scored(make_chunk(i), score=1.0 / (n + 1), source=source) for n, i in enumerate(ids)
    ]


def test_rrf_k_constant():
    assert RRF_K == 60


def test_rrf_prefers_doc_ranked_high_in_both():
    dense = _ranking(["a", "b", "c"], "dense")
    sparse = _ranking(["b", "a", "d"], "sparse")
    fused = reciprocal_rank_fusion([dense, sparse])
    ids = [s.chunk.id for s in fused]
    assert set(ids[:2]) == {"a", "b"}
    assert set(ids[2:]) == {"c", "d"}


def test_rrf_dedupes_by_chunk_id():
    dense = _ranking(["a", "b"], "dense")
    sparse = _ranking(["a", "b"], "sparse")
    fused = reciprocal_rank_fusion([dense, sparse])
    assert [s.chunk.id for s in fused] == ["a", "b"]
    assert len(fused) == 2


def test_rrf_single_ranking_preserves_order():
    dense = _ranking(["x", "y", "z"], "dense")
    fused = reciprocal_rank_fusion([dense])
    assert [s.chunk.id for s in fused] == ["x", "y", "z"]


def test_rrf_score_formula_matches_1_over_k_plus_rank():
    dense = _ranking(["a", "b"], "dense")
    sparse = _ranking(["b", "a"], "sparse")
    fused = reciprocal_rank_fusion([dense, sparse], k=10)
    by_id = {s.chunk.id: s.score for s in fused}
    # a: rank 1 in dense, rank 2 in sparse (and symmetrically for b)
    assert by_id["a"] == pytest.approx(1 / (10 + 1) + 1 / (10 + 2))
    assert by_id["b"] == pytest.approx(1 / (10 + 1) + 1 / (10 + 2))
    single = reciprocal_rank_fusion([_ranking(["only"], "dense")])
    assert single[0].score == pytest.approx(1 / (RRF_K + 1))


def test_rrf_source_is_rrf():
    fused = reciprocal_rank_fusion([_ranking(["a"], "dense")])
    assert fused[0].source == "rrf"


def test_rrf_handles_empty_rankings():
    assert reciprocal_rank_fusion([]) == []
    assert reciprocal_rank_fusion([[], []]) == []
    only = _ranking(["a"], "dense")
    assert [s.chunk.id for s in reciprocal_rank_fusion([[], only])] == ["a"]


def test_rrf_is_sorted_descending():
    dense = _ranking(["a", "b", "c", "d"], "dense")
    sparse = _ranking(["d", "c", "b", "a"], "sparse")
    fused = reciprocal_rank_fusion([dense, sparse])
    scores = [s.score for s in fused]
    assert scores == sorted(scores, reverse=True)
