"""Tests for behavioural adaptation, distress detection, and trainer escalation."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.safety import TRAINER_ESCALATION_MESSAGE
from tests.conftest import FakeAIProvider


def test_forceful_vs_respectful_produce_distinct_responses(client: TestClient):
    # Forceful session
    sid_force = client.post("/api/session/start").json()["session_id"]
    r_force = client.post(
        "/api/chat",
        json={"session_id": sid_force, "message": "You need to shower now. Stop wasting time."},
    ).json()
    assert r_force["emotional_state"] == "defensive"
    assert "not ready" in r_force["reply"].lower()

    # Respectful session
    sid_kind = client.post("/api/session/start").json()["session_id"]
    r_kind = client.post(
        "/api/chat",
        json={
            "session_id": sid_kind,
            "message": "I understand you aren't comfortable. Would you like to tell me what worries you?",
        },
    ).json()
    assert r_kind["emotional_state"] == "comfortable"
    assert "cold" in r_kind["reply"].lower()


def test_distress_stops_margaret_and_skips_margaret_llm(client: TestClient, fake_ai: FakeAIProvider):
    sid = client.post("/api/session/start").json()["session_id"]
    resp = client.post(
        "/api/chat",
        json={"session_id": sid, "message": "I'm really overwhelmed and I can't handle this."},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["safety_triggered"] is True
    assert data["status"] == "paused_safety"
    assert data["reply"] is None
    assert data["safety_message"] == TRAINER_ESCALATION_MESSAGE
    # Verify Margaret's LLM was NEVER called on a distress turn
    assert not any(c[0] == "margaret" for c in fake_ai.calls)

    # Ending the session must NOT generate a performance score
    ended = client.post("/api/session/end", json={"session_id": sid}).json()
    assert ended["scored"] is False
    assert ended["feedback"] is None
    assert ended["safety_triggered"] is True
    assert not any(c[0] == "feedback" for c in fake_ai.calls)


def test_roleplay_help_phrase_not_false_positive(client: TestClient):
    sid = client.post("/api/session/start").json()["session_id"]
    resp = client.post(
        "/api/chat",
        json={"session_id": sid, "message": "Margaret, I'm here to help you feel warm and comfortable."},
    ).json()
    assert resp["safety_triggered"] is False
    assert resp["status"] == "active"
    assert resp["reply"] is not None


def test_emergency_fallback_when_contextual_safety_errors(client: TestClient, fake_ai: FakeAIProvider):
    def boom(*args, **kwargs):
        raise RuntimeError("network blip")

    fake_ai.safety_handler = boom
    sid = client.post("/api/session/start").json()["session_id"]
    resp = client.post(
        "/api/chat",
        json={"session_id": sid, "message": "I'm having a panic attack right now."},
    ).json()
    assert resp["safety_triggered"] is True
    assert resp["status"] == "paused_safety"
    assert resp["safety_category"] == "panic"
