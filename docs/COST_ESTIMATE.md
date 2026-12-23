# Cost-Per-Session Estimate

> **Transparency Note:** Token counts below are engineering estimates based on our concise prompt sizes and `max_output_tokens` caps. Actual billed tokens are tracked live per session in the feedback dashboard under **Session Telemetry & Token Usage**. Prices reflect published Google AI Studio / Gemini API standard rates researched in December 2026 — always verify current pricing at [ai.google.dev/gemini-api/docs/pricing](https://ai.google.dev/gemini-api/docs/pricing).

---

## Model Pricing Assumptions (Standard Paid Tier)

| Model | Input (per 1M tokens) | Output (per 1M tokens) | Source |
| :--- | :---: | :---: | :--- |
| **`gemini-3.5-flash-lite`** *(default)* | \$0.30 | \$2.50 | Google AI Studio / Gemini API pricing (2026) |
| **`gemini-2.5-flash`** *(optional)* | \$0.30 | \$2.50 | Google AI Studio / Gemini API pricing (2026) |

*Note: `thinking_budget=0` is configured for 2.5 Flash/Flash-Lite models to avoid hidden internal reasoning output token charges. Google AI Studio also offers a constrained free tier for prototyping (check Google's data-use terms before sending any non-fictional content).*

---

## Estimated Token Consumption — Typical 10-Turn Session

Assumes:
- **Opening greeting, Settings, Stop Audio, Restart:** `0` API calls (`\$0.00`).
- **Speech-to-Text:** Client-side browser `SpeechRecognition` (`\$0.00`).
- **Text-to-Speech:** Default `edge-tts` neural voice (`\$0.00` — optional ElevenLabs incurs separate per-character fees).
- **10 student turns**, triggering **1 rolling summary** (because `RECENT_TURN_WINDOW=6`, `SUMMARY_TRIGGER_TURNS=4`).
- **1 final evaluation call** on completion.

| Call Type | Calls | Est. Input / Call | Est. Output / Call | Total Input | Total Output |
| :--- | :---: | :---: | :---: | :---: | :---: |
| Safety Monitor (`check_student_distress`) | 10 | ~240 | ~35 | 2,400 | 350 |
| Margaret Turn (`generate_margaret_turn`) | 10 | ~620 | ~110 | 6,200 | 1,100 |
| Rolling Summary (`summarize_history`) | 1 | ~450 | ~90 | 450 | 90 |
| Final Evaluation (`generate_final_feedback`) | 1 | ~1,300 | ~420 | 1,300 | 420 |
| **Session Total** | **22** | — | — | **10,350** | **1,960** |

---

## Estimated Cost Per Completed Session

| Model Configuration | Input Cost | Output Cost | **Total / Session** | **Est. Cost / 1,000 Sessions** |
| :--- | :---: | :---: | :---: | :---: |
| **`gemini-3.5-flash-lite`** *(default)* | \$0.003105 | \$0.004900 | **~\$0.0080** | **~\$8.01** |
| **`gemini-2.5-flash`** *(optional)* | \$0.003105 | \$0.004900 | **~\$0.0080** | **~\$8.01** |

### Why Cost Stays Low
1. Single structured call combines Margaret's dialogue, mood, behaviour classification, trust delta, and memory facts (no separate "mood classifier" or "fact extractor" call).
2. Rolling summary caps history growth for longer sessions (20+ turns stay bounded).
3. Client-side STT + `edge-tts` eliminates paid voice API charges by default.
4. `client_turn_id` idempotency and cached end-of-session feedback prevent duplicate calls.
5. Zero LLM calls for session start, stopping audio, opening settings, or restarting.
6. Early safety pause immediately skips Margaret's call and the evaluation call.
