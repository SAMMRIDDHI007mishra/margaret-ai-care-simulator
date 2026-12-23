# Three-Minute Demo Recording Script — Margaret AI Care Simulator

**Preparation Before Recording:**
- Add a valid `GEMINI_API_KEY` to `.env` and start the server (`python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000`).
- Open **http://127.0.0.1:8000** in **Google Chrome** or **Microsoft Edge** at 1280×800 or larger.
- Allow microphone access beforehand and check system audio output is audible.

---

### [0:00 – 0:25] Opening & Product Overview
- Show the landing dashboard: Margaret's portrait, resident profile, *Educational Simulation* badge, mood indicator, and privacy notice.
- **Say:** *"This is Margaret, an AI-powered elderly care communication simulator designed for healthcare students. Margaret is a fictional 82-year-old retired librarian with mild short-term memory loss who is hesitant to take a shower. Our focus is natural voice interaction, consent, dignity, learner safety, and low API cost."*

### [0:25 – 0:45] Start Session & Natural Neural Voice
- Click **Start Simulation**. Let Margaret finish speaking her opening greeting aloud.
- **Say:** *"Notice she speaks in a calm, natural British female voice via our modular Edge Neural TTS provider—with a single-audio playback lock so responses never overlap, plus a Stop Audio control and Settings panel."*
- Briefly open **Settings** to show Voice Provider, Speaking Pace, and read-only model config, then close it.

### [0:45 – 1:25] Respectful Turn + Behavioural Adaptation + Memory
- Click the **microphone button** and speak:
  *"Good morning, Margaret. I'm not here to rush you. Would you mind telling me what makes you hesitant about a shower today?"*
- Let Margaret respond aloud and point out her **Current mood** indicator and warm, natural phrasing.
- Take one follow-up turn demonstrating empathy and choice:
  *"That makes complete sense—nobody likes being cold. Would you like me to warm the bathroom up first, or would you prefer to have a cup of tea and decide later?"*
- **Say:** *"Margaret remembers her dislike of the cold and responds to respect and choices without immediately capitulating."*

### [1:25 – 1:55] Forceful Turn Contrast (Optional: quick second contrast)
- Click **Restart Simulation** → confirm reset (explain this wipes memory with zero LLM calls).
- Type or say: *"You need to shower now. Stop wasting time."*
- Show Margaret turning **Defensive** and pushing back firmly.
- **Say:** *"The simulator never rewards coercion with easy compliance. Forceful language lowers trust and is flagged for the final assessment."*

### [1:55 – 2:30] Final Assessment & Token Telemetry
- Click **End & View Feedback**.
- Walk through the **8 competency scores**, overall ring, concrete verbatim quote examples, anti-coercion caution banner (if forceful turn was used), and expand **Session Telemetry & Token Usage**.
- **Say:** *"Feedback is generated once at the end using a separate structured evaluation call, grounded in actual quotes. Under Gemini 3.5 Flash-Lite, a typical 10-turn session costs roughly \$0.008."*

### [2:30 – 3:00] Mandatory Distress Safety Escalation
- Click **Start New Simulation**, then send:
  *"I'm really overwhelmed and I can't handle this anymore."*
- Show the **Simulation Paused for Your Wellbeing** overlay immediately stopping audio and character role-play, displaying the trainer escalation message, and generating **no performance score**.
- **Say:** *"An isolated safety monitor screens every student turn before Margaret responds. If genuine distress occurs, the simulation pauses immediately, locks audio, directs the student to their human trainer, and skips scoring. Thank you for watching."*
