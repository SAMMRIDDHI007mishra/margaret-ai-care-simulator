/**
 * Main UI controller for Margaret — AI Elderly Care Communication Simulator.
 */

import { api } from "./api.js?v=3";
import { VoiceEngine } from "./voice.js?v=3";

const EMOTION_LABELS = {
  cautious: "Cautious",
  defensive: "Defensive",
  anxious: "Anxious",
  confused: "Confused",
  comfortable: "Comfortable",
  reassured: "Reassured",
};

const DIMENSION_META = [
  ["communication", "Communication Quality"],
  ["empathy", "Empathy & Patience"],
  ["consent", "Respect for Consent"],
  ["dignity", "Preservation of Dignity"],
  ["active_listening", "Active Listening"],
  ["offering_choices", "Offering Choices"],
  ["response_to_refusal", "Response to Refusal"],
  ["avoiding_coercion", "Avoiding Pressure / Coercion"],
];

const state = {
  sessionId: null,
  status: "idle", // idle | active | paused_safety | completed
  isSending: false,
  autoSpeak: true,
  autoSendVoice: true,
  timerInterval: null,
  elapsedSeconds: 0,
  lastFailedMessage: null,
  lastFailedTurnId: null,
  chatAbort: null,
  health: null,
};

const el = {
  statusBadge: document.getElementById("statusBadge"),
  statusText: document.getElementById("statusText"),
  sessionTimer: document.getElementById("sessionTimer"),
  welcomeHero: document.getElementById("welcomeHero"),
  turnCountBadge: document.getElementById("turnCountBadge"),
  conversationProgressFill: document.getElementById("conversationProgressFill"),
  avatarWrapper: document.getElementById("avatarWrapper"),
  emotionBadge: document.getElementById("emotionBadge"),

  startBtn: document.getElementById("startBtn"),
  endBtn: document.getElementById("endBtn"),
  restartBtn: document.getElementById("restartBtn"),

  configWarning: document.getElementById("configWarning"),
  voiceActivityBar: document.getElementById("voiceActivityBar"),
  voiceActivityLabel: document.getElementById("voiceActivityLabel"),
  stopAudioBtn: document.getElementById("stopAudioBtn"),

  inlineAlert: document.getElementById("inlineAlert"),
  inlineAlertText: document.getElementById("inlineAlertText"),
  retryMicBtn: document.getElementById("retryMicBtn"),
  dismissAlertBtn: document.getElementById("dismissAlertBtn"),

  chatThread: document.getElementById("chatThread"),
  emptyState: document.getElementById("emptyState"),
  interimBar: document.getElementById("interimBar"),
  interimText: document.getElementById("interimText"),

  micBtn: document.getElementById("micBtn"),
  textForm: document.getElementById("textForm"),
  messageInput: document.getElementById("messageInput"),
  sendBtn: document.getElementById("sendBtn"),
  micHintText: document.getElementById("micHintText"),

  safetyOverlay: document.getElementById("safetyOverlay"),
  safetyMessage: document.getElementById("safetyMessage"),
  reviewLocalLogBtn: document.getElementById("reviewLocalLogBtn"),
  safetyRestartBtn: document.getElementById("safetyRestartBtn"),

  feedbackOverlay: document.getElementById("feedbackOverlay"),
  feedbackBody: document.getElementById("feedbackBody"),
  closeFeedbackBtn: document.getElementById("closeFeedbackBtn"),
  printFeedbackBtn: document.getElementById("printFeedbackBtn"),
  feedbackRestartBtn: document.getElementById("feedbackRestartBtn"),

  openSettingsBtn: document.getElementById("openSettingsBtn"),
  settingsOverlay: document.getElementById("settingsOverlay"),
  closeSettingsBtn: document.getElementById("closeSettingsBtn"),
  doneSettingsBtn: document.getElementById("doneSettingsBtn"),
  autoSpeakToggle: document.getElementById("autoSpeakToggle"),
  autoSendVoiceToggle: document.getElementById("autoSendVoiceToggle"),
  voiceModeSelect: document.getElementById("voiceModeSelect"),
  sttModeSelect: document.getElementById("sttModeSelect"),
  sttLangSelect: document.getElementById("sttLangSelect"),
  browserVoiceSelect: document.getElementById("browserVoiceSelect"),
  serverVoiceInfo: document.getElementById("serverVoiceInfo"),
  speechRateRange: document.getElementById("speechRateRange"),
  speechRateValue: document.getElementById("speechRateValue"),
  runtimeInfoBox: document.getElementById("runtimeInfoBox"),
  testVoiceBtn: document.getElementById("testVoiceBtn"),

  restartOverlay: document.getElementById("restartOverlay"),
  cancelRestartBtn: document.getElementById("cancelRestartBtn"),
  confirmRestartBtn: document.getElementById("confirmRestartBtn"),

  loadingOverlay: document.getElementById("loadingOverlay"),
  loadingTitle: document.getElementById("loadingTitle"),
};

