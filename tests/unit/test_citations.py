from tests.unit.conftest import make_chunk, make_scored

from agentic_rag.services.citations import build_citation_map, strip_unsupported_markers


def _contexts(n: int, text_len: int = 50):
    return [make_scored(make_chunk(f"doc{i}:{i}", text=f"ctx{i} " * text_len)) for i in range(n)]


def test_markers_are_parsed_one_based():
    cites = build_citation_map("Fact [1]. Another [2].", _contexts(3))
    assert [c.chunk_id for c in cites] == ["doc0:0", "doc1:1"]
    assert cites[0].document_id == "doc0"
    assert cites[0].page == 1


def test_out_of_range_markers_are_ignored():
    cites = build_citation_map("Fact [1]. Bogus [7]. Zero [0].", _contexts(2))
    assert [c.chunk_id for c in cites] == ["doc0:0"]


def test_duplicate_markers_are_deduped():
    cites = build_citation_map("A [1]. B [1]. C [2]. D [1].", _contexts(2))
    assert [c.chunk_id for c in cites] == ["doc0:0", "doc1:1"]


def test_quote_is_capped_at_200_chars():
    ctx = [make_scored(make_chunk("d:0", text="x" * 1000))]
    (cite,) = build_citation_map("Claim [1].", ctx)
    assert len(cite.quote) == 200
    short = [make_scored(make_chunk("d:0", text="short"))]
    (cite,) = build_citation_map("Claim [1].", short)
    assert cite.quote == "short"


def test_no_markers_gives_empty_tuple():
    assert build_citation_map("No citations here.", _contexts(2)) == ()
    assert build_citation_map("Marker [1]", []) == ()


def test_returns_tuple():
    assert isinstance(build_citation_map("x [1]", _contexts(1)), tuple)


def test_strip_unsupported_markers_removes_out_of_range():
    out = strip_unsupported_markers("Keep [1] and [2], drop [5] and [0].", 2)
    assert "[1]" in out
    assert "[2]" in out
    assert "[5]" not in out
    assert "[0]" not in out


def test_strip_unsupported_markers_leaves_valid_text_untouched():
    text = "All good [1] [2]."
    assert strip_unsupported_markers(text, 2) == text


def test_strip_unsupported_markers_with_zero_contexts_removes_all():
    out = strip_unsupported_markers("A [1] B [2]", 0)
    assert "[" not in out
