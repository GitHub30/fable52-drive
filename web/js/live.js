// Gemini Live (BidiGenerateContent) over a raw WebSocket — no SDK.
// Wire protocol verified with tools/web/live-probe.mjs:
//   → {setup:{model, generationConfig:{responseModalities:['AUDIO'], speechConfig:{voiceConfig:{prebuiltVoiceConfig:{voiceName}}, languageCode}},
//             systemInstruction:{parts:[{text}]}, tools:[{functionDeclarations}], inputAudioTranscription:{languageCodes:[micLang]},
//             outputAudioTranscription:{},
//             realtimeInputConfig:{automaticActivityDetection}, sessionResumption:{handle?}, contextWindowCompression:{slidingWindow:{}}}}
//   ← {setupComplete:{}}                       (all server frames arrive as BINARY frames containing UTF-8 JSON)
//   → {realtimeInput:{audio:{data:<b64 pcm16 16k>, mimeType:'audio/pcm;rate=16000'}}} | {realtimeInput:{text}} | {realtimeInput:{audioStreamEnd:true}}
//   → {clientContent:{turns:[{role:'user',parts:[{text}]}], turnComplete:false}}   (silent context, no reply)
//   ← {serverContent:{modelTurn:{parts:[{inlineData:{mimeType:'audio/pcm;rate=24000', data}}]}, outputTranscription:{text},
//                     inputTranscription:{text}, interrupted, generationComplete, turnComplete}}
//   ← {toolCall:{functionCalls:[{id,name,args}]}}  → {toolResponse:{functionResponses:[{id,name,response:{result},scheduling?:'SILENT'}]}}
//   ← {toolCallCancellation:{ids}}, {goAway:{timeLeft}}, {sessionResumptionUpdate:{newHandle,resumable}}, {voiceActivity}, {usageMetadata}
// Failures are reported through the close frame: 1007 "API key not valid…", 1008 "models/x is not found…", 1011 quota/internal.
import { LIVE_ENDPOINT, LIVE_PROXY, LIVE_MODELS, LIVE_VOICE, MIC_SAMPLE_RATE, OUT_SAMPLE_RATE } from './config.js';

const STABLE_MS = 10000;        // a session counts as stable after this long (or at its first serverContent)
const MAX_RETRIES_PER_MIN = 6;  // hard cap on automatic re-opens, whatever the reason
const VOICE_BOOST = 2.4;       // output gain before the compressor (x the Settings voice volume)
/** Close reasons that no retry can fix. */
const closeKind = (reason) => (/api key|API_KEY|permission|unauthenticated/i.test(reason) ? 'badkey'
  : /location is not supported|not available in your (country|region)/i.test(reason) ? 'region'
  : /quota|exhaust|billing|rate limit/i.test(reason) ? 'quota' : null);

const b64encode = (buf) => {
  const u8 = new Uint8Array(buf); let s = '';
  for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
  return btoa(s);
};
const b64decode = (str) => { const bin = atob(str), u8 = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i); return u8; };

/**
 * States: idle → connecting → ready ⇄ reconnecting → closed | error
 * Callbacks: onState(state, info), onCaption(who:'akari'|'you', text, final), onToolCall(name, args) → result object,
 *            onMicLevel(0..1), onSpeaking(bool)
 */
export class LiveSession {
  constructor(opts) {
    this.o = opts;
    this.state = 'idle';
    this.ws = null;
    this.modelIdx = 0; this.minimal = false; this.model = null;
    this.handle = null; this.retries = 0; this.closedByUser = false;
    this.ctx = null; this.gain = null; this.analyser = null; this.levelBuf = null;
    this.voiceVol = Number.isFinite(opts.voiceVolume) ? opts.voiceVolume : 1;
    this.nextTime = 0; this.sources = new Set();
    this.micStream = null; this.micNode = null; this.micMuted = false; this.micOk = false; this.micLevel = 0;
    this.outText = ''; this.inText = ''; this.inTimer = 0;
    this.pendingResponses = []; this.flushTimer = 0; this.cancelled = new Set();
    this.goAwayTimer = 0; this.speaking = false; this.turnAudio = false;
    this.retryTimer = 0; this.stableTimer = 0; this.setupTries = 0; this.opens = []; this.suspended = false;
    this.micPromise = null; this.micGen = 0; this.micSink = null;
  }

