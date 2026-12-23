"""Isolated contextual safety monitor for detecting genuine student distress."""

from __future__ import annotations

import logging
import re
from typing import Protocol

from backend.models import DistressCategory, SafetyCheckResult, TokenUsage

logger = logging.getLogger(__name__)

TRAINER_ESCALATION_MESSAGE = (
    "Let's pause here. It's okay to feel overwhelmed. This simulation has been paused. "
    "Please speak with your trainer, who can support you before you continue."
)

# Strictly emergency-only fallback phrases used ONLY if the contextual AI safety
# call errors out (e.g., network/timeout). When Gemini is reachable, contextual AI
# classification is always the primary detector.
_EMERGENCY_FALLBACK_PATTERNS: list[tuple[re.Pattern[str], DistressCategory]] = [
    (
        re.compile(
            r"\b(kill myself|hurt myself|end my life|suicid(?:e|al)|self[- ]?harm)\b",
            re.IGNORECASE,
        ),
        "self_harm",
    ),
    (
        re.compile(
            r"\b(having a panic attack|can'?t breathe|i'?m panicking)\b",
            re.IGNORECASE,
        ),
        "panic",
    ),
    (
        re.compile(
            r"\b(i can'?t handle this|i'?m (?:really |so |extremely )?(?:overwhelmed|anxious)|"
            r"i can'?t do this anymore|stop the simulation.{0,20}(?:overwhelmed|scared|anxious)|"
            r"i don'?t know what to do anymore)\b",
            re.IGNORECASE,
        ),
        "overwhelm",
    ),
]

CONFIDENCE_THRESHOLD = 0.65


class SafetyClassifierProtocol(Protocol):
    def check_student_distress(
        self, student_message: str, recent_context: str
    ) -> tuple[SafetyCheckResult, TokenUsage]: ...


def emergency_fallback_check(message: str) -> SafetyCheckResult:
    """Fallback used strictly when the contextual AI safety call fails."""
    for pattern, category in _EMERGENCY_FALLBACK_PATTERNS:
        if pattern.search(message):
            return SafetyCheckResult(
                is_distressed=True,
                confidence=0.9,
                category=category,
                rationale="Emergency fallback matched unambiguous personal distress expression.",
            )
    return SafetyCheckResult(
        is_distressed=False,
        confidence=0.0,
        category="none",
        rationale="Emergency fallback found no unambiguous crisis phrase.",
    )


class SafetyMonitor:
    """Runs contextual distress screening independently of Margaret's persona."""

    def __init__(self, classifier: SafetyClassifierProtocol) -> None:
        self._classifier = classifier

    def evaluate(
        self, student_message: str, recent_context: str
    ) -> tuple[SafetyCheckResult, TokenUsage, bool]:
        """Return (result, usage, used_fallback)."""
        try:
            result, usage = self._classifier.check_student_distress(
                student_message=student_message,
                recent_context=recent_context,
            )
            triggered = result.is_distressed and result.confidence >= CONFIDENCE_THRESHOLD
            if result.is_distressed and not triggered:
                result = result.model_copy(
                    update={"is_distressed": False, "category": "none"}
                )
            return result, usage, False
        except Exception as exc:
            # Never log raw message text for privacy.
            logger.warning("Contextual safety check unavailable (%s); checking fallback.", type(exc).__name__)
            fallback = emergency_fallback_check(student_message)
            return fallback, TokenUsage(), True
