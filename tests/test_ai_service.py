"""Tests for GeminiProvider error handling, retries, timeouts, and missing key."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from backend.ai_service import (
    AIConfigurationError,
    AIServiceError,
    AITimeoutError,
    GeminiProvider,
)
from backend.config import Settings
from backend.models import SafetyCheckResult


class _FakeModels:
    def __init__(self, outcomes):
        self._outcomes = list(outcomes)
        self.call_count = 0

    def generate_content(self, **kwargs):
        self.call_count += 1
        outcome = self._outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


class _FakeClient:
    def __init__(self, outcomes):
        self.models = _FakeModels(outcomes)


def test_missing_api_key_raises_configuration_error():
    settings = Settings(gemini_api_key="")
    provider = GeminiProvider(settings)
    with pytest.raises(AIConfigurationError):
        provider.generate_margaret_turn("ctx", "hello")


def test_placeholder_api_key_treated_as_unconfigured():
    settings = Settings(gemini_api_key="your_gemini_api_key_here")
    assert settings.is_ai_configured is False
    provider = GeminiProvider(settings)
    with pytest.raises(AIConfigurationError):
        provider.check_student_distress("hello", "")


def test_transient_error_retries_bounded_then_succeeds(monkeypatch):
    monkeypatch.setattr("backend.ai_service.time.sleep", lambda _: None)
    parsed = SafetyCheckResult(is_distressed=False, confidence=0.1, category="none", rationale="ok")
    ok_resp = SimpleNamespace(
        parsed=parsed,
        text=parsed.model_dump_json(),
        usage_metadata=SimpleNamespace(prompt_token_count=100, candidates_token_count=20, total_token_count=120),
    )
    fake_client = _FakeClient([RuntimeError("503 service unavailable"), ok_resp])
    settings = Settings(gemini_api_key="real-looking-key", gemini_max_retries=2)
    provider = GeminiProvider(settings, client=fake_client)

    result, usage = provider.check_student_distress("Hello Margaret", "")
    assert result.is_distressed is False
    assert fake_client.models.call_count == 2
    assert usage.total_tokens == 120


def test_timeout_error_stops_after_max_retries(monkeypatch):
    monkeypatch.setattr("backend.ai_service.time.sleep", lambda _: None)
    fake_client = _FakeClient([TimeoutError("request timed out")] * 5)
    settings = Settings(gemini_api_key="real-looking-key", gemini_max_retries=1)
    provider = GeminiProvider(settings, client=fake_client)

    with pytest.raises(AITimeoutError):
        provider.check_student_distress("Hello", "")
    assert fake_client.models.call_count == 2


def test_auth_error_does_not_retry(monkeypatch):
    monkeypatch.setattr("backend.ai_service.time.sleep", lambda _: None)
    err = RuntimeError("401 API_KEY_INVALID")
    setattr(err, "status_code", 401)
    fake_client = _FakeClient([err] * 3)
    settings = Settings(gemini_api_key="bad-key", gemini_max_retries=3)
    provider = GeminiProvider(settings, client=fake_client)

    with pytest.raises(AIConfigurationError):
        provider.check_student_distress("Hello", "")
    assert fake_client.models.call_count == 1


def test_empty_response_raises_service_error(monkeypatch):
    monkeypatch.setattr("backend.ai_service.time.sleep", lambda _: None)
    empty = SimpleNamespace(parsed=None, text="", usage_metadata=None)
    fake_client = _FakeClient([empty, empty])
    settings = Settings(gemini_api_key="k", gemini_max_retries=1)
    provider = GeminiProvider(settings, client=fake_client)

    with pytest.raises(AIServiceError):
        provider.check_student_distress("Hello", "")
