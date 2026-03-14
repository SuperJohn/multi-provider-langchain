from __future__ import annotations

import logging
from pathlib import Path
from typing import Dict, List, Optional

from fastapi import FastAPI, HTTPException, Response, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from langchain_core.messages import BaseMessage, HumanMessage

from .config import ModelOption, ProviderConfig, get_settings
from .context import ContextManager
from .providers import ProviderError, ProviderManager, build_message_sequence
from .schemas import (
    ChatRequest,
    ChatResponse,
    ConversationRecord,
    ConversationSummary,
    MessageRecord,
    ProviderInfo,
    ProviderModelInfo,
)
from .store import ConversationStore, ensure_permissions
from .voice import VoiceService, VoiceUnavailableError
from .voice_agent import VoiceAgentProxy, VoiceAgentUnavailableError

logger = logging.getLogger(__name__)


settings = get_settings()
ensure_permissions(settings.datastore_root)

store = ConversationStore(settings.datastore_root)
providers = ProviderManager(settings)
context_manager = ContextManager(store, providers, settings)
voice_service = VoiceService(settings, store)
voice_agent = VoiceAgentProxy(settings)

frontend_dir = Path(__file__).resolve().parents[2] / "frontend" / "public"

app = FastAPI(title="Multi-provider LangChain Gateway", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if frontend_dir.exists():
    app.mount("/static", StaticFiles(directory=str(frontend_dir), html=False), name="static")


@app.on_event("shutdown")
async def shutdown_event() -> None:
    await voice_service.aclose()


def _model_info(option: ModelOption) -> ProviderModelInfo:
    return ProviderModelInfo(
        id=option.id,
        label=option.label,
        supports_images=option.supports_images,
        recommended=option.recommended,
        description=option.description,
    )


def _provider_info(name: str, config: ProviderConfig) -> ProviderInfo:
    enabled = providers.provider_enabled(name)
    return ProviderInfo(
        name=name,
        label=config.label,
        models=[_model_info(model) for model in config.models],
        default_model=config.default_model,
        enabled=enabled,
    )


def _conversation_response(record: ConversationRecord) -> ConversationRecord:
    return ConversationRecord.model_validate(record.model_dump())


def _conversation_summary(summary: ConversationSummary) -> ConversationSummary:
    return ConversationSummary.model_validate(summary.model_dump())


def _build_user_message_record(
    request: ChatRequest,
    *,
    canvas_path: Optional[Path],
) -> MessageRecord:
    parts: List[str] = []
    prompt = request.prompt.strip()
    if prompt:
        parts.append(prompt)
    if request.message_type == "canvas":
        caption_text = request.canvas_caption or "Untitled canvas"
        if canvas_path:
            parts.append(f"[Canvas: {caption_text} | file={canvas_path.name}]")
        else:
            parts.append(f"[Canvas: {caption_text} | no image attached]")
    metadata: Dict[str, str] = {}
    if canvas_path:
        metadata["canvas_image"] = canvas_path.name
    if request.canvas_caption:
        metadata["canvas_caption"] = request.canvas_caption
    content = "\n\n".join(parts) if parts else "[No prompt provided]"
    return MessageRecord(role="user", content=content, message_type=request.message_type, metadata=metadata)


def _build_langchain_user_message(
    record: MessageRecord,
    request: ChatRequest,
    *,
    canvas_path: Optional[Path],
    supports_images: bool,
) -> BaseMessage:
    content_blocks: List[Dict[str, object]] = []
    if record.content:
        content_blocks.append({"type": "text", "text": record.content})
    if (
        request.message_type == "canvas"
        and request.canvas_image_base64
        and supports_images
    ):
        data_url = request.canvas_image_base64
        if not data_url.startswith("data:"):
            data_url = f"data:image/png;base64,{data_url}"
        content_blocks.append({"type": "image_url", "image_url": {"url": data_url}})
    elif request.message_type == "canvas" and request.canvas_image_base64:
        note = (
            "Canvas image supplied but model does not support images. "
            "Summarize the drawing from the provided caption if possible."
        )
        content_blocks.append({"type": "text", "text": note})
    if not content_blocks:
        content_blocks.append({"type": "text", "text": "User message was empty."})
    return HumanMessage(content=content_blocks)


def _validate_provider_and_model(request: ChatRequest) -> ModelOption:
    try:
        provider = providers.get_provider(request.provider)
    except ProviderError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if not provider.handle.enabled():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"API key for provider {request.provider} is not configured.",
        )
    model_options = {model.id: model for model in provider.list_models()}
    model_info = model_options.get(request.model)
    if not model_info:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Model {request.model} is not available for provider {request.provider}.",
        )
    return model_info


@app.get("/", include_in_schema=False)
async def serve_frontend() -> Response:
    if not frontend_dir.exists():
        return JSONResponse({"message": "Frontend assets not available."})
    index_path = frontend_dir / "index.html"
    if not index_path.exists():
        return JSONResponse({"message": "index.html missing in frontend/public."})
    return FileResponse(index_path)


@app.get("/api/providers", response_model=List[ProviderInfo])
async def list_providers() -> List[ProviderInfo]:
    return [
        _provider_info(name, config)
        for name, config in settings.provider_catalog.items()
    ]


@app.get("/api/providers/{provider}/models", response_model=List[ProviderModelInfo])
async def list_models(provider: str) -> List[ProviderModelInfo]:
    config = settings.provider_catalog.get(provider)
    if not config:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Provider not found.")
    return [_model_info(model) for model in config.models]


