# Limitations & Future Roadmap

## Current Limitations

1. **Live Gemini API Verification Pending Key:** No `GEMINI_API_KEY` was present in the build environment. While the `google-genai` SDK integration, structured Pydantic schemas, retry/timeout handling, and error paths are implemented and unit-tested with deterministic mocks, live conversational quality and latency with Gemini must be verified once a key is added to `.env`.
2. **Browser Speech Recognition Support:** `SpeechRecognition` / `webkitSpeechRecognition` works best in Chrome and Edge. Firefox and some mobile browsers have partial or no support; text input fallback is always available.
3. **Outbound Network Dependency for Edge TTS:** Default `edge-tts` neural synthesis connects to Microsoft's online TTS endpoint. Offline environments or restrictive firewalls automatically fall back to local browser `speechSynthesis`, which may sound less natural depending on installed OS voices.
4. **In-Memory Session Persistence:** Sessions live inside the FastAPI process memory (`max_sessions=200`). Restarting the server clears active sessions. This is intentional to avoid storing transcripts or unnecessary personal data during an educational demo.
5. **Single Scenario / Character:** The prototype focuses on Margaret (82, shower reluctance, mild short-term memory loss). Multi-resident scenario authoring is planned next.
6. **Acoustic Turn Detection:** Standard browser speech recognition uses fixed silence timeouts; rapid interruptions or noisy clinical lab environments may require manual mic toggle or text fallback.

## Future Improvements

- **Live Evaluation & Prompt Calibration:** Run scripted multi-turn benchmarks against live `gemini-2.5-flash-lite` and `gemini-2.5-flash` to tune Margaret's memory recall nuance and scoring consistency across borderline respectful/firm turns.
- **Cross-Browser Server STT Option:** Add an optional modular `STTProvider` (e.g., `faster-whisper` or cloud STT) for browsers lacking Web Speech API support.
- **Educator Dashboard & Scenario Builder:** Allow nursing/care trainers to configure additional resident personas, difficulty levels, and anonymised cohort reflection summaries.
- **Voice Prosody & Emotion Matching:** Modulate TTS speaking rate and gentle pauses subtly based on Margaret's emotional state (e.g., slightly slower when hesitant, slightly warmer when reassured).
- **Accessibility Enhancements:** Add keyboard push-to-talk shortcut, high-contrast theme option, and live captions toggle.
- **Automated E2E Browser CI:** Add Playwright tests exercising full voice-mocked flows, responsive breakpoints, and accessibility audits on every commit.