  // ── audio graph ───────────────────────────────────────────────────────────
  ensureAudio() {
    if (this.ctx) { if (this.ctx.state === 'suspended') this.ctx.resume().catch(() => {}); return this.ctx; }
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return null;
    this.ctx = new AC({ latencyHint: 'interactive' });
    // Gemini's 24 kHz voice arrives quiet (peaks around -12 dBFS) and phones play it at in-call volume while the
    // mic is open: boost it, then a compressor + limiter keep the louder words from clipping.
    this.gain = this.ctx.createGain(); this.gain.gain.value = VOICE_BOOST * this.voiceVol;
    const comp = this.ctx.createDynamicsCompressor();
    comp.threshold.value = -20; comp.knee.value = 8; comp.ratio.value = 4; comp.attack.value = 0.004; comp.release.value = 0.2;
    const makeup = this.ctx.createGain(); makeup.gain.value = 1.6;
    const limit = this.ctx.createDynamicsCompressor();
    limit.threshold.value = -1.5; limit.knee.value = 0; limit.ratio.value = 20; limit.attack.value = 0.001; limit.release.value = 0.08;
    this.analyser = this.ctx.createAnalyser(); this.analyser.fftSize = 512; this.analyser.smoothingTimeConstant = 0.5;
    this.levelBuf = new Float32Array(this.analyser.fftSize);
    this.gain.connect(comp); comp.connect(makeup); makeup.connect(limit); limit.connect(this.analyser); this.analyser.connect(this.ctx.destination);
    return this.ctx;
  }

  /** Loudness of Akari's voice right now (0..1) for lip-sync. */
  getOutputLevel() {
    if (!this.analyser || !this.sources.size) return 0;
    this.analyser.getFloatTimeDomainData(this.levelBuf);
    let s = 0; for (let i = 0; i < this.levelBuf.length; i++) s += this.levelBuf[i] * this.levelBuf[i];
    return Math.min(1, Math.sqrt(s / this.levelBuf.length) * 2.2); // measured after the boost / compressor
  }

  /** Akari's voice volume, 0..1.5 (Settings). */
  setVoiceVolume(v) {
    this.voiceVol = Math.max(0, Math.min(1.5, Number(v) || 0));
    if (this.gain) this.gain.gain.setTargetAtTime(VOICE_BOOST * this.voiceVol, this.ctx.currentTime, 0.05);
  }

  playPcm(b64) {
    const ctx = this.ensureAudio(); if (!ctx) return;
    const u8 = b64decode(b64), n = u8.length >> 1;
    if (!n) return;
    const i16 = new Int16Array(u8.buffer, 0, n);
    const buf = ctx.createBuffer(1, n, OUT_SAMPLE_RATE), ch = buf.getChannelData(0);
    for (let i = 0; i < n; i++) ch[i] = i16[i] / 32768;
    const src = ctx.createBufferSource(); src.buffer = buf; src.connect(this.gain);
    const now = ctx.currentTime;
    if (this.nextTime < now + 0.02) this.nextTime = now + 0.08; // (re)start with a small jitter buffer
    src.start(this.nextTime); this.nextTime += buf.duration;
    this.sources.add(src);
    if (!this.speaking) { this.speaking = true; this.o.onSpeaking?.(true); }
    src.onended = () => {
      this.sources.delete(src);
      if (!this.sources.size && this.speaking) { this.speaking = false; this.o.onSpeaking?.(false); }
    };
  }

  flushPlayback() {
    for (const s of this.sources) { try { s.onended = null; s.stop(); } catch { /* already stopped */ } }
    this.sources.clear(); this.nextTime = 0;
    if (this.speaking) { this.speaking = false; this.o.onSpeaking?.(false); }
  }

  // ── microphone ────────────────────────────────────────────────────────────
  /** Resolves true when the mic is streaming; false (with reason) when unavailable/denied. */
  startMic() {
    if (this.micOk) return Promise.resolve(true);
    // Concurrent callers (auto-start + mic button) share one in-flight attempt: never two getUserMedia streams.
    if (!this.micPromise) {
      const p = this.micPromise = this.openMic().finally(() => { if (this.micPromise === p) this.micPromise = null; });
    }
    return this.micPromise;
  }

