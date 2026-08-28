"""Anthropic Messages API client behind the ``LLMClient`` port."""

import anthropic
from tenacity import (
    AsyncRetrying,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from agentic_rag.core.exceptions import UpstreamLLMError

MAX_ATTEMPTS = 3
# Only what the gateway can plausibly recover from: throttling, server faults, transport.
_RETRYABLE = (anthropic.RateLimitError, anthropic.InternalServerError, anthropic.APIConnectionError)


def _is_retryable(exc: BaseException) -> bool:
    return isinstance(exc, _RETRYABLE)


class AnthropicLLMClient:
    """Thin wrapper: one ``complete`` call, retries, errors mapped to ``UpstreamLLMError``."""

    def __init__(self, api_key: str, default_model: str, base_url: str | None = None) -> None:
        # ``base_url`` lets this point at an LLM gateway (logging, budgets) later without
        # touching services. SDK retries are disabled so tenacity owns the policy; two
        # nested retry loops would multiply the worst-case latency.
        self._client = anthropic.AsyncAnthropic(api_key=api_key, base_url=base_url, max_retries=0)
        self._default_model = default_model

    async def complete(
        self, system: str, user: str, *, model: str | None = None, max_tokens: int = 1024
    ) -> str:
        """Return the concatenated text blocks of one assistant turn.

        Raises:
            UpstreamLLMError: After retries are exhausted or on a non-retryable API error.
        """
        try:
            async for attempt in AsyncRetrying(
                stop=stop_after_attempt(MAX_ATTEMPTS),
                wait=wait_exponential_jitter(initial=1, max=10),
                retry=retry_if_exception(_is_retryable),
                reraise=True,
            ):
                with attempt:
                    response = await self._client.messages.create(
                        model=model or self._default_model,
                        max_tokens=max_tokens,
                        system=system,
                        messages=[{"role": "user", "content": user}],
                    )
                    return "".join(b.text for b in response.content if b.type == "text")
        except anthropic.APIStatusError as exc:
            raise UpstreamLLMError("anthropic", exc.status_code, exc.message) from exc
        except anthropic.APIConnectionError as exc:
            raise UpstreamLLMError("anthropic", 503, str(exc)) from exc
        raise UpstreamLLMError("anthropic", 500, "retry loop exited without a response")

    async def close(self) -> None:
        """Release the underlying HTTP connection pool."""
        await self._client.close()
