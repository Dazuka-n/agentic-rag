from tests.evals.metrics import (
    citation_accuracy,
    claim_for_citation,
    exact_numeric_match,
    extract_numbers,
    parse_judge_verdict,
)
from tests.unit.conftest import make_chunk, make_scored

from agentic_rag.domain.models import Answer, Query


def test_extract_numbers_handles_percent_and_decimals():
    assert extract_numbers("Agriculture target is 18% and micro 7.5%") == {18.0, 7.5}


def test_extract_numbers_strips_indian_and_western_grouping():
    assert extract_numbers("Rs. 1,00,000 or 2,000,000") == {100000.0, 2000000.0}


def test_extract_numbers_reads_small_number_words():
    assert extract_numbers("once in two years, eight for medium") == {2.0, 8.0}


def test_extract_numbers_ignores_identifiers():
    # q001 / section refs glued to letters are not standalone figures
    assert extract_numbers("q001 para2") == set()


def test_exact_numeric_match_requires_all_truth_numbers():
    assert exact_numeric_match("LCR of 100% from 1 January 2019", "100%") is True
    assert exact_numeric_match("minimum 9% CRAR", "9% CRAR plus 2.5% CCB") is False
    assert exact_numeric_match("anything", "no numbers here") is True


def test_parse_judge_verdict():
    assert parse_judge_verdict("Yes") is True
    assert parse_judge_verdict("  yes, it does") is True
    assert parse_judge_verdict("No") is False
    assert parse_judge_verdict("") is False
    assert parse_judge_verdict("Yesterday") is True  # startswith; judge is told one word


def test_claim_for_citation_picks_sentence_with_marker():
    text = "LCR is 100% [1]. NSFR is also 100% [2]. Unrelated."
    assert claim_for_citation(text, 2) == "NSFR is also 100% [2]."
    assert claim_for_citation(text, 9) == text


class _Judge:
    def __init__(self, verdicts: dict[str, str]) -> None:
        self._v = verdicts
        self.prompts: list[str] = []

    async def complete(self, system, user, *, model=None, max_tokens=1024) -> str:
        self.prompts.append(user)
        for key, v in self._v.items():
            if key in user:
                return v
        return "no"


def _answer(text: str, n_ctx: int) -> Answer:
    from agentic_rag.services.citations import build_citation_map

    ctx = [make_scored(make_chunk(f"d:{i}", text=f"passage {i} body")) for i in range(n_ctx)]
    return Answer(
        text=text,
        citations=build_citation_map(text, ctx),
        contexts=tuple(ctx),
        query=Query(text="q"),
    )


async def test_citation_accuracy_is_fraction_supported():
    ans = _answer("A [1]. B [2]. C [3].", 3)
    judge = _Judge({"passage 0": "yes", "passage 1": "no", "passage 2": "yes"})
    assert await citation_accuracy(ans, judge) == 2 / 3
    assert len(judge.prompts) == 3
    assert "A [1]." in judge.prompts[0]


async def test_citation_accuracy_no_citations_is_one():
    ans = _answer("No markers.", 2)
    assert await citation_accuracy(ans, _Judge({})) == 1.0
