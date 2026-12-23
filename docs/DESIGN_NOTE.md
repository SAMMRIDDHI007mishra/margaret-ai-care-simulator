# Design Note — Margaret: AI-Powered Elderly Care Communication Simulator

**Submission:** Internship Assessment (Deadline: 28 December 2026) | **Repository:** [margaret-ai-care-simulator](https://github.com/SAMMRIDDHI007mishra/margaret-ai-care-simulator)  
**Stack:** HTML5 / CSS3 / Vanilla JS · Python / FastAPI / Pydantic · `google-genai` (`gemini-3.5-flash-lite`) · `edge-tts` (`en-GB-HollieNeural`)

---

## 1. Design Choices & Product Identity
Healthcare students often struggle to navigate personal-care refusals with patience rather than pressure. Rather than building a generic chatbot or clinical dashboard, **Margaret** is designed as a warm, welcoming practice studio (`#FAF7F2` cream, `#E8D8D0` blush, `#DCE7DC` sage, `#E9E1F0` lavender, `#B98282` dusty rose, `Fraunces` + `DM Sans`) with zero frontend frameworks, zero databases, and zero unnecessary dependencies. Every architectural choice prioritises **natural voice interaction, learner safety, respectful care pedagogy, low cost, and reliability**.

## 2. AI, Memory & Behavioural Adaptation
The backend uses the official `google-genai` SDK with **Pydantic structured JSON schemas** (`response_schema`), explicit HTTP timeouts, and bounded retries limited to transient errors. Four isolated prompts separate concerns:
1. **Isolated Safety Monitor** (`temperature=0.0`) — screens every student turn *before* Margaret responds to distinguish genuine personal distress from normal role-play dialogue (e.g., *"I'm here to help you"* is never a false positive).
2. **Margaret Character Engine** (`temperature=0.75`) — portrays Margaret (82, retired librarian with mild short-term memory loss, *not* severe dementia) in one structured call returning spoken dialogue, emotional state, communication style, observed behaviours, `trust_delta` (`-2..+2`), new facts, refusal flag, consent status, and coercion flag.
3. **Rolling Summariser** (`temperature=0.2`) — triggers only when un-summarised turns overflow `RECENT_TURN_WINDOW` (default 6), compressing older context into a `<= 110`-word summary so prompt size stays bounded.
4. **End-of-Session Evaluator** (`temperature=0.2`) — generates an evidence-based reflection report across 8 domains (Communication, Empathy, Consent, Dignity, Active Listening, Offering Choices, Response to Refusal, Avoiding Coercion) with verbatim transcript quotes. Respecting refusal is explicitly rewarded; `enforce_anti_coercion_sanity()` prevents inflated scores whenever coercion occurred.

Idempotent `client_turn_id` caching prevents duplicate API calls, and opening greetings, settings, audio stopping, and session resets consume **zero LLM tokens**.

## 3. Voice Architecture & Safety Mechanism
- **Text-to-Speech (Modular):** Defaults to `edge-tts` (`en-GB-HollieNeural`, `-10%` rate, `-3Hz` pitch) with 3-attempt retry, an in-memory 32-item audio cache (`~0.004s` cached replay), optional ElevenLabs support, and browser `speechSynthesis` fallback. A monotonic playback generation counter prevents overlapping or stale audio, and both backend and frontend sanitize text so internal JSON or stage directions are never spoken.
- **Speech-to-Text (Resilient Dual Path):** Supports browser `SpeechRecognition` (continuous listening + 2.6s silence debounce + accent selector) **and** an **Enhanced Mic** mode (`MediaRecorder` + adaptive Web Audio noise-floor calibration → `POST /api/voice/transcribe` via structured Gemini JSON `{has_speech, transcript}` filtering silence/tone hallucinations). Enhanced Mic was made default after Chrome/Edge cloud STT returned `error: "network"` and local `faster-whisper` was blocked by Windows Application Control on `ctranslate2._ext`. Audio is processed strictly in memory and never saved to disk.
- **Distress Escalation:** On high-confidence distress (`>= 0.65`), Margaret's LLM call is skipped, audio is stopped and locked, the calm *A Gentle Pause* screen directs the learner to their human trainer, **no score is generated**, and the local transcript remains available for trainer support. An emergency-phrase fallback covers safety-API outages.

## 4. Cost Per Session Estimate
Based on published 2026 Google AI Studio standard paid pricing for **`gemini-3.5-flash-lite`** (**\$0.30 / 1M input**, **\$2.50 / 1M output**; `edge-tts` is **\$0.00**) and token counts observed during live testing:

| Call Type (10-turn session) | Calls | Est. Input Tokens | Est. Output Tokens | Cost |
| :--- | :---: | :---: | :---: | :---: |
| Safety Monitor *(~316 tok observed/call)* | 10 | 2,700 | 460 | \$0.00196 |
| Margaret Turn *(~575 tok observed/call)* | 10 | 4,850 | 900 | \$0.00371 |
| Rolling Summary | 1 | 450 | 90 | \$0.00036 |
| Final Evaluation | 1 | 1,300 | 420 | \$0.00144 |
| **Subtotal (text / browser STT)** | **22** | **9,300** | **1,870** | **~\$0.0075** |
| Optional Enhanced Mic STT *(~193 tok observed/clip)* | 10 | 1,800 | 150 | +\$0.00092 |
| **Total (with Enhanced Mic on every turn)** | **32** | **11,100** | **2,020** | **~\$0.0084** |

That is roughly **\$7.50–\$8.40 per 1,000 completed 10-turn sessions**. Exact billed counts are surfaced per session inside the feedback report's telemetry panel.

## 5. Verification, Limitations & Next Steps
- **Verified:** **29/29 automated pytest checks**, live `gemini-3.5-flash-lite` dialogue, live reflection report (`89/100`), live contextual distress pause, live `edge-tts` synthesis & cache hit, live structured audio transcription (`'Hello Margaret, would you like a warm cup of tea first?'`; pure tone filtered to `''`), desktop (`1280×800`, sticky right panel) and mobile (`390×844`) responsive layouts, cache-busted JS modules (`Cache-Control: no-store` + `?v=3`), and clean secret scan.
- **Current Limitations:** `gemini-2.5-flash-lite` was retired for new keys (migrated to `gemini-3.5-flash-lite`); `faster-whisper` cannot run under this machine's Windows Application Control policy; `edge-tts` depends on outbound connectivity (mitigated by retries + browser fallback); sessions live in RAM (`max_sessions=200`) and clear on server restart; Enhanced Mic uses transient in-memory cloud transcription rather than fully offline STT; live physical microphone recording still requires final user-side confirmation in Chrome/Edge.
- **Next Steps:** Complete multi-scenario educator validation across respectful, hesitant, and coercive transcripts; add optional local/offline STT where DLL policies allow; build an educator scenario-authoring view with anonymised CSV export; modulate TTS warmth/pace by emotional state; add Playwright end-to-end CI coverage and host behind HTTPS for tablet classroom pilots.
