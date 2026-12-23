"""Tests for structured memory state, fact deduplication, and rolling summarisation."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.memory import SessionStore
from backend.models import MargaretTurnOutput
from tests.conftest import FakeAIProvider


def test_memory_tracks_facts_trust_and_refusals():
    store = SessionStore()
    session = store.create_session()
    session.apply_margaret_update(
        MargaretTurnOutput(
            dialogue="I don't want to feel cold.",
            emotional_state="anxious",
            communication_style="respectful",
            observed_behaviors=["empathy", "asked_permission"],
            trust_delta=2,
            new_facts=["dislikes cold bathroom", "Dislikes Cold Bathroom"],
            refusal_expressed=True,
            consent_status="refused",
            coercion_detected=False,
        )
    )
    assert session.trust_level == 2
    assert session.emotional_state == "anxious"
    assert session.refusal_count == 1
    assert session.respectful_turns == 1
    assert len(session.facts_remembered) == 1  # case-insensitive dedupe

    # Trust is clamped to [-5, 5]
    for _ in range(5):
        session.apply_margaret_update(
            MargaretTurnOutput(
                dialogue="No.",
                emotional_state="defensive",
                communication_style="rushed_or_forceful",
                trust_delta=-2,
                refusal_expressed=True,
                consent_status="refused",
                coercion_detected=True,
            )
        )
    assert session.trust_level == -5
    assert session.coercion_count == 5
    assert session.forceful_turns == 5


def test_rolling_summarization_triggers_and_prunes_context(client: TestClient, fake_ai: FakeAIProvider):
    # test_settings sets recent_turn_window=2, summary_trigger_turns=2 => threshold 8 msgs
    sid = client.post("/api/session/start").json()["session_id"]  # 1 initial msg
    summaries_seen = 0
    for i in range(4):
        r = client.post("/api/chat", json={"session_id": sid, "message": f"Turn {i}: I understand, no rush."})
        assert r.status_code == 200
        if r.json()["summary_updated"]:
            summaries_seen += 1

    assert summaries_seen >= 1
    assert any(call[0] == "summary" for call in fake_ai.calls)

    # Confirm rolling summary is present inside Margaret's subsequent prompt context
    margaret_calls = [c for c in fake_ai.calls if c[0] == "margaret"]
    assert margaret_calls
    session = client.app.state.services.store.get_session(sid)  # type: ignore[attr-defined]
    assert session.rolling_summary != ""
    assert "Earlier summary:" in session.build_recent_context(2)
