/**
 * Modular Voice Engine:
 * - Primary STT: Browser SpeechRecognition (continuous + silence debounce)
 * - Automatic Fallback STT: MediaRecorder + Web Audio silence detection
 *   -> POST /api/voice/transcribe (Gemini, in-memory only, never stored!)
 *   Keeps working seamlessly when Chrome/Edge reports error:"network" or in
 *   browsers without SpeechRecognition (Firefox/Safari/Brave).
 * - TTS: Server neural female voice (Edge/ElevenLabs) + browser fallback,
 *   protected by a strict single-instance playback lock.
 */

import { api } from "./api.js?v=3";

const PREFERRED_FEMALE_VOICES = [
  "libby",
  "sonia",
  "hollie",
  "maisie",
  "kate",
  "serena",
  "martha",
  "hazel",
  "susan",
  "ava",
  "jenny",
  "aria",
  "samantha",
  "karen",
  "moira",
  "fiona",
  "zira",
];

function detectDefaultRecognitionLang() {
  const nav = (navigator.language || "").trim();
  if (nav.toLowerCase().startsWith("en-")) return nav;
  if (nav.toLowerCase() === "en") return "en-GB";
  return "en-GB";
}

function pickRecorderMimeType() {
  if (typeof MediaRecorder === "undefined") return "";
  const candidates = [
    "audio/webm;codecs=opus",
    "audio/webm",
    "audio/mp4",
    "audio/ogg;codecs=opus",
    "audio/ogg",
  ];
  for (const type of candidates) {
    if (MediaRecorder.isTypeSupported?.(type)) return type;
  }
  return "";
}

function blobToBase64(blob) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      const result = String(reader.result || "");
      const idx = result.indexOf(",");
      resolve(idx >= 0 ? result.slice(idx + 1) : result);
    };
    reader.onerror = () => reject(new Error("Could not read recorded audio."));
    reader.readAsDataURL(blob);
  });
}

