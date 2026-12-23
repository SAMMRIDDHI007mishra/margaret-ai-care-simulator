# System Architecture — Margaret AI Care Communication Simulator

## Overview

Margaret uses a lightweight, modular client-server architecture designed for low latency, predictable cost, strict safety isolation, and reliable voice interaction without unnecessary databases or frontend build pipelines.

```mermaid
flowchart LR
    subgraph Browser["Frontend (HTML5 / CSS3 / Vanilla JS)"]
        UI["UI Controller<br/>(app.js)"]
        VE["VoiceEngine<br/>(voice.js)<br/>STT + Single-Audio Lock"]
        API["API Client<br/>(api.js)"]
    end

    subgraph Server["FastAPI Backend (Python + Pydantic)"]
        MAIN["REST Endpoints<br/>(main.py)"]
        SAFE["SafetyMonitor<br/>(safety.py)"]
        MEM["SessionStore &<br/>Rolling Memory<br/>(memory.py)"]
        AI["GeminiProvider<br/>(ai_service.py)"]
        TTS["Modular VoiceProvider<br/>(voice_service.py)"]
    end

    subgraph External["External Services"]
        GEM["Gemini API<br/>(google-genai SDK)"]
        EDGE["Edge Neural TTS /<br/>ElevenLabs (Optional)"]
    end

    UI --> VE
    UI --> API
    API -->|JSON HTTPS/HTTP| MAIN
    MAIN --> SAFE
    SAFE -->|Isolated check first| AI
    MAIN --> MEM
    MAIN --> AI
    AI -->|Structured JSON| GEM
    VE -->|POST /api/voice/synthesize| MAIN
    MAIN --> TTS
    TTS --> EDGE
```

## Request Lifecycle (`POST /api/chat`)

1. **Input Validation & Idempotency:** Pydantic validates `session_id`, non-empty `message` (`<= 1500` chars), and checks `client_turn_id` cache to guarantee repeated clicks/retries never trigger duplicate Gemini calls.
2. **Session Guard:** Rejects unknown (`404`) or completed (`409`) sessions. Already-paused safety sessions immediately re-return the trainer escalation state.
3. **Isolated Distress Screening:** `SafetyMonitor.evaluate()` runs an independent, low-temperature (`0.0`) contextual classifier **before** Margaret's prompt is invoked. If genuine learner distress is detected (`confidence >= 0.65`), the session flips to `paused_safety`, skips Margaret's LLM call completely, preserves the local transcript, and returns the trainer escalation message. If the safety API call errors, an unambiguous emergency-phrase fallback protects the learner.
4. **Margaret Character & Adaptation Turn:** Builds a compact prompt from `SessionState.build_recent_context()` (structured mood/trust/consent/refusal counters, remembered facts, rolling summary, and recent window only). One structured Gemini call returns `MargaretTurnOutput` (`dialogue`, `emotional_state`, `communication_style`, `observed_behaviors`, `trust_delta`, `new_facts`, `refusal_expressed`, `consent_status`, `coercion_detected`).
5. **Memory Update & Conditional Summarisation:** Dialogue is sanitized before returning and storing. When un-summarised history reaches `(RECENT_TURN_WINDOW + SUMMARY_TRIGGER_TURNS) * 2` messages, older turns are compressed into `rolling_summary` (`<= 110` words) and removed from future prompts.

## Voice Engine Concurrency & Safety Lock

- **Monotonic Generation Counter (`_playbackGen`):** Increments on every `speak()`, `stopSpeaking()`, or `lockForSafety()` call. Async TTS fetches check `myGen === this._playbackGen` before playing, preventing stale audio from playing after interruption, restart, or distress escalation.
- **Stop-Before-Speak & Stop-Before-Listen:** Starting speech cancels any prior `Audio` element, aborts pending fetches, revokes object URLs, and calls `speechSynthesis.cancel()`. Starting the microphone immediately stops Margaret's speech.
- **Dialogue Sanitization:** Both backend and frontend strip JSON braces, markdown, speaker prefixes, and stage directions so internal state is never vocalised.
- **Provider Modularity:** Swapping `edge`, `elevenlabs`, or `browser` requires only changing `TTS_PROVIDER` in `.env`.

## Security & Privacy Boundaries

- Secrets (`GEMINI_API_KEY`, `ELEVENLABS_API_KEY`) live exclusively in server environment variables.
- Server logs record only truncated session IDs, event types, categories, and scores — never raw conversation transcripts or keys.
- In-memory `SessionStore` uses a thread lock and FIFO eviction cap (`max_sessions=200`) with zero disk persistence of audio or transcripts.
- Security response headers (`nosniff`, `DENY`, `no-referrer`, `Permissions-Policy: microphone=(self)`) are applied globally.
