from __future__ import annotations

import logging
from typing import Optional

import httpx

from .config import AppSettings
from .store import ConversationStore

logger = logging.getLogger(__name__)


class VoiceUnavailableError(RuntimeError):
    pass


class VoiceService:
    """Manages Grok voice synthesis for rapid speech back-and-forth."""

    def __init__(self, settings: AppSettings, store: ConversationStore) -> None:
        self.settings = settings
        self.store = store
        self._client: Optional[httpx.AsyncClient] = None

    @property
    def enabled(self) -> bool:
        return bool(self.settings.grok_voice.enabled and self.settings.xai_api_key)

    async def ensure_client(self) -> httpx.AsyncClient:
        if self._client is None:
            timeout = httpx.Timeout(15.0, connect=5.0)
            self._client = httpx.AsyncClient(timeout=timeout)
        return self._client

    async def synthesize(
        self,
        *,
        conversation_id: str,
        text: str,
    ) -> Optional[tuple[str, str]]:
        if not self.enabled:
            logger.debug("Voice synthesis requested but Grok voice is disabled.")
            return None
        if not text.strip():
            logger.debug("Skipping voice synthesis for empty text.")
            return None

        client = await self.ensure_client()
        headers = {
            "Authorization": f"Bearer {self.settings.xai_api_key}",
            "Accept": self.settings.grok_voice.format,
        }
        payload = {
            "model": self.settings.grok_voice.model,
            "input": text,
            "format": self.settings.grok_voice.format,
            "sample_rate": self.settings.grok_voice.sample_rate,
            "channel": self.settings.grok_voice.channel,
        }
        if self.settings.grok_voice.voice:
            payload["voice"] = self.settings.grok_voice.voice

        try:
            response = await client.post(
                self.settings.grok_voice.endpoint,
                json=payload,
                headers=headers,
            )
        except httpx.HTTPError as exc:
            logger.exception("HTTP error during Grok voice synthesis")
            raise VoiceUnavailableError("Grok voice synthesis failed to connect.") from exc

        if response.status_code >= 400:
            logger.error("Grok voice synthesis responded with status %s: %s", response.status_code, response.text)
            raise VoiceUnavailableError(
                f"Grok voice synthesis failed with status {response.status_code}: {response.text}"
            )

        content_type = response.headers.get("Content-Type", self.settings.grok_voice.format)
        audio_bytes = response.content
        audio_path = self.store.save_audio_asset(
            conversation_id,
            audio_bytes,
            content_type=content_type,
        )
        return audio_path.name, content_type

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

