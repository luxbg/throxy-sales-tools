// Batches native-rate mono samples into 512-sample chunks for the bridge (it resamples to 16 kHz).
registerProcessor('pcm', class extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Float32Array(512); this.n = 0; }
  process([input]) {
    const ch = input[0];
    if (ch) for (const s of ch) { this.buf[this.n++] = s; if (this.n === 512) { this.port.postMessage(this.buf.slice()); this.n = 0; } }
    return true;
  }
});