function sanitizeForSpeech(text) {
  if (!text) return "";
  let cleaned = String(text).trim();
  if (cleaned.startsWith("{") && cleaned.endsWith("}")) return "";
  cleaned = cleaned
    .replace(/\{[^{}]*\}/g, " ")
    .replace(/\[[^\]]*\]/g, " ")
    .replace(/\((?:sighs?|pauses?|softly|quietly|hesitates?|nervously|smiles?|frowns?|laughs?|whispers?)\)/gi, " ")
    .replace(/^(?:margaret|dialogue|reply|response)\s*:\s*/i, "")
    .replace(/[*_`~#]+/g, "")
    .replace(/\s+/g, " ")
    .trim();
  return cleaned;
}

export class VoiceEngine {
  constructor({ onStateChange, onInterim, onFinalTranscript, onError, onVoicesLoaded }) {
    this.onStateChange = onStateChange || (() => {});
    this.onInterim = onInterim || (() => {});
    this.onFinalTranscript = onFinalTranscript || (() => {});
    this.onError = onError || (() => {});
    this.onVoicesLoaded = onVoicesLoaded || (() => {});

    // Settings
    this.voiceMode = "server"; // "server" | "browser"
    this.sttMode = "enhanced"; // "enhanced" | "auto" | "browser"
    this.speechRate = 0.9; // 0.75 - 1.15
    this.selectedBrowserVoiceURI = "";
    this.recognitionLang = ""; // empty => auto browser English locale
    this.silenceTimeoutMs = 2600;

    // Capabilities
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    this._RecognitionCtor = SR || null;
    this.browserSttSupported = Boolean(SR);
    this.mediaRecorderSupported = Boolean(
      navigator.mediaDevices?.getUserMedia && typeof MediaRecorder !== "undefined"
    );
    this.sttSupported = this.browserSttSupported || this.mediaRecorderSupported;

    // Auto-switch flag: once Chrome/Edge cloud STT throws 'network', stay on
    // MediaRecorder + Gemini transcription for the rest of the session.
    this._browserSttNetworkFailed = false;

    // Browser SpeechRecognition state
    this._recognition = null;
    this.isListening = false;
    this._userWantsListening = false;
    this._committedText = "";
    this._sessionFinalText = "";
    this._lastInterimText = "";
    this._silenceTimer = null;
    this._restartCount = 0;
    this._fatalSttError = false;
    this._hasSpokenAnyWord = false;
    this._submitOnEnd = false;

    // MediaRecorder + Web Audio silence detection state
    this._mediaStream = null;
    this._mediaRecorder = null;
    this._audioChunks = [];
    this._audioContext = null;
    this._vadInterval = null;
    this._maxRecordTimer = null;
    this._recSubmit = false;
    this._recHeardSpeech = false;
    this._recLastSpeechAt = 0;
    this._recStartedAt = 0;
    this._recMimeType = "";
    this._transcribeAbort = null;
    this._activeRecMode = null; // "browser" | "enhanced" | null

    // TTS single-instance playback state
    this.ttsSupported = "speechSynthesis" in window;
    this.isSpeaking = false;
    this._playbackGen = 0;
    this._activeAudio = null;
    this._activeObjectUrl = null;
    this._fetchAbort = null;
    this._locked = false;
    this._browserVoices = [];

    if (this.ttsSupported) {
      this._loadBrowserVoices();
      window.speechSynthesis.addEventListener?.("voiceschanged", () => this._loadBrowserVoices());
    }
  }

  _loadBrowserVoices() {
    const all = window.speechSynthesis.getVoices() || [];
    const english = all.filter((v) => v.lang && v.lang.toLowerCase().startsWith("en"));
    this._browserVoices = english.length ? english : all;
    this.onVoicesLoaded(this._browserVoices);
  }

  getEffectiveRecognitionLang() {
    return this.recognitionLang || detectDefaultRecognitionLang();
  }

  _shouldUseEnhancedRecorder() {
    if (this.sttMode === "enhanced") return this.mediaRecorderSupported;
    if (this.sttMode === "browser") return false;
    // "auto": prefer browser STT unless unsupported or it hit a network error
    if (!this.browserSttSupported) return this.mediaRecorderSupported;
    if (this._browserSttNetworkFailed && this.mediaRecorderSupported) return true;
    return false;
  }

  getBestBrowserVoice() {
    if (!this._browserVoices.length) return null;
    if (this.selectedBrowserVoiceURI) {
      const explicit = this._browserVoices.find((v) => v.voiceURI === this.selectedBrowserVoiceURI);
      if (explicit) return explicit;
    }
    const lowerScore = (v) => {
      const name = (v.name || "").toLowerCase();
      const lang = (v.lang || "").toLowerCase();
      let score = 0;
      if (lang.startsWith("en-gb")) score += 40;
      else if (lang.startsWith("en-ie") || lang.startsWith("en-au")) score += 20;
      else if (lang.startsWith("en-us")) score += 10;
      if (name.includes("natural") || name.includes("neural") || name.includes("online")) score += 30;
      for (let i = 0; i < PREFERRED_FEMALE_VOICES.length; i++) {
        if (name.includes(PREFERRED_FEMALE_VOICES[i])) {
          score += 50 - i;
          break;
        }
      }
      if (/\bmale\b|david|george|mark|ryan|james|oliver|guy|daniel/i.test(name) && !/female/i.test(name)) {
        score -= 40;
      }
      return score;
    };
    return [...this._browserVoices].sort((a, b) => lowerScore(b) - lowerScore(a))[0];
  }

  _rateToEdgePercent() {
    const pct = Math.round((this.speechRate - 1.0) * 100);
    return `${pct >= 0 ? "+" : ""}${pct}%`;
  }

  lockForSafety() {
    this._locked = true;
    this.cancelListening();
    this.stopSpeaking();
  }

  unlock() {
    this._locked = false;
  }

  stopAll() {
    this.cancelListening();
    this.stopSpeaking();
  }

  // -------------------------------------------------------------------------
  // Unified Microphone Start / Stop / Cancel
  // -------------------------------------------------------------------------

  startListening() {
    if (this._locked) return false;

    if (!this.sttSupported) {
      this.onError(
        "Voice input isn't available in this browser. Please use Chrome, Edge, or type below.",
        { canRetry: false }
      );
      return false;
    }

    // Never allow Margaret to talk over the student
    this.stopSpeaking();

    if (this.isListening) {
      this.stopListening({ submit: true });
      return false;
    }

    if (this._shouldUseEnhancedRecorder()) {
      this._startEnhancedRecording();
      return true;
    }

    return this._startBrowserRecognition();
  }

  stopListening({ submit = true } = {}) {
    if (this._activeRecMode === "enhanced") {
      this._stopEnhancedRecording({ submit });
    } else {
      this._stopBrowserRecognition({ submit });
    }
  }

  cancelListening() {
    if (this._transcribeAbort) {
      try {
        this._transcribeAbort.abort();
      } catch {}
      this._transcribeAbort = null;
    }
    this._stopEnhancedRecording({ submit: false, immediate: true });
    this._cancelBrowserRecognition();
  }

  // -------------------------------------------------------------------------
  // Enhanced Mic Recorder (MediaRecorder + Web Audio Silence Detection -> Gemini)
  // -------------------------------------------------------------------------

  _releaseMediaResources() {
    if (this._vadInterval) {
      clearInterval(this._vadInterval);
      this._vadInterval = null;
    }
    if (this._maxRecordTimer) {
      clearTimeout(this._maxRecordTimer);
      this._maxRecordTimer = null;
    }
    if (this._audioContext) {
      try {
        this._audioContext.close();
      } catch {}
      this._audioContext = null;
    }
    if (this._mediaStream) {
      try {
        this._mediaStream.getTracks().forEach((t) => t.stop());
      } catch {}
      this._mediaStream = null;
    }
  }

  async _startEnhancedRecording({ switchedFromNetworkError = false } = {}) {
    if (this._locked) return;
    if (!this.mediaRecorderSupported) {
      this.onError(
        "Speech recognition encountered a network issue and microphone recording is unavailable in this browser. Please type below.",
        { canRetry: true }
      );
      return;
    }

    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
    } catch (err) {
      const denied = err?.name === "NotAllowedError" || err?.name === "PermissionDeniedError";
      this.onError(
        denied
          ? "Microphone permission was denied. Please allow microphone access in your browser settings, or type below."
          : "No working microphone was detected. Please connect a microphone or type below.",
        { canRetry: !denied }
      );
      return;
    }

    if (this._locked) {
      stream.getTracks().forEach((t) => t.stop());
      return;
    }

    this._mediaStream = stream;
    this._audioChunks = [];
    this._recSubmit = true;
    this._recHeardSpeech = false;
    this._recStartedAt = Date.now();
    this._recLastSpeechAt = Date.now();
    this._activeRecMode = "enhanced";
    this._recMimeType = pickRecorderMimeType();

    let recorder;
    try {
      recorder = this._recMimeType
        ? new MediaRecorder(stream, { mimeType: this._recMimeType })
        : new MediaRecorder(stream);
    } catch {
      recorder = new MediaRecorder(stream);
    }
    this._mediaRecorder = recorder;

    recorder.ondataavailable = (event) => {
      if (event.data && event.data.size > 0) {
        this._audioChunks.push(event.data);
      }
    };

    recorder.onstop = async () => {
      const chunks = this._audioChunks;
      const mime = recorder.mimeType || this._recMimeType || "audio/webm";
      const shouldSubmit = this._recSubmit && !this._locked;

      this._releaseMediaResources();
      this._mediaRecorder = null;
      this._audioChunks = [];
      this.isListening = false;
      this._activeRecMode = null;

      if (!shouldSubmit || !chunks.length) {
        this.onInterim("");
        this.onStateChange("idle");
        return;
      }

      const blob = new Blob(chunks, { type: mime });
      if (blob.size < 400) {
        this.onInterim("");
        this.onStateChange("idle");
        this.onError("I didn't catch any speech. Tap the mic and speak clearly, or type below.", {
          canRetry: true,
        });
        return;
      }

      // Transcribe in-memory via backend Gemini endpoint
      this.onInterim("Transcribing your voice…");
      this.onStateChange("processing");
      const abortCtrl = new AbortController();
      this._transcribeAbort = abortCtrl;

      try {
        const b64 = await blobToBase64(blob);
        const res = await api.transcribeAudio({
          audioBase64: b64,
          mimeType: mime,
          signal: abortCtrl.signal,
        });
        this._transcribeAbort = null;
        this.onInterim("");
        this.onStateChange("idle");

        if (this._locked) return;
        const text = (res?.text || "").trim();
        if (!text || res?.empty) {
          this.onError("I didn't catch clear words. Tap the mic to try again, or type below.", {
            canRetry: true,
          });
          return;
        }
        this.onFinalTranscript(text);
      } catch (err) {
        this._transcribeAbort = null;
        this.onInterim("");
        this.onStateChange("idle");
        if (err.name === "AbortError" || this._locked) return;
        this.onError(
          err.message || "Could not transcribe your voice right now. Please retry or type below.",
          { canRetry: true }
        );
      }
    };

    // Start Web Audio adaptive volume monitor for natural silence detection
    try {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      if (AudioCtx) {
        const ctx = new AudioCtx();
        if (ctx.state === "suspended") {
          ctx.resume().catch(() => {});
        }
        const source = ctx.createMediaStreamSource(stream);
        const analyser = ctx.createAnalyser();
        analyser.fftSize = 512;
        source.connect(analyser);
        const samples = new Uint8Array(analyser.fftSize);
        this._audioContext = ctx;

        let noiseSamples = [];
        let speechThreshold = 0.012; // Safe default for Windows laptop mics

        this._vadInterval = setInterval(() => {
          if (!this.isListening || this._activeRecMode !== "enhanced") return;
          analyser.getByteTimeDomainData(samples);
          let sumSq = 0;
          for (let i = 0; i < samples.length; i++) {
            const norm = (samples[i] - 128) / 128;
            sumSq += norm * norm;
          }
          const rms = Math.sqrt(sumSq / samples.length);
          const now = Date.now();
          const elapsed = now - this._recStartedAt;

          // Calibrate ambient room noise floor during the first ~480ms
          if (elapsed < 480 && !this._recHeardSpeech) {
            noiseSamples.push(rms);
            const avgNoise =
              noiseSamples.reduce((a, b) => a + b, 0) / Math.max(1, noiseSamples.length);
            speechThreshold = Math.max(0.006, Math.min(0.025, avgNoise * 2.5 + 0.003));
            return;
          }

          if (rms > speechThreshold) {
            if (!this._recHeardSpeech) {
              this._recHeardSpeech = true;
              this.onInterim("Hearing you… pause briefly or tap mic when done.");
            }
            this._recLastSpeechAt = now;
          } else if (
            this._recHeardSpeech &&
            now - this._recLastSpeechAt >= this.silenceTimeoutMs
          ) {
            this._stopEnhancedRecording({ submit: true });
          } else if (!this._recHeardSpeech && elapsed >= 15000) {
            // After 15s of total silence, still try transcribing rather than discarding
            this._stopEnhancedRecording({ submit: true });
          }
        }, 120);
      }
    } catch {
      // Manual stop via mic button still works cleanly
    }

    // Hard safety cap (45s) so audio never grows excessively large
    this._maxRecordTimer = setTimeout(() => {
      if (this.isListening && this._activeRecMode === "enhanced") {
        this._stopEnhancedRecording({ submit: true });
      }
    }, 45000);

    recorder.start(250);
    this.isListening = true;
    this.onInterim(
      switchedFromNetworkError
        ? "Using enhanced mic — speak now, then pause or tap mic to send."
        : "Listening… speak naturally, then pause or tap mic to send."
    );
    this.onStateChange("listening");
  }

  _stopEnhancedRecording({ submit = true, immediate = false } = {}) {
    this._recSubmit = submit;
    if (!this._mediaRecorder) {
      this._releaseMediaResources();
      if (this._activeRecMode === "enhanced") {
        this.isListening = false;
        this._activeRecMode = null;
        this.onInterim("");
        this.onStateChange("idle");
      }
      return;
    }

    const rec = this._mediaRecorder;
    if (immediate) {
      rec.ondataavailable = null;
      rec.onstop = null;
      try {
        if (rec.state !== "inactive") rec.stop();
      } catch {}
      this._releaseMediaResources();
      this._mediaRecorder = null;
      this._audioChunks = [];
      this.isListening = false;
      this._activeRecMode = null;
      this.onInterim("");
      this.onStateChange("idle");
      return;
    }

    try {
      if (rec.state !== "inactive") rec.stop();
    } catch {
      this._releaseMediaResources();
      this._mediaRecorder = null;
      this.isListening = false;
      this._activeRecMode = null;
      this.onInterim("");
      this.onStateChange("idle");
    }
  }

  // -------------------------------------------------------------------------
  // Browser SpeechRecognition (Continuous + Silence Debounce + Auto Fallback)
  // -------------------------------------------------------------------------

  _clearSilenceTimer() {
    if (this._silenceTimer) {
      clearTimeout(this._silenceTimer);
      this._silenceTimer = null;
    }
  }

  _scheduleSilenceFinish() {
    this._clearSilenceTimer();
    this._silenceTimer = setTimeout(() => {
      if (this._userWantsListening && this._hasSpokenAnyWord) {
        this._stopBrowserRecognition({ submit: true });
      }
    }, this.silenceTimeoutMs);
  }

  _getCombinedTranscript() {
    return [this._committedText, this._sessionFinalText, this._lastInterimText]
      .filter((s) => s && s.trim())
      .join(" ")
      .replace(/\s+/g, " ")
      .trim();
  }

  _spawnRecognitionInstance() {
    const recognition = new this._RecognitionCtor();
    recognition.lang = this.getEffectiveRecognitionLang();
    recognition.interimResults = true;
    recognition.continuous = true;
    recognition.maxAlternatives = 3;

    this._sessionFinalText = "";
    this._lastInterimText = "";
    this._activeRecMode = "browser";

    recognition.onstart = () => {
      if (this._recognition !== recognition) return;
      this.isListening = true;
      const preview = this._getCombinedTranscript();
      this.onInterim(
        preview || "Listening… speak naturally (tap mic again when finished)"
      );
      this.onStateChange("listening");
    };

    recognition.onresult = (event) => {
      if (this._recognition !== recognition) return;
      let rebuiltFinal = "";
      let rebuiltInterim = "";

      for (let i = 0; i < event.results.length; i++) {
        const res = event.results[i];
        const piece = (res[0]?.transcript || "").trim();
        if (!piece) continue;
        if (res.isFinal) {
          rebuiltFinal += (rebuiltFinal ? " " : "") + piece;
        } else {
          rebuiltInterim += (rebuiltInterim ? " " : "") + piece;
        }
      }

      this._sessionFinalText = rebuiltFinal;
      this._lastInterimText = rebuiltInterim;
      this._restartCount = 0;

      const combined = this._getCombinedTranscript();
      if (combined) {
        this._hasSpokenAnyWord = true;
        this.onInterim(combined);
        this._scheduleSilenceFinish();
      }
    };

    recognition.onerror = (event) => {
      if (this._recognition !== recognition) return;
      const code = event.error;

      if (code === "aborted") return;
      if (code === "no-speech" && this._userWantsListening && this._hasSpokenAnyWord) {
        return;
      }

      // SEAMLESS AUTO FALLBACK on Chrome/Edge cloud STT network error!
      if (
        code === "network" &&
        this.sttMode === "auto" &&
        this.mediaRecorderSupported
      ) {
        this._browserSttNetworkFailed = true;
        this._fatalSttError = true;
        this._userWantsListening = false;
        this._submitOnEnd = false;
        this._clearSilenceTimer();
        const rec = this._recognition;
        this._recognition = null;
        this.isListening = false;
        this._activeRecMode = null;
        try {
          rec.abort();
        } catch {}
        this._startEnhancedRecording({ switchedFromNetworkError: true });
        return;
      }

      const fatal =
        code === "not-allowed" ||
        code === "service-not-allowed" ||
        code === "audio-capture" ||
        code === "network";

      if (fatal) {
        this._fatalSttError = true;
        this._userWantsListening = false;
        this._clearSilenceTimer();
      }

      const messages = {
        "not-allowed":
          "Microphone permission was denied. Please allow microphone access in your browser settings, or type below.",
        "service-not-allowed":
          "Speech recognition service was blocked. Please check browser permissions or type below.",
        "audio-capture":
          "No working microphone was detected. Please connect a microphone or type below.",
        "no-speech":
          "I didn't catch any speech. Tap the microphone to try again, or type below.",
        network:
          "Browser speech recognition hit a network issue. Switch Speech Input to Enhanced Mic in Settings, or type below.",
      };

      const canRetry = code !== "not-allowed" && code !== "service-not-allowed";
      this.onError(messages[code] || `Microphone error (${code}). Please retry or type below.`, {
        canRetry,
      });
    };

    recognition.onend = () => {
      if (this._recognition !== recognition) return;

      if (this._sessionFinalText.trim()) {
        this._committedText = [this._committedText, this._sessionFinalText]
          .filter((s) => s && s.trim())
          .join(" ")
          .trim();
        this._sessionFinalText = "";
      }

      if (
        this._userWantsListening &&
        !this._fatalSttError &&
        !this._locked &&
        this._restartCount < 5
      ) {
        this._restartCount += 1;
        this._recognition = null;
        try {
          this._spawnRecognitionInstance();
          return;
        } catch {}
      }

      const finalText = [this._committedText, this._lastInterimText]
        .filter((s) => s && s.trim())
        .join(" ")
        .replace(/\s+/g, " ")
        .trim();

      const shouldSubmit = this._submitOnEnd && Boolean(finalText) && !this._locked;

      this._clearSilenceTimer();
      this._recognition = null;
      this.isListening = false;
      this._activeRecMode = null;
      this._userWantsListening = false;
      this._committedText = "";
      this._sessionFinalText = "";
      this._lastInterimText = "";
      this._hasSpokenAnyWord = false;
      this._submitOnEnd = false;

      this.onInterim("");
      this.onStateChange("idle");

      if (shouldSubmit) {
        this.onFinalTranscript(finalText);
      }
    };

    this._recognition = recognition;
    recognition.start();
  }

  _startBrowserRecognition() {
    this._committedText = "";
    this._sessionFinalText = "";
    this._lastInterimText = "";
    this._hasSpokenAnyWord = false;
    this._restartCount = 0;
    this._fatalSttError = false;
    this._userWantsListening = true;
    this._submitOnEnd = true;
    this._clearSilenceTimer();

    try {
      this._spawnRecognitionInstance();
      return true;
    } catch {
      this._recognition = null;
      this.isListening = false;
      this._activeRecMode = null;
      this._userWantsListening = false;
      if (this.sttMode === "auto" && this.mediaRecorderSupported) {
        this._browserSttNetworkFailed = true;
        this._startEnhancedRecording({ switchedFromNetworkError: true });
        return true;
      }
      this.onError("Could not start the microphone. Please check permissions and retry.", {
        canRetry: true,
      });
      return false;
    }
  }

  _stopBrowserRecognition({ submit = true } = {}) {
    this._clearSilenceTimer();
    this._userWantsListening = false;
    this._submitOnEnd = submit;

    if (!this._recognition) {
      if (this._activeRecMode === "browser") {
        this.isListening = false;
        this._activeRecMode = null;
      }
      return;
    }
    const rec = this._recognition;
    try {
      rec.stop();
    } catch {
      this._recognition = null;
      this.isListening = false;
      this._activeRecMode = null;
      this.onInterim("");
      this.onStateChange("idle");
    }
  }

  _cancelBrowserRecognition() {
    this._clearSilenceTimer();
    this._userWantsListening = false;
    this._submitOnEnd = false;
    this._committedText = "";
    this._sessionFinalText = "";
    this._lastInterimText = "";
    this._hasSpokenAnyWord = false;

    if (!this._recognition) return;
    const rec = this._recognition;
    this._recognition = null;
    this.isListening = false;
    this._activeRecMode = null;
    try {
      rec.abort();
    } catch {}
    this.onInterim("");
    this.onStateChange("idle");
  }

  // -------------------------------------------------------------------------
  // Text-to-Speech (Single-Instance Playback Lock)
  // -------------------------------------------------------------------------

  stopSpeaking() {
    this._playbackGen += 1;

    if (this._fetchAbort) {
      try {
        this._fetchAbort.abort();
      } catch {}
      this._fetchAbort = null;
    }

    if (this._activeAudio) {
      try {
        this._activeAudio.pause();
        this._activeAudio.src = "";
      } catch {}
      this._activeAudio = null;
    }

    if (this._activeObjectUrl) {
      try {
        URL.revokeObjectURL(this._activeObjectUrl);
      } catch {}
      this._activeObjectUrl = null;
    }

    if (this.ttsSupported) {
      try {
        window.speechSynthesis.cancel();
      } catch {}
    }

    if (this.isSpeaking) {
      this.isSpeaking = false;
      this.onStateChange(this.isListening ? "listening" : "idle");
    }
  }

  async speak(rawText) {
    if (this._locked) return;
    const text = sanitizeForSpeech(rawText);
    if (!text) return;

    this.stopSpeaking();
    const myGen = this._playbackGen;

    this.isSpeaking = true;
    this.onStateChange("speaking");

    if (this.voiceMode === "server") {
      const controller = new AbortController();
      this._fetchAbort = controller;
      try {
        const result = await api.synthesizeSpeech({
          text,
          rate: this._rateToEdgePercent(),
          signal: controller.signal,
        });
        this._fetchAbort = null;

        if (myGen !== this._playbackGen || this._locked) return;

        if (!result.fallbackToBrowser && result.audioBlob) {
          await this._playAudioBlob(result.audioBlob, myGen);
          return;
        }
      } catch (err) {
        this._fetchAbort = null;
        if (err.name === "AbortError" || myGen !== this._playbackGen || this._locked) {
          return;
        }
      }
    }

    if (myGen !== this._playbackGen || this._locked) return;
    await this._speakWithBrowser(text, myGen);
  }

  _playAudioBlob(blob, myGen) {
    return new Promise((resolve) => {
      if (myGen !== this._playbackGen || this._locked) {
        resolve();
        return;
      }
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      this._activeAudio = audio;
      this._activeObjectUrl = url;

      const cleanup = () => {
        if (this._activeAudio === audio) this._activeAudio = null;
        if (this._activeObjectUrl === url) {
          URL.revokeObjectURL(url);
          this._activeObjectUrl = null;
        }
        if (myGen === this._playbackGen) {
          this.isSpeaking = false;
          this.onStateChange(this.isListening ? "listening" : "idle");
        }
        resolve();
      };

      audio.addEventListener("ended", cleanup, { once: true });
      audio.addEventListener("error", cleanup, { once: true });

      audio.play().catch(() => cleanup());
    });
  }

  _speakWithBrowser(text, myGen) {
    return new Promise((resolve) => {
      if (!this.ttsSupported || myGen !== this._playbackGen || this._locked) {
        if (myGen === this._playbackGen) {
          this.isSpeaking = false;
          this.onStateChange("idle");
        }
        resolve();
        return;
      }

      const utterance = new SpeechSynthesisUtterance(text);
      const voice = this.getBestBrowserVoice();
      if (voice) utterance.voice = voice;
      utterance.lang = voice?.lang || "en-GB";
      utterance.rate = Math.max(0.75, Math.min(1.15, this.speechRate));
      utterance.pitch = 0.94;

      const finish = () => {
        if (myGen === this._playbackGen) {
          this.isSpeaking = false;
          this.onStateChange(this.isListening ? "listening" : "idle");
        }
        resolve();
      };

      utterance.onend = finish;
      utterance.onerror = finish;

      try {
        window.speechSynthesis.speak(utterance);
      } catch {
        finish();
      }
    });
  }
}
