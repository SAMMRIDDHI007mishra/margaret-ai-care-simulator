/**
 * Modular Voice Engine:
 * - Browser SpeechRecognition (STT) with continuous listening, silence debounce,
 *   auto-restart guard so mid-sentence pauses don't cut the student off, and
 *   honest permission handling.
 * - Server neural TTS (via modular backend provider) + browser speechSynthesis fallback.
 * - Strict single-instance audio lock (zero overlapping or stale playback).
 */

import { api } from "./api.js";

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
    this.speechRate = 0.9; // 0.75 - 1.15
    this.selectedBrowserVoiceURI = "";
    this.recognitionLang = ""; // empty => auto browser English locale
    this.silenceTimeoutMs = 2800; // Wait 2.8s of silence before auto-finishing

    // STT state (continuous + silence debounce + restart guard)
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    this.sttSupported = Boolean(SR);
    this._RecognitionCtor = SR || null;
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

    // TTS single-instance playback state
    this.ttsSupported = "speechSynthesis" in window;
    this.isSpeaking = false;
    this._playbackGen = 0;
    this._activeAudio = null;
    this._activeObjectUrl = null;
    this._fetchAbort = null;
    this._locked = false; // Set true during safety pause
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
  // Speech-to-Text (Continuous + Silence Debounce + Seamless Mid-Sentence Keepalive)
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
        this.stopListening({ submit: true });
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
        // Reset silence debounce on every spoken word or interim update
        this._scheduleSilenceFinish();
      }
    };

    recognition.onerror = (event) => {
      if (this._recognition !== recognition) return;
      const code = event.error;

      // Ignore benign 'aborted' and 'no-speech' while user is still pausing
      if (code === "aborted") return;
      if (code === "no-speech" && this._userWantsListening && this._hasSpokenAnyWord) {
        // Keep waiting until silence timer finishes
        return;
      }

      const fatal =
        code === "not-allowed" ||
        code === "service-not-allowed" ||
        code === "audio-capture";

      if (fatal) {
        this._fatalSttError = true;
        this._userWantsListening = false;
        this._clearSilenceTimer();
      }

      const messages = {
        "not-allowed":
          "Microphone permission was denied. Please allow microphone access in your browser settings, or type your response below.",
        "service-not-allowed":
          "Speech recognition service was blocked. Please check browser permissions or type below.",
        "audio-capture":
          "No working microphone was detected. Please connect a microphone or type below.",
        "no-speech":
          "I didn't catch any speech. Tap the microphone to try again, or type below.",
        network:
          "Speech recognition encountered a network issue. Please retry or type below.",
      };

      if (code === "network") {
        this._fatalSttError = true;
        this._userWantsListening = false;
        this._clearSilenceTimer();
      }

      const canRetry = code !== "not-allowed" && code !== "service-not-allowed";
      this.onError(messages[code] || `Microphone error (${code}). Please retry or type below.`, {
        canRetry,
      });
    };

    recognition.onend = () => {
      if (this._recognition !== recognition) return;

      // Preserve anything finalised in this recognition slice
      if (this._sessionFinalText.trim()) {
        this._committedText = [this._committedText, this._sessionFinalText]
          .filter((s) => s && s.trim())
          .join(" ")
          .trim();
        this._sessionFinalText = "";
      }

      // If the browser stopped early while the user still wants to speak,
      // transparently restart without dropping words (up to a safe cap).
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
        } catch {
          // Fall through to normal finish
        }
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

  startListening() {
    if (this._locked) return false;
    if (!this.sttSupported) {
      this.onError(
        "Voice recognition isn't supported in this browser. Please use Chrome, Edge, or type below.",
        { canRetry: false }
      );
      return false;
    }

    // Never allow Margaret to keep talking over the student
    this.stopSpeaking();

    if (this.isListening) {
      // User tapped mic again to finish speaking and send right away
      this.stopListening({ submit: true });
      return false;
    }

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
      this._userWantsListening = false;
      this.onError("Could not start the microphone. Please check permissions and retry.", {
        canRetry: true,
      });
      return false;
    }
  }

  stopListening({ submit = true } = {}) {
    this._clearSilenceTimer();
    this._userWantsListening = false;
    this._submitOnEnd = submit;

    if (!this._recognition) {
      this.isListening = false;
      return;
    }
    const rec = this._recognition;
    try {
      rec.stop();
    } catch {
      this._recognition = null;
      this.isListening = false;
      this.onInterim("");
      this.onStateChange("idle");
    }
  }

  cancelListening() {
    this._clearSilenceTimer();
    this._userWantsListening = false;
    this._submitOnEnd = false;
    this._committedText = "";
    this._sessionFinalText = "";
    this._lastInterimText = "";
    this._hasSpokenAnyWord = false;

    if (!this._recognition) {
      this.isListening = false;
      return;
    }
    const rec = this._recognition;
    this._recognition = null;
    this.isListening = false;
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
