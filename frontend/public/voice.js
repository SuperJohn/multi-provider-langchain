/**
 * voice.js — Grok Voice Agent UI
 *
 * Manages:
 *   - Mic capture via AudioWorklet (Float32 → PCM16 → base64)
 *   - WebSocket connection to /api/voice/ws (server-side proxy to xAI)
 *   - Audio playback of streaming PCM deltas via AudioContext
 *   - Real-time transcript display
 *
 * Called from index.html when the Voice tab is active and the selected
 * provider is "xai".
 */

const SAMPLE_RATE = 24000; // must match backend config

export class VoiceSession {
  constructor({ transcriptEl, statusEl, voiceSelect }) {
    this._transcriptEl = transcriptEl;
    this._statusEl = statusEl;
    this._voiceSelect = voiceSelect;

    this._ws = null;
    this._audioCtx = null;
    this._micStream = null;
    this._workletNode = null;

    // Playback queue: AudioBufferSourceNode items scheduled back-to-back
    this._nextPlayAt = 0;
    this._running = false;
  }

  get running() {
    return this._running;
  }

  async start(systemPrompt = "") {
    if (this._running) return;
    this._setStatus("Requesting microphone…");

    try {
      this._micStream = await navigator.mediaDevices.getUserMedia({
        audio: { sampleRate: SAMPLE_RATE, channelCount: 1, echoCancellation: true },
      });
    } catch (err) {
      this._setStatus(`Mic access denied: ${err.message}`);
      return;
    }

    // AudioContext at the target sample rate so we skip resampling
    this._audioCtx = new AudioContext({ sampleRate: SAMPLE_RATE });
    await this._audioCtx.audioWorklet.addModule("/static/audio-processor.js");

    const voiceName = this._voiceSelect?.value || "Eve";
    const wsUrl = this._buildWsUrl(voiceName, systemPrompt);

    this._setStatus("Connecting to Grok…");
    this._ws = new WebSocket(wsUrl);
    this._ws.binaryType = "arraybuffer";

    this._ws.addEventListener("open", () => {
      this._setStatus("Connected — waiting for session…");
    });

    this._ws.addEventListener("message", (evt) => {
      const event = JSON.parse(evt.data);
      this._handleServerEvent(event);
    });

    this._ws.addEventListener("close", () => {
      this._setStatus("Session closed.");
      this._teardownMic();
      this._running = false;
    });

    this._ws.addEventListener("error", () => {
      this._setStatus("WebSocket error — see console.");
      this.stop();
    });
  }

  stop() {
    if (this._ws && this._ws.readyState <= WebSocket.OPEN) {
      this._ws.close();
    }
    this._teardownMic();
    if (this._audioCtx) {
      this._audioCtx.close();
      this._audioCtx = null;
    }
    this._running = false;
    this._setStatus("Stopped.");
  }

  // ------------------------------------------------------------------
  // Private helpers
  // ------------------------------------------------------------------

  _buildWsUrl(voice, systemPrompt) {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    const params = new URLSearchParams();
    if (voice) params.set("voice", voice);
    if (systemPrompt) params.set("system_prompt", systemPrompt.slice(0, 500));
    return `${proto}://${location.host}/api/voice/ws?${params}`;
  }

  _handleServerEvent(event) {
    switch (event.type) {
      case "session.ready":
        this._setStatus(`Live — speaking to Grok (${event.voice})`);
        this._running = true;
        this._startMicCapture();
        break;

      case "response.output_audio.delta":
        this._playAudioDelta(event.delta);
        break;

      case "response.output_audio_transcript.delta":
        this._appendTranscript("assistant", event.delta);
        break;

      case "input_audio_buffer.speech_started":
        this._appendTranscript("user", "🎤 …");
        break;

      case "conversation.item.input_audio_transcription.delta":
        this._appendTranscript("user-transcript", event.delta);
        break;

      case "response.done":
        // Ready for next user turn
        break;

      case "error":
      case "session.closed":
        this._setStatus(`${event.type}: ${event.message || ""}`);
        break;

      default:
        break;
    }
  }

  _startMicCapture() {
    const source = this._audioCtx.createMediaStreamSource(this._micStream);
    this._workletNode = new AudioWorkletNode(this._audioCtx, "pcm-capture-processor");

    this._workletNode.port.onmessage = ({ data }) => {
      if (!this._ws || this._ws.readyState !== WebSocket.OPEN) return;
      const pcm16 = new Int16Array(data.pcm16);
      // Encode as base64 for JSON transport
      const b64 = _arrayBufferToBase64(pcm16.buffer);
      this._ws.send(JSON.stringify({
        type: "input_audio_buffer.append",
        audio: b64,
      }));
    };

    source.connect(this._workletNode);
    // Don't connect to destination — we don't want to hear ourselves
  }

  _teardownMic() {
    if (this._workletNode) {
      this._workletNode.disconnect();
      this._workletNode = null;
    }
    if (this._micStream) {
      this._micStream.getTracks().forEach((t) => t.stop());
      this._micStream = null;
    }
  }

  _playAudioDelta(base64) {
    if (!this._audioCtx) return;
    const pcm16 = _base64ToInt16Array(base64);
    const float32 = new Float32Array(pcm16.length);
    for (let i = 0; i < pcm16.length; i++) {
      float32[i] = pcm16[i] / (pcm16[i] < 0 ? 0x8000 : 0x7fff);
    }
    const audioBuffer = this._audioCtx.createBuffer(1, float32.length, SAMPLE_RATE);
    audioBuffer.copyToChannel(float32, 0);

    const source = this._audioCtx.createBufferSource();
    source.buffer = audioBuffer;
    source.connect(this._audioCtx.destination);

    const now = this._audioCtx.currentTime;
    const startAt = Math.max(now, this._nextPlayAt);
    source.start(startAt);
    this._nextPlayAt = startAt + audioBuffer.duration;
  }

  _appendTranscript(role, text) {
    if (!this._transcriptEl || !text) return;
    const last = this._transcriptEl.lastElementChild;
    if (last && last.dataset.role === role && role !== "user") {
      last.textContent += text;
    } else {
      const p = document.createElement("p");
      p.dataset.role = role;
      p.className = `voice-line voice-${role}`;
      p.textContent = text;
      this._transcriptEl.appendChild(p);
    }
    this._transcriptEl.scrollTop = this._transcriptEl.scrollHeight;
  }

  _setStatus(msg) {
    if (this._statusEl) this._statusEl.textContent = msg;
  }
}

// ------------------------------------------------------------------
// Utilities
// ------------------------------------------------------------------

function _arrayBufferToBase64(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.length; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary);
}

function _base64ToInt16Array(b64) {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return new Int16Array(bytes.buffer);
}
