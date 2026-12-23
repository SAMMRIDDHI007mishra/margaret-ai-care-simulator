"""Modular Text-to-Speech voice provider layer and dialogue sanitizer."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Protocol

import httpx

from backend.config import Settings

logger = logging.getLogger(__name__)

# Patterns that must never be spoken aloud (debug labels, JSON, stage directions, markdown)
_JSON_BLOCK_RE = re.compile(r"\{[^{}]*\}", re.DOTALL)
_BRACKET_NOTE_RE = re.compile(r"\[[^\]]*\]")
_PAREN_STAGE_RE = re.compile(
    r"\((?:sighs?|pauses?|softly|quietly|hesitates?|nervously|smiles?|frowns?|laughs?|whispers?|looks?\s+[^)]{0,30}|tone[^)]{0,30})\)",
    re.IGNORECASE,
)
_SPEAKER_PREFIX_RE = re.compile(r"^(?:margaret|dialogue|reply|response)\s*:\s*", re.IGNORECASE)
_MARKDOWN_RE = re.compile(r"[*_`~#]+")
_MULTI_SPACE_RE = re.compile(r"\s+")


def sanitize_for_speech(text: str) -> str:
    """Strip any stray JSON, stage directions, markdown, or labels so only dialogue is spoken."""
    cleaned = text.strip()
    if cleaned.startswith("{") and cleaned.endswith("}"):
        return ""
    cleaned = _JSON_BLOCK_RE.sub(" ", cleaned)
    cleaned = _BRACKET_NOTE_RE.sub(" ", cleaned)
    cleaned = _PAREN_STAGE_RE.sub(" ", cleaned)
    cleaned = _SPEAKER_PREFIX_RE.sub("", cleaned)
    cleaned = _MARKDOWN_RE.sub("", cleaned)
    # Remove quotes wrapping the entire line
    if len(cleaned) >= 2 and cleaned[0] == '"' and cleaned[-1] == '"':
        cleaned = cleaned[1:-1]
    cleaned = _MULTI_SPACE_RE.sub(" ", cleaned).strip()
    return cleaned


@dataclass
class SynthesisResult:
    audio_bytes: bytes | None
    content_type: str
    provider_used: str
    fallback_to_browser: bool = False
    fallback_reason: str | None = None


class VoiceProviderProtocol(Protocol):
    name: str

    async def synthesize(
        self, text: str, voice: str | None = None, rate: str | None = None
    ) -> SynthesisResult: ...


class BrowserOnlyVoiceProvider:
    """Signals the frontend to use the browser Web Speech API."""

    name = "browser"

    async def synthesize(
        self, text: str, voice: str | None = None, rate: str | None = None
    ) -> SynthesisResult:
        return SynthesisResult(
            audio_bytes=None,
            content_type="",
            provider_used="browser",
            fallback_to_browser=True,
            fallback_reason="Browser speech synthesis configured.",
        )


class EdgeTTSProvider:
    """High-quality neural female voice synthesis via edge-tts (no API key required)."""

    name = "edge"

    def __init__(self, default_voice: str, default_rate: str = "-10%", default_pitch: str = "-3Hz") -> None:
        self._default_voice = default_voice
        self._default_rate = default_rate
        self._default_pitch = default_pitch
        self._cache: dict[tuple[str, str, str], bytes] = {}
        self._cache_order: list[tuple[str, str, str]] = []
        self._max_cache_items = 32

    async def synthesize(
        self, text: str, voice: str | None = None, rate: str | None = None
    ) -> SynthesisResult:
        safe_text = sanitize_for_speech(text)
        if not safe_text:
            return SynthesisResult(
                audio_bytes=None,
                content_type="",
                provider_used="edge",
                fallback_to_browser=True,
                fallback_reason="Nothing speakable after sanitization.",
            )

        selected_voice = (voice or self._default_voice).strip()
        # Validate simple voice identifier pattern
        if not re.fullmatch(r"[A-Za-z0-9\-]+", selected_voice):
            selected_voice = self._default_voice

        selected_rate = (rate or self._default_rate).strip()
        if not re.fullmatch(r"[+-]?\d{1,2}%", selected_rate):
            selected_rate = self._default_rate

        cache_key = (safe_text, selected_voice, selected_rate)
        if cache_key in self._cache:
            return SynthesisResult(
                audio_bytes=self._cache[cache_key],
                content_type="audio/mpeg",
                provider_used="edge",
                fallback_to_browser=False,
            )

        import asyncio

        last_exc: Exception | None = None
        for attempt in range(1, 4):
            try:
                import edge_tts

                communicator = edge_tts.Communicate(
                    text=safe_text,
                    voice=selected_voice,
                    rate=selected_rate,
                    pitch=self._default_pitch,
                )
                chunks: list[bytes] = []
                async for chunk in communicator.stream():
                    if chunk.get("type") == "audio" and chunk.get("data"):
                        chunks.append(chunk["data"])
                audio = b"".join(chunks)
                if not audio:
                    raise RuntimeError("Empty audio stream returned by edge-tts.")
                self._cache[cache_key] = audio
                self._cache_order.append(cache_key)
                while len(self._cache_order) > self._max_cache_items:
                    oldest = self._cache_order.pop(0)
                    self._cache.pop(oldest, None)
                return SynthesisResult(
                    audio_bytes=audio,
                    content_type="audio/mpeg",
                    provider_used="edge",
                    fallback_to_browser=False,
                )
            except Exception as exc:
                last_exc = exc
                if attempt < 3:
                    await asyncio.sleep(0.2 * attempt)
                    continue
        logger.warning(
            "edge-tts synthesis failed (%s); falling back to browser TTS.",
            type(last_exc).__name__,
        )
        return SynthesisResult(
            audio_bytes=None,
            content_type="",
            provider_used="edge",
            fallback_to_browser=True,
            fallback_reason="Neural voice service temporarily unavailable; using browser voice.",
        )


class ElevenLabsTTSProvider:
    """Optional ElevenLabs TTS provider used only when configured with API key + voice ID."""

    name = "elevenlabs"

    def __init__(self, api_key: str, voice_id: str) -> None:
        self._api_key = api_key
        self._voice_id = voice_id

    async def synthesize(
        self, text: str, voice: str | None = None, rate: str | None = None
    ) -> SynthesisResult:
        safe_text = sanitize_for_speech(text)
        if not safe_text:
            return SynthesisResult(
                audio_bytes=None,
                content_type="",
                provider_used="elevenlabs",
                fallback_to_browser=True,
                fallback_reason="Nothing speakable after sanitization.",
            )
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{self._voice_id}"
        headers = {
            "xi-api-key": self._api_key,
            "Accept": "audio/mpeg",
            "Content-Type": "application/json",
        }
        payload = {
            "text": safe_text,
            "model_id": "eleven_turbo_v2_5",
            "voice_settings": {"stability": 0.65, "similarity_boost": 0.75, "speed": 0.9},
        }
        try:
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(url, headers=headers, json=payload)
                resp.raise_for_status()
                return SynthesisResult(
                    audio_bytes=resp.content,
                    content_type="audio/mpeg",
                    provider_used="elevenlabs",
                    fallback_to_browser=False,
                )
        except Exception as exc:
            logger.warning("ElevenLabs synthesis failed (%s); falling back to browser TTS.", type(exc).__name__)
            return SynthesisResult(
                audio_bytes=None,
                content_type="",
                provider_used="elevenlabs",
                fallback_to_browser=True,
                fallback_reason="Premium TTS unavailable; using browser voice.",
            )


def build_voice_provider(settings: Settings) -> VoiceProviderProtocol:
    """Factory returning the configured TTS provider with safe fallback."""
    if settings.tts_provider == "elevenlabs" and settings.is_elevenlabs_configured:
        return ElevenLabsTTSProvider(
            api_key=settings.elevenlabs_api_key,
            voice_id=settings.elevenlabs_voice_id,
        )
    if settings.tts_provider == "edge":
        return EdgeTTSProvider(
            default_voice=settings.edge_tts_voice,
            default_rate=settings.edge_tts_rate,
            default_pitch=settings.edge_tts_pitch,
        )
    return BrowserOnlyVoiceProvider()
