"""
End-to-end validation of xAI Voice Agent API connectivity.

Usage:
    cd multi-provider-langchain
    XAI_API_KEY=your_key python tests/test_voice_e2e.py

What it tests:
    1. Connect to wss://api.x.ai/v1/realtime with Bearer auth
    2. Send session.update (Eve voice, server_vad, PCM 24kHz)
    3. Send a text message and request a response
    4. Collect events until response.done
    5. Assert audio delta(s) and transcript delta(s) were received
    6. Print PASS / FAIL with transcript
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from typing import Any, Dict, List

try:
    import websockets
except ImportError:
    print("ERROR: 'websockets' package not installed. Run: pip install websockets>=12.0")
    sys.exit(1)

XAI_REALTIME_URL = "wss://api.x.ai/v1/realtime"
TIMEOUT_SECONDS = 30


async def run_test(api_key: str) -> bool:
    print(f"Connecting to {XAI_REALTIME_URL} …")
    try:
        async with websockets.connect(
            XAI_REALTIME_URL,
            ssl=True,
            additional_headers={"Authorization": f"Bearer {api_key}"},
            open_timeout=10,
        ) as ws:
            print("Connected.")

            # 1. Configure session
            await ws.send(json.dumps({
                "type": "session.update",
                "session": {
                    "voice": "Eve",
                    "instructions": "You are a concise assistant. Keep responses very short.",
                    "turn_detection": {"type": "server_vad"},
                    "audio": {
                        "input": {"format": {"type": "audio/pcm", "rate": 24000}},
                        "output": {"format": {"type": "audio/pcm", "rate": 24000}},
                    },
                },
            }))
            print("Sent session.update")

            # 2. Send a text message
            await ws.send(json.dumps({
                "type": "conversation.item.create",
                "item": {
                    "type": "message",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "Say exactly: hello world"}],
                },
            }))
            print("Sent text message")

            # 3. Request response
            await ws.send(json.dumps({"type": "response.create"}))
            print("Sent response.create — waiting for response …")

            # 4. Collect events
            audio_deltas: List[str] = []
            transcript_chunks: List[str] = []
            all_events: List[str] = []

            try:
                async with asyncio.timeout(TIMEOUT_SECONDS):
                    async for raw in ws:
                        event: Dict[str, Any] = json.loads(raw)
                        etype = event.get("type", "")
                        all_events.append(etype)

                        if etype == "response.output_audio.delta":
                            audio_deltas.append(event.get("delta", ""))
                        elif etype == "response.output_audio_transcript.delta":
                            transcript_chunks.append(event.get("delta", ""))
                        elif etype == "error":
                            print(f"ERROR event from server: {event}")
                            return False
                        elif etype == "response.done":
                            print("Received response.done")
                            break
            except TimeoutError:
                print(f"TIMEOUT after {TIMEOUT_SECONDS}s waiting for response.done")
                print(f"Events received so far: {all_events}")
                return False

    except websockets.exceptions.InvalidStatusCode as exc:
        print(f"WebSocket handshake failed (HTTP {exc.status_code}). Check your API key.")
        return False
    except OSError as exc:
        print(f"Connection error: {exc}")
        return False

    # 5. Assertions
    transcript = "".join(transcript_chunks)
    print(f"\nTranscript: {transcript!r}")
    print(f"Audio chunks received: {len(audio_deltas)}")
    print(f"All event types: {all_events}")

    failures: List[str] = []
    if not audio_deltas:
        failures.append("No response.output_audio.delta events received")
    if not transcript_chunks:
        failures.append("No response.output_audio_transcript.delta events received")
    if "response.done" not in all_events:
        failures.append("response.done was not received")

    if failures:
        for f in failures:
            print(f"FAIL: {f}")
        return False

    print("\nPASS — xAI Voice Agent API round-trip validated.")
    return True


def main() -> None:
    api_key = os.environ.get("XAI_API_KEY") or ""
    if not api_key:
        # Try loading from backend/.env
        env_path = os.path.join(os.path.dirname(__file__), "..", "backend", ".env")
        if os.path.exists(env_path):
            with open(env_path) as fh:
                for line in fh:
                    line = line.strip()
                    if line.startswith("XAI_API_KEY="):
                        api_key = line.split("=", 1)[1].strip().strip('"').strip("'")
                        break

    if not api_key:
        print("ERROR: XAI_API_KEY not set. Export it or add it to backend/.env")
        sys.exit(1)

    passed = asyncio.run(run_test(api_key))
    sys.exit(0 if passed else 1)


if __name__ == "__main__":
    main()
