import itertools

import pytest

from agentic_rag.domain.models import ChunkStrategy, PageText
from agentic_rag.services.chunking import (
    detect_heading,
    is_table_block,
    split_fixed,
    split_structure_aware,
)

TABLE = "\n".join(
    [
        "| Category | Target |",
        "|---|---|",
        "| Agriculture | 18% |",
        "| Micro enterprises | 7.5% |",
        "| Weaker sections | 12% |",
    ]
)


def _long_para(n_words: int = 400) -> str:
    return " ".join(f"word{i}" for i in range(n_words))


# ---------- fixed ----------


def test_empty_pages_return_no_chunks():
    assert split_fixed([], "d") == []
    assert split_structure_aware([], "d") == []
    assert split_fixed([PageText(page=1, text="   \n ")], "d") == []


def test_fixed_respects_max_chars():
    pages = [PageText(page=1, text=_long_para(1000))]
    chunks = split_fixed(pages, "d", max_chars=500, overlap=50)
    assert len(chunks) > 1
    assert all(len(c.text) <= 500 for c in chunks)


def test_fixed_overlap_is_respected():
    text = " ".join(f"w{i:04d}" for i in range(600))
    chunks = split_fixed([PageText(page=1, text=text)], "d", max_chars=300, overlap=60)
    assert len(chunks) >= 2
    # the last token of chunk i must reappear near the start of chunk i+1
    for a, b in itertools.pairwise(chunks):
        last_token = a.text.strip().split()[-1]
        assert last_token in b.text[:120], (last_token, b.text[:120])


def test_fixed_marks_strategy_and_ordinals():
    chunks = split_fixed([PageText(page=1, text=_long_para())], "d", max_chars=400, overlap=0)
    assert [c.ordinal for c in chunks] == list(range(len(chunks)))
    assert {c.strategy for c in chunks} == {ChunkStrategy.FIXED}


def test_chunk_ids_are_deterministic():
    pages = [PageText(page=1, text=_long_para()), PageText(page=2, text=_long_para())]
    a = split_structure_aware(pages, "docA", max_chars=600)
    b = split_structure_aware(pages, "docA", max_chars=600)
    assert [c.id for c in a] == [c.id for c in b]
    assert all(c.id == f"docA:{c.ordinal}" for c in a)
    fixed = split_fixed(pages, "docA", max_chars=600)
    assert all(c.id == f"docA:{c.ordinal}" for c in fixed)


def test_page_range_is_tracked():
    pages = [PageText(page=3, text="Short paragraph on page three.")]
    (chunk,) = split_structure_aware(pages, "d")
    assert chunk.page_start == 3
    assert chunk.page_end == 3


# ---------- structure aware ----------


def test_structure_aware_keeps_table_intact():
    text = "1. Targets\n\nIntro paragraph.\n\n" + TABLE + "\n\nTrailing paragraph."
    chunks = split_structure_aware([PageText(page=1, text=text)], "d", max_chars=1500)
    table_chunks = [c for c in chunks if c.is_table]
    assert len(table_chunks) == 1
    assert "Agriculture" in table_chunks[0].text
    assert "Weaker sections" in table_chunks[0].text


def test_table_block_larger_than_max_chars_is_still_one_chunk():
    rows = "\n".join(f"| Row {i} | {i * 1.5}% | note {i} |" for i in range(80))
    big_table = "| A | B | C |\n|---|---|---|\n" + rows
    assert len(big_table) > 300
    chunks = split_structure_aware([PageText(page=1, text=big_table)], "d", max_chars=300)
    table_chunks = [c for c in chunks if c.is_table]
    assert len(table_chunks) == 1
    assert "Row 79" in table_chunks[0].text


def test_heading_path_is_carried_into_children():
    text = (
        "Chapter II\n\n"
        "2.1 Customer Due Diligence\n\n"
        + _long_para(300)
        + "\n\n"
        + _long_para(300)
        + "\n\n3. Record Management\n\nKeep records for five years."
    )
    chunks = split_structure_aware([PageText(page=1, text=text)], "d", max_chars=800)
    cdd = [c for c in chunks if "word1" in c.text]
    assert cdd, "expected body chunks under 2.1"
    assert all(any("Customer Due Diligence" in h for h in c.heading_path) for c in cdd)
    rec = [c for c in chunks if "five years" in c.text]
    assert rec
    assert any("Record Management" in h for h in rec[0].heading_path)
    assert not any("Customer Due Diligence" in h for h in rec[0].heading_path)


def test_structure_aware_splits_long_body_under_max_chars():
    chunks = split_structure_aware([PageText(page=1, text=_long_para(2000))], "d", max_chars=700)
    assert len(chunks) > 1
    assert all(len(c.text) <= 700 for c in chunks if not c.is_table)


def test_structure_aware_strategy_flag():
    chunks = split_structure_aware([PageText(page=1, text="hello world")], "d")
    assert chunks[0].strategy == ChunkStrategy.STRUCTURE_AWARE
    assert chunks[0].is_table is False


def test_structure_aware_spans_pages():
    pages = [PageText(page=1, text="para one"), PageText(page=2, text="para two")]
    chunks = split_structure_aware(pages, "d", max_chars=1500)
    assert chunks[0].page_start == 1
    assert chunks[-1].page_end == 2


# ---------- helpers ----------


@pytest.mark.parametrize(
    "line",
    [
        "1. Introduction",
        "2.3 Customer Due Diligence",
        "Chapter IV",
        "CHAPTER II - GENERAL",
        "Part A",
        "Annex I",
        "Section 5",
    ],
)
def test_detect_heading_numbered_section(line):
    assert detect_heading(line) is True


@pytest.mark.parametrize(
    "line",
    [
        "The bank shall maintain records for a period of five years from the date of transaction.",
        "",
        "   ",
        "| a | b |",
        "This is a plain sentence that happens to be fairly long and ends with a full stop.",
    ],
)
def test_detect_heading_rejects_body_text(line):
    assert detect_heading(line) is False


def test_is_table_block_detects_pipe_table():
    assert is_table_block(TABLE.splitlines()) is True


def test_is_table_block_rejects_prose():
    assert is_table_block(["Just a sentence.", "Another sentence here."]) is False
    assert is_table_block([]) is False
