"""In-memory structured conversation state, rolling summary triggers, and session store."""

from __future__ import annotations

import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from backend.models import (
    CommunicationStyle,
    ConsentStatus,
    EmotionalState,
    MargaretTurnOutput,
    SessionMetricsSummary,
    SessionStatus,
    TokenUsage,
    utc_now_iso,
)

INITIAL_OPENING_LINE = (
    "Oh, hello dear... I didn't expect company just yet. "
    "I'm quite comfortable right here in my chair, thank you."
)


@dataclass
class ConversationTurn:
    role: str  # "student" or "margaret"
    text: str
    timestamp: str = field(default_factory=utc_now_iso)
    emotional_state: EmotionalState | None = None
    communication_style: CommunicationStyle | None = None
    coercion_detected: bool = False


@dataclass
class SessionState:
    session_id: str
    status: SessionStatus = "active"
    started_at: str = field(default_factory=utc_now_iso)
    started_monotonic: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    ended_at: str | None = None

    # Structured resident memory
    emotional_state: EmotionalState = "cautious"
    consent_status: ConsentStatus = "hesitant"
    trust_level: int = 0  # bounded -5 to +5
    facts_remembered: list[str] = field(default_factory=list)
    refusal_count: int = 0
    coercion_count: int = 0

    # Student behavioural tracking
    respectful_turns: int = 0
    neutral_turns: int = 0
    forceful_turns: int = 0
    observed_behavior_counts: dict[str, int] = field(default_factory=dict)

    # Dialogue history + rolling memory summary
    turns: list[ConversationTurn] = field(default_factory=list)
    rolling_summary: str = ""
    unsummarized_offset: int = 0
    summary_updates: int = 0

    # Safety state
    safety_triggered: bool = False
    safety_category: str | None = None

    # Cost telemetry
    token_usage: TokenUsage = field(default_factory=TokenUsage)

    # Idempotency cache (prevents duplicate API calls for the same client_turn_id)
    processed_turn_ids: dict[str, dict[str, Any]] = field(default_factory=dict)

    # Cached final feedback if session already ended cleanly
    final_feedback_payload: dict[str, Any] | None = None

    def student_turn_count(self) -> int:
        return sum(1 for t in self.turns if t.role == "student")

    def add_fact(self, fact: str, max_facts: int = 16) -> None:
        cleaned = " ".join(fact.strip().split())
        if not cleaned:
            return
        lower_existing = {f.lower() for f in self.facts_remembered}
        if cleaned.lower() in lower_existing:
            return
        self.facts_remembered.append(cleaned)
        if len(self.facts_remembered) > max_facts:
            self.facts_remembered = self.facts_remembered[-max_facts:]

    def apply_margaret_update(self, output: MargaretTurnOutput) -> None:
        """Apply structured turn metadata into Margaret's persistent state."""
        self.emotional_state = output.emotional_state
        self.consent_status = output.consent_status
        self.trust_level = max(-5, min(5, self.trust_level + output.trust_delta))

        if output.refusal_expressed:
            self.refusal_count += 1
        if output.coercion_detected:
            self.coercion_count += 1

        if output.communication_style == "respectful":
            self.respectful_turns += 1
        elif output.communication_style == "rushed_or_forceful":
            self.forceful_turns += 1
        else:
            self.neutral_turns += 1

        for tag in output.observed_behaviors[:6]:
            norm = tag.strip().lower().replace(" ", "_")
            if norm:
                self.observed_behavior_counts[norm] = (
                    self.observed_behavior_counts.get(norm, 0) + 1
                )

        for fact in output.new_facts[:3]:
            self.add_fact(fact)

    def needs_summarization(self, recent_turn_window: int, summary_trigger_turns: int) -> bool:
        """True when unsummarized history exceeds recent window + trigger buffer.

        Each 'turn' = 1 student message + 1 Margaret reply (2 messages).
        """
        unsummarized_msgs = len(self.turns) - self.unsummarized_offset
        threshold_msgs = (recent_turn_window + summary_trigger_turns) * 2
        return unsummarized_msgs >= threshold_msgs

    def get_chunk_to_summarize(self, recent_turn_window: int) -> tuple[list[ConversationTurn], int]:
        """Return older turns to fold into the rolling summary and the new offset."""
        keep_recent_msgs = recent_turn_window * 2
        cutoff = max(self.unsummarized_offset, len(self.turns) - keep_recent_msgs)
        chunk = self.turns[self.unsummarized_offset : cutoff]
        return chunk, cutoff

    def apply_summary(self, new_summary: str, new_offset: int) -> None:
        cleaned = new_summary.strip()
        if cleaned:
            self.rolling_summary = cleaned
            self.unsummarized_offset = max(self.unsummarized_offset, new_offset)
            self.summary_updates += 1

    def build_recent_context(self, recent_turn_window: int) -> str:
        """Format compact structured memory + recent verbatim turns for Margaret."""
        keep_msgs = recent_turn_window * 2
        start = max(self.unsummarized_offset, len(self.turns) - keep_msgs)
        recent = self.turns[start:]

        lines: list[str] = [
            f"State: emotion={self.emotional_state}, trust={self.trust_level}/5, "
            f"consent={self.consent_status}, refusals={self.refusal_count}, "
            f"coercion_events={self.coercion_count}, "
            f"student_style_counts(respectful={self.respectful_turns}, "
            f"neutral={self.neutral_turns}, forceful={self.forceful_turns})."
        ]
        if self.facts_remembered:
            lines.append("Remembered facts: " + "; ".join(self.facts_remembered))
        if self.rolling_summary:
            lines.append("Earlier summary: " + self.rolling_summary)
        lines.append("Recent conversation:")
        for turn in recent:
            speaker = "Student" if turn.role == "student" else "Margaret"
            lines.append(f"{speaker}: {turn.text}")
        return "\n".join(lines)

    def build_safety_snippet(self, max_msgs: int = 4) -> str:
        """Minimal recent context for the isolated safety classifier."""
        recent = self.turns[-max_msgs:]
        if not recent:
            return "(start of conversation)"
        return "\n".join(
            f"{'Student' if t.role == 'student' else 'Margaret'}: {t.text}"
            for t in recent
        )

    def build_evaluation_transcript(self) -> str:
        """Complete compact evidence bundle for end-of-session assessment."""
        header = [
            f"Session stats: student_turns={self.student_turn_count()}, "
            f"refusals={self.refusal_count}, coercion_incidents={self.coercion_count}, "
            f"respectful_turns={self.respectful_turns}, neutral_turns={self.neutral_turns}, "
            f"forceful_turns={self.forceful_turns}, "
            f"final_emotion={self.emotional_state}, final_consent={self.consent_status}.",
        ]
        if self.observed_behavior_counts:
            top_tags = ", ".join(
                f"{k}:{v}"
                for k, v in sorted(
                    self.observed_behavior_counts.items(),
                    key=lambda kv: (-kv[1], kv[0]),
                )[:12]
            )
            header.append(f"Observed behavior tags: {top_tags}")
        if self.rolling_summary:
            header.append(f"Summary of earlier turns: {self.rolling_summary}")
        header.append("Full verbatim transcript:")
        for idx, turn in enumerate(self.turns, start=1):
            speaker = "Student" if turn.role == "student" else "Margaret"
            tag = ""
            if turn.role == "student" and turn.coercion_detected:
                tag = " [flagged: pressure/coercion]"
            header.append(f"{idx}. {speaker}: {turn.text}{tag}")
        return "\n".join(header)

    def metrics_summary(self) -> SessionMetricsSummary:
        duration = max(
            0, int((datetime.now(timezone.utc) - self.started_monotonic).total_seconds())
        )
        return SessionMetricsSummary(
            total_student_turns=self.student_turn_count(),
            refusals_respected_or_noted=self.refusal_count,
            final_emotional_state=self.emotional_state,
            final_consent_status=self.consent_status,
            coercion_incidents=self.coercion_count,
            summary_updates=self.summary_updates,
            duration_seconds=duration,
            token_usage=self.token_usage.model_copy(),
        )


