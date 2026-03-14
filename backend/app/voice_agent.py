"""
VoiceAgentProxy — bidirectional WebSocket proxy between a browser client
and xAI's real-time Voice Agent API (wss://api.x.ai/v1/realtime).

The browser connects to our FastAPI WebSocket endpoint; this module opens a
corresponding WebSocket to xAI, initialises the session, then forwards
messages in both directions until either side disconnects.

Audio format: PCM 24 kHz, base64-encoded, little-endian Int16.
Turn detection: server VAD (automatic speech boundary detection).
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Optional

from fastapi import WebSocket, WebSocketDisconnect

try:
    import websockets
    import websockets.exceptions
except ImportError:  # pragma: no cover
    websockets = None  # type: ignore[assignment]

from .config import AppSettings

logger = logging.getLogger(__name__)

_REALTIME_OPEN_TIMEOUT = 10  # seconds
_RELAY_BUFFER = 256           # asyncio queue size for outbound-to-xAI messages


class VoiceAgentUnavailableError(RuntimeError):
    pass


class VoiceAgentProxy:
    """
    Manages one paired session: browser WebSocket <-> xAI realtime WebSocket.

    Usage::

        proxy = VoiceAgentProxy(settings)
        await proxy.run(browser_ws, voice=..., system_prompt=...)
    """

    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings

    @property
    def available(self) -> bool:
        return bool(
            websockets is not None
            and self.settings.xai_api_key
            and self.settings.grok_voice.enabled
        )

    async def run(
        self,
        browser_ws: WebSocket,
        *,
        voice: Optional[str] = None,
        system_prompt: Optional[str] = None,
    ) -> None:
        """
        Accept the browser WebSocket, open xAI, proxy until done.
        Raises VoiceAgentUnavailableError if voice is not configured.
        """
        if websockets is None:
            raise VoiceAgentUnavailableError(
                "websockets package not installed. Run: pip install websockets>=12.0"
            )
        if not self.settings.xai_api_key:
            raise VoiceAgentUnavailableError("XAI_API_KEY is not configured.")

        api_key = self.settings.xai_api_key
        url = self.settings.grok_voice.realtime_endpoint
        effective_voice = voice or self.settings.grok_voice.voice or "Eve"
        instructions = system_prompt or "You are a helpful, concise assistant."

        logger.info("Opening xAI realtime session (voice=%s)", effective_voice)

        try:
            async with websockets.connect(
                url,
                ssl=True,
                additional_headers={"Authorization": f"Bearer {api_key}"},
                open_timeout=_REALTIME_OPEN_TIMEOUT,
                ping_interval=20,
                ping_timeout=20,
            ) as xai_ws:
                # Configure the session immediately after connecting
                await xai_ws.send(json.dumps({
                    "type": "session.update",
                    "session": {
                        "voice": effective_voice,
                        "instructions": instructions,
                        "turn_detection": {"type": "server_vad"},
                        "audio": {
                            "input": {
                                "format": {
                                    "type": "audio/pcm",
                                    "rate": self.settings.grok_voice.sample_rate,
                                }
                            },
                            "output": {
                                "format": {
                                    "type": "audio/pcm",
                                    "rate": self.settings.grok_voice.sample_rate,
                                }
                            },
                        },
                    },
                }))

                # Tell the browser the session is ready
                await browser_ws.send_json({"type": "session.ready", "voice": effective_voice})

                # Run both relay directions concurrently; cancel on first exit
                async with asyncio.TaskGroup() as tg:
                    tg.create_task(
                        self._relay_browser_to_xai(browser_ws, xai_ws),
                        name="browser→xai",
                    )
                    tg.create_task(
                        self._relay_xai_to_browser(xai_ws, browser_ws),
                        name="xai→browser",
                    )

        except websockets.exceptions.InvalidStatusCode as exc:
            logger.error("xAI WebSocket handshake failed: HTTP %s", exc.status_code)
            await _safe_send_error(browser_ws, f"xAI connection failed (HTTP {exc.status_code})")
        except websockets.exceptions.ConnectionClosedError as exc:
            logger.info("xAI WebSocket closed: %s", exc)
        except VoiceAgentUnavailableError:
            raise
        except WebSocketDisconnect:
            logger.info("Browser WebSocket disconnected")
        except Exception as exc:
            logger.exception("Voice agent relay error: %s", exc)

    @staticmethod
    async def _relay_browser_to_xai(
        browser_ws: WebSocket,
        xai_ws: "websockets.WebSocketClientProtocol",
    ) -> None:
        """Forward all messages from the browser to xAI."""
        try:
            while True:
                data = await browser_ws.receive_text()
                await xai_ws.send(data)
        except WebSocketDisconnect:
            logger.info("Browser disconnected — closing xAI side")
            await xai_ws.close()
        except websockets.exceptions.ConnectionClosed:
            pass

    @staticmethod
    async def _relay_xai_to_browser(
        xai_ws: "websockets.WebSocketClientProtocol",
        browser_ws: WebSocket,
    ) -> None:
        """Forward all events from xAI to the browser."""
        try:
            async for message in xai_ws:
                try:
                    await browser_ws.send_text(message if isinstance(message, str) else message.decode())
                except WebSocketDisconnect:
                    break
        except websockets.exceptions.ConnectionClosed:
            pass
        finally:
            # Signal the browser that the session has ended
            await _safe_send_error(browser_ws, "xAI session closed", error_type="session.closed")


async def _safe_send_error(
    ws: WebSocket,
    message: str,
    *,
    error_type: str = "error",
) -> None:
    try:
        await ws.send_json({"type": error_type, "message": message})
    except Exception:
        pass
