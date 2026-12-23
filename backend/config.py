"""Application configuration loaded exclusively from environment variables."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env", override=False)

_PLACEHOLDER_KEYS = {
    "",
    "your_gemini_api_key_here",
    "YOUR_GEMINI_API_KEY",
    "changeme",
    "replace_me",
}


class Settings(BaseModel):
    """Runtime settings parsed from environment variables."""

    gemini_api_key: str = Field(default="")
    gemini_model: str = Field(default="gemini-3.5-flash-lite")
    gemini_eval_model: str = Field(default="")
    gemini_timeout_seconds: float = Field(default=20.0, ge=2.0, le=120.0)
    gemini_max_retries: int = Field(default=2, ge=0, le=5)

    tts_provider: Literal["edge", "elevenlabs", "browser"] = Field(default="edge")
    edge_tts_voice: str = Field(default="en-GB-HollieNeural")
    edge_tts_rate: str = Field(default="-10%")
    edge_tts_pitch: str = Field(default="-3Hz")

    elevenlabs_api_key: str = Field(default="")
    elevenlabs_voice_id: str = Field(default="")

    recent_turn_window: int = Field(default=6, ge=2, le=20)
    summary_trigger_turns: int = Field(default=4, ge=2, le=20)

    app_host: str = Field(default="127.0.0.1")
    app_port: int = Field(default=8000, ge=1, le=65535)
    allowed_origins: list[str] = Field(
        default_factory=lambda: ["http://127.0.0.1:8000", "http://localhost:8000"]
    )
    log_level: str = Field(default="INFO")
    max_sessions: int = Field(default=200, ge=10, le=2000)

    @property
    def is_ai_configured(self) -> bool:
        return self.gemini_api_key.strip() not in _PLACEHOLDER_KEYS

    @property
    def effective_eval_model(self) -> str:
        return self.gemini_eval_model.strip() or self.gemini_model

    @property
    def is_elevenlabs_configured(self) -> bool:
        return bool(self.elevenlabs_api_key.strip() and self.elevenlabs_voice_id.strip())

    def safe_public_summary(self) -> dict[str, object]:
        """Return non-sensitive config info safe to expose to the frontend."""
        return {
            "ai_configured": self.is_ai_configured,
            "model": self.gemini_model,
            "eval_model": self.effective_eval_model,
            "tts_provider": self.tts_provider,
            "tts_voice": (
                self.edge_tts_voice
                if self.tts_provider == "edge"
                else ("elevenlabs" if self.tts_provider == "elevenlabs" else "browser")
            ),
            "elevenlabs_configured": self.is_elevenlabs_configured,
        }


def load_settings_from_env() -> Settings:
    """Build Settings from current process environment."""
    raw_origins = os.getenv(
        "ALLOWED_ORIGINS", "http://127.0.0.1:8000,http://localhost:8000"
    )
    origins = [o.strip() for o in raw_origins.split(",") if o.strip()]

    raw_tts = os.getenv("TTS_PROVIDER", "edge").strip().lower()
    if raw_tts not in {"edge", "elevenlabs", "browser"}:
        raw_tts = "edge"

    return Settings(
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
        or "gemini-3.5-flash-lite",
        gemini_eval_model=os.getenv("GEMINI_EVAL_MODEL", "").strip(),
        gemini_timeout_seconds=float(os.getenv("GEMINI_TIMEOUT_SECONDS", "20")),
        gemini_max_retries=int(os.getenv("GEMINI_MAX_RETRIES", "2")),
        tts_provider=raw_tts,  # type: ignore[arg-type]
        edge_tts_voice=os.getenv("EDGE_TTS_VOICE", "en-GB-HollieNeural").strip()
        or "en-GB-HollieNeural",
        edge_tts_rate=os.getenv("EDGE_TTS_RATE", "-10%").strip() or "-10%",
        edge_tts_pitch=os.getenv("EDGE_TTS_PITCH", "-3Hz").strip() or "-3Hz",
        elevenlabs_api_key=os.getenv("ELEVENLABS_API_KEY", "").strip(),
        elevenlabs_voice_id=os.getenv("ELEVENLABS_VOICE_ID", "").strip(),
        recent_turn_window=int(os.getenv("RECENT_TURN_WINDOW", "6")),
        summary_trigger_turns=int(os.getenv("SUMMARY_TRIGGER_TURNS", "4")),
        app_host=os.getenv("APP_HOST", "127.0.0.1").strip() or "127.0.0.1",
        app_port=int(os.getenv("APP_PORT", "8000")),
        allowed_origins=origins,
        log_level=os.getenv("LOG_LEVEL", "INFO").strip().upper() or "INFO",
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Cached global settings singleton."""
    return load_settings_from_env()