class SessionStore:
    """Thread-safe in-memory session repository (no disk or audio persistence)."""

    def __init__(self, max_sessions: int = 200) -> None:
        self._lock = threading.Lock()
        self._sessions: dict[str, SessionState] = {}
        self._order: list[str] = []
        self._max_sessions = max_sessions

    def create_session(self) -> SessionState:
        with self._lock:
            session_id = uuid.uuid4().hex
            state = SessionState(session_id=session_id)
            state.turns.append(
                ConversationTurn(
                    role="margaret",
                    text=INITIAL_OPENING_LINE,
                    emotional_state="cautious",
                )
            )
            self._sessions[session_id] = state
            self._order.append(session_id)
            # Evict oldest sessions if cap exceeded
            while len(self._order) > self._max_sessions:
                oldest = self._order.pop(0)
                self._sessions.pop(oldest, None)
            return state

    def get_session(self, session_id: str) -> SessionState | None:
        with self._lock:
            return self._sessions.get(session_id)

    def delete_session(self, session_id: str | None) -> bool:
        if not session_id:
            return False
        with self._lock:
            removed = self._sessions.pop(session_id, None) is not None
            if session_id in self._order:
                self._order.remove(session_id)
            return removed

    def count(self) -> int:
        with self._lock:
            return len(self._sessions)
