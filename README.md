# Margaret — AI-Powered Elderly Care Communication Simulator

An educational, voice-enabled web application where healthcare students practice calm, respectful, consent-focused communication with **Margaret**, a fictional 82-year-old retired librarian experiencing mild short-term memory difficulties who is reluctant to take a shower.

> **Educational Notice:** Margaret is entirely fictional. This application is an educational training simulator only and is **not** a clinical decision-making tool. No microphone audio is recorded or stored.

---

## Key Features

- **Natural Voice Conversation:** Browser speech recognition (`SpeechRecognition` / `webkitSpeechRecognition`) with honest microphone permission handling, retry controls, and text input fallback.
- **Warm Modular Female TTS:** Backend neural voice provider powered by `edge-tts` (`en-GB-HollieNeural`, calm `-10%` rate, `-3Hz` pitch) with optional **ElevenLabs** support and automatic browser `speechSynthesis` fallback. Strict single-instance playback lock prevents overlapping or stale audio.
- **Real Gemini Intelligence:** Uses the official `google-genai` SDK (`gemini-3.5-flash-lite` by default, configurable via `.env`) with Pydantic structured JSON outputs, timeouts, bounded retries, and token usage tracking.
- **Structured Conversational Memory:** Tracks emotional state, trust level, consent status, remembered facts, refusals, coercion incidents, and behavioural tags, plus automatic rolling conversation summaries to control token growth.
- **Behavioural Adaptation Engine:** Dynamically adjusts Margaret's tone, openness, and trust based on respectful vs. rushed/forceful student behaviour. Never rewards coercion with easy compliance.
- **Isolated Student Distress Detection & Safety Escalation:** A separate contextual safety classifier screens every student message **before** Margaret responds. Genuine distress immediately stops playback, exits character, skips scoring, preserves the local conversation for trainer support, and displays a calm escalation screen.
- **Evidence-Based Final Assessment:** Separate end-of-session evaluation across 8 competencies (Communication, Empathy, Consent, Dignity, Active Listening, Offering Choices, Response to Refusal, Avoiding Pressure/Coercion) with verbatim transcript quotes, strengths, improvements, and an anti-coercion sanity check.
- **Token & Cost Optimisation:** Concise system prompts, non-LLM opening greeting/UI/restart actions, idempotent turn IDs, cached final feedback, and configurable `GEMINI_MODEL`.

---

## Project Structure

```text
Internship Assignment/
├── .env.example                 # Safe environment variable template
├── .gitignore                   # Excludes .env, caches, audio temp files
├── requirements.txt             # Python dependencies
├── README.md                    # Setup, usage, and testing guide
├── backend/
│   ├── config.py                # Environment-driven configuration
│   ├── models.py                # Pydantic request/response/AI schemas
│   ├── prompts.py               # Concise versioned system prompts
│   ├── memory.py                # Session store, memory state, rolling summary
│   ├── safety.py                # Isolated contextual distress monitor + fallback
│   ├── ai_service.py            # google-genai SDK wrapper, retries, anti-coercion check
│   ├── voice_service.py         # Modular TTS (Edge, ElevenLabs, Browser) + sanitizer
│   └── main.py                  # FastAPI routes, security headers, static serving
├── frontend/
│   ├── index.html               # Accessible semantic UI
│   ├── styles.css               # Responsive warm healthcare-tech design system
│   ├── assets/margaret.jpg      # Fictional resident portrait
│   └── js/
│       ├── api.js               # Fetch API client (no secrets)
│       ├── voice.js             # STT + single-instance TTS VoiceEngine
│       └── app.js               # UI state, timer, safety overlay, feedback dashboard
├── tests/
│   ├── conftest.py              # Fixtures & FakeAIProvider (mocked AI unit tests)
│   ├── test_api.py              # Endpoints, validation, idempotency, reset
│   ├── test_memory.py           # Structured memory & rolling summarisation
│   ├── test_ai_service.py       # Errors, timeouts, bounded retries, missing key
│   ├── test_safety_and_behavior.py # Adaptation, distress escalation, fallback
│   ├── test_feedback.py         # Structured assessment, anti-coercion, caching
│   └── test_voice.py            # Provider factory & dialogue sanitization
└── docs/
    ├── ARCHITECTURE.md          # Detailed system architecture & flow diagram
    ├── DESIGN_NOTE.md           # One-page internship submission design note
    ├── COST_ESTIMATE.md         # Cost-per-session estimate & pricing source
    ├── LIMITATIONS_AND_ROADMAP.md
    └── DEMO_SCRIPT.md           # 3-minute demo recording script
```

---

## Setup & Installation

### 1. Prerequisites
- **Python 3.11+** (verified on Python 3.14.6)
- A **Google AI Studio API key** for live AI conversation (`https://aistudio.google.com/apikey`)
- Recommended browser for voice input: **Google Chrome** or **Microsoft Edge** (supports Web Speech API `SpeechRecognition`)

### 2. Install Dependencies
```bash
pip install -r requirements.txt
```

### 3. Configure Environment Variables
Copy `.env.example` to `.env` and add your Gemini API key:

**Windows (PowerShell):**
```powershell
Copy-Item .env.example .env
```
**macOS / Linux:**
```bash
cp .env.example .env
```
Edit `.env`:
```env
GEMINI_API_KEY=your_real_gemini_api_key
GEMINI_MODEL=gemini-3.5-flash-lite
TTS_PROVIDER=edge
EDGE_TTS_VOICE=en-GB-HollieNeural
```
> Never commit `.env` to version control. It is already listed in `.gitignore`.

### 4. Run the Application
```bash
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```
Open your browser to: **http://127.0.0.1:8000**

---

## Running Automated Tests

```bash
python -m pytest -v
```
All backend tests run deterministically using an injected `FakeAIProvider` so they consume zero Gemini tokens. Live Gemini verification requires a real `GEMINI_API_KEY` in `.env`.

Check frontend JavaScript syntax (requires Node.js):
```bash
node --check frontend/js/api.js
node --check frontend/js/voice.js
node --check frontend/js/app.js
```

---

## Optional Voice Providers

Change `TTS_PROVIDER` in `.env` without modifying application code:
- `edge` *(default)* — High-quality neural female voice via `edge-tts` (no API key needed; requires internet access to Microsoft TTS endpoint).
- `elevenlabs` — Set `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID`.
- `browser` — Client-side `window.speechSynthesis` only.

If a server TTS provider is unavailable, the backend returns HTTP `204` with `X-TTS-Fallback: browser` and the frontend seamlessly switches to the best available English female browser voice.

---

## Privacy & Security

- Zero real resident or student data collected.
- Audio is **never** saved to disk or transmitted to Gemini.
- API keys stay exclusively in backend environment variables; `/api/health` never exposes secrets.
- Security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy: microphone=(self)`) enabled on every response.
- Raw conversation text is never written to server logs.
