// Game shell: loaded only after the player presses Start. Imports the engine lazily, wires the HUD,
// controls, voice (Akari), settings and screen handling (fullscreen / landscape / wake lock).
import { K, store, ROOT, MIC_LANGS, DRIVER_NAME_MAX, LIVE_VOICES, liveVoice, voiceVolume } from './config.js';
import { t, getLang, applyI18n, onLangChange, pickName, customDriverName } from './i18n.js';
import { cleanName } from './persona.js';
import { GAME_HTML, Hud } from './hud.js';
import { MapView } from './mapview.js';
import { Akari } from './akari.js';
import { offlineLine } from './akari-offline.js';
import * as auth from './auth.js';

const d = document, root = d.documentElement, $ = (id) => d.getElementById(id);
const ASSETS = `${ROOT}assets/`;
const CAMS = ['passenger', 'chase', 'hood', 'orbit'];
const coarse = () => matchMedia('(pointer:coarse)').matches;
const isLocal = /^(localhost|127\.|\[::1\])/.test(location.host);

// One-time: the old default was "auto", which started phones on low. Move it to the new default, high.
if (!store.get(K.qualityMig)) { if (store.get(K.quality) === 'auto') store.set(K.quality, 'high'); store.set(K.qualityMig, '1'); }

let G = null; // live game instance (null on the title screen)

function loadCss(href) {
  return new Promise((res) => {
    if (d.querySelector(`link[href="${href}"]`)) return res();
    const l = d.createElement('link'); l.rel = 'stylesheet'; l.href = href; l.onload = l.onerror = () => res(); d.head.append(l);
  });
}

// ── screen: fullscreen, orientation, auto-rotation, wake lock ────────────────────────
const fsElement = () => d.fullscreenElement || d.webkitFullscreenElement;
const fsSupported = () => !!(root.requestFullscreen || root.webkitRequestFullscreen);
const exitFullscreen = () => {
  try { if (fsElement()) Promise.resolve((d.exitFullscreen || d.webkitExitFullscreen)?.call(d)).catch(() => {}); } catch { /* unsupported */ }
};
export async function enterFullscreen() {
  try {
    if (!fsElement()) await (root.requestFullscreen || root.webkitRequestFullscreen)?.call(root, { navigationUI: 'hide' });
    await screen.orientation?.lock?.('landscape');
  } catch { /* unsupported or denied: CSS auto-rotation takes over */ }
}

function makeScreen(game) {
  let wake = null, wakePending = false, disposed = false, rotated = false, fsTimer = 0;
  const forceRot = new URLSearchParams(location.search).get('rotate') === '1';
  const layout = () => {
    const w = innerWidth, h = innerHeight;
    rotated = h > w * 1.02 && (coarse() || forceRot);
    game.classList.toggle('rot', rotated);
    // In rotated mode the game box is landscape-sized and turned 90° clockwise around the top-left corner.
    game.style.width = rotated ? `${h}px` : ''; game.style.height = rotated ? `${w}px` : '';
    game.style.transform = rotated ? `translateX(${w}px) rotate(90deg)` : '';
    G?.eng?.resize?.();
  };
  const acquireWake = async () => {
    if (wake || wakePending || disposed || !('wakeLock' in navigator) || d.visibilityState !== 'visible') return;
    wakePending = true;
    try {
      const w = await navigator.wakeLock.request('screen');
      if (disposed) { w.release().catch(() => {}); return; } // the game was quit while the request was pending
      wake = w; w.addEventListener('release', () => { if (wake === w) wake = null; });
    } catch { /* denied */ } finally { wakePending = false; }
  };
  const standalone = () => matchMedia('(display-mode: fullscreen), (display-mode: standalone)').matches || navigator.standalone;
  // Small pill under the score; it hides by itself (touch too: it must not sit over captions and toasts).
  // The pause sheet keeps a fullscreen button for later.
  const fsPrompt = (show) => {
    clearTimeout(fsTimer);
    $('fs-prompt').hidden = !show;
    if (show) fsTimer = setTimeout(() => { $('fs-prompt').hidden = true; }, coarse() ? 5000 : 7000);
  };
  const onFs = () => { if (G) fsPrompt(!fsElement() && fsSupported() && !standalone() && !G.sheetOpen); layout(); };
  addEventListener('resize', layout); addEventListener('orientationchange', layout);
  d.addEventListener('fullscreenchange', onFs); d.addEventListener('webkitfullscreenchange', onFs);
  layout(); acquireWake();
  return {
    get rotated() { return rotated; },
    /** Convert screen-space pointer deltas into the (possibly rotated) game UI space. */
    toUi: (dx, dy) => (rotated ? [dy, -dx] : [dx, dy]),
    acquireWake, layout, fsPrompt, checkFs: onFs,
    dispose() {
      removeEventListener('resize', layout); removeEventListener('orientationchange', layout);
      d.removeEventListener('fullscreenchange', onFs); d.removeEventListener('webkitfullscreenchange', onFs);
      disposed = true; clearTimeout(fsTimer);
      wake?.release().catch(() => {}); wake = null;
      game.classList.remove('rot'); game.removeAttribute('style');
    },
  };
}

// ── pointer lock (mouse look) ──────────────────────────────────────────────────────
const lockEl = () => d.pointerLockElement || d.mozPointerLockElement || null;
/** Leave pointer lock (never touches fullscreen). Remembers that the exit was ours, not the player's Esc. */
function releaseLock() {
  if (!lockEl()) return;
  if (G?.lock) G.lock.selfAt = performance.now();
  try { (d.exitPointerLock || d.mozExitPointerLock)?.call(d); } catch { /* unsupported */ }
}

