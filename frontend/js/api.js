/**
 * API client for Margaret backend.
 * Zero secrets live in the frontend; all AI and TTS keys stay on the server.
 */

export class ApiError extends Error {
  constructor(message, status = 0) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function requestJson(url, options = {}) {
  let response;
  try {
    response = await fetch(url, {
      ...options,
      headers: {
        "Content-Type": "application/json",
        ...(options.headers || {}),
      },
    });
  } catch (err) {
    if (err.name === "AbortError") throw err;
    throw new ApiError(
      "Unable to reach the simulation server. Please check that the backend is running.",
      0
    );
  }

  let data = null;
  const contentType = response.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    data = await response.json().catch(() => null);
  }

  if (!response.ok) {
    const detail =
      (data && (data.detail || data.message)) ||
      `Request failed (${response.status}).`;
    throw new ApiError(detail, response.status);
  }

  return data;
}

export const api = {
  getHealth() {
    return requestJson("/api/health", { method: "GET" });
  },

  startSession() {
    return requestJson("/api/session/start", {
      method: "POST",
      body: JSON.stringify({}),
    });
  },

  resetSession(previousSessionId) {
    return requestJson("/api/session/reset", {
      method: "POST",
      body: JSON.stringify({ session_id: previousSessionId || null }),
    });
  },

  sendMessage({ sessionId, message, clientTurnId, signal }) {
    return requestJson("/api/chat", {
      method: "POST",
      body: JSON.stringify({
        session_id: sessionId,
        message,
        client_turn_id: clientTurnId,
      }),
      signal,
    });
  },

  endSession(sessionId) {
    return requestJson("/api/session/end", {
      method: "POST",
      body: JSON.stringify({ session_id: sessionId }),
    });
  },

  transcribeAudio({ audioBase64, mimeType, signal }) {
    return requestJson("/api/voice/transcribe", {
      method: "POST",
      body: JSON.stringify({
        audio_base64: audioBase64,
        mime_type: mimeType || "audio/webm",
      }),
      signal,
    });
  },

  async synthesizeSpeech({ text, rate, signal }) {
    const response = await fetch("/api/voice/synthesize", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text, rate }),
      signal,
    });

    if (response.status === 204) {
      return {
        audioBlob: null,
        fallbackToBrowser: true,
        provider: response.headers.get("X-TTS-Provider") || "browser",
      };
    }

    if (!response.ok) {
      return { audioBlob: null, fallbackToBrowser: true, provider: "browser" };
    }

    const blob = await response.blob();
    return {
      audioBlob: blob,
      fallbackToBrowser: false,
      provider: response.headers.get("X-TTS-Provider") || "server",
    };
  },
};
