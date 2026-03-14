/**
 * audio-processor.js — AudioWorkletProcessor
 *
 * Runs in the audio rendering thread. Receives Float32 frames from the mic,
 * converts them to Int16 PCM (little-endian) and posts the ArrayBuffer to
 * the main thread for WebSocket transmission.
 *
 * Registered as: "pcm-capture-processor"
 */
class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    // Accumulate samples until we have a chunk worth sending (~20 ms at 24 kHz = 480 samples)
    this._chunkSamples = 480;
    this._buffer = new Float32Array(this._chunkSamples);
    this._filled = 0;
  }

  process(inputs) {
    const input = inputs[0];
    if (!input || !input[0]) return true;

    const channel = input[0];

    let offset = 0;
    while (offset < channel.length) {
      const remaining = this._chunkSamples - this._filled;
      const toCopy = Math.min(remaining, channel.length - offset);
      this._buffer.set(channel.subarray(offset, offset + toCopy), this._filled);
      this._filled += toCopy;
      offset += toCopy;

      if (this._filled >= this._chunkSamples) {
        this._flush();
      }
    }

    return true; // keep processor alive
  }

  _flush() {
    const pcm16 = new Int16Array(this._filled);
    for (let i = 0; i < this._filled; i++) {
      // Clamp to [-1, 1] then scale to Int16 range
      const s = Math.max(-1, Math.min(1, this._buffer[i]));
      pcm16[i] = s < 0 ? s * 0x8000 : s * 0x7fff;
    }
    // Transfer ownership to main thread (zero-copy)
    this.port.postMessage({ pcm16: pcm16.buffer }, [pcm16.buffer]);
    this._filled = 0;
  }
}

registerProcessor("pcm-capture-processor", PcmCaptureProcessor);
