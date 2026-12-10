// AudioWorklet: captures the microphone, resamples to 16 kHz mono PCM16 and posts ~100 ms chunks.
// This only downsamples: when the AudioContext runs below 16 kHz the samples pass through unchanged and the
// chunk is labelled with the true rate (`rate`), which the sender puts into the mimeType.
class MicCapture extends AudioWorkletProcessor {
  constructor(options) {
    super();
    this.target = Math.min(options.processorOptions?.targetRate || 16000, sampleRate);
    this.chunk = Math.round(this.target / 10); // 100 ms
    this.alive = true;
    this.port.onmessage = (e) => { if (e.data === 'stop') this.alive = false; };
    this.out = new Int16Array(this.chunk);
    this.n = 0;
    this.ratio = sampleRate / this.target; // input samples per output sample
    this.pos = 0;      // fractional read position into the virtual input stream
    this.acc = 0;      // box-filter accumulator (cheap anti-aliasing when downsampling)
    this.accN = 0;
    this.sumSq = 0;
  }
  process(inputs) {
    if (!this.alive) return false; // lets the node be garbage-collected after stopMic()
    const ch = inputs[0]?.[0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) {
      this.acc += ch[i]; this.accN++;
      this.pos += 1;
      if (this.pos >= this.ratio) {
        this.pos -= this.ratio;
        const v = Math.max(-1, Math.min(1, this.acc / this.accN));
        this.acc = 0; this.accN = 0;
        this.sumSq += v * v;
        this.out[this.n++] = v < 0 ? v * 0x8000 : v * 0x7fff;
        if (this.n === this.chunk) {
          const buf = this.out.buffer.slice(0);
          this.port.postMessage({ pcm: buf, rms: Math.sqrt(this.sumSq / this.chunk), rate: this.target }, [buf]);
          this.n = 0; this.sumSq = 0;
        }
      }
    }
    return true;
  }
}
registerProcessor('mic-capture', MicCapture);