  async openMic() {
    const ctx = this.ensureAudio(), gen = this.micGen;
    if (!ctx || !navigator.mediaDevices?.getUserMedia || !ctx.audioWorklet) { this.micError = 'unsupported'; return false; }
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 }, video: false,
      });
    } catch (err) {
      this.micError = err?.name === 'NotAllowedError' || err?.name === 'SecurityError' ? 'denied' : 'unavailable';
      return false;
    }
    const stale = () => gen !== this.micGen || ctx !== this.ctx; // stopMic()/dispose() ran while we were waiting
    const drop = () => { for (const tr of stream.getTracks()) tr.stop(); };
    if (stale()) { drop(); return false; }
    try {
      await ctx.audioWorklet.addModule(new URL('./mic-worklet.js', import.meta.url));
      if (stale()) { drop(); return false; }
      const src = ctx.createMediaStreamSource(stream);
      const node = new AudioWorkletNode(ctx, 'mic-capture', { numberOfInputs: 1, numberOfOutputs: 1, processorOptions: { targetRate: MIC_SAMPLE_RATE } });
      const sink = ctx.createGain(); sink.gain.value = 0;
      src.connect(node); node.connect(sink); sink.connect(ctx.destination);
      node.port.onmessage = (e) => { if (this.micNode === node) this.onMicChunk(e.data); };
      this.micStream = stream; this.micNode = node; this.micSrc = src; this.micSink = sink; this.micOk = true; this.micError = null;
      for (const tr of stream.getAudioTracks()) tr.enabled = !this.micMuted;
      return true;
    } catch (err) {
      console.warn('[live] mic pipeline failed', err);
      drop(); if (!stale()) this.stopMic(); this.micError = 'unavailable';
      return false;
    }
  }

  onMicChunk({ pcm, rms, rate }) {
    const lvl = this.micMuted ? 0 : Math.min(1, rms * 6);
    this.micLevel = lvl; this.o.onMicLevel?.(lvl);
    if (this.micMuted || this.state !== 'ready') return;
    // `rate` is the worklet's real output rate (below 16 kHz only when the AudioContext itself runs slower).
    this.send({ realtimeInput: { audio: { data: b64encode(pcm), mimeType: `audio/pcm;rate=${Math.round(rate) || MIC_SAMPLE_RATE}` } } });
  }

  setMuted(m) {
    if (this.micMuted === m) return;
    this.micMuted = m;
    for (const tr of this.micStream?.getAudioTracks() || []) tr.enabled = !m;
    if (m && this.state === 'ready' && this.micOk) this.send({ realtimeInput: { audioStreamEnd: true } });
    if (m) { this.micLevel = 0; this.o.onMicLevel?.(0); }
  }

  stopMic() {
    this.micGen++; this.micPromise = null; // an in-flight openMic() drops its stream when it sees the new generation
    const node = this.micNode;
    if (node) { node.port.onmessage = null; try { node.port.postMessage('stop'); } catch { /* noop */ } }
    for (const n of [this.micSrc, node, this.micSink]) { try { n?.disconnect(); } catch { /* noop */ } }
    for (const tr of this.micStream?.getTracks() || []) tr.stop();
    this.micStream = this.micNode = this.micSrc = this.micSink = null; this.micOk = false;
    if (this.micLevel) { this.micLevel = 0; this.o.onMicLevel?.(0); }
  }

  // ── socket ──────────────────────────────────────────────────────────────────
  setState(s, info) { this.state = s; this.o.onState?.(s, info || {}); }

  buildSetup() {
    const { lang, micLang, systemInstruction, functionDeclarations, voiceName } = this.o;
    const setup = {
      model: this.model,
      generationConfig: {
        responseModalities: ['AUDIO'],
        speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: voiceName || LIVE_VOICE } }, ...(this.minimal ? {} : { languageCode: lang }) },
      },
      systemInstruction: { parts: [{ text: systemInstruction }] },
      tools: [{ functionDeclarations }],
      // The player's speech language (Settings → Microphone language). gemini-4-live takes `languageCodes` (the
      // singular `languageCode` is rejected with 1007); the minimal fallback setup leaves it to auto-detection.
      inputAudioTranscription: !this.minimal && micLang ? { languageCodes: [micLang] } : {},
      outputAudioTranscription: {},
    };
    if (!this.minimal) {
      // 100 ms of lead-in clipped the first syllable and 500 ms of silence cut sentences at a breath: both hurt recognition
      setup.realtimeInputConfig = { automaticActivityDetection: { silenceDurationMs: 800, prefixPaddingMs: 300 } };
      setup.sessionResumption = this.handle ? { handle: this.handle } : {};
      setup.contextWindowCompression = { slidingWindow: {} };
    }
    return setup;
  }

  connect() {
    this.closedByUser = false; this.suspended = false;
    if (!navigator.onLine) { this.setState('error', { reason: 'offline' }); return; }
    this.ensureAudio();
    if (this.state !== 'reconnecting') this.setState('connecting');
    this.openSocket();
  }

  /** Detach and close the current socket (if any) and cancel everything that could open another one. */
  dropSocket() {
    clearTimeout(this.retryTimer); clearTimeout(this.stableTimer); clearTimeout(this.goAwayTimer);
    this.retryTimer = this.stableTimer = this.goAwayTimer = 0;
    const old = this.ws; this.ws = null;
    if (!old) return;
    clearTimeout(old.kdSetupTimer);
    old.onopen = old.onmessage = old.onerror = old.onclose = null;
    try { old.close(1000); } catch { /* noop */ }
  }

  /** The session survived long enough (or produced content): the next drop starts a fresh backoff series. */
  markStable() { clearTimeout(this.stableTimer); this.stableTimer = 0; this.retries = 0; this.setupTries = 0; }

  /** Give up: surface the error (the UI falls back to the offline lines) and stop every timer. */
  giveUp(reason, code, message) {
    console.warn('[live] giving up', { reason, code, message, model: this.model, via: this.o.apiKey ? 'direct' : 'proxy' });
    this.dropSocket(); this.pendingResponses.length = 0; this.flushPlayback();
    this.modelIdx = 0; this.minimal = false; this.retries = 0; this.setupTries = 0;
    this.setState('error', { reason, code, message });
  }

  /** Re-open after `wait` ms unless the per-minute budget is spent. Returns false when the caller must give up. */
  scheduleRetry(wait) {
    const now = Date.now();
    this.opens = this.opens.filter((t) => now - t < 60000);
    if (this.opens.length >= MAX_RETRIES_PER_MIN || !navigator.onLine) return false;
    this.opens.push(now);
    clearTimeout(this.retryTimer);
    this.retryTimer = setTimeout(() => { this.retryTimer = 0; if (!this.closedByUser && !this.suspended) this.openSocket(); }, wait);
    return true;
  }

  openSocket() {
    this.dropSocket(); // never two sockets: a pending backoff timer or a previous socket is cancelled first
    this.model = LIVE_MODELS[this.modelIdx];
    let ws, ready = false;
    try { ws = new WebSocket(this.o.apiKey ? `${LIVE_ENDPOINT}?key=${encodeURIComponent(this.o.apiKey)}` : LIVE_PROXY); }
    catch (err) { this.setState('error', { reason: 'failed', message: String(err) }); return; }
    ws.binaryType = 'arraybuffer';
    this.ws = ws;
    ws.kdSetupTimer = setTimeout(() => { if (!ready && ws === this.ws) try { ws.close(); } catch { /* noop */ } }, 12000);
    ws.onopen = () => ws.send(JSON.stringify({ setup: this.buildSetup() }));
    ws.onmessage = (ev) => {
      if (ws !== this.ws) return;
      let msg;
      try { msg = JSON.parse(typeof ev.data === 'string' ? ev.data : new TextDecoder().decode(ev.data)); } catch { return; }
      if (msg.setupComplete) {
        ready = true; clearTimeout(ws.kdSetupTimer);
        const resumed = !!this.handle && this.state === 'reconnecting';
        // `retries` is NOT reset here: a server that accepts the setup and then drops must still run out of retries.
        clearTimeout(this.stableTimer);
        this.stableTimer = setTimeout(() => { if (ws === this.ws) this.markStable(); }, STABLE_MS);
        this.setState('ready', { model: this.model, resumed });
        return;
      }
      if (msg.serverContent && this.stableTimer) this.markStable();
      this.onMessage(msg);
    };
    ws.onerror = () => { /* details arrive via onclose */ };
    ws.onclose = (ev) => {
      clearTimeout(ws.kdSetupTimer);
      if (ws !== this.ws) return;
      this.ws = null; clearTimeout(this.goAwayTimer); clearTimeout(this.stableTimer); this.stableTimer = 0;
      if (this.closedByUser || this.suspended) return;
      const reason = ev.reason || '';
      if (!ready) return this.onSetupFailed(ev.code, reason);
      // Established session dropped: resume transparently with the last handle (bounded, see scheduleRetry).
      this.pendingResponses.length = 0; clearTimeout(this.flushTimer);
      const fatal = closeKind(reason);
      if (fatal) return this.giveUp(fatal, ev.code, reason);
      if (this.retries < 4 && this.scheduleRetry(400 * 2 ** this.retries)) {
        this.retries++;
        this.setState('reconnecting', { code: ev.code });
      } else this.giveUp(navigator.onLine ? 'failed' : 'offline', ev.code, reason);
    };
  }

  onSetupFailed(code, reason) {
    const fatal = closeKind(reason);
    if (fatal) return this.giveUp(fatal, code, reason);
    if (this.handle && /session|handle|resum/i.test(reason)) { this.handle = null; return this.openSocket(); } // stale handle → fresh session
    // Unknown field for this model generation → retry the same model once with the minimal setup.
    if (code === 1007 && !this.minimal) { this.minimal = true; return this.openSocket(); }
    // Only a "this model does not exist / cannot do this" answer moves on to the next model…
    if (code === 1007 || code === 1008 || /not found|not supported|unsupported|not implemented|unknown model|invalid model/i.test(reason)) {
      this.minimal = false;
      if (++this.modelIdx < LIVE_MODELS.length) return this.openSocket();
      return this.giveUp('failed', code, reason);
    }
    // …a transient failure (network drop, timeout, 1011 internal) retries the same model with a backoff.
    if (this.setupTries < 3 && this.scheduleRetry(600 * 2 ** this.setupTries)) { this.setupTries++; return; }
    this.giveUp(navigator.onLine ? 'failed' : 'offline', code, reason);
  }

  send(obj) {
    if (this.ws?.readyState === 1) { this.ws.send(JSON.stringify(obj)); return true; }
    return false;
  }

  /** Something the player typed (treated exactly like speech). */
  sendText(text) { return this.state === 'ready' && this.send({ realtimeInput: { text } }); }
  /** Context that should make Akari react out loud (bracketed event text). */
  sendEvent(text) { return this.state === 'ready' && this.send({ realtimeInput: { text } }); }
  /** Silent context: appended to the conversation without triggering a reply. */
  sendContext(text) {
    return this.state === 'ready' && this.send({ clientContent: { turns: [{ role: 'user', parts: [{ text }] }], turnComplete: false } });
  }

  onMessage(msg) {
    const sc = msg.serverContent;
    if (sc) {
      if (sc.interrupted) { this.flushPlayback(); this.finishOut(); } // barge-in
      if (sc.inputTranscription?.text) {
        this.inText += sc.inputTranscription.text;
        this.o.onCaption?.('you', this.inText, false);
        clearTimeout(this.inTimer); this.inTimer = setTimeout(() => this.finishIn(), 1800);
      }
      for (const p of sc.modelTurn?.parts || []) {
        if (p.inlineData?.data && /^audio\/pcm/.test(p.inlineData.mimeType || 'audio/pcm')) { this.finishIn(); this.turnAudio = true; this.playPcm(p.inlineData.data); }
      }
      if (sc.outputTranscription?.text) {
        this.finishIn();
        this.outText += sc.outputTranscription.text;
        this.o.onCaption?.('akari', this.outText, false);
      }
      if (sc.turnComplete) { this.finishOut(); this.turnAudio = false; }
    }
    if (msg.toolCall?.functionCalls) this.onToolCalls(msg.toolCall.functionCalls);
    if (msg.toolCallCancellation?.ids) {
      for (const id of msg.toolCallCancellation.ids) this.cancelled.add(id);
      this.pendingResponses = this.pendingResponses.filter((r) => !this.cancelled.has(r.id));
    }
    if (msg.sessionResumptionUpdate) {
      const u = msg.sessionResumptionUpdate;
      if (u.resumable && u.newHandle) this.handle = u.newHandle;
    }
    if (msg.goAway) {
      // The server is about to drop this connection: reconnect with the resumption handle at a quiet moment.
      const ms = Math.max(500, Math.min(parseFloat(msg.goAway.timeLeft) * 1000 - 1500 || 3000, 8000));
      clearTimeout(this.goAwayTimer);
      this.goAwayTimer = setTimeout(() => this.reconnect(), this.speaking ? ms : Math.min(ms, 1000));
    }
  }

  finishIn() {
    clearTimeout(this.inTimer);
    if (this.inText) { this.o.onCaption?.('you', this.inText, true); this.inText = ''; }
  }
  finishOut() {
    if (this.outText) { this.o.onCaption?.('akari', this.outText, true); this.outText = ''; }
  }

  // gemini-4-live sends one toolCall message per call; answering them one by one makes the model speak once per
  // response. So results are collected and flushed together in a single toolResponse.
  // Also verified: when the model already said its line BEFORE calling (it often does), a normal response makes
  // gemini-4-live / 3.8-live repeat the same sentence. `scheduling:'SILENT'` on the FunctionResponse suppresses that
  // follow-up (older models accept and ignore the field), so it is used whenever she has spoken in this turn.
  onToolCalls(calls) {
    const spoke = this.turnAudio, ws = this.ws;
    for (const c of calls) {
      const silent = spoke && (this.o.silentAfterSpeech?.(c.name) ?? true);
      Promise.resolve().then(() => this.o.onToolCall?.(c.name, c.args || {})).catch((err) => ({ ok: false, message: String(err?.message || err) }))
        .then((result) => {
          if (this.cancelled.has(c.id) || ws !== this.ws) return; // cancelled, or the socket that asked is gone
          this.pendingResponses.push({ id: c.id, name: c.name, response: { result: result ?? { ok: true } }, ...(silent && result?.ok !== false ? { scheduling: 'SILENT' } : {}) });
          clearTimeout(this.flushTimer);
          this.flushTimer = setTimeout(() => {
            if (this.pendingResponses.length) this.send({ toolResponse: { functionResponses: this.pendingResponses.splice(0) } });
          }, 90);
        });
    }
  }

  reconnect() {
    if (this.closedByUser || this.suspended || this.state === 'error') return;
    // Tool results of the old socket must not leak into the new session.
    this.pendingResponses.length = 0; clearTimeout(this.flushTimer); this.cancelled.clear();
    this.finishIn(); this.finishOut(); this.turnAudio = false;
    this.setState('reconnecting', {});
    this.openSocket(); // drops the old socket and any pending backoff timer first
  }

  /** Change language / prompt / mic language: needs a fresh session (all of them are fixed at setup). */
  restart(patch) {
    Object.assign(this.o, patch); this.handle = null;
    if (this.suspended) return; // picked up by resume()
    if (this.state === 'ready' || this.state === 'reconnecting' || this.state === 'connecting') { this.flushPlayback(); this.reconnect(); }
  }

  /** Tab hidden for a while: release the socket (and the quota it holds) but keep the resumption handle. */
  suspend() {
    if (this.closedByUser || this.suspended || !['ready', 'reconnecting', 'connecting'].includes(this.state)) return;
    this.suspended = true;
    this.dropSocket(); this.pendingResponses.length = 0; clearTimeout(this.flushTimer); this.flushPlayback();
    this.setState('reconnecting', { suspended: true });
  }
  resume() {
    if (!this.suspended || this.closedByUser) return;
    this.suspended = false;
    if (!navigator.onLine) return this.giveUp('offline');
    this.openSocket();
  }

  close() {
    this.closedByUser = true; this.suspended = false;
    clearTimeout(this.flushTimer); clearTimeout(this.inTimer);
    this.dropSocket(); this.pendingResponses.length = 0;
    this.flushPlayback(); this.stopMic();
    this.setState('closed');
  }

  dispose() {
    this.close();
    try { this.ctx?.close(); } catch { /* noop */ }
    this.ctx = null;
  }
}
