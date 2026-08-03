"""Typed settings loaded from the environment. Fails fast at startup on missing keys."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Single source of configuration. Every knob the app reads lives here."""

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # LLM
    anthropic_api_key: SecretStr
    # Point at the llm-gateway project (http://localhost:8080) to get rate limits, fallback,
    # caching and cost metering for free; None calls Anthropic directly.
    anthropic_base_url: str | None = None
    llm_model: str = "claude-sonnet-5-5"
    rewriter_model: str = "claude-haiku-5-5"
    judge_model: str = "claude-sonnet-5-5"

    # Stores
    qdrant_url: str = "http://localhost:6333"
    qdrant_collection: str = "rbi_circulars"
    database_url: str = "postgresql+asyncpg://rag:rag@localhost:5432/rag"
    redis_url: str = "redis://localhost:6379/0"

    # Local models
    embedding_model: str = "BAAI/bge-m3"
    reranker_model: str = "BAAI/bge-reranker-v2-m3"

    # Retrieval knobs
    retrieval_top_k: int = Field(default=50, ge=1, le=500)
    rerank_top_k: int = Field(default=8, ge=1, le=50)
    rrf_k: int = Field(default=60, ge=1)
    semantic_cache_threshold: float = Field(default=0.95, ge=0.0, le=1.0)

    # App
    log_level: str = "INFO"
    env: Literal["dev", "test", "prod"] = "dev"


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return the process-wide settings instance (validated once)."""
    return Settings()  # type: ignore[call-arg]  # pydantic-settings fills from env
