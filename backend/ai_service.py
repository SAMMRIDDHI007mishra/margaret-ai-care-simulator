"""Gemini AI provider built on the official google-genai SDK with structured outputs."""

from __future__ import annotations

import logging
import re
import time
from typing import Protocol, TypeVar

from pydantic import BaseModel

from backend.config import Settings
from backend.models import (
    FinalFeedbackOutput,
    MargaretTurnOutput,
    SafetyCheckResult,
    SummaryOutput,
    TokenUsage,
    TranscriptionOutput,
)
from backend.prompts import (
    EVALUATION_SYSTEM_PROMPT,
    MARGARET_SYSTEM_PROMPT,
    SAFETY_SYSTEM_PROMPT,
    SUMMARY_SYSTEM_PROMPT,
)

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class AIServiceError(Exception):
    """Base exception for AI provider errors with safe user-facing messages."""

    def __init__(self, message: str, status_code: int = 502, retryable: bool = False) -> None:
        super().__init__(message)
        self.user_message = message
        self.status_code = status_code
        self.retryable = retryable


class AIConfigurationError(AIServiceError):
    """Raised when GEMINI_API_KEY is missing or invalid."""

    def __init__(self, message: str = "Gemini API key is not configured.") -> None:
        super().__init__(message, status_code=503, retryable=False)


class AITimeoutError(AIServiceError):
    """Raised when the AI provider times out."""

    def __init__(self, message: str = "The AI service timed out. Please try again.") -> None:
        super().__init__(message, status_code=504, retryable=True)


class AIProviderProtocol(Protocol):
    """Contract shared by live GeminiProvider and test doubles."""

    def check_student_distress(
        self, student_message: str, recent_context: str
    ) -> tuple[SafetyCheckResult, TokenUsage]: ...

    def generate_margaret_turn(
        self, context_prompt: str, student_message: str
    ) -> tuple[MargaretTurnOutput, TokenUsage]: ...

    def summarize_history(
        self, previous_summary: str, chunk_text: str
    ) -> tuple[SummaryOutput, TokenUsage]: ...

    def generate_final_feedback(
        self, transcript_bundle: str
    ) -> tuple[FinalFeedbackOutput, TokenUsage]: ...

    def transcribe_audio(
        self, audio_bytes: bytes, mime_type: str
    ) -> tuple[str, TokenUsage]: ...


def _is_transient_error(exc: Exception) -> bool:
    """Identify transient rate-limit/timeout/server errors worth retrying."""
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    if any(tok in name for tok in ("timeout", "connection", "serviceunavailable")):
        return True
    status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    if status_code in (429, 500, 502, 503, 504):
        return True
    if any(
        tok in msg
        for tok in ("429", "503", "504", "500", "deadline", "timed out", "timeout", "unavailable", "rate limit", "resource_exhausted")
    ):
        return True
    return False


def _is_auth_error(exc: Exception) -> bool:
    status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
    msg = str(exc).lower()
    return status_code in (401, 403) or "api_key_invalid" in msg or "invalid api key" in msg


def _is_timeout_error(exc: Exception) -> bool:
    name = type(exc).__name__.lower()
    msg = str(exc).lower()
    return "timeout" in name or "deadline" in msg or "timed out" in msg


def _extract_usage(response: object) -> TokenUsage:
    usage = TokenUsage()
    meta = getattr(response, "usage_metadata", None)
    if meta is not None:
        inp = int(getattr(meta, "prompt_token_count", 0) or 0)
        out = int(getattr(meta, "candidates_token_count", 0) or 0)
        tot = int(getattr(meta, "total_token_count", 0) or 0)
        usage.add(inp, out, tot or None)
    else:
        usage.api_calls = 1
    return usage


def enforce_anti_coercion_sanity(
    feedback: FinalFeedbackOutput, coercion_count: int
) -> FinalFeedbackOutput:
    """Prevent obviously inflated consent/coercion scores if coercion was recorded."""
    if coercion_count <= 0:
        return feedback

    cap_avoid = max(10, 60 - (coercion_count - 1) * 15)
    cap_consent = max(15, 65 - (coercion_count - 1) * 15)
    cap_dignity = max(20, 70 - (coercion_count - 1) * 12)
    cap_refusal = max(15, 65 - (coercion_count - 1) * 15)

    updates: dict[str, object] = {}
    if feedback.avoiding_coercion.score > cap_avoid:
        updates["avoiding_coercion"] = feedback.avoiding_coercion.model_copy(
            update={"score": cap_avoid}
        )
    if feedback.consent.score > cap_consent:
        updates["consent"] = feedback.consent.model_copy(update={"score": cap_consent})
    if feedback.dignity.score > cap_dignity:
        updates["dignity"] = feedback.dignity.model_copy(update={"score": cap_dignity})
    if feedback.response_to_refusal.score > cap_refusal:
        updates["response_to_refusal"] = feedback.response_to_refusal.model_copy(
            update={"score": cap_refusal}
        )

    if updates:
        adjusted = feedback.model_copy(update=updates)
        dims = [
            adjusted.communication.score,
            adjusted.empathy.score,
            adjusted.consent.score,
            adjusted.dignity.score,
            adjusted.active_listening.score,
            adjusted.offering_choices.score,
            adjusted.response_to_refusal.score,
            adjusted.avoiding_coercion.score,
        ]
        recomputed = round(sum(dims) / len(dims))
        if adjusted.overall_score > recomputed:
            adjusted = adjusted.model_copy(update={"overall_score": recomputed})
        return adjusted

    return feedback


