"""Custom eval metrics. Pure helpers are unit-tested; ``citation_accuracy`` needs a judge."""

import asyncio
import re

from agentic_rag.domain.models import Answer
from agentic_rag.domain.ports import LLMClient

JUDGE_SYSTEM = (
    "You are a strict fact checker for answers about Reserve Bank of India regulations. "
    "Given a passage and a claim, reply with exactly one word: yes if the passage supports "
    "the claim, no otherwise."
)
JUDGE_MAX_TOKENS = 4
MAX_PARALLEL_JUDGE_CALLS = 8

# "7.5%", "1,00,000", "2,000", "18", "0.05" -> numbers. Indian lakh grouping has 2-digit
# groups, so accept comma groups of 2 or 3 digits.
_NUMBER = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.(\d+))?(?![\w])")
_WORD_NUMBERS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "twelve": 12,
    "fifteen": 15,
    "thirty": 30,
    "sixty": 60,
    "ninety": 90,
}
_WORD = re.compile(r"\b(" + "|".join(_WORD_NUMBERS) + r")\b", re.IGNORECASE)


def extract_numbers(text: str) -> set[float]:
    """Return every number in ``text`` as a float, ignoring thousands/lakh separators."""
    out: set[float] = set()
    for whole, frac in _NUMBER.findall(text):
        out.add(float(whole.replace(",", "") + (f".{frac}" if frac else "")))
    for w in _WORD.findall(text):
        out.add(float(_WORD_NUMBERS[w.lower()]))
    return out


def exact_numeric_match(pred: str, truth: str) -> bool:
    """True when every number in ``truth`` appears in ``pred``.

    The prediction may contain extra numbers (e.g. a section reference); the truth's
    figures are what matter. A truth with no numbers trivially matches.
    """
    return extract_numbers(truth) <= extract_numbers(pred)


def parse_judge_verdict(text: str) -> bool:
    """Map a judge reply to a boolean; anything that does not start with yes is a no."""
    return text.strip().lower().startswith("yes")


def claim_for_citation(answer_text: str, marker: int) -> str:
    """Return the sentence(s) in ``answer_text`` that carry ``[marker]``.

    Falls back to the whole answer when the marker is absent (e.g. the text was
    rewritten after citations were mapped).
    """
    sentences = re.split(r"(?<=[.!?])\s+", answer_text)
    hits = [s for s in sentences if f"[{marker}]" in s]
    return " ".join(hits) if hits else answer_text


async def citation_accuracy(answer: Answer, judge: LLMClient, *, model: str | None = None) -> float:
    """Fraction of citations whose chunk the judge says supports the cited claim.

    Returns 1.0 for an answer with no citations: nothing claimed, nothing unsupported.
    Each citation is checked against the full text of its chunk (not the 200-char quote)
    found in ``answer.contexts``.
    """
    if not answer.citations:
        return 1.0
    by_id = {sc.chunk.id: sc.chunk.text for sc in answer.contexts}
    sem = asyncio.Semaphore(MAX_PARALLEL_JUDGE_CALLS)

    async def check(idx: int, chunk_id: str, quote: str) -> bool:
        passage = by_id.get(chunk_id, quote)
        claim = claim_for_citation(answer.text, idx)
        async with sem:
            verdict = await judge.complete(
                JUDGE_SYSTEM,
                f"Passage:\n{passage}\n\nClaim:\n{claim}\n\nAnswer yes or no.",
                model=model,
                max_tokens=JUDGE_MAX_TOKENS,
            )
        return parse_judge_verdict(verdict)

    # citations are in first-appearance order of distinct markers; recover the marker
    # index from the context position so the claim lookup matches the prompt numbering.
    positions = {sc.chunk.id: i + 1 for i, sc in enumerate(answer.contexts)}
    results = await asyncio.gather(
        *(check(positions.get(c.chunk_id, 0), c.chunk_id, c.quote) for c in answer.citations)
    )
    return sum(results) / len(results)
