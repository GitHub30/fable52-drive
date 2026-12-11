// AudioWorklet: captures the microphone, resamples to 16 kHz mono PCM16 and posts ~100 ms chunks.
// Resampling is a windowed-sinc low-pass (cut-off ~0.45 x the output rate) evaluated at each fractional output
// position: proper anti-aliasing matters for speech recognition (the old 3-sample box average let 8-16 kHz hiss
// fold back into the speech band). This only downsamples: when the AudioContext runs at or below 16 kHz the
// samples pass through unchanged and the chunk is labelled with the true rate (`rate`).
class MicCapture extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.target = Math.min(options.processorOptions?.targetRate || 16000, sampleRate);
    this.chunk = Math.round(this.target / 10); // 100 ms
    this.alive = true;
    this.port.onmessage = (e) => { if (e.data === 'stop') this.alive = false; };
    this.out = new Int16Array(this.chunk);
    this.n = 0;
    this.sumSq = 0;
    this.ratio = sampleRate / this.target; // input samples per output sample
    this.pass = this.ratio <= 1.0001;
    // filter: normalised cut-off (cycles per input sample) and half-width in input samples
    this.fc = (0.45 * this.target) / sampleRate;
    this.half = Math.max(4, Math.ceil(8 * this.ratio));
    this.size = 1;
    while (this.size < this.half * 2 + 256) this.size <<= 1;
    this.hist = new Float32Array(this.size); // ring buffer of input samples
    this.mask = this.size - 1;
    this.inN = 0;        // input samples received so far
    this.t = this.half;  // next output position, in input-sample units (needs `half` samples of look-ahead)
    // polyphase table: PH fractional phases x 2*half taps, each phase normalised to unity DC gain
    this.PH = 64;
    const taps = this.half * 2;
    this.tab = new Float32Array(this.PH * taps);
    for (let p = 0; p < this.PH; p++) {
      const frac = p / this.PH;
      let norm = 0;
      for (let j = 0; j < taps; j++) { const h = this.kernel(j - this.half + 1 - frac); this.tab[p * taps + j] = h; norm += h; }
      for (let j = 0; j < taps; j++) this.tab[p * taps + j] /= norm || 1;
    }
  }
  kernel(d) {
    // Blackman-windowed sinc, 2*fc gain normalised to unity at DC
    const x = d / this.half;
    if (x <= -1 || x >= 1) return 0;
    const w = 0.42 + 0.5 * Math.cos(Math.PI * x) + 0.08 * Math.cos(2 * Math.PI * x);
    const a = 2 * Math.PI * this.fc * d;
    return 2 * this.fc * (Math.abs(a) < 1e-6 ? 1 : Math.sin(a) / a) * w;
  }
  emit(v) {
    v = Math.max(-1, Math.min(1, v));
    this.sumSq += v * v;
    this.out[this.n++] = v < 0 ? v * 0x8000 : v * 0x7fff;
    if (this.n === this.chunk) {
      const buf = this.out.buffer.slice(0);
      this.port.postMessage({ pcm: buf, rms: Math.sqrt(this.sumSq / this.chunk), rate: this.target }, [buf]);
      this.n = 0; this.sumSq = 0;
    }
  }
  process(inputs) {
    if (!this.alive) return false; // lets the node be garbage-collected after stopMic()
    const ch = inputs[0]?.[0];
    if (!ch) return true;
    if (this.pass) { for (let i = 0; i < ch.length; i++) this.emit(ch[i]); return true; }
    for (let i = 0; i < ch.length; i++) { this.hist[this.inN & this.mask] = ch[i]; this.inN++; }
    // produce every output sample whose filter window is fully inside the received input
    while (this.t + this.half < this.inN) {
      const c = Math.floor(this.t), taps = this.half * 2;
      const base = Math.min(this.PH - 1, Math.round((this.t - c) * this.PH)) * taps, start = c - this.half + 1;
      let acc = 0;
      for (let j = 0; j < taps; j++) acc += this.hist[(start + j) & this.mask] * this.tab[base + j];
      this.emit(acc);
      this.t += this.ratio;
    }
    return true;
  }
}
registerProcessor('mic-capture', MicCapture);
