"""
Benchmark top models from each provider: latency, tokens/sec, time-to-first-token.
Includes xAI Voice Agent API (WebSocket realtime) benchmark.

Usage:
    python tests/test_model_perf.py
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time

try:
    from openai import OpenAI
except ImportError:
    print("ERROR: openai package not installed. Run: pip install openai")
    sys.exit(1)

try:
    import anthropic
except ImportError:
    anthropic = None

try:
    import websockets
except ImportError:
    websockets = None

PROVIDERS = {
    "xai": {
        "env_key": "XAI_API_KEY",
        "base_url": "https://api.x.ai/v1",
        "type": "openai",
        "models": [
            "grok-4-1-fast-reasoning",
        ],
    },
    "anthropic": {
        "env_key": "ANTHROPIC_API_KEY",
        "type": "anthropic",
        "models": [
            "claude-sonnet-4-6",
            "claude-opus-4-6",
            "claude-haiku-4-5-20251001",
        ],
    },
}

PROMPT = "Explain quantum entanglement in exactly 3 sentences."


def load_key(env_key: str) -> str:
    key = os.environ.get(env_key, "")
    if not key:
        result = subprocess.run(
            ["zsh", "-c", f"source ~/.zshrc 2>/dev/null && echo ${env_key}"],
            capture_output=True, text=True,
        )
        key = result.stdout.strip()
    return key


def benchmark_openai(client: OpenAI, model: str) -> dict:
    result = {"model": model, "status": "FAIL", "ttft_ms": None, "total_ms": None,
              "completion_tokens": 0, "tokens_per_sec": None, "response_preview": ""}
    try:
        t_start = time.perf_counter()
        first_token_time = None
        chunks = []
        token_count = 0

        stream = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": PROMPT}],
            stream=True,
            max_tokens=256,
            temperature=0.3,
        )
        for chunk in stream:
            if chunk.choices and chunk.choices[0].delta.content:
                if first_token_time is None:
                    first_token_time = time.perf_counter()
                chunks.append(chunk.choices[0].delta.content)
                token_count += 1

        t_end = time.perf_counter()
        total_ms = (t_end - t_start) * 1000
        ttft_ms = (first_token_time - t_start) * 1000 if first_token_time else None
        gen_time = (t_end - first_token_time) if first_token_time else None
        tps = token_count / gen_time if gen_time and gen_time > 0 else None
        full = "".join(chunks)

        result.update({"status": "PASS", "ttft_ms": round(ttft_ms, 1) if ttft_ms else None,
                       "total_ms": round(total_ms, 1), "completion_tokens": token_count,
                       "tokens_per_sec": round(tps, 1) if tps else None,
                       "response_preview": full[:80] + ("…" if len(full) > 80 else "")})
    except Exception as exc:
        result["status"] = f"FAIL: {str(exc)[:80]}"
    return result


def benchmark_anthropic(client, model: str) -> dict:
    result = {"model": model, "status": "FAIL", "ttft_ms": None, "total_ms": None,
              "completion_tokens": 0, "tokens_per_sec": None, "response_preview": ""}
    try:
        t_start = time.perf_counter()
        first_token_time = None
        chunks = []
        token_count = 0

        with client.messages.stream(
            model=model,
            messages=[{"role": "user", "content": PROMPT}],
            max_tokens=256,
            temperature=0.3,
        ) as stream:
            for text in stream.text_stream:
                if first_token_time is None:
                    first_token_time = time.perf_counter()
                chunks.append(text)
                token_count += 1

        t_end = time.perf_counter()
        total_ms = (t_end - t_start) * 1000
        ttft_ms = (first_token_time - t_start) * 1000 if first_token_time else None
        gen_time = (t_end - first_token_time) if first_token_time else None
        tps = token_count / gen_time if gen_time and gen_time > 0 else None
        full = "".join(chunks)

        result.update({"status": "PASS", "ttft_ms": round(ttft_ms, 1) if ttft_ms else None,
                       "total_ms": round(total_ms, 1), "completion_tokens": token_count,
                       "tokens_per_sec": round(tps, 1) if tps else None,
                       "response_preview": full[:80] + ("…" if len(full) > 80 else "")})
    except Exception as exc:
        result["status"] = f"FAIL: {str(exc)[:80]}"
    return result


def benchmark_voice(api_key: str) -> dict:
    """Benchmark xAI Voice Agent API: connect, send text, measure TTFT and total time."""
    result = {"provider": "xai-voice", "model": "grok-realtime (Eve)",
              "status": "FAIL", "ttft_ms": None, "total_ms": None,
              "completion_tokens": 0, "tokens_per_sec": None, "response_preview": ""}
    if websockets is None:
        result["status"] = "SKIP (no websockets package)"
        return result

    async def _run():
        t_start = time.perf_counter()
        first_audio_time = None
        audio_count = 0
        transcript_chunks = []

        async with websockets.connect(
            "wss://api.x.ai/v1/realtime",
            ssl=True,
            additional_headers={"Authorization": f"Bearer {api_key}"},
            open_timeout=10,
        ) as ws:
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
            await ws.send(json.dumps({
                "type": "conversation.item.create",
                "item": {
                    "type": "message", "role": "user",
                    "content": [{"type": "input_text", "text": "Say exactly: hello world"}],
                },
            }))
            await ws.send(json.dumps({"type": "response.create"}))

            deadline = time.perf_counter() + 30
            async for raw in ws:
                if time.perf_counter() > deadline:
                    raise RuntimeError("Timeout waiting for response.done")
                event = json.loads(raw)
                etype = event.get("type", "")
                if etype == "response.output_audio.delta":
                    if first_audio_time is None:
                        first_audio_time = time.perf_counter()
                    audio_count += 1
                elif etype == "response.output_audio_transcript.delta":
                    transcript_chunks.append(event.get("delta", ""))
                elif etype == "error":
                    raise RuntimeError(f"Server error: {event.get('error', {}).get('message', '')[:80]}")
                elif etype == "response.done":
                    break

        t_end = time.perf_counter()
        total_ms = (t_end - t_start) * 1000
        ttft_ms = (first_audio_time - t_start) * 1000 if first_audio_time else None
        transcript = "".join(transcript_chunks)
        return {
            "total_ms": round(total_ms, 1),
            "ttft_ms": round(ttft_ms, 1) if ttft_ms else None,
            "audio_chunks": audio_count,
            "transcript": transcript,
        }

    try:
        r = asyncio.run(_run())
        result.update({
            "status": "PASS",
            "ttft_ms": r["ttft_ms"],
            "total_ms": r["total_ms"],
            "completion_tokens": r["audio_chunks"],
            "response_preview": f"[{r['audio_chunks']} audio chunks] {r['transcript'][:60]}",
        })
    except Exception as exc:
        result["status"] = f"FAIL: {str(exc)[:80]}"
    return result


def main():
    print(f'Prompt: "{PROMPT}"')
    print()

    all_results = []

    for provider_name, cfg in PROVIDERS.items():
        api_key = load_key(cfg["env_key"])
        if not api_key:
            print(f"  [{provider_name}] SKIP — {cfg['env_key']} not set\n")
            for model in cfg["models"]:
                all_results.append({"provider": provider_name, "model": model,
                                    "status": "SKIP (no key)", "ttft_ms": None,
                                    "total_ms": None, "completion_tokens": 0,
                                    "tokens_per_sec": None, "response_preview": ""})
            continue

        print(f"  [{provider_name}] Testing {len(cfg['models'])} models...")

        for model in cfg["models"]:
            print(f"    {model}...", end=" ", flush=True)

            if cfg["type"] == "openai":
                client = OpenAI(api_key=api_key, base_url=cfg["base_url"])
                r = benchmark_openai(client, model)
            elif cfg["type"] == "anthropic":
                if anthropic is None:
                    print("SKIP (anthropic package not installed)")
                    r = {"model": model, "status": "SKIP (no package)", "ttft_ms": None,
                         "total_ms": None, "completion_tokens": 0, "tokens_per_sec": None,
                         "response_preview": ""}
                else:
                    client = anthropic.Anthropic(api_key=api_key)
                    r = benchmark_anthropic(client, model)
            else:
                continue

            r["provider"] = provider_name
            all_results.append(r)

            if "PASS" in str(r["status"]):
                print(f"done ({r['total_ms']:.0f}ms)")
            else:
                short = r["status"][:60]
                print(f"{short}")

        print()

    # Voice benchmark
    xai_key = load_key("XAI_API_KEY")
    if xai_key:
        print("  [xai-voice] Testing Grok realtime voice...", end=" ", flush=True)
        vr = benchmark_voice(xai_key)
        all_results.append(vr)
        if "PASS" in str(vr["status"]):
            print(f"done ({vr['total_ms']:.0f}ms)")
        else:
            print(vr["status"][:60])
        print()

    # Print table
    header = f"{'Provider':<12} {'Model':<32} {'Status':<6} {'TTFT':>8} {'Total':>9} {'Tokens':>7} {'Tok/s':>8}"
    print(header)
    print("=" * len(header))
    last_provider = None
    for r in all_results:
        if last_provider and r["provider"] != last_provider:
            print("-" * len(header))
        last_provider = r["provider"]

        ttft = f"{r['ttft_ms']:.0f}ms" if r.get("ttft_ms") else "—"
        total = f"{r['total_ms']:.0f}ms" if r.get("total_ms") else "—"
        tokens = str(r["completion_tokens"]) if r.get("completion_tokens") else "—"
        tps = f"{r['tokens_per_sec']:.1f}" if r.get("tokens_per_sec") else "—"
        st = "PASS" if r["status"] == "PASS" else ("SKIP" if "SKIP" in str(r["status"]) else "FAIL")
        print(f"{r['provider']:<12} {r['model']:<32} {st:<6} {ttft:>8} {total:>9} {tokens:>7} {tps:>8}")

    print()
    for r in all_results:
        if r.get("response_preview"):
            print(f"  [{r['model']}] {r['response_preview']}")


if __name__ == "__main__":
    main()