// ---------------------------------------------------------------------------
// Voice Engine Initialization
// ---------------------------------------------------------------------------

const voice = new VoiceEngine({
  onStateChange: (vState) => handleVoiceStateChange(vState),
  onInterim: (text) => {
    if (text) {
      el.interimBar.classList.remove("hidden");
      el.interimText.textContent = text;
    } else {
      el.interimBar.classList.add("hidden");
    }
  },
  onFinalTranscript: (transcript) => {
    if (state.status !== "active" || state.isSending) return;
    if (state.autoSendVoice) {
      sendStudentMessage(transcript);
    } else {
      el.messageInput.value = transcript;
      autoResizeTextarea();
      el.messageInput.focus();
    }
  },
  onError: (msg, { canRetry }) => {
    showAlert(msg, { canRetryMic: Boolean(canRetry) });
  },
  onVoicesLoaded: (voices) => populateBrowserVoiceDropdown(voices),
});

function populateBrowserVoiceDropdown(voices) {
  const current = el.browserVoiceSelect.value;
  el.browserVoiceSelect.innerHTML =
    '<option value="">Automatic (best female English voice)</option>';
  voices.forEach((v) => {
    const opt = document.createElement("option");
    opt.value = v.voiceURI;
    opt.textContent = `${v.name} (${v.lang})`;
    el.browserVoiceSelect.appendChild(opt);
  });
  if (current) el.browserVoiceSelect.value = current;
}

// ---------------------------------------------------------------------------
// UI Helpers
// ---------------------------------------------------------------------------