// ── overlays ────────────────────────────────────────────────────────────────────
function showMessage(titleKey, bodyHtml, { retry } = {}) {
  $('loading').hidden = true; releaseLock();
  $('msg-title').textContent = t(titleKey); $('msg-body').innerHTML = bodyHtml;
  $('msg-retry').hidden = !retry; $('msg').hidden = false; $('hud').hidden = true;
  $('msg-retry').onclick = retry || null;
  ($('msg-retry').hidden ? $('msg-back') : $('msg-retry')).focus();
}
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

async function importEngine(mock) {
  if (mock) return import('./engine-mock.js');
  try { return await import('../engine/engine.js'); }
  catch (err) {
    if (!isLocal) throw err;
    console.warn('[app] real engine unavailable in dev, falling back to the mock engine:', err?.message || err);
    return import('./engine-mock.js');
  }
}

// ── entry point ───────────────────────────────────────────────────────────────────
export async function startGame(boot) {
  if (G) return;
  const game = $('game');
  await loadCss(`${ROOT}css/game.css`);
  game.innerHTML = GAME_HTML;
  applyI18n(game);
  game.hidden = false; root.classList.add('playing'); scrollTo(0, 0);
  const g = G = { boot, game, eng: null, hud: null, akari: null, screen: null, sheetOpen: false, paused: false, raf: 0, cam: 0, cleanup: [], lastFocus: null, tipTimer: 0, lost: false };
  const on = (target, type, fn, opts) => { target.addEventListener(type, fn, opts); g.cleanup.push(() => target.removeEventListener(type, fn, opts)); };
  g.screen = makeScreen(game);
  $('msg-back').onclick = () => quit();
  $('fs-prompt').onclick = () => enterFullscreen();
  $('load-face').onerror = (e) => { e.target.hidden = true; };

  // loading tips (the timer lives only while the loading card is up: every exit path of boots() stops it)
  let tip = Math.floor(Math.random() * 3);
  const stopTips = () => { clearInterval(g.tipTimer); g.tipTimer = 0; };
  const showTip = () => { const el = $('load-tip'); if (!el || G !== g) return stopTips(); el.textContent = t(`load_tip${(tip++ % 3) + 1}`); };
  const startTips = () => { stopTips(); showTip(); if (G === g) g.tipTimer = setInterval(showTip, 3500); };
  // A failure after the game object exists must never leave it half-alive (Start would be ignored forever).
  const retry = () => boots().catch((err) => { console.warn('[app] restart failed', err); quit(); });
  const progress = (f, label) => {
    const pct = Math.round(Math.max(0, Math.min(1, f)) * 100);
    $('load-fill').style.transform = `scaleX(${pct / 100})`; $('load-pct').textContent = `${pct}%`; $('load-bar').setAttribute('aria-valuenow', pct);
    if (label) $('load-bar').setAttribute('aria-valuetext', `${pct}% ${label}`);
  };

  const boots = async () => {
    $('msg').hidden = true; $('loading').hidden = false; progress(0); startTips();
    try { await load(); } finally { stopTips(); }
  };
  const load = async () => {
    let mod;
    // Missions mode: its module loads in parallel with the engine (never on the free-drive path).
    const missionsP = boot.mission ? import('./missions.js').catch((err) => { console.warn('[app] missions.js failed', err); return null; }) : null;
    try { mod = await importEngine(boot.mock); }
    catch (err) {
      if (G !== g) return;
      console.warn('[app] engine import failed', err);
      return showMessage('err_title', `<p>${esc(t('err_engine'))}</p>`, { retry });
    }
    if (G !== g) return;
    const queued = [];
    try {
      g.eng = await mod.createEngine($('cv'), {
        assetsBase: ASSETS,
        quality: store.get(K.quality, 'high'),
        onProgress: progress,
        onEvent: (ev) => (g.akari ? onEvent(g, ev) : queued.push(ev)),
      });
      if (/[?&]debug\b/.test(location.search)) window.__eng = g.eng;   // for headless tests
    } catch (err) {
      if (G !== g) return;
      if (err?.code === 'NO_WEBGPU') {
        return showMessage('nogpu_title', `<p>${esc(t('nogpu_body'))}</p><ul><li>${esc(t('nogpu_1'))}</li><li>${esc(t('nogpu_2'))}</li><li>${esc(t('nogpu_3'))}</li></ul><p class="hint">${esc(t('nogpu_hint'))}</p>`);
      }
      console.warn('[app] engine failed to start', err);
      return showMessage('err_title', `<p>${esc(t('err_engine'))}</p><p class="hint">${esc(err?.message || '')}</p>`, { retry });
    }
    if (G !== g) { g.eng.dispose(); return; }
    g.M = missionsP ? await missionsP : null;
    if (G !== g) { g.eng.dispose(); return; }
    stopTips();
    run(g, on);
    for (const ev of queued) onEvent(g, ev);
  };
  await boots();
}

