"""FastAPI application for the Margaret AI Elderly Care Communication Simulator."""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.ai_service import (
    AIProviderProtocol,
    AIServiceError,
    GeminiProvider,
    enforce_anti_coercion_sanity,
)
from backend.config import BASE_DIR, Settings, get_settings
from backend.memory import INITIAL_OPENING_LINE, ConversationTurn, SessionStore
from backend.models import (
    ChatRequest,
    ChatResponse,
    EndSessionRequest,
    EndSessionResponse,
    ResetSessionRequest,
    ResetSessionResponse,
    ResidentProfile,
    SessionStartResponse,
    SynthesizeRequest,
    TranscribeRequest,
    TranscribeResponse,
    utc_now_iso,
)
from backend.safety import TRAINER_ESCALATION_MESSAGE, SafetyMonitor
from backend.voice_service import (
    VoiceProviderProtocol,
    build_voice_provider,
    sanitize_for_speech,
)

FRONTEND_DIR = BASE_DIR / "frontend"


class AppServices:
    """Dependency container holding runtime services (easily overridden in tests)."""

    def __init__(
        self,
        settings: Settings,
        ai_provider: AIProviderProtocol | None = None,
        voice_provider: VoiceProviderProtocol | None = None,
        store: SessionStore | None = None,
    ) -> None:
        self.settings = settings
        self.ai_provider = ai_provider or GeminiProvider(settings)
        self.voice_provider = voice_provider or build_voice_provider(settings)
        self.store = store or SessionStore(max_sessions=settings.max_sessions)
        self.safety_monitor = SafetyMonitor(self.ai_provider)


