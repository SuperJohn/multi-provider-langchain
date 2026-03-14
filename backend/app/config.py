from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Dict, List, Optional

from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ModelOption(BaseModel):
    id: str
    label: str
    supports_images: bool = False
    recommended: bool = False
    description: Optional[str] = None


class ProviderConfig(BaseModel):
    name: str
    label: str
    env_key: str
    models: List[ModelOption]
    default_model: str
    base_url: Optional[str] = None
    summary_model: Optional[str] = None


class VoiceConfig(BaseModel):
    enabled: bool = False
    provider: str = "xai"
    model: str = "grok-voice-latest"
    voice: Optional[str] = None
    format: str = "audio/wav"
    sample_rate: int = 24000
    endpoint: str = "https://api.x.ai/v1/audio/speech"
    realtime_endpoint: str = "wss://api.x.ai/v1/realtime"
    channel: str = "mono"


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", case_sensitive=False)

    anthropic_api_key: Optional[str] = Field(default=None, alias="ANTHROPIC_API_KEY")
    openai_api_key: Optional[str] = Field(default=None, alias="OPENAI_API_KEY")
    xai_api_key: Optional[str] = Field(default=None, alias="XAI_API_KEY")

    datastore_root: Path = Field(
        default_factory=lambda: Path(__file__).resolve().parents[2] / "data" / "conversations"
    )
    summary_trigger_messages: int = 12
    recent_history_messages: int = 6
    summary_model_override: Optional[str] = None
    default_temperature: float = 0.3

    provider_catalog: Dict[str, ProviderConfig] = Field(default_factory=dict)
    grok_voice: VoiceConfig = Field(default_factory=VoiceConfig)

    def model_post_init(self, __context: Dict[str, object]) -> None:
        if not self.provider_catalog:
            self.provider_catalog = {
                "openai": ProviderConfig(
                    name="openai",
                    label="OpenAI",
                    env_key="OPENAI_API_KEY",
                    default_model="gpt-4o-mini",
                    summary_model="gpt-4o-mini",
                    models=[
                        ModelOption(id="gpt-4o", label="GPT-4o", supports_images=True),
                        ModelOption(
                            id="gpt-4o-mini",
                            label="GPT-4o Mini",
                            supports_images=True,
                            recommended=True,
                        ),
                        ModelOption(id="gpt-4.1-mini", label="GPT-4.1 Mini"),
                        ModelOption(id="gpt-3.5-turbo", label="GPT-3.5 Turbo"),
                    ],
                ),
                "anthropic": ProviderConfig(
                    name="anthropic",
                    label="Anthropic",
                    env_key="ANTHROPIC_API_KEY",
                    default_model="claude-3-haiku-20240307",
                    summary_model="claude-3-haiku-20240307",
                    models=[
                        ModelOption(
                            id="claude-3-opus-20240229",
                            label="Claude 3 Opus",
                            supports_images=True,
                        ),
                        ModelOption(
                            id="claude-3-sonnet-20240229",
                            label="Claude 3 Sonnet",
                            supports_images=True,
                        ),
                        ModelOption(
                            id="claude-3-haiku-20240307",
                            label="Claude 3 Haiku",
                            supports_images=True,
                            recommended=True,
                        ),
                    ],
                ),
                "xai": ProviderConfig(
                    name="xai",
                    label="xAI (Grok)",
                    env_key="XAI_API_KEY",
                    default_model="grok-2",
                    summary_model="grok-2",
                    base_url="https://api.x.ai/v1",
                    models=[
                        ModelOption(id="grok-2", label="Grok 2", supports_images=True, recommended=True),
                        ModelOption(id="grok-2-mini", label="Grok 2 Mini"),
                    ],
                ),
            }

        env_enabled_raw = os.getenv("GROK_VOICE_ENABLED")
        if isinstance(env_enabled_raw, str):
            self.grok_voice.enabled = env_enabled_raw.lower() in {"1", "true", "yes", "on"}
        if value := os.getenv("GROK_VOICE_MODEL"):
            self.grok_voice.model = value
        if value := os.getenv("GROK_VOICE_VOICE"):
            self.grok_voice.voice = value
        if value := os.getenv("GROK_VOICE_FORMAT"):
            self.grok_voice.format = value
        if value := os.getenv("GROK_VOICE_ENDPOINT"):
            self.grok_voice.endpoint = value
        if value := os.getenv("GROK_VOICE_SAMPLE_RATE"):
            try:
                rate = int(value)
            except ValueError:
                rate = None
            if rate and rate > 0:
                self.grok_voice.sample_rate = rate
        if value := os.getenv("GROK_VOICE_CHANNEL"):
            self.grok_voice.channel = value

    def provider_api_key(self, provider: str) -> Optional[str]:
        mapping = {
            "openai": self.openai_api_key,
            "anthropic": self.anthropic_api_key,
            "xai": self.xai_api_key,
        }
        return mapping.get(provider)


@lru_cache(maxsize=1)
def get_settings() -> AppSettings:
    settings = AppSettings()
    settings.datastore_root.mkdir(parents=True, exist_ok=True)
    return settings
