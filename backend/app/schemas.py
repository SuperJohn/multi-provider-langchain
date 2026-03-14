from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field


MessageRole = Literal["user", "assistant", "system"]
MessageType = Literal["text", "canvas"]


class MessageRecord(BaseModel):
    role: MessageRole
    content: str
    message_type: MessageType = "text"
    created_at: datetime = Field(default_factory=datetime.utcnow)
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ConversationRecord(BaseModel):
    id: str
    provider: str
    model: str
    created_at: datetime
    updated_at: datetime
    messages: List[MessageRecord] = Field(default_factory=list)
    summary: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)


class ConversationSummary(BaseModel):
    id: str
    provider: str
    model: str
    created_at: datetime
    updated_at: datetime
    message_count: int
    summary_preview: Optional[str] = None


class ProviderModelInfo(BaseModel):
    id: str
    label: str
    supports_images: bool = False
    recommended: bool = False
    description: Optional[str] = None


class ProviderInfo(BaseModel):
    name: str
    label: str
    models: List[ProviderModelInfo]
    default_model: str
    enabled: bool


class ChatRequest(BaseModel):
    provider: str
    model: str
    prompt: str
    conversation_id: Optional[str] = None
    system_prompt: Optional[str] = None
    message_type: MessageType = "text"
    canvas_image_base64: Optional[str] = None
    canvas_caption: Optional[str] = None
    metadata: Dict[str, Any] = Field(default_factory=dict)
    enable_context: bool = True
    speak: bool = False


class ChatResponse(BaseModel):
    conversation_id: str
    reply: str
    summary: Optional[str] = None
    messages: List[MessageRecord]
    provider: str
    model: str
    audio_asset: Optional[str] = None
    audio_content_type: Optional[str] = None


class ErrorResponse(BaseModel):
    detail: str
