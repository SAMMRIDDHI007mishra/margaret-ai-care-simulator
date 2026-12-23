# Design Note — Margaret AI Elderly Care Communication Simulator

**Submission Date:** December 2026 | **Stack:** HTML5/CSS3/Vanilla JS, Python/FastAPI/Pydantic, `google-genai`, `edge-tts`

## 1. Problem & Design Decisions
Healthcare students often struggle with sensitive personal-care refusals—balancing empathy, consent, and safety without lapsing into rushed or coercive language. **Margaret** is designed as a focused, realistic, voice-first simulation using minimal dependencies: no frontend framework, no database, and no audio storage. Every architectural decision prioritises **reliability, voice naturalness, learner safety, and low per-session cost**.

## 2. AI Architecture
The backend uses the official `google-genai` SDK targeting `gemini-3.5-flash-lite` (configurable via `GEMINI_MODEL`). Every AI task uses **Pydantic structured JSON schemas** (`response_schema`), explicit HTTP timeouts, thinking tokens disabled (`thinking_budget=0`) for low voice latency, and bounded retries limited to transient failures. Four distinct, concise prompts separate responsibilities:
1. **Safety Monitor** (`temperature=0.0`) — isolated student-distress classifier.
2. **Margaret Character Engine** (`temperature=0.75`) — dialogue + behavioural metadata in one call.
3. **Rolling Summariser** (`temperature=0.2`) — triggered only when history overflows the sliding window.
4. **Final Evaluator** (`temperature=0.2`) — invoked once at session end.

## 3. Memory Mechanism
Rather than sending an ever-growing transcript, `SessionState` maintains structured resident memory: `emotional_state`, `trust_level` (`[-5, 5]`), `consent_status`, deduplicated `facts_remembered`, `refusal_count`, `coercion_count`, and observable behaviour counts. Only the most recent `RECENT_TURN_WINDOW` turns (default 6) are sent verbatim. Overflow turns are folded into a `<= 110`-word `rolling_summary`. Idempotent `client_turn_id` caching prevents duplicate calls on retries, and restarting wipes backend memory completely with zero LLM calls.

## 4. Behavioural Adaptation & Anti-Coercion
Margaret is characterised with mild short-term memory loss (not severe dementia), retaining dignity, preferences (dislikes cold bathrooms, worries about slipping, values tea and privacy), and agency. Each turn classifies the student's communication style and updates trust. Respectful approaches (asking permission, listening, offering choices, accepting refusal) gradually soften her mood. Rushed or commanding language pushes her toward defensive/anxious refusal—**never** rewarding coercion with compliance. Post-validation (`enforce_anti_coercion_sanity`) caps inflated consent/dignity/coercion scores if coercive turns were recorded, while respectful acceptance of refusal can score 85–100.

## 5. Safety Mechanism
Learner wellbeing takes priority over role-play continuity. Before Margaret's model is called on any turn, `SafetyMonitor` screens the student's message in isolation to distinguish genuine personal distress from ordinary role-play dialogue (e.g., *"I'm here to help you"* is not a false positive). On high-confidence distress (`>= 0.65`), Margaret is skipped, audio is forcefully locked/stopped, the simulation pauses with a supportive trainer-escalation message, no performance score is generated, and the local transcript remains available for trainer review. An emergency-phrase fallback activates only if the contextual safety call itself encounters an error.

## 6. Cost Assumptions
Using `gemini-3.5-flash-lite` (standard pricing: \$0.30 / 1M input tokens, \$2.50 / 1M output tokens) and free `edge-tts` neural voices (`en-GB-HollieNeural`), a typical 10-turn simulation uses roughly ~10,350 input tokens and ~1,960 output tokens—**roughly \$0.008 per session** (see `docs/COST_ESTIMATE.md` for full breakdown). Opening greeting, UI actions, audio stop, and restarts consume zero API tokens.

## 7. Current Limitations & Next Steps
- **Limitations:** Live Gemini API calls are **unverified** in this build environment until a real `GEMINI_API_KEY` is supplied in `.env`; browser STT (`SpeechRecognition`) depends on Chrome/Edge and user mic permission; in-memory sessions reset on server restart; `edge-tts` relies on outbound network connectivity.
- **Next Steps:** Verify multi-turn live Gemini conversations and prompt tuning; add optional server-side Whisper STT for Safari/Firefox; support educator scenario authoring and anonymised CSV export; add automated Playwright end-to-end voice/UI tests.
