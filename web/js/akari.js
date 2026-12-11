// Akari's "brain" bridge: routes instructions and engine events either to Gemini Live (voice) or to the
// offline canned-line fallback, and keeps the mic/voice status shown in the HUD in sync.
import { K, store, getApiKey, liveVoice, voiceVolume } from './config.js';
import { t, getLang, BCP47, micLang, customDriverName } from './i18n.js';
import { offlineLine, speak, stopSpeaking, offlineVoiceLevel, parseInstruction } from './akari-offline.js';
import { functionDeclarations, systemInstruction, toCommand, stateSummary, stateLine, eventText } from './persona.js';
import { getProfile } from './auth.js';

// priority (higher wins the single pending slot) and per-type cooldown in ms
const EVENTS = {
  collision: [9, 4000], arrived: [9, 0], red_light_run: [8, 4000], wrong_way: [7, 12000], near_miss: [6, 8000],
  speeding: [5, 20000], red_light_ahead: [5, 10000], destination: [4, 0], button: [4, 0], override_steer: [3, 15000],
  override_brake: [3, 15000], stalled: [2, 30000], need_direction: [6, 5000], turn_done: [1, 20000], mission: [10, 0],
};
const MIN_GAP = 3000;         // between two narrated events
const STATE_EVERY = 6000;     // silent state line period (only when changed)
const HIDDEN_CLOSE_MS = 60000; // tab hidden this long → release the Live socket (reopened when visible again)
const EMOTE = { collision: 'scared', near_miss: 'scared', red_light_run: 'scared', arrived: 'proud', turn_done: 'happy', speeding: 'scared', wrong_way: 'scared' };

export class Akari {
  constructor({ eng, hud, onNeedText, onStatus }) {
    this.eng = eng; this.hud = hud; this.onNeedText = onNeedText || (() => {}); this.onStatus = onStatus || null;
    this.micState = 'off';
    this.live = null; this.liveState = 'idle'; this.muted = false; this.micOk = false;
    this.voiceEnabled = store.get(K.voice, '1') !== '0';
    this.lastSent = {}; this.lastEventAt = 0; this.pending = null; this.lastState = ''; this.lastStateAt = 0;
    this.speaking = false; this.greeted = false; this.warned = {};
    this.disposed = false; this.hiddenTimer = 0;
    this.missionContext = ''; // Japanese description of the running mission (missions.js), part of the system prompt
    this.onCommand = null;    // (cmd, arg, source, result) observer (missions.js)
    this.renderStatus();
  }

  get liveReady() { return this.liveState === 'ready'; }

  // ── voice session lifecycle ───────────────────────────────────────────────
  sessionOptions() {
    const lang = getLang();
    return {
      apiKey: getApiKey(), lang: BCP47[lang], micLang: micLang(), voiceName: liveVoice(), voiceVolume: voiceVolume(),
      systemInstruction: systemInstruction(lang, {
        pois: this.eng.pois || [], playerName: getProfile()?.given_name || '',
        driverName: customDriverName(), localName: t('akari'), micLang: micLang(), mission: this.missionContext,
      }),
      functionDeclarations: functionDeclarations(this.eng.pois || []),
    };
  }

  async enableVoice() {
    this.voiceEnabled = true; store.set(K.voice, '1');
    if (this.live || this.disposed) return;
    if (!navigator.onLine || !('WebSocket' in window)) { this.liveState = 'error'; this.fail('offline'); return; }
    this.liveState = 'connecting'; this.renderStatus();
    let LiveSession;
    try { ({ LiveSession } = await import('./live.js')); } catch (err) { console.error('[voice] live.js failed to load', err); this.liveState = 'error'; this.fail('failed'); return; }
    if (this.disposed || !this.voiceEnabled || this.live) return;
    stopSpeaking();
    const live = this.live = new LiveSession({
      ...this.sessionOptions(),
      onState: (s, info) => this.onLiveState(s, info),
      onCaption: (who, text, final) => this.hud.caption(who, text, final),
      onToolCall: (name, args) => this.onToolCall(name, args),
      silentAfterSpeech: (name) => name !== 'get_driving_state',
      onMicLevel: (v) => this.hud.setMicLevel(v),
      onSpeaking: (v) => { this.speaking = v; },
    });
    live.connect();
    // Ask for the microphone in parallel; the session also works as text-in / voice-out without it.
    live.startMic().then((ok) => {
      if (this.live !== live) return;
      this.micOk = ok; live.setMuted(this.muted);
      if (!ok) { if (live.micError === 'denied') this.warn('voice_denied'); this.onNeedText(); }
      this.renderStatus();
    });
  }