function run(g, on) {
  const { eng, game } = g;
  const hud = g.hud = new Hud(eng, ASSETS);
  const akari = g.akari = new Akari({ eng, hud, onNeedText: () => toggleSay(true, false), onStatus: () => g.syncSay?.() });
  akari.onCommand = (cmd, arg, source, res) => g.mission?.onCommand(cmd, arg, source, res);
  $('hud').hidden = false;
  // Effective graphics quality: the stored choice, or what the engine picked / dropped to while on "auto".
  g.syncQuality = () => {
    const q = store.get(K.quality, 'high'); let eff = q;
    if (q === 'auto') { try { eff = eng.getState().quality || g.autoQuality || 'auto'; } catch { eff = g.autoQuality || 'auto'; } }
    game.classList.toggle('noblur', eff === 'low'); // no backdrop blur on low quality
    for (const r of game.querySelectorAll('input[name=quality]')) r.checked = r.value === q;
    const lab = game.querySelector('input[name=quality][value=auto] + span');
    if (lab) lab.textContent = q === 'auto' && ['low', 'medium', 'high'].includes(eff) ? `${t('q_auto')} · ${t('q_' + eff)}` : t('q_auto');
  };
  g.syncQuality();
  const savedVol = parseFloat(store.get(K.volume, ''));
  const volume = Number.isFinite(savedVol) ? Math.max(0, Math.min(1, savedVol)) : 0.6; // engine default
  try { eng.setVolume?.(volume); } catch { /* optional (mock engine has no cabin audio) */ }
  const savedTime = parseFloat(store.get(K.time, ''));
  eng.setTimeOfDay(Number.isFinite(savedTime) ? savedTime : 12);
  eng.start();
  progressDone();
  g.screen.layout(); g.screen.checkFs();

  // ── frame loop ──
  let lastNow = performance.now();
  const frame = (now) => {
    g.raf = requestAnimationFrame(frame);
    g.syncLock();
    const dt = Math.min(0.1, Math.max(0, (now - lastNow) / 1000)); lastNow = now;
    if (g.paused) return;
    const st = eng.getState();
    g.state = st;
    hud.update(st, now);
    akari.tick(now, st);
    g.mission?.tick(st, dt);
  };
  g.raf = requestAnimationFrame(frame);

  // Free drive: load the leaderboard client now, so that pagehide can post the best without waiting for an import.
  if (!g.boot.mission) import('./scores.js').then((m) => { g.scoresMod = m; }).catch(() => {});

  // ── missions ──
  if (g.M && g.boot.mission) startMission(g, g.boot.mission, { brief: true });
  $('s-mretry').hidden = !g.mission;
  $('s-mretry').onclick = () => { if (!g.mission) return; closeSheet(); missionRetry(g, g.mission.m.id); };

  // ── voice ──
  if (akari.voiceEnabled) akari.enableVoice(); else { akari.renderStatus(); }
  setTimeout(() => { if (G === g) akari.greetOffline(); }, 4500);
  $('mic-btn').onclick = () => akari.toggleMic();
  on(window, 'online', () => { if (akari.voiceEnabled && akari.liveState === 'error') akari.toggleMic(); });
  on(window, 'offline', () => akari.warn('voice_offline'));

  // ── hold controls: grab the wheel / handbrake ──
  const held = { steer: 0, brake: false };
  const setSteer = (v) => {
    if (held.steer === v) return;
    if (v && !held.steer) akari.narrate({ type: 'override_steer' });
    held.steer = v; eng.setOverride({ steer: v || null });
  };
  const setBrake = (v) => {
    if (held.brake === v) return;
    if (v) akari.narrate({ type: 'override_brake' });
    held.brake = v; eng.setOverride({ brake: v ? 1 : 0 });
  };
  // ── text input ──
  // Desktop: T / Enter opens it (and it stays open once voice is off or failed). Touch has no keyboard shortcut and no
  // on-screen command buttons, so there the box shows by itself whenever she cannot hear the player (mic off, muted,
  // denied, connecting, error), and a tap on a caption opens it too.
  let sayPinned = false;
  const sayIn = $('say-in');
  /** `release`: on touch, let go of a box the player opened by hand once they are done with it and she can hear. */
  function syncSay({ release = false } = {}) {
    if (G !== g) return;
    if (release && coarse() && akari.micState === 'listening' && d.activeElement !== sayIn && !sayIn.value) sayPinned = false;
    const show = sayPinned || (coarse() && akari.micState !== 'listening') || d.activeElement === sayIn || !!sayIn.value;
    $('say').hidden = !show;
  }
  g.syncSay = () => syncSay({ release: true });
  function toggleSay(open, focus = true) {
    sayPinned = open; syncSay();
    if (open && focus) { releaseLock(); sayIn.focus(); }
  }
  g.toggleSay = toggleSay;
  $('say').addEventListener('submit', (e) => {
    e.preventDefault();
    const v = sayIn.value; sayIn.value = '';
    akari.say(v);
  });
  // Touch: a box that was opened by a caption tap goes away again once the player is done with it and she can hear.
  sayIn.addEventListener('blur', () => setTimeout(() => syncSay({ release: true }), 0));
  $('caps').addEventListener('click', (e) => { if (e.target.closest('.cap')) toggleSay(true); });
  if (!akari.voiceEnabled) toggleSay(true, false); else syncSay({ release: true });

  // ── keyboard ──
  const KEYS = {
    ArrowUp: ['start'], ArrowDown: ['stop'], ArrowLeft: ['turn_left'], ArrowRight: ['turn_right'], w: ['go_straight'], e: ['faster'], q: ['slower'],
    x: ['emergency_stop'], p: ['pull_over'], r: ['reverse', 5], u: ['u_turn'], h: ['horn'], z: ['signal', 'hazard'],
  };
  on(window, 'keydown', (e) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const k = e.key.length === 1 ? e.key.toLowerCase() : e.key, typing = /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName);
    // A control that holds keyboard focus (Tab navigation) owns the keys: Space/Enter activate it, nothing drives.
    // A button that merely kept focus after a mouse / touch click does not count, or the pad would mute the keys.
    const ae = d.activeElement;
    let onControl = typing;
    try { onControl ||= !!ae?.matches?.('button,a[href],[role=listbox],[role=option],[role=switch]') && ae.matches(':focus-visible'); } catch { /* old engine */ }
    if (g.lost) return;
    // While the mouse is locked the browser spends Esc on releasing it; never let that same press open the pause
    // sheet (a press that arrives just after the release counts too). A second Esc, or the pause button, pauses.
    if (k === 'Escape' && (g.lock?.on || performance.now() - (g.lock?.userExitAt || -1e9) < 300)) { releaseLock(); e.preventDefault(); return; }
    if (k === 'Escape') {
      if (!$('msg').hidden || g.mission?.modalOpen) return;
      if (!$('dest-sheet').hidden) closeDest();
      else if (!$('map-sheet').hidden) closeMap();
      else if (g.sheetOpen) closeSheet();
      else if (onControl) ae.blur();
      else openSheet();
      e.preventDefault(); return;
    }
    const modal = g.sheetOpen || !$('msg').hidden || !$('dest-sheet').hidden || !$('map-sheet').hidden || !$('loading').hidden || !!g.mission?.modalOpen || !!game.querySelector('[role=listbox]:not([hidden])');
    if (onControl || modal) return;
    if (k === 'a' || k === 'd') { setSteer(k === 'a' ? -1 : 1); e.preventDefault(); return; }
    // Space is the handbrake while driving, unless a control has keyboard focus or a dialog is open (handled above).
    if (k === ' ') { setBrake(true); e.preventDefault(); return; }
    if (e.repeat) return;
    if (KEYS[k]) {
      if (k.startsWith('Arrow') && e.target.closest?.('[role=listbox]')) return;
      akari.command(KEYS[k][0], KEYS[k][1], 'key');
      e.preventDefault();
    } else if (k === 'c') cycleCam();
    else if (k === 'm') akari.toggleMic();
    else if (k === 't' || k === 'Enter') { if (!e.target.closest?.('button')) { toggleSay(true); e.preventDefault(); } }
  });
  on(window, 'keyup', (e) => {
    const k = e.key.toLowerCase();
    if ((k === 'a' && held.steer < 0) || (k === 'd' && held.steer > 0)) setSteer(0);
    if (k === ' ' && held.brake) { setBrake(false); e.preventDefault(); } // only swallow the Space we used as the handbrake
  });
  on(window, 'blur', () => { setSteer(0); setBrake(false); releaseLock(); });

  // ── look around: mouse → pointer lock (FPS style); touch / pen / no Pointer Lock → drag the canvas ──
  const SENS_MIN = 0.2, SENS_MAX = 3;
  const clampSens = (v) => (Number.isFinite(v) ? Math.max(SENS_MIN, Math.min(SENS_MAX, v)) : 1);
  const finePointer = matchMedia('(pointer:fine)'), anyFine = matchMedia('(any-pointer:fine)');
  // ok: Pointer Lock usable (turns false for good after repeated failures, e.g. a sandboxed iframe) · on: locked
  const lk = g.lock = { ok: typeof HTMLCanvasElement.prototype.requestPointerLock === 'function', on: false, ever: false, fails: 0,
    pending: 0, seq: 0, viaPromise: false, warm: 0, selfAt: -1e9, userExitAt: -1e9, hint: null, sens: clampSens(parseFloat(store.get(K.mouseSens, ''))) };
  {
    const cv = $('cv'); let drag = null;
    // The engine turns 0.0035 rad per pixel: ×0.9 makes ~1000 px of mouse travel ≈ 180° at sensitivity 1.
    const BASE = 0.9, SPIKE = 400, MAX_STEP = 150, WARM_JUMP = 50;
    const lockFail = (id) => {
      if (lk.pending !== id) return;
      lk.pending = 0;
      if (!lk.ever && ++lk.fails >= 2) lk.ok = false; // never worked here: drag from now on
    };
    const requestLock = () => {
      if (lk.pending || lk.on || G !== g) return;
      const id = lk.pending = ++lk.seq, fail = () => lockFail(id);
      let p;
      try { p = cv.requestPointerLock({ unadjustedMovement: true }); } catch { try { p = cv.requestPointerLock(); } catch { return fail(); } }
      lk.viaPromise = typeof p?.then === 'function';
      // Raw (unaccelerated) movement is not available everywhere: retry with a plain request (still inside the gesture).
      if (lk.viaPromise) {
        p.catch(() => {
          if (lk.pending !== id || G !== g) return;
          let q; try { q = cv.requestPointerLock(); } catch { return fail(); }
          if (typeof q?.then === 'function') q.catch(fail); else lk.viaPromise = false;
        });
      }
      setTimeout(() => { if (lk.pending === id) lk.pending = 0; }, 2000); // no answer at all: allow a new request
    };
    on(d, 'pointerlockchange', () => {
      const was = lk.on; lk.on = lockEl() === cv;
      if (lk.on) { lk.ever = true; lk.fails = 0; lk.pending = 0; lk.warm = 3; drag = null; }
      else if (was && performance.now() - lk.selfAt > 500) lk.userExitAt = performance.now(); // Esc / browser, not us
    });
    on(d, 'pointerlockerror', () => { if (!lk.viaPromise) lockFail(lk.pending); });
    on(d, 'mousemove', (e) => {
      if (!lk.on) return;
      let mx = e.movementX || 0, my = e.movementY || 0;
      const big = Math.max(Math.abs(mx), Math.abs(my));
      // Some browsers report one huge jump right after locking (or now and then): drop it instead of spinning the view.
      if (lk.warm > 0) { lk.warm--; if (big > WARM_JUMP) return; }
      if (big > SPIKE) return;
      mx = Math.max(-MAX_STEP, Math.min(MAX_STEP, mx)); my = Math.max(-MAX_STEP, Math.min(MAX_STEP, my));
      const [dx, dy] = g.screen.toUi(mx * BASE * lk.sens, my * BASE * lk.sens);
      if (dx || dy) eng.look(dx, dy);
    });
    cv.addEventListener('pointerdown', (e) => {
      if (lk.on) return; // locked: the mouse only looks
      if (e.pointerType === 'mouse' && lk.ok) {
        if (e.button !== 0) return;
        requestLock(); // until (unless) the lock is granted, this press still drags as before
      }
      drag = { id: e.pointerId, x: e.clientX, y: e.clientY }; try { cv.setPointerCapture(e.pointerId); } catch { /* noop */ }
    });
    cv.addEventListener('pointermove', (e) => {
      if (!drag || drag.id !== e.pointerId || lk.on) return;
      const [dx, dy] = g.screen.toUi(e.clientX - drag.x, e.clientY - drag.y);
      drag.x = e.clientX; drag.y = e.clientY;
      if (dx || dy) eng.look(dx, dy);
    });
    for (const ev of ['pointerup', 'pointercancel']) cv.addEventListener(ev, () => { drag = null; });
    // Typing somewhere (say box, settings fields) needs the cursor back.
    on(d, 'focusin', (e) => { if (/^(INPUT|TEXTAREA|SELECT)$/.test(e.target?.tagName)) releaseLock(); });
  }
  /** Hint + cursor: shown while Pointer Lock is usable with a mouse, the game runs and the view is not locked. */
  g.syncLock = () => {
    const mouse = lk.ok && finePointer.matches;
    const show = mouse && !lk.on && !g.paused && !g.sheetOpen && !g.mission?.modalOpen && $('dest-sheet').hidden && $('map-sheet').hidden && $('msg').hidden && $('loading').hidden;
    if (show === lk.hint) return;
    lk.hint = show; $('lock-hint').hidden = !show; game.classList.toggle('plock', mouse);
  };

  // ── camera ──
  g.cam = 0;
  const camLabel = () => { $('s-cam-name').textContent = t('cam_' + CAMS[g.cam]); };
  function cycleCam() { g.cam = (g.cam + 1) % CAMS.length; eng.setCamera(CAMS[g.cam]); camLabel(); hud.toast(`${t('cam')}: ${t('cam_' + CAMS[g.cam])}`); }
  $('cam-btn').onclick = cycleCam; $('s-cam').onclick = cycleCam; camLabel();

  // ── pause / settings sheet ──
  const setPaused = (p) => {
    if (g.paused === p || g.lost) return;
    g.paused = p; p ? eng.pause() : eng.resume(); akari.pause(p);
    if (p) { setSteer(0); setBrake(false); saveScore(g); }
  };
  function openSheet() {
    if (g.sheetOpen) return;
    g.sheetOpen = true; g.lastFocus = d.activeElement; setPaused(true); releaseLock();
    refreshSheet(); $('sheet').hidden = false; $('hud').inert = true; g.screen.fsPrompt(false);
    $('resume').focus();
  }
  function closeSheet() {
    if (!g.sheetOpen) return;
    g.sheetOpen = false; $('sheet').hidden = true; $('hud').inert = false; setPaused(d.hidden);
    (g.lastFocus?.isConnected ? g.lastFocus : $('pause-btn')).focus?.();
  }
  $('pause-btn').onclick = openSheet; $('resume').onclick = closeSheet;
  $('sheet').addEventListener('pointerdown', (e) => { if (e.target === $('sheet')) closeSheet(); });
  $('quit').onclick = () => quit();
  $('s-fs').onclick = () => (fsElement() ? exitFullscreen() : enterFullscreen());
  trapFocus($('sheet')); trapFocus($('dest-sheet')); trapFocus($('map-sheet')); trapFocus($('msg'));

  function refreshSheet() {
    for (const r of game.querySelectorAll('input[name=theme]')) r.checked = r.value === g.boot.getTheme();
    g.syncQuality();
    $('vol').value = Math.round(volNow * 100); volOut(volNow);
    $('vvol').value = Math.round(voiceVolume() * 100); vvolOut(voiceVolume());
    $('sens-field').hidden = !(lk.ok && anyFine.matches); $('sens').value = lk.sens; sensOut(lk.sens);
    const tod = eng.getState().timeOfDay ?? 14;
    $('tod').value = tod; todOut(tod);
    $('voice-on').checked = akari.voiceEnabled;
    $('api-key').value = store.get(K.apiKey, '');
    $('key-help').textContent = t('set_key_help');
    const ml = store.get(K.micLang, '');
    $('mic-lang').value = MIC_LANGS.includes(ml) ? ml : '';
    $('driver-name').value = customDriverName(); $('driver-name').placeholder = t('akari');
    renderVoices();
    $('name-help').textContent = t('set_name_help');
    const dest = g.state?.dest?.id, p = eng.pois?.find((x) => x.id === dest);
    $('s-dest-name').textContent = dest ? pickName(p?.name) || dest : t('hud_free');
    $('attr').textContent = eng.mapInfo?.attribution || '';
    renderAccount();
  }
  const todOut = (v) => { const h = Math.floor(v) % 24, m = Math.round((v % 1) * 60); $('tod-out').textContent = `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}`; };
  $('tod').addEventListener('input', (e) => { const v = Number(e.target.value); eng.setTimeOfDay(v); todOut(v); store.set(K.time, String(v)); });
  let volNow = volume;
  const volOut = (v) => { $('vol-out').textContent = `${Math.round(v * 100)}%`; };
  $('vol').addEventListener('input', (e) => {
    volNow = Math.max(0, Math.min(1, Number(e.target.value) / 100)); volOut(volNow); store.set(K.volume, String(volNow));
    try { eng.setVolume?.(volNow); } catch { /* optional */ }
  });
  // Akari's voice (Gemini Live audio), separate from the car sound above: 0–150 %.
  const vvolOut = (v) => { $('vvol-out').textContent = `${Math.round(v * 100)}%`; };
  $('vvol').addEventListener('input', (e) => {
    const v = Math.max(0, Math.min(1.5, Number(e.target.value) / 100)); vvolOut(v); store.set(K.voiceVolume, String(v));
    try { akari.live?.setVoiceVolume?.(v); } catch { /* optional */ }
  });
  const sensOut = (v) => { $('sens-out').textContent = `${v.toFixed(1)}×`; };
  $('sens').addEventListener('input', (e) => { lk.sens = clampSens(Number(e.target.value)); sensOut(lk.sens); store.set(K.mouseSens, String(lk.sens)); });
  $('sheet').addEventListener('change', (e) => {
    const el = e.target;
    if (el.name === 'theme') g.boot.setTheme(el.value);
    else if (el.name === 'quality') { store.set(K.quality, el.value); eng.setQuality(el.value); g.syncQuality(); }
    else if (el.id === 'voice-on') { el.checked ? akari.enableVoice() : akari.disableVoice(); if (!el.checked) toggleSay(true, false); }
    else if (el.id === 'live-voice') {
      const v = LIVE_VOICES.some((x) => x.id === el.value) ? el.value : null;
      if ((v || '') !== store.get(K.liveVoice, '')) { store.set(K.liveVoice, v); akari.refreshSession(); hud.toast(t('voice_changed', { voice: v || liveVoice() }), 'good'); }
    }
    else if (el.id === 'mic-lang') {
      const v = MIC_LANGS.includes(el.value) ? el.value : '';
      if (v !== store.get(K.micLang, '')) { store.set(K.micLang, v || null); akari.refreshSession(); } // transcription language is fixed at setup
    }
  });
  // Her Live voice: female-sounding presets first (she is a woman), every verified preset selectable.
  function renderVoices() {
    const sel = $('live-voice'), cur = liveVoice();
    const opt = (v) => `<option value="${v.id}"${v.id === cur ? ' selected' : ''}>${v.id} – ${esc(t('voice_d_' + v.d))}</option>`;
    sel.innerHTML = `<optgroup label="${esc(t('voice_g_f'))}">${LIVE_VOICES.filter((v) => v.f).map(opt).join('')}</optgroup>`
      + `<optgroup label="${esc(t('voice_g_m'))}">${LIVE_VOICES.filter((v) => !v.f).map(opt).join('')}</optgroup>`;
    sel.value = cur;
  }
  // Driver name: sanitised like the names that go into the prompt; empty = the default (あかり / Akari / 明里…).
  $('name-form').addEventListener('submit', (e) => {
    e.preventDefault();
    const v = cleanName($('driver-name').value, DRIVER_NAME_MAX), changed = v !== customDriverName();
    store.set(K.driverName, v || null);
    $('driver-name').value = v; $('name-help').textContent = t('saved');
    if (!changed) return;
    applyI18n(game); hud.relabel(); akari.renderStatus(); // labels / placeholders that contain {name}
    $('name-help').textContent = t('saved');
    akari.refreshSession(); // her name is in the system prompt
  });
  $('key-form').addEventListener('submit', (e) => {
    e.preventDefault();
    store.set(K.apiKey, $('api-key').value.trim() || null);
    $('key-help').textContent = t('saved');
    akari.warned = {}; akari.refreshSession();
  });
  g.cleanup.push(g.boot.mountLangPicker($('s-lp-btn'), $('s-lp-list'), { flag: $('s-lp-flag'), cur: $('s-lp-cur') }));

  // account
  function renderAccount() {
    const p = auth.getProfile(), s = auth.getScores();
    $('s-user').textContent = p ? p.name || p.email || '' : t('guest');
    $('s-best').textContent = (s.best || 0).toLocaleString(); $('s-trips').textContent = s.trips || 0;
    $('s-signin').hidden = !!p; $('s-signout').hidden = !p; if (p) $('s-gbtn').textContent = '';
  }
  g.cleanup.push(auth.onAuthChange(renderAccount));
  $('s-signin').onclick = async () => {
    const ok = await auth.renderButton($('s-gbtn'));
    if (ok) { $('s-signin').hidden = true; auth.promptOneTap(); } else hud.toast(t('signin_blocked'), 'warn');
  };
  $('s-signout').onclick = () => auth.signOut();

  // ── destination picker ──
  function openDest() {
    const st = eng.getState(), [px, pz] = st.pos || [0, 0], cur = st.dest?.id || '';
    const items = [{ id: '', label: t('dest_free'), dist: '' }, ...(eng.pois || []).map((p) => {
      const m = Math.hypot(p.x - px, p.z - pz);
      return { id: p.id, label: pickName(p.name) || p.id, dist: m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${Math.round(m / 10) * 10} m` };
    })];
    const list = $('dest-list'); list.textContent = '';
    for (const it of items) {
      const b = d.createElement('button'); b.type = 'button'; b.className = 'dest-item'; b.dataset.id = it.id;
      b.setAttribute('aria-pressed', String(it.id === cur));
      const n = d.createElement('span'); n.textContent = it.label; const m = d.createElement('b'); m.textContent = it.dist;
      b.append(n, m); list.append(b);
    }
    g.destFocus = d.activeElement; g.destWasPaused = g.paused; releaseLock();
    $('dest-sheet').hidden = false; $('hud').inert = true; $('sheet').inert = true;
    (list.querySelector('[aria-pressed=true]') || list.firstChild).focus();
  }
  function closeDest() {
    $('dest-sheet').hidden = true; $('sheet').inert = false; $('hud').inert = g.sheetOpen;
    (g.destFocus?.isConnected ? g.destFocus : $('dest-btn')).focus?.();
    if (g.sheetOpen) refreshSheet();
  }
  $('dest-btn').onclick = openDest; $('s-dest').onclick = openDest; $('dest-close').onclick = closeDest;
  $('dest-sheet').addEventListener('pointerdown', (e) => { if (e.target === $('dest-sheet')) closeDest(); });
  $('dest-list').addEventListener('click', (e) => {
    const b = e.target.closest('.dest-item'); if (!b) return;
    const id = b.dataset.id || null;
    eng.setDestination(id);
    g.state = eng.getState(); hud.update(g.state, performance.now());
    hud.toast(id ? t('dest_set', { name: b.firstChild.textContent }) : t('hud_free'), 'good');
    akari.narrate({ type: 'destination', poiId: id });
    closeDest();
  });

  // ── city map (tap the minimap) ──
  let mapView = null;
  function pickDest(id) {
    eng.setDestination(id);
    g.state = eng.getState(); hud.update(g.state, performance.now());
    const p = id && eng.pois?.find((x) => x.id === id);
    hud.toast(id ? t('dest_set', { name: pickName(p?.name) || id }) : t('hud_free'), 'good');
    akari.narrate({ type: 'destination', poiId: id });
  }
  function openMap() {
    if (g.boot.mission) return;  // missions set their own destinations
    g.mapFocus = d.activeElement; releaseLock();
    $('map-sheet').hidden = false; $('hud').inert = true; $('sheet').inert = true;
    mapView ||= new MapView({ canvas: $('map-cv'), eng, assetsBase: ASSETS, getState: () => g.state || eng.getState(),
      onPick: (id) => { pickDest(id); closeMap(); } });
    mapView.show();
    $('map-close').focus();
  }
  function closeMap() {
    if ($('map-sheet').hidden) return;
    mapView?.hide();
    $('map-sheet').hidden = true; $('sheet').inert = false; $('hud').inert = g.sheetOpen;
    (g.mapFocus?.isConnected ? g.mapFocus : $('mm-wrap')).focus?.();
  }
  $('mm-wrap').onclick = openMap; $('map-close').onclick = closeMap;
  $('map-in').onclick = () => mapView?.zoomBy(1.6); $('map-out').onclick = () => mapView?.zoomBy(1 / 1.6); $('map-me').onclick = () => mapView?.recenter();
  $('map-sheet').addEventListener('pointerdown', (e) => { if (e.target === $('map-sheet')) closeMap(); });

  // ── lifecycle ──
  on(d, 'visibilitychange', () => {
    if (d.hidden) { setPaused(true); releaseLock(); } else { if (!g.sheetOpen) setPaused(false); g.screen.acquireWake(); }
    akari.setHidden(d.hidden); // a long stay in the background releases the Live socket; it resumes on return
  });
  on(window, 'pagehide', () => { saveScore(g); submitFree(g, { keepalive: true }); });
  // Mobile browsers often kill a hidden tab without a pagehide: post the free-drive best while it is still alive.
  on(d, 'visibilitychange', () => { if (d.visibilityState === 'hidden') submitFree(g, { keepalive: true }); });
  // Resume a suspended AudioContext on the next gesture (autoplay policies).
  on(window, 'pointerdown', () => akari.live?.ensureAudio(), { passive: true });
  g.cleanup.push(onLangChange(() => { hud.relabel(); camLabel(); g.syncQuality(); akari.renderStatus(); akari.refreshSession(); if (g.sheetOpen) refreshSheet(); }));
  on(d, 'kd:theme', () => { if (!$('s-gbtn').hidden && $('s-gbtn').childElementCount) auth.renderButton($('s-gbtn')); });
  $('cv').setAttribute('aria-label', t('title'));
}

function progressDone() { $('loading').hidden = true; }

function trapFocus(box) {
  box.addEventListener('keydown', (e) => {
    if (e.key !== 'Tab') return;
    const f = [...box.querySelectorAll('button,input,select,[tabindex="0"],a[href]')].filter((el) => !el.disabled && el.offsetParent !== null && !el.closest('[hidden]'));
    if (!f.length) return;
    const first = f[0], last = f[f.length - 1];
    if (e.shiftKey && d.activeElement === first) { last.focus(); e.preventDefault(); }
    else if (!e.shiftKey && d.activeElement === last) { first.focus(); e.preventDefault(); }
  });
}

// ── engine events → HUD toasts, score keeping, Akari ───────────────────────────────
const REASONS = new Set(['smooth_stop', 'signal', 'clean_turn', 'arrived', 'collision', 'red_light_run', 'speeding', 'near_miss', 'wrong_way', 'safe_driving', 'stop_at_red', 'grabbed_wheel']);
function onEvent(g, ev) {
  const { hud, eng } = g;
  if (G !== g || g.lost) return;
  switch (ev.type) {
    case 'gpu_lost': gpuLost(g); return;
    case 'quality': g.autoQuality = ev.quality; g.syncQuality?.(); return; // the engine changed quality by itself ("auto")
    case 'collision': hud.toast(t(ev.with === 'person' ? 'ev_collision_person' : ev.with === 'car' ? 'ev_collision_car' : 'ev_collision'), 'bad'); navigator.vibrate?.(ev.severity > 0.5 ? [80, 40, 120] : 60); break;
    case 'near_miss': hud.toast(t('ev_near_miss'), 'warn'); break;
    case 'red_light_ahead': hud.toast(t('ev_red_ahead'), 'warn'); break;
    case 'red_light_run': hud.toast(t('ev_red_run'), 'bad'); break;
    case 'speeding': hud.toast(t('ev_speeding', { speed: Math.round(ev.speedKmh), limit: ev.limitKmh }), 'warn'); break;
    case 'wrong_way': hud.toast(t('ev_wrong_way'), 'bad'); break;
    case 'stalled': hud.toast(t('ev_stalled')); break;
    case 'need_direction': hud.toast(t('ev_need_dir'), 'warn'); break;
    case 'arrived': {
      const p = eng.pois?.find((x) => x.id === ev.poiId);
      hud.toast(t('ev_arrived', { name: pickName(p?.name) || ev.poiId }), 'good');
      const total = eng.getState().score;
      if (auth.recordScore(total, { arrivedAt: ev.poiId }) && total > 0) hud.toast(t('ev_newbest', { n: Math.round(total).toLocaleString() }), 'good');
      break;
    }
    case 'score': {
      if (!ev.delta) break;
      const key = String(ev.reason || '').toLowerCase().replace(/[^a-z0-9]+/g, '_');
      const reason = REASONS.has(key) ? t('r_' + key) : String(ev.reason || '').replace(/_/g, ' ');
      if (Math.abs(ev.delta) >= 10) hud.toast(`${ev.delta > 0 ? '+' : '−'}${Math.abs(Math.round(ev.delta))} ${reason}`.trim(), ev.delta > 0 ? 'good' : 'bad');
      break;
    }
    default: break;
  }
  g.akari.onEngineEvent(ev);
  g.mission?.onEvent(ev);
}

/** The WebGPU device is gone (driver reset, GPU process crash…): stop everything and offer a clean restart. */
function gpuLost(g) {
  g.lost = true;
  saveScore(g);
  cancelAnimationFrame(g.raf); g.paused = true;
  try { g.akari?.dispose(); } catch { /* noop */ }
  try { g.eng?.dispose(); } catch { /* noop */ }
  for (const id of ['sheet', 'dest-sheet', 'map-sheet', 'fs-prompt']) { const el = $(id); if (el) { el.hidden = true; el.inert = false; } }
  g.sheetOpen = false;
  const boot = g.boot;
  showMessage('err_title', `<p>${esc(t('err_gpu_lost'))}</p>`, {
    retry: () => { quit({ restart: true }); startGame(boot).catch((err) => { console.warn('[app] restart failed', err); quit(); }); },
  });
}

function saveScore(g) {
  try { const s = g.eng?.getState().score; if (s > 0) auth.recordScore(s); } catch { /* engine gone */ }
}

/** Free drive → the "free" online board (fire-and-forget; only a new device best, only with a name).
 *  `keepalive` (pagehide / tab hidden): the module is already loaded (see run()), so the request starts synchronously. */
function submitFree(g, { keepalive = false } = {}) {
  if (g.boot.mission || g.lost) return;
  let s = 0; try { s = g.eng?.getState().score || 0; } catch { return; }
  if (s <= 0) return;
  if (g.scoresMod) { g.scoresMod.submitFreeBest(s, { keepalive }).catch(() => {}); return; }
  import('./scores.js').then((m) => m.submitFreeBest(s, { keepalive })).catch(() => {});
}

// ── missions ────────────────────────────────────────────────────────────────────
function startMission(g, id, { brief = true } = {}) {
  g.mission?.dispose();
  g.boot = { ...g.boot, mission: id };
  const app = {
    get eng() { return g.eng; }, get hud() { return g.hud; }, get akari() { return g.akari; }, get state() { return g.state; },
    game: g.game, offlineLine,
    retry: (mid) => missionRetry(g, mid),
    toMenu: (mid) => { const boot = g.boot; quit(); import('./missions.js').then((m) => m.openMenu({ play: (x) => boot.play?.(x), focusId: mid })); },
    toTitle: () => quit(),
  };
  const run = g.mission = new g.M.MissionRun(app, id);
  if (brief) run.begin(); else { run.begin(); run.restart(); }
}

/** Retry (same id: straight back to the start) or next mission (briefing first). Without an in-place respawn the game reloads. */
function missionRetry(g, id) {
  if (G !== g || !g.M) return;
  if (!g.M.canRespawn(g.eng)) {
    const boot = { ...g.boot, mission: id };
    quit({ restart: true });
    startGame(boot).catch((err) => { console.warn('[app] restart failed', err); quit(); });
    return;
  }
  if (g.mission && g.mission.m.id === id) g.mission.restart();
  else startMission(g, id, { brief: true });
  $('s-mretry').hidden = false;
}

export function quit({ restart = false } = {}) {
  const g = G; if (!g) return;
  if (!g.lost) { saveScore(g); submitFree(g); }
  try { g.mission?.dispose(); } catch { /* noop */ }
  releaseLock();
  G = null;
  clearInterval(g.tipTimer);
  cancelAnimationFrame(g.raf);
  for (const fn of g.cleanup) try { fn(); } catch { /* noop */ }
  try { g.akari?.dispose(); } catch { /* noop */ }
  try { g.eng?.dispose(); } catch { /* noop */ }
  try { g.screen?.dispose(); } catch { /* noop */ }
  g.game.hidden = true; g.game.textContent = '';
  if (restart) return; // startGame() follows immediately: stay fullscreen / landscape
  root.classList.remove('playing');
  try { screen.orientation?.unlock?.(); } catch { /* noop */ }
  exitFullscreen();
  d.dispatchEvent(new CustomEvent('kd:title'));
  $('start')?.focus();
}
