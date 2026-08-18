"""Map inline ``[n]`` markers in an answer back to the chunks that support them."""

import re
from collections.abc import Sequence

from agentic_rag.domain.models import Citation, ScoredChunk

QUOTE_CHARS = 200
_MARKER = re.compile(r"\[(\d{1,3})\]")


def _marker_indices(answer_text: str) -> list[int]:
    """1-based context indices in first-appearance order, deduplicated."""
    seen: dict[int, None] = {}
    for m in _MARKER.finditer(answer_text):
        seen.setdefault(int(m.group(1)), None)
    return list(seen)


def build_citation_map(answer_text: str, contexts: Sequence[ScoredChunk]) -> tuple[Citation, ...]:
    """Turn ``[n]`` markers into citations against the n-th (1-based) context.

    Out-of-range markers are ignored rather than raised: the LLM occasionally invents
    an index and a missing citation is better than a failed request. Callers that want
    the text cleaned up pair this with :func:`strip_unsupported_markers`.

    Args:
        answer_text: Model output containing markers such as ``[1]``.
        contexts: The contexts the model was shown, in prompt order.

    Returns:
        One citation per distinct in-range marker, in first-appearance order.
    """
    out: list[Citation] = []
    for idx in _marker_indices(answer_text):
        if 1 <= idx <= len(contexts):
            chunk = contexts[idx - 1].chunk
            out.append(
                Citation(
                    chunk_id=chunk.id,
                    document_id=chunk.document_id,
                    quote=chunk.text[:QUOTE_CHARS],
                    page=chunk.page_start,
                )
            )
    return tuple(out)


def strip_unsupported_markers(answer_text: str, n_contexts: int) -> str:
    """Remove ``[n]`` markers whose index has no matching context."""
    return _MARKER.sub(
        lambda m: m.group(0) if 1 <= int(m.group(1)) <= n_contexts else "", answer_text
    )
