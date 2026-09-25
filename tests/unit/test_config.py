import pytest
from pydantic import ValidationError

from agentic_rag.core.config import Settings, get_settings


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    # Run from an empty dir so a developer's .env cannot leak into the test.
    monkeypatch.chdir(tmp_path)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_missing_api_key_fails_fast(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(ValidationError) as exc:
        get_settings()
    assert "anthropic_api_key" in str(exc.value)


def test_settings_load_with_key_and_defaults(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    s = get_settings()
    assert s.anthropic_api_key.get_secret_value() == "sk-test"
    assert s.rrf_k == 60
    assert s.rerank_top_k == 8
    assert s.env == "dev"
    assert get_settings() is s  # cached


def test_secret_is_not_printed(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-super-secret")
    assert "sk-super-secret" not in repr(Settings())


def test_out_of_range_knob_is_rejected(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("RERANK_TOP_K", "500")
    with pytest.raises(ValidationError):
        Settings()