  disableVoice() {
    this.voiceEnabled = false; store.set(K.voice, '0');
    clearTimeout(this.hiddenTimer);
    this.live?.dispose(); this.live = null; this.liveState = 'idle'; this.micOk = false; this.speaking = false;
    this.hud.setMicLevel(0); this.renderStatus();
  }

  /** Mic button: off → on, listening ⇄ muted, error → retry. */
  async toggleMic() {
    if (!this.voiceEnabled || !this.live) { this.muted = false; this.warned = {}; await this.enableVoice(); return; }
    if (this.liveState === 'error') { this.warned = {}; this.live.dispose(); this.live = null; this.micOk = false; await this.enableVoice(); return; }
    if (!this.micOk) {
      const live = this.live, ok = await live.startMic(); // shares the attempt enableVoice() may still have in flight
      if (this.live !== live) return;
      this.micOk = ok; if (ok) live.setMuted(this.muted);
      if (!ok && live.micError === 'denied') { this.warned.voice_denied = false; this.warn('voice_denied'); }
    } else { this.muted = !this.muted; this.live.setMuted(this.muted); }
    this.renderStatus();
  }

  /** Language, mic language, driver name or API key changed: all are fixed at setup → new session. */
  refreshSession() {
    this.lastState = '';
    if (!this.live) return;
    if (this.liveState === 'error') { this.live.dispose(); this.live = null; this.micOk = false; this.warned = {}; this.enableVoice(); return; }
    // `greeted` is kept: the new session gets the current state line (see onLiveState), not "lesson start, car stopped".
    this.live.restart(this.sessionOptions());
  }

  /** Tab visibility: after a minute in the background the socket is closed; it is resumed when the tab is back. */
  setHidden(hidden) {
    clearTimeout(this.hiddenTimer);
    if (hidden) this.hiddenTimer = setTimeout(() => this.live?.suspend(), HIDDEN_CLOSE_MS);
    else this.live?.resume();
  }

  onLiveState(state, info) {
    this.liveState = state;
    if (state === 'ready') {
      this.lastState = '';
      if (!info.resumed && !this.greeted) {
        this.greeted = true;
        this.live.sendEvent('[イベント: お兄ちゃんが助手席に乗り込んでシートベルトを締めた。運転の練習スタート。まだ車は停まっている]');
        this.lastEventAt = performance.now();
      } else if (!info.resumed) {
        // Fresh session in the middle of a drive (language / key change, lost handle): tell her where things stand.
        let line = '';
        try { line = stateLine(this.eng.getState(), this.eng.pois || []); } catch { /* engine not ready */ }
        if (line) { this.live.sendContext(`[状況] 練習の途中で通信がつながり直した。挨拶はやり直さず、そのまま運転を続ける。\n${line}`); this.lastState = line; this.lastStateAt = performance.now(); }
      }
      if (!this.warned.connected) { this.warned.connected = true; this.hud.toast(t('voice_connected'), 'good'); }
    } else if (state === 'error') this.fail(info.reason);
    this.renderStatus();
  }

  fail(reason) {
    this.warn({ badkey: 'voice_badkey', quota: 'voice_quota', offline: 'voice_offline', region: 'voice_region' }[reason] || 'voice_failed');
    this.onNeedText(); this.renderStatus();
  }
  warn(key) { if (!this.warned[key]) { this.warned[key] = true; this.hud.toast(t(key), 'warn'); } }

  renderStatus() {
    const s = !this.voiceEnabled ? 'off'
      : this.liveState === 'error' ? 'error'
      : this.liveState === 'connecting' || this.liveState === 'reconnecting' || this.liveState === 'idle' ? 'connecting'
      : !this.micOk ? 'textonly' : this.muted ? 'muted' : 'listening';
    const label = this.liveState === 'reconnecting' ? t('voice_reconnecting') : t('mic_' + s);
    this.micState = s;
    this.hud.setMic(s, label);
    this.onStatus?.(s);
  }

  // ── instructions ────────────────────────────────────────────────────────────
  /** Run an engine command. `source`: 'pad' | 'key' | 'text' | 'model'. */
  command(cmd, arg, source = 'pad') {
    if (cmd === 'signal' && arg === 'hazard' && source !== 'model' && this.eng.getState().signal === 'hazard') arg = 'off';
    let res;
    try { res = this.eng.command(cmd, arg) || { ok: true, message: '' }; }
    catch (err) { res = { ok: false, message: String(err?.message || err) }; }
    if (source !== 'model') this.narrate({ type: 'button', cmd, ok: res.ok });
    try { this.onCommand?.(cmd, arg, source, res); } catch (err) { console.warn('[akari] command observer', err); }
    return res;
  }