class GeminiProvider:
    """Official google-genai SDK wrapper with timeouts, bounded retries, and usage tracking."""

    def __init__(self, settings: Settings, client: object | None = None) -> None:
        self._settings = settings
        self._client = client

    def _get_client(self) -> object:
        if self._client is not None:
            return self._client
        if not self._settings.is_ai_configured:
            raise AIConfigurationError(
                "GEMINI_API_KEY is not configured. Copy .env.example to .env, add your "
                "Google AI Studio API key, and restart the server."
            )
        from google import genai
        from google.genai import types

        timeout_ms = int(self._settings.gemini_timeout_seconds * 1000)
        # Disable hidden SDK retries so our own bounded retry policy controls cost & latency.
        http_opts = types.HttpOptions(
            timeout=timeout_ms,
            retry_options=types.HttpRetryOptions(attempts=1),
        )
        self._client = genai.Client(
            api_key=self._settings.gemini_api_key,
            http_options=http_opts,
        )
        return self._client

    def _generate_structured(
        self,
        *,
        model: str,
        system_instruction: str,
        user_content: str,
        schema: type[T],
        temperature: float,
        max_output_tokens: int,
    ) -> tuple[T, TokenUsage]:
        client = self._get_client()
        from google.genai import types

        config_kwargs: dict[str, object] = {
            "system_instruction": system_instruction,
            "response_mime_type": "application/json",
            "response_schema": schema,
            "temperature": temperature,
            "max_output_tokens": max_output_tokens,
        }
        # Disable internal thinking tokens on 2.5 Flash/Flash-Lite models where supported
        # to keep latency low and avoid unnecessary output token charges.
        if "2.5-flash" in model:
            config_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)

        config = types.GenerateContentConfig(**config_kwargs)  # type: ignore[arg-type]

        max_attempts = 1 + max(0, self._settings.gemini_max_retries)
        last_exc: Exception | None = None

        for attempt in range(1, max_attempts + 1):
            try:
                response = client.models.generate_content(  # type: ignore[attr-defined]
                    model=model,
                    contents=user_content,
                    config=config,
                )
                usage = _extract_usage(response)

                parsed = getattr(response, "parsed", None)
                if isinstance(parsed, schema):
                    return parsed, usage

                raw_text = getattr(response, "text", None)
                if not raw_text:
                    raise AIServiceError(
                        "The AI service returned an empty response. Please try again.",
                        status_code=502,
                        retryable=True,
                    )
                validated = schema.model_validate_json(raw_text)
                return validated, usage

            except AIServiceError as exc:
                last_exc = exc
                if not exc.retryable or attempt >= max_attempts:
                    raise
            except Exception as exc:
                last_exc = exc
                if _is_auth_error(exc):
                    logger.error("Gemini authentication failed (%s).", type(exc).__name__)
                    raise AIConfigurationError(
                        "Gemini API key was rejected. Please verify GEMINI_API_KEY in .env."
                    ) from exc

                status_code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
                if status_code == 404 or "not_found" in str(exc).lower():
                    logger.error("Configured Gemini model not found (%s).", model)
                    raise AIServiceError(
                        f"Configured Gemini model '{model}' is not available. Update GEMINI_MODEL in .env (e.g. gemini-3.5-flash-lite) and restart.",
                        status_code=502,
                        retryable=False,
                    ) from exc

                if attempt < max_attempts and _is_transient_error(exc):
                    backoff = min(2.0, 0.5 * (2 ** (attempt - 1)))
                    logger.warning(
                        "Transient Gemini error (%s) on attempt %d/%d; retrying in %.1fs.",
                        type(exc).__name__,
                        attempt,
                        max_attempts,
                        backoff,
                    )
                    time.sleep(backoff)
                    continue

                if _is_timeout_error(exc):
                    logger.warning("Gemini request timed out after %d attempt(s).", attempt)
                    raise AITimeoutError() from exc

                logger.error("Gemini request failed (%s).", type(exc).__name__)
                raise AIServiceError(
                    "Unable to generate a response right now. Please try again in a moment.",
                    status_code=502,
                    retryable=False,
                ) from exc

        raise AIServiceError(
            "Unable to reach the AI service after multiple attempts.",
            status_code=502,
            retryable=False,
        ) from last_exc

    def check_student_distress(
        self, student_message: str, recent_context: str
    ) -> tuple[SafetyCheckResult, TokenUsage]:
        prompt = (
            f"Recent context:\n{recent_context}\n\n"
            f"Latest student message to assess:\n\"{student_message}\""
        )
        return self._generate_structured(
            model=self._settings.gemini_model,
            system_instruction=SAFETY_SYSTEM_PROMPT,
            user_content=prompt,
            schema=SafetyCheckResult,
            temperature=0.0,
            max_output_tokens=160,
        )

    def generate_margaret_turn(
        self, context_prompt: str, student_message: str
    ) -> tuple[MargaretTurnOutput, TokenUsage]:
        prompt = (
            f"{context_prompt}\n"
            f"Latest Student utterance: {student_message}\n\n"
            "Respond as Margaret in character."
        )
        return self._generate_structured(
            model=self._settings.gemini_model,
            system_instruction=MARGARET_SYSTEM_PROMPT,
            user_content=prompt,
            schema=MargaretTurnOutput,
            temperature=0.75,
            max_output_tokens=320,
        )

    def summarize_history(
        self, previous_summary: str, chunk_text: str
    ) -> tuple[SummaryOutput, TokenUsage]:
        prev = previous_summary.strip() or "(none yet)"
        prompt = (
            f"Previous summary:\n{prev}\n\n"
            f"Older turns to fold into the summary:\n{chunk_text}"
        )
        return self._generate_structured(
            model=self._settings.gemini_model,
            system_instruction=SUMMARY_SYSTEM_PROMPT,
            user_content=prompt,
            schema=SummaryOutput,
            temperature=0.2,
            max_output_tokens=200,
        )

    def generate_final_feedback(
        self, transcript_bundle: str
    ) -> tuple[FinalFeedbackOutput, TokenUsage]:
        return self._generate_structured(
            model=self._settings.effective_eval_model,
            system_instruction=EVALUATION_SYSTEM_PROMPT,
            user_content=transcript_bundle,
            schema=FinalFeedbackOutput,
            temperature=0.2,
            max_output_tokens=1000,
        )

    def transcribe_audio(
        self, audio_bytes: bytes, mime_type: str
    ) -> tuple[str, TokenUsage]:
        """Transcribe an in-memory voice clip using Gemini (never stored to disk)."""
        if not audio_bytes:
            return "", TokenUsage()

        client = self._get_client()
        from google.genai import types

        config = types.GenerateContentConfig(
            temperature=0.0,
            max_output_tokens=240,
            response_mime_type="application/json",
            response_schema=TranscriptionOutput,
        )
        contents = [
            types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
            (
                "Transcribe the spoken English in this audio accurately. "
                "If there is only silence, music, tones, or background noise with no clear "
                "human speech, return has_speech=false and transcript=''."
            ),
        ]

        max_attempts = 1 + max(0, self._settings.gemini_max_retries)
        last_exc: Exception | None = None

        for attempt in range(1, max_attempts + 1):
            try:
                response = client.models.generate_content(  # type: ignore[attr-defined]
                    model=self._settings.gemini_model,
                    contents=contents,
                    config=config,
                )
                usage = _extract_usage(response)
                parsed = getattr(response, "parsed", None)
                if isinstance(parsed, TranscriptionOutput):
                    if not parsed.has_speech:
                        return "", usage
                    text = parsed.transcript.strip()
                else:
                    raw_json = getattr(response, "text", None) or ""
                    if not raw_json.strip():
                        return "", usage
                    validated = TranscriptionOutput.model_validate_json(raw_json)
                    if not validated.has_speech:
                        return "", usage
                    text = validated.transcript.strip()

                # Filter stray punctuation / timestamp artifacts like "00:00"
                if not text or re.fullmatch(r"[\d:\s.,\-?!]+", text):
                    return "", usage
                return text, usage
            except Exception as exc:
                last_exc = exc
                if _is_auth_error(exc):
                    raise AIConfigurationError(
                        "Gemini API key was rejected. Please verify GEMINI_API_KEY in .env."
                    ) from exc
                if attempt < max_attempts and _is_transient_error(exc):
                    time.sleep(min(1.5, 0.4 * attempt))
                    continue
                if _is_timeout_error(exc):
                    raise AITimeoutError("Voice transcription timed out. Please try again.") from exc
                logger.error("Gemini audio transcription failed (%s).", type(exc).__name__)
                raise AIServiceError(
                    "Unable to transcribe voice right now. Please retry or type below.",
                    status_code=502,
                    retryable=False,
                ) from exc

        raise AIServiceError(
            "Unable to transcribe voice right now.",
            status_code=502,
            retryable=False,
        ) from last_exc
