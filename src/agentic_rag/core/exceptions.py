"""Application error hierarchy. Caught once at the API boundary and mapped to HTTP codes."""


class AppError(Exception):
    """Base class for every error the application raises on purpose."""

    status_code: int = 500

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        if status_code is not None:
            self.status_code = status_code


class ConfigError(AppError):
    """Misconfiguration detected at startup."""


class RetrievalError(AppError):
    """Vector store or sparse search failed."""

    status_code = 503


class UpstreamLLMError(AppError):
    """An LLM provider returned an error or timed out."""

    status_code = 502

    def __init__(self, provider: str, status: int, detail: str = "") -> None:
        super().__init__(f"{provider} returned {status}: {detail}".rstrip(": "))
        self.provider = provider
        self.status = status


class IngestionError(AppError):
    """A document could not be parsed, chunked or indexed."""


class NotFoundError(AppError):
    """Requested entity does not exist."""

    status_code = 404


class ValidationError(AppError):
    """Request failed domain validation (not pydantic schema validation)."""

    status_code = 422
