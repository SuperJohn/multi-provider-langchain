from __future__ import annotations

from typing import List, Optional, Tuple

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage

from .config import AppSettings, get_settings
from .providers import ProviderManager
from .schemas import ConversationRecord, MessageRecord
from .store import ConversationStore


def _message_to_langchain(record: MessageRecord) -> BaseMessage:
    content = record.content
    if record.role == "system":
        return SystemMessage(content=content)
    if record.role == "assistant":
        return AIMessage(content=content)
    return HumanMessage(content=content)


def _format_transcript(messages: List[MessageRecord]) -> str:
    parts: List[str] = []
    for item in messages:
        label = item.role.capitalize()
        postfix = " (canvas)" if item.message_type == "canvas" else ""
        parts.append(f"{label}{postfix}: {item.content}")
    return "\n".join(parts)


class ContextManager:
    def __init__(
        self,
        store: ConversationStore,
        providers: ProviderManager,
        settings: Optional[AppSettings] = None,
    ) -> None:
        self.store = store
        self.providers = providers
        self.settings = settings or get_settings()

    async def prepare_context(
        self,
        conversation: ConversationRecord,
        incoming_message: MessageRecord,  # retained for API compatibility, not used
        *,
        enable_context: bool,
    ) -> Tuple[Optional[str], List[BaseMessage]]:
        _ = incoming_message
        summary = conversation.summary if enable_context else None
        history_messages = list(conversation.messages)
        history_tail = history_messages[-self.settings.recent_history_messages :]
        history = [_message_to_langchain(msg) for msg in history_tail] if enable_context else []

        return summary if enable_context else None, history

    async def maybe_refresh_summary(
        self,
        conversation: ConversationRecord,
        provider_name: str,
        model: str,
    ) -> Optional[str]:
        if len(conversation.messages) < self.settings.summary_trigger_messages:
            return conversation.summary
        transcript = _format_transcript(conversation.messages)
        summary_text = await self.providers.summarize_messages(
            provider_name=provider_name,
            model=model,
            summary_prompt="Conversation transcript:",
            transcript=transcript,
        )
        self.store.update_summary(conversation.id, summary_text)
        return summary_text
