"""Query rewriting: conversational question -> retrieval-friendly search text."""

from agentic_rag.core.exceptions import UpstreamLLMError
from agentic_rag.core.logging import get_logger
from agentic_rag.domain.ports import LLMClient

# Short questions ("CRR rate?") are already keyword-dense; rewriting them costs a round
# trip and tends to add noise.
MIN_WORDS_TO_REWRITE = 6
MAX_REWRITE_TOKENS = 128

_SYSTEM = (
    "You rewrite user questions about Reserve Bank of India circulars into concise search "
    "queries. Keep every regulatory term, number, date and acronym. Expand pronouns. "
    "Return only the rewritten query, no explanation."
)

log = get_logger(__name__)


class QueryRewriteService:
    """Rewrites queries with a small LLM; degrades to the original text on failure."""

    def __init__(self, llm: LLMClient, model: str) -> None:
        self._llm = llm
        self._model = model

    async def rewrite(self, text: str) -> str:
        """Return a retrieval-friendly rewrite of ``text``, or ``text`` itself.

        Falls back to the input when it is short or when the LLM is unavailable: a
        rewrite is an optimisation, never worth failing the request over.
        """
        if len(text.split()) < MIN_WORDS_TO_REWRITE:
            return text
        try:
            rewritten = await self._llm.complete(
                _SYSTEM, text, model=self._model, max_tokens=MAX_REWRITE_TOKENS
            )
        except UpstreamLLMError as exc:
            log.warning("rewrite_failed", error=str(exc))
            return text
        return rewritten.strip() or text
