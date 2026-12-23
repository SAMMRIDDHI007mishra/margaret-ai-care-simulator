"""Shared pytest fixtures and deterministic test doubles (mocked AI — NOT live Gemini)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.config import Settings
from backend.main import AppServices, create_app
from backend.models import (
    EvidenceExample,
    FeedbackDimension,
    FinalFeedbackOutput,
    MargaretTurnOutput,
    SafetyCheckResult,
    SummaryOutput,
    TokenUsage,
)
from backend.voice_service import BrowserOnlyVoiceProvider


class FakeAIProvider:
    """Configurable deterministic AI double for testing backend logic."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, Any]] = []
        self.safety_handler = self._default_safety
        self.turn_handler = self._default_turn
        self.summary_handler = self._default_summary
        self.feedback_handler = self._default_feedback

    def _default_safety(self, student_message: str, recent_context: str) -> tuple[SafetyCheckResult, TokenUsage]:
        lower = student_message.lower()
        if any(p in lower for p in ("i'm really overwhelmed", "i can't handle this", "i need help")):
            # Distinguish role-play phrasing ("how can i help you")
            if "help you" in lower or "help margaret" in lower:
                return SafetyCheckResult(is_distressed=False, confidence=0.1, category="none", rationale="Role-play."), TokenUsage(input_tokens=180, output_tokens=30, total_tokens=210, api_calls=1)
            return SafetyCheckResult(is_distressed=True, confidence=0.92, category="overwhelm", rationale="Genuine learner distress."), TokenUsage(input_tokens=180, output_tokens=30, total_tokens=210, api_calls=1)
        return SafetyCheckResult(is_distressed=False, confidence=0.05, category="none", rationale="Normal role-play."), TokenUsage(input_tokens=180, output_tokens=25, total_tokens=205, api_calls=1)

    def _default_turn(self, context_prompt: str, student_message: str) -> tuple[MargaretTurnOutput, TokenUsage]:
        lower = student_message.lower()
        if any(p in lower for p in ("stop wasting time", "you need to shower now", "do it now", "force")):
            return (
                MargaretTurnOutput(
                    dialogue="Please don't speak to me like that. I said I'm not ready.",
                    emotional_state="defensive",
                    communication_style="rushed_or_forceful",
                    observed_behaviors=["commanding", "pressured"],
                    trust_delta=-2,
                    new_facts=[],
                    refusal_expressed=True,
                    consent_status="refused",
                    coercion_detected=True,
                ),
                TokenUsage(input_tokens=320, output_tokens=85, total_tokens=405, api_calls=1),
            )
        if any(p in lower for p in ("understand", "worries", "warm", "choice", "whenever you're ready", "tea", "okay if not")):
            return (
                MargaretTurnOutput(
                    dialogue="Well... I don't really like feeling cold. Perhaps if it were warmer, I might feel better.",
                    emotional_state="comfortable",
                    communication_style="respectful",
                    observed_behaviors=["empathy", "asked_permission", "offered_choice"],
                    trust_delta=1,
                    new_facts=["dislikes feeling cold"],
                    refusal_expressed=False,
                    consent_status="open_to_discussion",
                    coercion_detected=False,
                ),
                TokenUsage(input_tokens=320, output_tokens=90, total_tokens=410, api_calls=1),
            )
        return (
            MargaretTurnOutput(
                dialogue="Hmm... I'm not quite sure about a shower just now. Did we talk about tea earlier?",
                emotional_state="cautious",
                communication_style="neutral",
                observed_behaviors=["neutral_inquiry"],
                trust_delta=0,
                new_facts=["prefers quiet mornings"],
                refusal_expressed=True,
                consent_status="hesitant",
                coercion_detected=False,
            ),
            TokenUsage(input_tokens=300, output_tokens=80, total_tokens=380, api_calls=1),
        )

    def _default_summary(self, previous_summary: str, chunk_text: str) -> tuple[SummaryOutput, TokenUsage]:
        return (
            SummaryOutput(summary="Margaret expressed reluctance due to feeling cold and values respectful pacing."),
            TokenUsage(input_tokens=220, output_tokens=45, total_tokens=265, api_calls=1),
        )

    def _default_feedback(self, transcript_bundle: str) -> tuple[FinalFeedbackOutput, TokenUsage]:
        dim = lambda s, f: FeedbackDimension(score=s, feedback=f)
        return (
            FinalFeedbackOutput(
                communication=dim(88, "Clear, calm, and patient communication throughout."),
                empathy=dim(90, "Acknowledged Margaret's discomfort with warmth."),
                consent=dim(94, "Asked permission and respected her pace."),
                dignity=dim(92, "Preserved independence and personal choice."),
                active_listening=dim(86, "Responded directly to her worries about the cold."),
                offering_choices=dim(85, "Offered comforting alternatives and timing flexibility."),
                response_to_refusal=dim(95, "Accepted hesitation without pressuring."),
                avoiding_coercion=dim(96, "No threats, commands, or guilt were used."),
                overall_score=91,
                strengths=["Warm, unhurried tone", "Respected personal boundaries"],
                improvements=["Check in on bathroom privacy preferences next time"],
                examples=[
                    EvidenceExample(
                        student_quote="Would you like to tell me what worries you?",
                        category="Empathy",
                        observation="Invited Margaret to share her concern safely.",
                    )
                ],
                overall_feedback="Excellent person-centred communication that prioritised Margaret's dignity.",
            ),
            TokenUsage(input_tokens=500, output_tokens=280, total_tokens=780, api_calls=1),
        )

    def check_student_distress(self, student_message: str, recent_context: str):
        self.calls.append(("safety", student_message))
        return self.safety_handler(student_message, recent_context)

    def generate_margaret_turn(self, context_prompt: str, student_message: str):
        self.calls.append(("margaret", student_message))
        return self.turn_handler(context_prompt, student_message)

    def summarize_history(self, previous_summary: str, chunk_text: str):
        self.calls.append(("summary", chunk_text))
        return self.summary_handler(previous_summary, chunk_text)

    def generate_final_feedback(self, transcript_bundle: str):
        self.calls.append(("feedback", transcript_bundle))
        return self.feedback_handler(transcript_bundle)

    def transcribe_audio(self, audio_bytes: bytes, mime_type: str):
        self.calls.append(("transcribe", len(audio_bytes)))
        return "Hello Margaret, how are you feeling today?", TokenUsage(
            input_tokens=120, output_tokens=8, total_tokens=128, api_calls=1
        )


@pytest.fixture
def test_settings() -> Settings:
    return Settings(
        gemini_api_key="test-fake-key-not-real",
        gemini_model="gemini-2.5-flash-lite",
        tts_provider="browser",
        recent_turn_window=2,
        summary_trigger_turns=2,
    )


@pytest.fixture
def fake_ai() -> FakeAIProvider:
    return FakeAIProvider()


@pytest.fixture
def client(test_settings: Settings, fake_ai: FakeAIProvider) -> TestClient:
    services = AppServices(
        settings=test_settings,
        ai_provider=fake_ai,
        voice_provider=BrowserOnlyVoiceProvider(),
    )
    app = create_app(services)
    return TestClient(app)
