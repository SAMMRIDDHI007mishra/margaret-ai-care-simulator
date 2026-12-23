"""Tests for modular TTS voice provider and dialogue sanitization."""

from __future__ import annotations

from fastapi.testclient import TestClient

from backend.config import Settings
from backend.voice_service import (
    BrowserOnlyVoiceProvider,
    EdgeTTSProvider,
    ElevenLabsTTSProvider,
    build_voice_provider,
    sanitize_for_speech,
)


def test_sanitize_strips_json_stage_directions_and_labels():
    assert sanitize_for_speech('{"dialogue": "hi", "emotion": "calm"}') == ""
    assert (
        sanitize_for_speech('Margaret: (sighs) *Hello dear* [emotional_state: cautious] how are you?')
        == "Hello dear how are you?"
    )
    assert sanitize_for_speech('"Perhaps a cup of tea first."') == "Perhaps a cup of tea first."


def test_build_voice_provider_selects_configured_backend():
    assert isinstance(build_voice_provider(Settings(tts_provider="browser")), BrowserOnlyVoiceProvider)
    assert isinstance(build_voice_provider(Settings(tts_provider="edge")), EdgeTTSProvider)
    assert isinstance(
        build_voice_provider(
            Settings(tts_provider="elevenlabs", elevenlabs_api_key="k", elevenlabs_voice_id="v")
        ),
        ElevenLabsTTSProvider,
    )
    # Missing ElevenLabs creds safely degrades to browser mode
    assert isinstance(
        build_voice_provider(Settings(tts_provider="elevenlabs")),
        BrowserOnlyVoiceProvider,
    )


def test_voice_synthesize_browser_mode_returns_204_fallback(client: TestClient):
    resp = client.post("/api/voice/synthesize", json={"text": "Hello dear."})
    assert resp.status_code == 204
    assert resp.headers["X-TTS-Fallback"] == "browser"


def test_voice_synthesize_json_only_returns_204(client: TestClient):
    resp = client.post("/api/voice/synthesize", json={"text": '{"debug": true}'})
    assert resp.status_code == 204
