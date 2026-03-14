from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI

try:
    from langchain_anthropic import ChatAnthropic
except ImportError:  # pragma: no cover - optional dependency
    ChatAnthropic = None  # type: ignore[assignment]

from .config import AppSettings, ModelOption, ProviderConfig, get_settings


class ProviderError(RuntimeError):
    pass


@dataclass
class ProviderHandle:
    config: ProviderConfig
    api_key: Optional[str]

    def enabled(self) -> bool:
        return bool(self.api_key)


class BaseProvider:
    def __init__(self, handle: ProviderHandle, settings: AppSettings) -> None:
        self.handle = handle
        self.settings = settings

    def list_models(self) -> List[ModelOption]:
        return self.handle.config.models

    def default_model(self) -> str:
        return self.handle.config.default_model

    def summary_model(self) -> str:
        return self.handle.config.summary_model or self.handle.config.default_model

    def supports_images(self, model: str) -> bool:
        for item in self.handle.config.models:
            if item.id == model:
                return item.supports_images
        return False

    def build_chat_model(self, model: str, *, temperature: Optional[float] = None) -> BaseChatModel:
        raise NotImplementedError


class OpenAICompatibleProvider(BaseProvider):
    def build_chat_model(self, model: str, *, temperature: Optional[float] = None) -> BaseChatModel:
        if not self.handle.api_key:
            raise ProviderError(f"API key missing for provider {self.handle.config.name}")
        return ChatOpenAI(
            model=model,
            api_key=self.handle.api_key,
            base_url=self.handle.config.base_url,
            temperature=temperature if temperature is not None else self.settings.default_temperature,
            max_retries=3,
        )


class AnthropicProvider(BaseProvider):
    def build_chat_model(self, model: str, *, temperature: Optional[float] = None) -> BaseChatModel:
        if ChatAnthropic is None:
            raise ProviderError("langchain-anthropic package is not available")
        if not self.handle.api_key:
            raise ProviderError("API key missing for Anthropic provider")
        return ChatAnthropic(
            model=model,
            anthropic_api_key=self.handle.api_key,
            max_retries=3,
            temperature=temperature if temperature is not None else self.settings.default_temperature,
        )


class ProviderManager:
    def __init__(self, settings: Optional[AppSettings] = None) -> None:
        self.settings = settings or get_settings()
        self._providers: Dict[str, BaseProvider] = {}

    def available_providers(self) -> Dict[str, BaseProvider]:
        return {name: self.get_provider(name) for name in self.settings.provider_catalog.keys()}

    def get_provider(self, name: str) -> BaseProvider:
        if name in self._providers:
            return self._providers[name]
        config = self.settings.provider_catalog.get(name)
        if not config:
            raise ProviderError(f"Unknown provider: {name}")
        handle = ProviderHandle(config=config, api_key=self.settings.provider_api_key(name))
        provider: BaseProvider
        if name in {"openai", "xai"}:
            provider = OpenAICompatibleProvider(handle, self.settings)
        elif name == "anthropic":
            provider = AnthropicProvider(handle, self.settings)
        else:
            raise ProviderError(f"No provider implementation for {name}")
        self._providers[name] = provider
        return provider

    def provider_enabled(self, name: str) -> bool:
        provider = self.get_provider(name)
        return provider.handle.enabled()

    def models_for_provider(self, name: str) -> List[ModelOption]:
        return self.get_provider(name).list_models()

    async def invoke_chat(
        self,
        provider_name: str,
        model: str,
        messages: Iterable[BaseMessage],
    ) -> AIMessage:
        provider = self.get_provider(provider_name)
        llm = provider.build_chat_model(model=model)
        message_list = list(messages)
        return await asyncio.to_thread(llm.invoke, message_list)

    async def summarize_messages(
        self,
        provider_name: str,
        model: str,
        summary_prompt: str,
        transcript: str,
    ) -> str:
        provider = self.get_provider(provider_name)
        summary_model = provider.summary_model()
        llm = provider.build_chat_model(model=summary_model, temperature=0.0)
        messages: List[BaseMessage] = [
            SystemMessage(
                content=(
                    "You are a meticulous note-taker. Summarize the given conversation so that a model "
                    "can quickly regain necessary context. Focus on goals, decisions, open questions, "
                    "and entities. Keep it under 10 sentences."
                )
            ),
            HumanMessage(content=f"{summary_prompt}\n\n{transcript}"),
        ]
        ai_message: AIMessage = await asyncio.to_thread(llm.invoke, messages)
        return ai_message.content if isinstance(ai_message.content, str) else str(ai_message.content)


def build_message_sequence(
    *,
    summary: Optional[str],
    history: List[BaseMessage],
    user_message: BaseMessage,
    system_prompt: Optional[str] = None,
) -> List[BaseMessage]:
    messages: List[BaseMessage] = []
    if system_prompt:
        messages.append(SystemMessage(content=system_prompt))
    if summary:
        messages.append(SystemMessage(content=f"Conversation summary:\n{summary}"))
    messages.extend(history)
    messages.append(user_message)
    return messages