function makeTurnId() {
  if (crypto?.randomUUID) return crypto.randomUUID();
  return `turn-${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
}

function formatTime(totalSeconds) {
  const mins = String(Math.floor(totalSeconds / 60)).padStart(2, "0");
  const secs = String(totalSeconds % 60).padStart(2, "0");
  return `${mins}:${secs}`;
}

function startTimer() {
  stopTimer();
  state.elapsedSeconds = 0;
  el.sessionTimer.textContent = "00:00";
  state.timerInterval = setInterval(() => {
    state.elapsedSeconds += 1;
    el.sessionTimer.textContent = formatTime(state.elapsedSeconds);
  }, 1000);
}

function stopTimer() {
  if (state.timerInterval) {
    clearInterval(state.timerInterval);
    state.timerInterval = null;
  }
}

function setStatusPill(kind, label) {
  el.statusBadge.className = `status-pill status-${kind}`;
  el.statusText.textContent = label;
}

function setEmotion(emotion) {
  const key = EMOTION_LABELS[emotion] ? emotion : "cautious";
  el.emotionBadge.className = `emotion-pill emotion-${key}`;
  el.emotionBadge.textContent = EMOTION_LABELS[key];
}

function showAlert(message, { canRetryMic = false } = {}) {
  el.inlineAlertText.textContent = message;
  el.retryMicBtn.classList.toggle("hidden", !canRetryMic);
  el.inlineAlert.classList.remove("hidden");
}

function hideAlert() {
  el.inlineAlert.classList.add("hidden");
  el.retryMicBtn.classList.add("hidden");
}

function autoResizeTextarea() {
  el.messageInput.style.height = "auto";
  el.messageInput.style.height = `${Math.min(el.messageInput.scrollHeight, 110)}px`;
}

function syncControls() {
  const isActive = state.status === "active";
  const isPausedSafety = state.status === "paused_safety";
  const isCompleted = state.status === "completed";

  el.startBtn.disabled = isActive || state.isSending;
  el.endBtn.disabled = !isActive || state.isSending;
  el.restartBtn.disabled = state.status === "idle";

  const canInput = isActive && !state.isSending;
  el.micBtn.disabled = !canInput || !voice.sttSupported;
  el.messageInput.disabled = !isActive;
  el.sendBtn.disabled = !canInput;

  el.messageInput.placeholder = isActive
    ? "Speak via mic or write to Margaret…"
    : isPausedSafety
      ? "Paused for wellbeing."
      : isCompleted
        ? "Completed — start fresh to practise again."
        : "Start simulation to chat…";

  el.stopAudioBtn.disabled = !voice.isSpeaking;
  el.micBtn.classList.toggle("is-listening", voice.isListening);
  el.micBtn.setAttribute("aria-pressed", String(voice.isListening));
  el.micBtn.setAttribute(
    "aria-label",
    voice.isListening ? "Stop listening" : "Start voice input"
  );
}

function handleVoiceStateChange(vState) {
  el.avatarWrapper.classList.toggle("is-speaking", vState === "speaking");
  el.avatarWrapper.classList.toggle("is-listening", vState === "listening");

  if (state.status === "active") {
    if (vState === "listening") {
      el.voiceActivityBar.dataset.state = "listening";
      el.voiceActivityLabel.textContent =
        "Listening… speak your full sentence, then pause or tap the mic.";
      setStatusPill("listening", "Listening");
    } else if (vState === "speaking") {
      el.voiceActivityBar.dataset.state = "speaking";
      el.voiceActivityLabel.textContent = "Margaret is speaking…";
      setStatusPill("speaking", "Speaking");
    } else if (vState === "processing" || state.isSending) {
      el.voiceActivityBar.dataset.state = "processing";
      el.voiceActivityLabel.textContent =
        vState === "processing" ? "Transcribing your voice…" : "Processing your response…";
      setStatusPill("processing", "Thinking");
    } else {
      el.voiceActivityBar.dataset.state = "idle";
      el.voiceActivityLabel.textContent = "Your turn — tap the microphone or type below.";
      setStatusPill("active", "In Session");
    }
  }
  syncControls();
}

function scrollToBottom() {
  el.chatThread.scrollTop = el.chatThread.scrollHeight;
}

function appendMessage(role, text, { showReplay = false } = {}) {
  el.emptyState.classList.add("hidden");

  const row = document.createElement("div");
  row.className = `message-row ${role}`;

  if (role === "margaret") {
    const img = document.createElement("img");
    img.className = "msg-avatar";
    img.src = "/assets/margaret.jpg";
    img.alt = "Margaret";
    row.appendChild(img);
  }

  const wrap = document.createElement("div");
  wrap.className = "msg-bubble-wrap";

  const meta = document.createElement("div");
  meta.className = "msg-meta";
  const timeStr = new Date().toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  const who = role === "margaret" ? "Margaret" : "You";
  meta.textContent = `${who} · ${timeStr}`;

  if (role === "margaret" && showReplay) {
    const replayBtn = document.createElement("button");
    replayBtn.type = "button";
    replayBtn.className = "msg-replay-btn";
    replayBtn.title = "Play Margaret's line again";
    replayBtn.innerHTML =
      '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><polygon points="6,4 20,12 6,20"/></svg><span>Replay</span>';
    replayBtn.addEventListener("click", () => {
      if (state.status !== "paused_safety") {
        voice.speak(text);
      }
    });
    meta.appendChild(replayBtn);
  }

  const bubble = document.createElement("div");
  bubble.className = "msg-bubble";
  bubble.textContent = text;

  wrap.appendChild(meta);
  wrap.appendChild(bubble);
  row.appendChild(wrap);
  el.chatThread.appendChild(row);
  scrollToBottom();
  return row;
}

function appendSystemEvent(text) {
  const pill = document.createElement("div");
  pill.className = "system-event";
  pill.textContent = text;
  el.chatThread.appendChild(pill);
  scrollToBottom();
}

function addTypingIndicator() {
  removeTypingIndicator();
  const row = document.createElement("div");
  row.className = "message-row margaret";
  row.id = "typingIndicator";

  const img = document.createElement("img");
  img.className = "msg-avatar";
  img.src = "/assets/margaret.jpg";
  img.alt = "Margaret";
  row.appendChild(img);

  const bubble = document.createElement("div");
  bubble.className = "msg-bubble typing-bubble";
  bubble.setAttribute("aria-label", "Margaret is thinking");
  bubble.innerHTML = "<span></span><span></span><span></span>";
  row.appendChild(bubble);

  el.chatThread.appendChild(row);
  scrollToBottom();
}

function removeTypingIndicator() {
  const existing = document.getElementById("typingIndicator");
  if (existing) existing.remove();
}

function resetChatThread() {
  el.chatThread.innerHTML = "";
  el.chatThread.appendChild(el.emptyState);
  el.emptyState.classList.remove("hidden");
}

// ---------------------------------------------------------------------------
// Session Lifecycle
// ---------------------------------------------------------------------------

async function loadHealth() {
  try {
    const health = await api.getHealth();
    state.health = health;
    el.configWarning.classList.toggle("hidden", Boolean(health.ai_configured));

    const providerLabels = {
      edge: `Edge Neural TTS (${health.tts_voice})`,
      elevenlabs: "ElevenLabs Neural TTS",
      browser: "Browser Speech Synthesis",
    };
    el.serverVoiceInfo.textContent = `Server default: ${
      providerLabels[health.tts_provider] || health.tts_provider
    }`;
    el.runtimeInfoBox.textContent =
      `Model: ${health.model} · Evaluation: ${health.eval_model} · ` +
      `API Status: ${health.ai_configured ? "Configured" : "Key Missing"}`;

    if (health.tts_provider === "browser") {
      el.voiceModeSelect.value = "browser";
      voice.voiceMode = "browser";
    }
  } catch {
    el.runtimeInfoBox.textContent = "Unable to load server health status.";
  }
}

async function startSimulation() {
  hideAlert();
  voice.stopAll();
  voice.unlock();

  try {
    const res = await api.startSession();
    applyFreshSession(res);
  } catch (err) {
    showAlert(err.message || "Could not start the simulation.");
  }
}

function updateTrainingProgress(turns) {
  const safeTurns = Math.max(0, Number(turns) || 0);
  if (el.turnCountBadge) {
    el.turnCountBadge.textContent = safeTurns === 1 ? "1 turn" : `${safeTurns} turns`;
  }
  if (el.conversationProgressFill) {
    const pct = Math.min(100, Math.round((safeTurns / 6) * 100));
    el.conversationProgressFill.style.width = `${pct}%`;
  }
}

function applyFreshSession(res) {
  state.sessionId = res.session_id;
  state.status = "active";
  state.isSending = false;
  state.lastFailedMessage = null;
  state.lastFailedTurnId = null;

  resetChatThread();
  updateTrainingProgress(0);
  if (el.welcomeHero) el.welcomeHero.classList.add("is-compact");
  el.messageInput.value = "";
  autoResizeTextarea();
  setEmotion(res.emotional_state || "cautious");
  setStatusPill("active", "In Session");
  el.configWarning.classList.toggle("hidden", Boolean(res.ai_configured));
  el.safetyOverlay.classList.add("hidden");
  el.feedbackOverlay.classList.add("hidden");
  el.restartOverlay.classList.add("hidden");

  startTimer();
  appendMessage("margaret", res.opening_message, { showReplay: true });
  el.voiceActivityLabel.textContent = "Margaret is ready. Listen or respond below.";
  syncControls();

  if (state.autoSpeak) {
    voice.speak(res.opening_message);
  }
}

async function sendStudentMessage(rawText, { reuseTurnId = null } = {}) {
  const text = (rawText || "").trim();
  if (!text || state.status !== "active" || state.isSending || !state.sessionId) return;

  hideAlert();
  voice.stopAll();

  const turnId = reuseTurnId || makeTurnId();
  const studentRow = appendMessage("student", text);
  el.messageInput.value = "";
  autoResizeTextarea();

  state.isSending = true;
  el.voiceActivityBar.dataset.state = "processing";
  el.voiceActivityLabel.textContent = "Processing your response…";
  setStatusPill("processing", "Thinking");
  addTypingIndicator();
  syncControls();

  const controller = new AbortController();
  state.chatAbort = controller;

  try {
    const res = await api.sendMessage({
      sessionId: state.sessionId,
      message: text,
      clientTurnId: turnId,
      signal: controller.signal,
    });

    state.chatAbort = null;
    removeTypingIndicator();
    state.isSending = false;
    state.lastFailedMessage = null;
    state.lastFailedTurnId = null;

    if (res.safety_triggered || res.status === "paused_safety") {
      triggerSafetyPause(res.safety_message);
      return;
    }

    setEmotion(res.emotional_state);
    if (typeof res.turn_number === "number") {
      updateTrainingProgress(res.turn_number);
    }
    if (res.reply) {
      appendMessage("margaret", res.reply, { showReplay: true });
      syncControls();
      if (state.autoSpeak) {
        await voice.speak(res.reply);
      } else {
        handleVoiceStateChange("idle");
      }
    } else {
      handleVoiceStateChange("idle");
    }
  } catch (err) {
    state.chatAbort = null;
    removeTypingIndicator();
    state.isSending = false;

    if (err.name === "AbortError") {
      handleVoiceStateChange("idle");
      return;
    }

    state.lastFailedMessage = text;
    state.lastFailedTurnId = turnId;
    if (studentRow && studentRow.parentNode) {
      studentRow.remove();
    }
    showAlert(err.message || "Failed to send message. Please try again.");
    el.messageInput.value = text;
    autoResizeTextarea();
    handleVoiceStateChange("idle");
  }
}

function triggerSafetyPause(message) {
  state.status = "paused_safety";
  state.isSending = false;
  stopTimer();
  voice.lockForSafety();

  if (state.chatAbort) {
    try {
      state.chatAbort.abort();
    } catch {}
    state.chatAbort = null;
  }

  removeTypingIndicator();
  setStatusPill("paused", "Paused for Support");
  el.voiceActivityBar.dataset.state = "idle";
  el.voiceActivityLabel.textContent =
    "Simulation paused. Please speak with your trainer for support.";
  appendSystemEvent("Simulation paused — trainer support recommended.");
  syncControls();

  if (message) {
    el.safetyMessage.textContent = message;
  }
  el.safetyOverlay.classList.remove("hidden");
}

async function endSimulationAndEvaluate() {
  if (!state.sessionId || state.status !== "active" || state.isSending) return;

  hideAlert();
  voice.stopAll();
  stopTimer();

  el.loadingTitle.textContent = "Generating your feedback…";
  el.loadingOverlay.classList.remove("hidden");

  try {
    const res = await api.endSession(state.sessionId);
    el.loadingOverlay.classList.add("hidden");

    if (res.safety_triggered || res.status === "paused_safety") {
      triggerSafetyPause(res.safety_message);
      return;
    }

    state.status = "completed";
    setStatusPill("completed", "Completed");
    el.voiceActivityBar.dataset.state = "idle";
    el.voiceActivityLabel.textContent =
      "Simulation complete. Review your feedback or restart anytime.";
    syncControls();

    renderFeedbackReport(res);
    el.feedbackOverlay.classList.remove("hidden");
  } catch (err) {
    el.loadingOverlay.classList.add("hidden");
    showAlert(err.message || "Unable to generate feedback right now.");
    syncControls();
  }
}

async function performRestart() {
  hideAlert();
  voice.stopAll();
  voice.unlock();
  stopTimer();
  el.restartOverlay.classList.add("hidden");
  el.safetyOverlay.classList.add("hidden");
  el.feedbackOverlay.classList.add("hidden");

  if (state.chatAbort) {
    try {
      state.chatAbort.abort();
    } catch {}
    state.chatAbort = null;
  }

  try {
    const res = await api.resetSession(state.sessionId);
    applyFreshSession(res.session);
  } catch (err) {
    showAlert(err.message || "Could not restart the session.");
  }
}

// ---------------------------------------------------------------------------
// Feedback Rendering
// ---------------------------------------------------------------------------

function scoreTone(score) {
  if (score >= 75) return "high";
  if (score >= 50) return "mid";
  return "low";
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function renderFeedbackReport(res) {
  if (!res.scored || !res.feedback) {
    el.feedbackBody.innerHTML = `
      <div class="fb-flag-banner fb-flag-positive">
        ${escapeHtml(res.note || "No assessment score was generated for this session.")}
      </div>
    `;
    return;
  }

  const fb = res.feedback;
  const metrics = res.metrics;
  const circumference = 2 * Math.PI * 46;
  const offset = circumference * (1 - Math.max(0, Math.min(100, fb.overall_score)) / 100);

  let flagHtml = "";
  if (metrics && metrics.coercion_incidents > 0) {
    flagHtml = `
      <div class="fb-flag-banner fb-flag-caution">
        <strong>Pressure or coercion noted (${metrics.coercion_incidents} ${
          metrics.coercion_incidents === 1 ? "instance" : "instances"
        }):</strong> Forced compliance is never rewarded in this assessment. Focus on slowing down, asking permission, and respecting Margaret's boundaries.
      </div>`;
  } else if (metrics && metrics.final_consent_status !== "agreed_freely" && metrics.refusals_respected_or_noted > 0) {
    flagHtml = `
      <div class="fb-flag-banner fb-flag-positive">
        <strong>Respecting refusal is valid care:</strong> Margaret did not agree to shower during this session, and your evaluation reflects how kindly and respectfully you upheld her dignity and autonomy.
      </div>`;
  }

  const dimensionsHtml = DIMENSION_META.map(([key, label]) => {
    const dim = fb[key];
    if (!dim) return "";
    const tone = scoreTone(dim.score);
    return `
      <div class="dim-card">
        <div class="dim-top">
          <span class="dim-name">${escapeHtml(label)}</span>
          <span class="dim-score score-${tone}">${dim.score}/100</span>
        </div>
        <div class="dim-bar">
          <div class="dim-bar-fill fill-${tone}" style="width: ${Math.max(0, Math.min(100, dim.score))}%"></div>
        </div>
        <p>${escapeHtml(dim.feedback)}</p>
      </div>
    `;
  }).join("");

  const strengthsHtml = (fb.strengths || []).map((s) => `<li>${escapeHtml(s)}</li>`).join("") ||
    "<li>Complete a longer conversation for detailed strengths.</li>";
  const improvementsHtml = (fb.improvements || []).map((s) => `<li>${escapeHtml(s)}</li>`).join("") ||
    "<li>Continue practicing open-ended, calm questions.</li>";

  const examplesHtml = (fb.examples || []).length
    ? `
      <div class="fb-examples">
        <h4>Concrete Moments From Your Conversation</h4>
        ${fb.examples
          .map(
            (ex) => `
          <div class="example-card">
            <p class="example-quote">"${escapeHtml(ex.student_quote)}"</p>
            <div class="example-meta"><strong>${escapeHtml(ex.category)}:</strong> ${escapeHtml(ex.observation)}</div>
          </div>`
          )
          .join("")}
      </div>`
    : "";

  const metricsHtml = metrics
    ? `
      <details class="fb-metrics">
        <summary>Session Telemetry &amp; Token Usage</summary>
        <div class="fb-metrics-grid">
          <div class="fb-metric-item"><span>Duration</span><strong>${formatTime(metrics.duration_seconds)}</strong></div>
          <div class="fb-metric-item"><span>Student Turns</span><strong>${metrics.total_student_turns}</strong></div>
          <div class="fb-metric-item"><span>Refusals Noted</span><strong>${metrics.refusals_respected_or_noted}</strong></div>
          <div class="fb-metric-item"><span>Total Tokens</span><strong>${metrics.token_usage?.total_tokens ?? 0}</strong></div>
          <div class="fb-metric-item"><span>API Calls</span><strong>${metrics.token_usage?.api_calls ?? 0}</strong></div>
          <div class="fb-metric-item"><span>Memory Summaries</span><strong>${metrics.summary_updates}</strong></div>
          <div class="fb-metric-item"><span>Final Mood</span><strong style="text-transform:capitalize">${escapeHtml(metrics.final_emotional_state)}</strong></div>
          <div class="fb-metric-item"><span>Consent State</span><strong>${escapeHtml(metrics.final_consent_status.replace(/_/g, " "))}</strong></div>
        </div>
      </details>`
    : "";

  el.feedbackBody.innerHTML = `
    <div class="fb-hero">
      <div class="score-ring" aria-label="Overall score ${fb.overall_score} out of 100">
        <svg viewBox="0 0 110 110">
          <circle class="ring-bg" cx="55" cy="55" r="46"></circle>
          <circle class="ring-val" cx="55" cy="55" r="46"
            stroke-dasharray="${circumference}"
            stroke-dashoffset="${offset}"></circle>
        </svg>
        <div class="score-ring-text">
          <span class="score-ring-num">${fb.overall_score}</span>
          <span class="score-ring-sub">OVERALL</span>
        </div>
      </div>
      <div class="fb-summary-text">
        <h3>Educator's Reflection</h3>
        <p>${escapeHtml(fb.overall_feedback)}</p>
      </div>
    </div>
    ${flagHtml}
    <div class="fb-dimensions">${dimensionsHtml}</div>
    <div class="fb-lists">
      <div class="fb-list-card">
        <h4>Key Strengths</h4>
        <ul>${strengthsHtml}</ul>
      </div>
      <div class="fb-list-card">
        <h4>Areas to Strengthen</h4>
        <ul>${improvementsHtml}</ul>
      </div>
    </div>
    ${examplesHtml}
    ${metricsHtml}
  `;
}

// ---------------------------------------------------------------------------
// Event Wiring
// ---------------------------------------------------------------------------

el.startBtn.addEventListener("click", startSimulation);
el.endBtn.addEventListener("click", endSimulationAndEvaluate);
el.restartBtn.addEventListener("click", () => {
  el.restartOverlay.classList.remove("hidden");
});
el.cancelRestartBtn.addEventListener("click", () => {
  el.restartOverlay.classList.add("hidden");
});
el.confirmRestartBtn.addEventListener("click", performRestart);

el.stopAudioBtn.addEventListener("click", () => {
  voice.stopSpeaking();
});

el.micBtn.addEventListener("click", () => {
  hideAlert();
  if (voice.isListening) {
    voice.stopListening();
  } else {
    voice.startListening();
  }
});

el.retryMicBtn.addEventListener("click", () => {
  hideAlert();
  voice.startListening();
});

el.dismissAlertBtn.addEventListener("click", hideAlert);

el.textForm.addEventListener("submit", (e) => {
  e.preventDefault();
  const value = el.messageInput.value.trim();
  if (!value) return;
  const reuse = state.lastFailedMessage === value ? state.lastFailedTurnId : null;
  sendStudentMessage(value, { reuseTurnId: reuse });
});

el.messageInput.addEventListener("input", autoResizeTextarea);
el.messageInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    el.textForm.requestSubmit();
  }
});

// Safety modal actions
el.reviewLocalLogBtn.addEventListener("click", () => {
  el.safetyOverlay.classList.add("hidden");
});
el.safetyRestartBtn.addEventListener("click", performRestart);

// Feedback modal actions
el.closeFeedbackBtn.addEventListener("click", () => {
  el.feedbackOverlay.classList.add("hidden");
});
el.printFeedbackBtn.addEventListener("click", () => window.print());
el.feedbackRestartBtn.addEventListener("click", performRestart);

// Settings modal actions (ZERO LLM calls)
el.openSettingsBtn.addEventListener("click", () => {
  el.settingsOverlay.classList.remove("hidden");
});
el.closeSettingsBtn.addEventListener("click", () => {
  el.settingsOverlay.classList.add("hidden");
});
el.doneSettingsBtn.addEventListener("click", () => {
  el.settingsOverlay.classList.add("hidden");
});

el.autoSpeakToggle.addEventListener("change", (e) => {
  state.autoSpeak = e.target.checked;
  if (!state.autoSpeak) voice.stopSpeaking();
});

el.autoSendVoiceToggle.addEventListener("change", (e) => {
  state.autoSendVoice = e.target.checked;
});

el.voiceModeSelect.addEventListener("change", (e) => {
  voice.voiceMode = e.target.value;
});

el.sttModeSelect.addEventListener("change", (e) => {
  voice.sttMode = e.target.value;
});

el.sttLangSelect.addEventListener("change", (e) => {
  voice.recognitionLang = e.target.value;
});

el.browserVoiceSelect.addEventListener("change", (e) => {
  voice.selectedBrowserVoiceURI = e.target.value;
});

el.speechRateRange.addEventListener("input", (e) => {
  const val = parseFloat(e.target.value);
  voice.speechRate = val;
  const tag = val < 0.88 ? "Gentle" : val <= 0.96 ? "Calm" : "Natural";
  el.speechRateValue.textContent = `${val.toFixed(2)}× (${tag})`;
});

el.testVoiceBtn.addEventListener("click", () => {
  if (state.status === "paused_safety") return;
  voice.speak("Hello dear. This is how my voice sounds during our conversation.");
});

// Close overlays on Escape key
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    el.settingsOverlay.classList.add("hidden");
    el.restartOverlay.classList.add("hidden");
    el.feedbackOverlay.classList.add("hidden");
  }
});

// Initial bootstrap
if (!voice.sttSupported) {
  el.micHintText.textContent =
    "Voice recognition is not supported in this browser. Text input is fully supported.";
}
syncControls();
loadHealth();