  /** Text typed by the player. */
  say(text) {
    text = text.trim(); if (!text) return;
    this.hud.caption('you', text, true);
    if (this.liveReady && this.live.sendText(text)) return;
    const parsed = parseInstruction(text);
    if (parsed) this.command(parsed[0], parsed[1], 'text');
    else this.offlineSay('unknown');
  }

  onToolCall(name, args) {
    if (name === 'get_driving_state') return stateSummary(this.eng.getState(), this.eng.pois);
    const c = toCommand(name, args);
    if (!c) return { ok: false, message: `unknown function ${name}` };
    const res = this.command(c[0], c[1], 'model'), st = this.eng.getState();
    return { ok: !!res.ok, message: res.message || '', speedKmh: Math.round(st.speedKmh), nextTurn: st.nextTurn || null };
  }

  // ── engine events → reactions ─────────────────────────────────────────────────
  onEngineEvent(ev) { if (EVENTS[ev.type]) this.narrate(ev); }

  narrate(ev) {
    const now = performance.now(), [prio, cooldown] = EVENTS[ev.type];
    const key = ev.type === 'button' ? `button:${ev.cmd}` : ev.type;
    if (cooldown && now - (this.lastSent[key] || -1e9) < cooldown) return;
    if (!this.pending || prio >= this.pending.prio) this.pending = { ev, prio, key, at: now };
    this.flush(now);
  }

  flush(now) {
    const p = this.pending;
    if (!p) return;
    if (now - p.at > 6000) { this.pending = null; return; }             // stale
    if (now - this.lastEventAt < (p.prio >= 8 ? 800 : MIN_GAP)) return;   // rate limit (urgent ones jump the queue)
    if (p.prio <= 2 && (this.speaking || now < this.offlineBusyUntil)) return;
    this.pending = null; this.lastEventAt = now; this.lastSent[p.key] = now;
    const ev = p.ev;
    if (this.liveReady) {
      const text = eventText(ev, { pois: this.eng.pois || [], driverName: customDriverName() });
      if (text) this.live.sendEvent(text);
    } else if (ev.type === 'red_light_ahead' && ev.noticed === false) {
      // She has not seen the light: no line from her (the HUD toast tells the instructor to warn her).
    } else {
      const key = ev.type === 'button' ? ev.cmd : ev.type === 'mission' ? ev.key : ev.type === 'destination' && !ev.poiId ? 'free' : ev.type;
      this.offlineSay(ev.type === 'button' && ev.ok === false ? 'unknown' : key);
      const emo = ev.emote || EMOTE[ev.type];
      if (emo) try { this.eng.command('emote', emo); } catch { /* optional */ }
    }
  }

  offlineSay(key) {
    const line = offlineLine(key);
    if (!line) return;
    this.hud.caption('akari', line, true);
    speak(line, { enabled: this.voiceEnabled });
    this.offlineBusyUntil = performance.now() + 1500 + line.length * 80;
  }

  /** Mission context (missions.js): kept in the system prompt so that a session restart still knows it. */
  setMission(text) { this.missionContext = text || ''; }

  greetOffline() { if (!this.greeted && !this.liveReady) { this.greeted = true; this.offlineSay('hello'); } }

  /** Per-frame: lip-sync level, pending event flush, periodic silent state line. */
  tick(now, st) {
    const level = this.live ? this.live.getOutputLevel() : offlineVoiceLevel(now);
    try { this.eng.setVoiceLevel(level || offlineVoiceLevel(now)); } catch { /* engine not ready */ }
    if (this.pending) this.flush(now);
    // Not while she is talking: a clientContent turn can cut her generation short. It simply goes out once she is done.
    if (this.liveReady && !this.speaking && now - this.lastStateAt > STATE_EVERY && now - this.lastEventAt > 1200) {
      this.lastStateAt = now;
      const line = stateLine(st, this.eng.pois || []);
      if (line && line !== this.lastState) { this.lastState = line; this.live.sendContext(line); }
    }
  }

  pause(paused) { if (this.live && this.micOk) this.live.setMuted(paused || this.muted); if (paused) stopSpeaking(); }

  dispose() {
    this.disposed = true; stopSpeaking(); clearTimeout(this.hiddenTimer);
    this.live?.dispose(); this.live = null;
  }
}