def create_app(services: AppServices | None = None) -> FastAPI:
    settings = services.settings if services else get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    logger = logging.getLogger("margaret.app")

    app_services = services or AppServices(settings)

    app = FastAPI(
        title="Margaret — AI Elderly Care Communication Simulator",
        version="1.0.0",
        description=(
            "Educational voice-enabled simulation for healthcare students practicing "
            "respectful, consent-focused communication with a fictional elderly resident."
        ),
    )

    app.state.services = app_services

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "microphone=(self)"
        path = request.url.path
        if path == "/" or path.startswith("/js/") or path == "/styles.css":
            response.headers["Cache-Control"] = "no-store, must-revalidate"
        return response

    def get_services(request: Request) -> AppServices:
        return request.app.state.services

    def _build_start_response(session_id: str, svc: AppServices) -> SessionStartResponse:
        session = svc.store.get_session(session_id)
        if session is None:
            raise HTTPException(status_code=500, detail="Failed to initialise session.")
        return SessionStartResponse(
            session_id=session.session_id,
            status=session.status,
            resident=ResidentProfile(),
            opening_message=INITIAL_OPENING_LINE,
            emotional_state=session.emotional_state,
            started_at=session.started_at,
            ai_configured=svc.settings.is_ai_configured,
        )

    @app.get("/api/health")
    def health(svc: AppServices = Depends(get_services)) -> dict[str, object]:
        return {
            "status": "ok",
            "active_sessions": svc.store.count(),
            **svc.settings.safe_public_summary(),
        }

    @app.get("/api/voice/config")
    def voice_config(svc: AppServices = Depends(get_services)) -> dict[str, object]:
        return {
            "provider": svc.voice_provider.name,
            "voice": svc.settings.edge_tts_voice if svc.voice_provider.name == "edge" else None,
            "rate": svc.settings.edge_tts_rate if svc.voice_provider.name == "edge" else None,
        }

    @app.post("/api/session/start", response_model=SessionStartResponse)
    def start_session(svc: AppServices = Depends(get_services)) -> SessionStartResponse:
        session = svc.store.create_session()
        logger.info("Simulation session started (id=%s...).", session.session_id[:8])
        return _build_start_response(session.session_id, svc)

    @app.post("/api/session/reset", response_model=ResetSessionResponse)
    def reset_session(
        payload: ResetSessionRequest,
        svc: AppServices = Depends(get_services),
    ) -> ResetSessionResponse:
        if payload.session_id:
            svc.store.delete_session(payload.session_id)
            logger.info("Simulation session reset (old=%s...).", payload.session_id[:8])
        new_session = svc.store.create_session()
        return ResetSessionResponse(
            previous_session_id=payload.session_id,
            session=_build_start_response(new_session.session_id, svc),
        )

    @app.post("/api/chat", response_model=ChatResponse)
    def chat(
        payload: ChatRequest,
        svc: AppServices = Depends(get_services),
    ) -> ChatResponse:
        session = svc.store.get_session(payload.session_id)
        if session is None:
            raise HTTPException(
                status_code=404,
                detail="Session not found or expired. Please start a new simulation.",
            )

        # Idempotency check: never make duplicate LLM calls for the same client turn ID
        if payload.client_turn_id and payload.client_turn_id in session.processed_turn_ids:
            cached = dict(session.processed_turn_ids[payload.client_turn_id])
            cached["duplicate_turn"] = True
            return ChatResponse(**cached)

        if session.status == "paused_safety":
            return ChatResponse(
                session_id=session.session_id,
                status="paused_safety",
                safety_triggered=True,
                safety_message=TRAINER_ESCALATION_MESSAGE,
                safety_category=session.safety_category or "overwhelm",  # type: ignore[arg-type]
                reply=None,
                emotional_state=session.emotional_state,
                turn_number=session.student_turn_count(),
            )

        if session.status == "completed":
            raise HTTPException(
                status_code=409,
                detail="This simulation has already ended. Please restart for a new session.",
            )

        # 1. ISOLATED SAFETY SCREENING FIRST (before Margaret generates anything)
        safety_snippet = session.build_safety_snippet(max_msgs=4)
        safety_result, safety_usage, used_fallback = svc.safety_monitor.evaluate(
            student_message=payload.message,
            recent_context=safety_snippet,
        )
        if safety_usage.api_calls > 0:
            session.token_usage.add(
                safety_usage.input_tokens,
                safety_usage.output_tokens,
                safety_usage.total_tokens,
            )

        if safety_result.is_distressed:
            session.status = "paused_safety"
            session.safety_triggered = True
            session.safety_category = safety_result.category
            session.ended_at = utc_now_iso()
            # Preserve the student's message in local session history without evaluating them
            session.turns.append(ConversationTurn(role="student", text=payload.message))
            logger.info(
                "Safety escalation triggered (session=%s..., category=%s, fallback=%s).",
                session.session_id[:8],
                safety_result.category,
                used_fallback,
            )
            resp = ChatResponse(
                session_id=session.session_id,
                status="paused_safety",
                safety_triggered=True,
                safety_message=TRAINER_ESCALATION_MESSAGE,
                safety_category=safety_result.category,
                reply=None,
                emotional_state=session.emotional_state,
                turn_number=session.student_turn_count(),
            )
            if payload.client_turn_id:
                session.processed_turn_ids[payload.client_turn_id] = resp.model_dump()
            return resp

        # 2. GENERATE MARGARET'S CHARACTER RESPONSE
        context_prompt = session.build_recent_context(svc.settings.recent_turn_window)
        try:
            turn_output, turn_usage = svc.ai_provider.generate_margaret_turn(
                context_prompt=context_prompt,
                student_message=payload.message,
            )
        except AIServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.user_message) from exc

        session.token_usage.add(
            turn_usage.input_tokens,
            turn_usage.output_tokens,
            turn_usage.total_tokens,
        )

        clean_dialogue = sanitize_for_speech(turn_output.dialogue)
        if not clean_dialogue:
            clean_dialogue = "I'm sorry dear, I lost my thread for a moment... what were you saying?"

        # 3. COMMIT STUDENT + MARGARET TURNS & UPDATE STRUCTURED MEMORY
        session.turns.append(
            ConversationTurn(
                role="student",
                text=payload.message,
                communication_style=turn_output.communication_style,
                coercion_detected=turn_output.coercion_detected,
            )
        )
        session.apply_margaret_update(turn_output)
        session.turns.append(
            ConversationTurn(
                role="margaret",
                text=clean_dialogue,
                emotional_state=turn_output.emotional_state,
            )
        )

        # 4. OPTIONAL ROLLING SUMMARIZATION (only when history overflows threshold)
        summary_updated = False
        if session.needs_summarization(
            svc.settings.recent_turn_window,
            svc.settings.summary_trigger_turns,
        ):
            chunk, new_offset = session.get_chunk_to_summarize(
                svc.settings.recent_turn_window
            )
            if chunk:
                chunk_text = "\n".join(
                    f"{'Student' if t.role == 'student' else 'Margaret'}: {t.text}"
                    for t in chunk
                )
                try:
                    sum_out, sum_usage = svc.ai_provider.summarize_history(
                        previous_summary=session.rolling_summary,
                        chunk_text=chunk_text,
                    )
                    session.apply_summary(sum_out.summary, new_offset)
                    session.token_usage.add(
                        sum_usage.input_tokens,
                        sum_usage.output_tokens,
                        sum_usage.total_tokens,
                    )
                    summary_updated = True
                except Exception as exc:
                    # Non-fatal: keep older turns until next turn retry
                    logger.warning("Rolling summary skipped (%s).", type(exc).__name__)

        resp = ChatResponse(
            session_id=session.session_id,
            status="active",
            safety_triggered=False,
            reply=clean_dialogue,
            emotional_state=session.emotional_state,
            turn_number=session.student_turn_count(),
            summary_updated=summary_updated,
        )
        if payload.client_turn_id:
            session.processed_turn_ids[payload.client_turn_id] = resp.model_dump()
        return resp

    @app.post("/api/session/end", response_model=EndSessionResponse)
    def end_session(
        payload: EndSessionRequest,
        svc: AppServices = Depends(get_services),
    ) -> EndSessionResponse:
        session = svc.store.get_session(payload.session_id)
        if session is None:
            raise HTTPException(
                status_code=404,
                detail="Session not found or expired.",
            )

        # Never generate a performance score for a distressed student!
        if session.status == "paused_safety" or session.safety_triggered:
            return EndSessionResponse(
                session_id=session.session_id,
                status="paused_safety",
                safety_triggered=True,
                safety_message=TRAINER_ESCALATION_MESSAGE,
                scored=False,
                feedback=None,
                note=(
                    "No assessment score was generated because this simulation was paused "
                    "for student wellbeing. Please speak with your trainer."
                ),
                metrics=session.metrics_summary(),
            )

        # Return cached assessment if already completed (prevents duplicate API calls)
        if session.status == "completed" and session.final_feedback_payload is not None:
            return EndSessionResponse(**session.final_feedback_payload)

        if session.student_turn_count() == 0:
            session.status = "completed"
            session.ended_at = utc_now_iso()
            resp = EndSessionResponse(
                session_id=session.session_id,
                status="completed",
                safety_triggered=False,
                scored=False,
                feedback=None,
                note=(
                    "No assessment was generated because no student turns were recorded "
                    "in this session."
                ),
                metrics=session.metrics_summary(),
            )
            session.final_feedback_payload = resp.model_dump()
            return resp

        transcript_bundle = session.build_evaluation_transcript()
        try:
            feedback, eval_usage = svc.ai_provider.generate_final_feedback(transcript_bundle)
        except AIServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.user_message) from exc

        feedback = enforce_anti_coercion_sanity(feedback, session.coercion_count)

        session.token_usage.add(
            eval_usage.input_tokens,
            eval_usage.output_tokens,
            eval_usage.total_tokens,
        )
        session.status = "completed"
        session.ended_at = utc_now_iso()

        resp = EndSessionResponse(
            session_id=session.session_id,
            status="completed",
            safety_triggered=False,
            scored=True,
            feedback=feedback,
            metrics=session.metrics_summary(),
        )
        session.final_feedback_payload = resp.model_dump()
        logger.info(
            "Simulation completed (id=%s..., turns=%d, overall=%d).",
            session.session_id[:8],
            session.student_turn_count(),
            feedback.overall_score,
        )
        return resp

    @app.post("/api/voice/transcribe", response_model=TranscribeResponse)
    def transcribe_voice(
        payload: TranscribeRequest,
        svc: AppServices = Depends(get_services),
    ) -> TranscribeResponse:
        import base64
        import binascii

        try:
            raw_b64 = payload.audio_base64.split(",", 1)[-1].strip()
            audio_bytes = base64.b64decode(raw_b64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(status_code=400, detail="Invalid base64 audio payload.") from exc

        if len(audio_bytes) < 256:
            return TranscribeResponse(text="", provider="gemini", empty=True)
        if len(audio_bytes) > 4 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="Audio clip is too large (max 4 MB).")

        try:
            transcript, _usage = svc.ai_provider.transcribe_audio(
                audio_bytes=audio_bytes,
                mime_type=payload.mime_type,
            )
        except AIServiceError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.user_message) from exc

        cleaned = transcript.strip()
        return TranscribeResponse(
            text=cleaned,
            provider="gemini",
            empty=(cleaned == ""),
        )

    @app.post("/api/voice/synthesize")
    async def synthesize_voice(
        payload: SynthesizeRequest,
        svc: AppServices = Depends(get_services),
    ) -> Response:
        safe_text = sanitize_for_speech(payload.text)
        if not safe_text:
            return Response(
                status_code=204,
                headers={"X-TTS-Fallback": "browser", "X-TTS-Provider": svc.voice_provider.name},
            )
        result = await svc.voice_provider.synthesize(
            text=safe_text,
            voice=payload.voice,
            rate=payload.rate,
        )
        if result.fallback_to_browser or not result.audio_bytes:
            return Response(
                status_code=204,
                headers={
                    "X-TTS-Fallback": "browser",
                    "X-TTS-Provider": result.provider_used,
                    "X-TTS-Reason": (result.fallback_reason or "fallback")[:120],
                },
            )
        return Response(
            content=result.audio_bytes,
            media_type=result.content_type or "audio/mpeg",
            headers={
                "X-TTS-Fallback": "none",
                "X-TTS-Provider": result.provider_used,
                "Cache-Control": "no-store",
            },
        )

    # Mount static frontend assets
    if FRONTEND_DIR.exists():
        app.mount("/js", StaticFiles(directory=str(FRONTEND_DIR / "js")), name="js")
        if (FRONTEND_DIR / "assets").exists():
            app.mount(
                "/assets",
                StaticFiles(directory=str(FRONTEND_DIR / "assets")),
                name="assets",
            )

        @app.get("/styles.css")
        def styles() -> FileResponse:
            return FileResponse(FRONTEND_DIR / "styles.css", media_type="text/css")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(FRONTEND_DIR / "index.html", media_type="text/html")

    else:

        @app.get("/")
        def missing_frontend() -> JSONResponse:
            return JSONResponse(
                {"status": "backend_only", "detail": "Frontend directory not found."}
            )

    return app


app = create_app()
