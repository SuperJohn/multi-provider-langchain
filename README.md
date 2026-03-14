# LangChain Multi-Provider Orchestrator

FastAPI + LangChain backend with a lightweight web UI for chatting with multiple LLM providers (Anthropic, xAI). Features:

- **Provider/model switching** at runtime via dropdown menus
- **Three interaction modes:** Chat, Canvas (whiteboard), and Voice (real-time speech with Grok)
- **Grok Voice Agent:** persistent, low-latency speech back-and-forth via xAI's real-time WebSocket API
- **Conversation logging** to local filesystem with optional context summarisation
- **System prompts** and **context memory toggle** per conversation

The UI is served directly by the backend — no build tooling required.

## Quick Start

```bash
cd multi-provider-langchain
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -U pip
pip install -e .
```

Set API keys (add to `~/.zshrc` or `~/.bashrc` for persistence):

```bash
export XAI_API_KEY=xai-...
export ANTHROPIC_API_KEY=sk-ant-... # optional
export GROK_VOICE_ENABLED=true      # enables the Voice tab
```

Start the server:

```bash
cd backend
python -m app
```

Open **http://127.0.0.1:8000/** in your browser.

## Using Voice Mode

1. Select **xAI (Grok)** as the provider — the **Voice** tab appears
2. Pick a voice (Eve, Ara, Rex, Sal, or Leo)
3. Click **Start Voice** — grant microphone access when prompted
4. Speak naturally — Grok responds with audio and a live transcript
5. Click **Stop Voice** to end the session

Voice uses xAI's real-time WebSocket API (`wss://api.x.ai/v1/realtime`) proxied through the backend, so your API key never leaves the server.

## Project Layout

```
multi-provider-langchain/
├── backend/
│   └── app/
│       ├── __main__.py         # python -m app entry point
│       ├── config.py           # Provider catalogue + voice settings
│       ├── context.py          # Conversation context / summarisation
│       ├── main.py             # FastAPI routes (chat, voice, assets)
│       ├── providers.py        # LangChain provider adapters
│       ├── schemas.py          # Pydantic request/response models
│       ├── store.py            # Filesystem-backed conversation store
│       ├── voice.py            # Text-to-speech synthesis (HTTP)
│       └── voice_agent.py      # Real-time voice proxy (WebSocket)
├── frontend/
│   └── public/
│       ├── index.html
│       ├── main.js             # App logic + voice tab wiring
│       ├── styles.css
│       ├── voice.js            # Voice session (mic, playback, transcript)
│       └── audio-processor.js  # AudioWorklet (Float32 → PCM16)
├── tests/
│   └── test_voice_e2e.py       # Validates xAI Voice Agent API round-trip
├── data/conversations/         # Created at runtime
└── pyproject.toml
```

## Useful Commands

| Command | What it does |
|---------|-------------|
| `cd backend && python -m app` | Start the server on port 8000 |
| `python tests/test_voice_e2e.py` | Test xAI Voice Agent API connectivity |
| `pip install -e ".[dev]"` | Install dev tools (pytest, ruff, mypy) |
| `curl http://localhost:8000/api/voice/status` | Check if voice is enabled |
| `curl http://localhost:8000/api/providers` | List available providers |

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `XAI_API_KEY` | For xAI/voice | xAI API key (enables Grok models + voice) |
| `ANTHROPIC_API_KEY` | For Anthropic | Anthropic API key |
| `GROK_VOICE_ENABLED` | No | Set to `true` to enable the Voice tab |
| `GROK_VOICE_VOICE` | No | Default voice: `Eve`, `Ara`, `Rex`, `Sal`, or `Leo` |
| `GROK_VOICE_SAMPLE_RATE` | No | Audio sample rate in Hz (default: `24000`) |

Only providers with API keys present are shown in the UI.

## Configuration

Key settings in `AppSettings` (`backend/app/config.py`):

- `summary_trigger_messages` — turns before auto-summarisation (default: 12)
- `recent_history_messages` — recent messages replayed after summary (default: 6)
- `default_temperature` — shared default for all providers (default: 0.3)
- `grok_voice` — voice config (enabled, voice, sample rate, endpoints)

## Model Performance (2026-03-13)

Benchmark: streaming response to "Explain quantum entanglement in exactly 3 sentences." Run via `python tests/test_model_perf.py`.

| Provider | Model | TTFT | Total | Tokens | Tok/s |
|----------|-------|------|-------|--------|-------|
| xai | grok-4-1-fast-reasoning | 1,732ms | 2,463ms | 109 | 149.2 |
| anthropic | claude-sonnet-4-6 | 1,001ms | 3,484ms | 51 | 20.5 |
| anthropic | claude-opus-4-6 | 1,522ms | 3,099ms | 30 | 19.0 |
| anthropic | claude-haiku-4-5-20251001 | 439ms | 1,489ms | 39 | 37.1 |
| xai-voice | grok-realtime (Eve) | 1,447ms | 1,684ms | 3 audio chunks | — |

- **TTFT** = time to first token/audio chunk
- **Tok/s** = tokens per second (generation phase only)
- Voice benchmark sends a text prompt and measures audio response latency

## Architecture Notes

- Static assets are unbundled vanilla JS/CSS — no build step needed
- Voice proxies through the backend (`/api/voice/ws` → `wss://api.x.ai/v1/realtime`) so the API key stays server-side
- Audio capture uses an AudioWorklet for low-latency PCM16 encoding at 24 kHz
- Server VAD (voice activity detection) handles turn-taking automatically
- The backend uses LangChain wrappers for provider abstraction; add new providers by extending `ProviderManager`