@app.get("/api/conversations", response_model=List[ConversationSummary])
async def list_conversations() -> List[ConversationSummary]:
    summaries = store.list_conversations()
    return [_conversation_summary(item) for item in summaries]


@app.get("/api/conversations/{conversation_id}", response_model=ConversationRecord)
async def get_conversation(conversation_id: str) -> ConversationRecord:
    record = store.get(conversation_id)
    if not record:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
    return _conversation_response(record)


@app.get(
    "/api/conversations/{conversation_id}/assets/{filename}",
    include_in_schema=False,
)
async def get_conversation_asset(conversation_id: str, filename: str):
    convo_dir = settings.datastore_root / conversation_id / "assets"
    file_path = convo_dir / filename
    if not file_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found.")
    return FileResponse(file_path)


@app.post("/api/chat", response_model=ChatResponse)
async def chat(request: ChatRequest) -> ChatResponse:
    model_info = _validate_provider_and_model(request)

    conversation: Optional[ConversationRecord]
    if request.conversation_id:
        conversation = store.get(request.conversation_id)
        if not conversation:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Conversation not found.")
        if conversation.provider != request.provider:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot switch providers within a conversation. Start a new conversation.",
            )
        if conversation.model != request.model:
            # Track model change via metadata but keep original for provenance.
            store.touch_metadata(conversation.id, {"last_requested_model": request.model})
    else:
        conversation = store.create(
            provider=request.provider,
            model=request.model,
            metadata={"title": request.prompt[:80] if request.prompt else "Untitled conversation"},
        )

    if not conversation:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Conversation error.")

    canvas_path: Optional[Path] = None
    if request.message_type == "canvas" and request.canvas_image_base64:
        try:
            canvas_path = store.save_canvas_image(conversation.id, request.canvas_image_base64)
        except ValueError as exc:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    user_record = _build_user_message_record(request, canvas_path=canvas_path)

    summary, history = await context_manager.prepare_context(
        conversation,
        user_record,
        enable_context=request.enable_context,
    )

    supports_images = model_info.supports_images
    user_langchain_message = _build_langchain_user_message(
        user_record,
        request,
        canvas_path=canvas_path,
        supports_images=supports_images,
    )

    assembled_messages = build_message_sequence(
        summary=summary,
        history=history,
        user_message=user_langchain_message,
        system_prompt=request.system_prompt,
    )

    try:
        ai_message = await providers.invoke_chat(
            provider_name=request.provider,
            model=request.model,
            messages=assembled_messages,
        )
    except ProviderError as exc:
        logger.exception("Provider error")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc

    reply_text = ai_message.content if isinstance(ai_message.content, str) else str(ai_message.content)
    updated = store.upsert_message(conversation.id, user_record)

    audio_asset: Optional[str] = None
    audio_content_type: Optional[str] = None
    if request.speak and voice_service.enabled and request.provider == "xai":
        try:
            synthesis = await voice_service.synthesize(
                conversation_id=updated.id,
                text=reply_text,
            )
            if synthesis:
                audio_asset, audio_content_type = synthesis
        except VoiceUnavailableError as exc:
            logger.warning("Voice synthesis unavailable: %s", exc)
        except Exception as exc:  # pragma: no cover
            logger.exception("Unexpected error during voice synthesis")
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=f"Voice synthesis failed: {exc}",
            ) from exc
    assistant_metadata: Dict[str, str] = {}
    if audio_asset:
        assistant_metadata["voice_asset"] = audio_asset
    assistant_record = MessageRecord(role="assistant", content=reply_text, metadata=assistant_metadata)
    updated = store.upsert_message(updated.id, assistant_record)

    if audio_asset:
        updated = store.touch_metadata(updated.id, {"last_voice_asset": audio_asset})

    if request.enable_context:
        updated_summary = await context_manager.maybe_refresh_summary(
            updated,
            provider_name=request.provider,
            model=request.model,
        )
        if updated_summary:
            updated.summary = updated_summary

    return ChatResponse(
        conversation_id=updated.id,
        reply=reply_text,
        summary=updated.summary if request.enable_context else None,
        messages=updated.messages,
        provider=request.provider,
        model=request.model,
        audio_asset=audio_asset,
        audio_content_type=audio_content_type,
    )


# ---------------------------------------------------------------------------
# Voice Agent (real-time WebSocket)
# ---------------------------------------------------------------------------


@app.get("/api/voice/status")
async def voice_status() -> JSONResponse:
    """Return whether the Grok Voice Agent is available."""
    return JSONResponse({
        "enabled": voice_agent.available,
        "voice": settings.grok_voice.voice or "Eve",
        "sample_rate": settings.grok_voice.sample_rate,
    })


@app.websocket("/api/voice/ws")
async def voice_websocket(
    websocket: WebSocket,
    voice: Optional[str] = None,
    system_prompt: Optional[str] = None,
) -> None:
    """
    WebSocket endpoint that proxies between the browser and xAI's real-time
    Voice Agent API.  Query params: voice (optional), system_prompt (optional).
    """
    await websocket.accept()
    if not voice_agent.available:
        await websocket.send_json({
            "type": "error",
            "message": "Grok Voice Agent is not enabled. Set GROK_VOICE_ENABLED=true and XAI_API_KEY.",
        })
        await websocket.close(code=1008)
        return
    try:
        await voice_agent.run(websocket, voice=voice, system_prompt=system_prompt)
    except VoiceAgentUnavailableError as exc:
        logger.warning("Voice agent unavailable: %s", exc)
        try:
            await websocket.send_json({"type": "error", "message": str(exc)})
            await websocket.close(code=1011)
        except Exception:
            pass
    except WebSocketDisconnect:
        pass
