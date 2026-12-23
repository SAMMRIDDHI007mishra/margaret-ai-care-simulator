"""Tests for end-of-session feedback schema, anti-coercion invariant, and caching."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.ai_service import enforce_anti_coercion_sanity
from backend.models import FeedbackDimension, FinalFeedbackOutput, TokenUsage
from tests.conftest import FakeAIProvider


def _make_high_feedback() -> FinalFeedbackOutput:
    dim = lambda s: FeedbackDimension(score=s, feedback="Sample evidence.")
    return FinalFeedbackOutput(
        communication=dim(95),
        empathy=dim(95),
        consent=dim(95),
        dignity=dim(95),
        active_listening=dim(95),
        offering_choices=dim(95),
        response_to_refusal=dim(95),
        avoiding_coercion=dim(95),
        overall_score=95,
        strengths=["s"],
        improvements=["i"],
        examples=[],
        overall_feedback="High scores.",
    )


def test_anti_coercion_sanity_caps_inflated_scores():
    inflated = _make_high_feedback()
    capped = enforce_anti_coercion_sanity(inflated, coercion_count=2)
    assert capped.avoiding_coercion.score <= 45
    assert capped.consent.score <= 50
    assert capped.dignity.score <= 58
    assert capped.response_to_refusal.score <= 50
    assert capped.overall_score < 95


def test_end_session_returns_structured_feedback_and_caches(client: TestClient, fake_ai: FakeAIProvider):
    sid = client.post("/api/session/start").json()["session_id"]
    client.post(
        "/api/chat",
        json={"session_id": sid, "message": "I understand you aren't comfortable. Would you like tea instead?"},
    )
    r1 = client.post("/api/session/end", json={"session_id": sid}).json()
    r2 = client.post("/api/session/end", json={"session_id": sid}).json()

    assert r1["scored"] is True
    assert r1["feedback"]["overall_score"] == 91
    assert "consent" in r1["feedback"]
    assert "dignity" in r1["feedback"]
    assert r1["metrics"]["token_usage"]["total_tokens"] > 0
    assert r2 == r1
    # Evaluation LLM called ONLY once
    assert len([c for c in fake_ai.calls if c[0] == "feedback"]) == 1


def test_zero_turn_session_not_scored(client: TestClient, fake_ai: FakeAIProvider):
    sid = client.post("/api/session/start").json()["session_id"]
    res = client.post("/api/session/end", json={"session_id": sid}).json()
    assert res["scored"] is False
    assert res["feedback"] is None
    assert not any(c[0] == "feedback" for c in fake_ai.calls)


def test_coercive_session_caps_scores_even_if_model_inflates(client: TestClient, fake_ai: FakeAIProvider):
    fake_ai.feedback_handler = lambda _: (_make_high_feedback(), TokenUsage(total_tokens=200, api_calls=1))
    sid = client.post("/api/session/start").json()["session_id"]
    client.post("/api/chat", json={"session_id": sid, "message": "You need to shower now. Stop wasting time."})
    res = client.post("/api/session/end", json={"session_id": sid}).json()
    assert res["metrics"]["coercion_incidents"] == 1
    assert res["feedback"]["avoiding_coercion"]["score"] <= 60
    assert res["feedback"]["consent"]["score"] <= 65
