"""Tests for FastAPI endpoints, input validation, idempotency, and session reset."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import FakeAIProvider


def test_health_never_exposes_api_key(client: TestClient):
    resp = client.get("/api/health")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "ok"
    assert "gemini_api_key" not in data
    assert "test-fake-key-not-real" not in str(data)


def test_security_headers_present(client: TestClient):
    resp = client.get("/api/health")
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Referrer-Policy"] == "no-referrer"


def test_start_session_uses_zero_llm_calls(client: TestClient, fake_ai: FakeAIProvider):
    resp = client.post("/api/session/start")
    assert resp.status_code == 200
    data = resp.json()
    assert data["status"] == "active"
    assert data["resident"]["name"] == "Margaret"
    assert data["resident"]["age"] == 82
    assert data["opening_message"]
    assert fake_ai.calls == []


def test_invalid_inputs_rejected(client: TestClient):
    assert client.post("/api/chat", json={"session_id": "short", "message": "hi"}).status_code == 422
    started = client.post("/api/session/start").json()
    sid = started["session_id"]
    assert client.post("/api/chat", json={"session_id": sid, "message": "   "}).status_code == 422
    assert client.post("/api/chat", json={"session_id": sid, "message": "a" * 1600}).status_code == 422
    assert client.post("/api/chat", json={"session_id": "nonexistent123", "message": "Hello"}).status_code == 404


def test_idempotency_prevents_duplicate_llm_calls(client: TestClient, fake_ai: FakeAIProvider):
    sid = client.post("/api/session/start").json()["session_id"]
    payload = {"session_id": sid, "message": "Hello Margaret, how are you?", "client_turn_id": "turn-abc-1"}
    r1 = client.post("/api/chat", json=payload)
    r2 = client.post("/api/chat", json=payload)
    assert r1.status_code == 200
    assert r2.status_code == 200
    assert r1.json()["reply"] == r2.json()["reply"]
    assert r1.json()["duplicate_turn"] is False
    assert r2.json()["duplicate_turn"] is True
    # Only 1 safety + 1 margaret call total across both requests
    assert len([c for c in fake_ai.calls if c[0] == "margaret"]) == 1


def test_reset_wipes_old_session_with_zero_llm_calls(client: TestClient, fake_ai: FakeAIProvider):
    sid = client.post("/api/session/start").json()["session_id"]
    client.post("/api/chat", json={"session_id": sid, "message": "Hello Margaret."})
    fake_ai.calls.clear()

    reset = client.post("/api/session/reset", json={"session_id": sid})
    assert reset.status_code == 200
    new_sid = reset.json()["session"]["session_id"]
    assert new_sid != sid
    assert fake_ai.calls == []
    # Old session no longer exists
    assert client.post("/api/chat", json={"session_id": sid, "message": "Still there?"}).status_code == 404


def test_chat_after_completed_session_returns_409(client: TestClient):
    sid = client.post("/api/session/start").json()["session_id"]
    client.post("/api/chat", json={"session_id": sid, "message": "I understand you aren't comfortable."})
    ended = client.post("/api/session/end", json={"session_id": sid})
    assert ended.status_code == 200
    after = client.post("/api/chat", json={"session_id": sid, "message": "One more thing"})
    assert after.status_code == 409


def test_frontend_index_served(client: TestClient):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "Margaret" in resp.text
