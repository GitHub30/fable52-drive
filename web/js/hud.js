// In-game HUD: markup + rendering (speedometer, indicators, minimap, toasts, captions).
import { t, pickName, driverName } from './i18n.js';
import { ROOT, MIC_LANGS, DRIVER_NAME_MAX } from './config.js';

const P = (d, extra = '') => `<svg width="24" height="24" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" ${extra}>${d}</svg>`;
export const ICON = {
  left: P('<path d="M15 20v-8a3 3 0 0 0-3-3H5m0 0 4-4M5 9l4 4"/>'),
  right: P('<path d="M9 20v-8a3 3 0 0 1 3-3h7m0 0-4-4m4 4-4 4"/>'),
  straight: P('<path d="M12 20V5m0 0-5 5m5-5 5 5"/>'),
  uturn: P('<path d="M7 20V9.500a4.500 4.500 0 0 1 9 0V17m0 0-3.500-3.500M16 17l3.500-3.500"/>'),
  go: P('<path d="M8 5.500v13l11-6.500z" fill="currentColor"/>'),
  stop: P('<rect x="6.500" y="6.500" width="11" height="11" rx="2" fill="currentColor"/>'),
  faster: P('<path d="m5 17 6-5-6-5m8 10 6-5-6-5"/>'),
  slower: P('<path d="m19 17-6-5 6-5m-8 10-6-5 6-5"/>'),
  pullover: P('<path d="M5 4v16M19 4c0 8-7 6-7 14m0 0-3-3m3 3 3-3"/>'),
  reverse: P('<path d="M12 4v15m0 0-5-5m5 5 5-5"/>'),
  horn: P('<path d="M4 10v4h3l5 4V6l-5 4zM16 9.500a4 4 0 0 1 0 5M18.500 7a7.500 7.500 0 0 1 0 10"/>'),
  hazard: P('<path d="M12 4 3 19.500h18zM12 9.500 7.800 16.700h8.400z"/>'),
  wheel: P('<circle cx="12" cy="12" r="8.500"/><circle cx="12" cy="12" r="2"/><path d="M12 14v6.500M3.700 11h6m4.600 0h6"/>'),
  chevL: P('<path d="m14 6-6 6 6 6"/>'),
  chevR: P('<path d="m10 6 6 6-6 6"/>'),
  brake: P('<circle cx="12" cy="12" r="6"/><path d="M12 9v3.500M12 15.200v.1M4.500 6a9 9 0 0 0 0 12m15-12a9 9 0 0 1 0 12"/>'),
  cam: P('<path d="M4 8h3l1.500-2.500h7L17 8h3v11H4z"/><circle cx="12" cy="13" r="3.200"/>'),
  pause: P('<path d="M9 6v12m6-12v12"/>'),
  fs: P('<path d="M4 9V4h5m6 0h5v5m0 6v5h-5m-6 0H4v-5"/>'),
  mic: P('<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.500 11.500a6.500 6.500 0 0 0 13 0M12 18v3"/>'),
  micOff: P('<path d="M9 9V6a3 3 0 0 1 5.800-1M15 11v.500a3 3 0 0 1-4.300 2.700M5.500 11.500a6.500 6.500 0 0 0 10.300 5.300m2.400-2.800a6.500 6.500 0 0 0 .300-2.500M12 18v3M4 4l16 16"/>'),
  key: P('<rect x="3" y="6.500" width="18" height="11" rx="2.500"/><path d="M7 10.500h.1m3.200 0h.1m3.200 0h.1m3.200 0h.1M8 14h8"/>'),
  pin: P('<path d="M12 21s6.500-5.800 6.500-11a6.500 6.500 0 0 0-13 0C5.500 15.200 12 21 12 21z"/><circle cx="12" cy="10" r="2.300"/>'),
  send: P('<path d="M4 12 20 4l-5 16-3.500-6.500z"/>'),
  pad: P('<rect x="4" y="4" width="6.500" height="6.500" rx="1.500"/><rect x="13.500" y="4" width="6.500" height="6.500" rx="1.500"/><rect x="4" y="13.500" width="6.500" height="6.500" rx="1.500"/><rect x="13.500" y="13.500" width="6.500" height="6.500" rx="1.500"/>'),
  x: P('<path d="M6 6l12 12M18 6 6 18"/>'),
};

/** Quick command pad: [command, arg, i18n key, icon, key hint, css class] */
export const PAD = [
  ['turn_left', undefined, 'c_left', 'left', '←', ''],
  ['go_straight', undefined, 'c_straight', 'straight', 'W', ''],
  ['turn_right', undefined, 'c_right', 'right', '→', ''],
  ['u_turn', undefined, 'c_uturn', 'uturn', 'U', ''],
  ['start', undefined, 'c_start', 'go', '↑', 'go'],
  ['stop', undefined, 'c_stop', 'stop', '↓', 'stop'],
  ['slower', undefined, 'c_slower', 'slower', 'Q', ''],
  ['faster', undefined, 'c_faster', 'faster', 'E', ''],
  ['pull_over', undefined, 'c_pullover', 'pullover', 'P', ''],
  ['reverse', 5, 'c_reverse', 'reverse', 'R', ''],
  ['horn', undefined, 'c_horn', 'horn', 'H', ''],
  ['signal', 'hazard', 'c_hazard', 'hazard', 'Z', ''],
];

/** Microphone language choices, named in their own language (Settings). */
const MIC_LANG_NAMES = { 'ja-JP': '日本語 (ja-JP)', 'en-US': 'English (en-US)', 'zh-CN': '中文 (zh-CN)', 'ko-KR': '한국어 (ko-KR)', 'vi-VN': 'Tiếng Việt (vi-VN)' };

const ARC = 'M42.020 157.980A82 82 0 1 1 157.980 157.980';
const ticks = [0, 20, 40, 60, 80, 100].map((v) => `<path d="M171 100h9" transform="rotate(${135 + 2.7 * v} 100 100)"/>`).join('');

export const GAME_HTML = `
<canvas class="cv" id="cv" tabindex="-1"></canvas>
<div class="hud" id="hud">
  <div class="tl">
    <div class="mm" id="mm-wrap"><canvas id="mm" width="132" height="132" role="img" data-i18n-aria="hud_minimap"></canvas></div>
    <div class="tl-col">
      <div class="glass street" id="street" aria-live="off"></div>
      <button type="button" class="glass dest" id="dest-btn" data-i18n-aria="hud_dest_pick">${ICON.pin}<span id="dest-name"></span><b id="dest-dist"></b></button>
    </div>
  </div>
  <div class="tc">
    <div class="glass lightbox" id="lightbox" role="img" data-light="none"><span class="lamp r"></span><span class="lamp y"></span><span class="lamp g"></span><b id="light-dist"></b></div>
    <div class="glass turnbox" id="turnbox" role="img" hidden><span id="turn-ico"></span><b id="turn-dist"></b></div>
  </div>
  <div class="tr">
    <div class="glass score"><span data-i18n="hud_score"></span><b id="score">0</b></div>
    <button type="button" class="glass hbtn" id="cam-btn" data-i18n-aria="cam" data-i18n-title="cam">${ICON.cam}</button>
    <button type="button" class="glass hbtn" id="pause-btn" data-i18n-aria="pause" data-i18n-title="pause" aria-haspopup="dialog">${ICON.pause}</button>
  </div>
  <div class="toasts">
    <div class="toast glass warn hint" id="hint" role="status" aria-live="polite" hidden></div>
    <div class="toast-list" id="toasts" role="status" aria-live="polite"></div>
  </div>
  <div class="bl">
    <div class="speedo" id="speedo">
      <svg viewBox="0 0 200 200" aria-hidden="true">
        <defs><linearGradient id="sp-g" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stop-color="#19c37d"/><stop offset=".6" stop-color="#f5b915"/><stop offset="1" stop-color="#ef3340"/></linearGradient></defs>
        <circle cx="100" cy="100" r="97" class="sp-bg"/>
        <path d="${ARC}" class="sp-track" pathLength="100"/>
        <path d="${ARC}" class="sp-val" id="sp-val" pathLength="100" stroke-dasharray="0 100"/>
        <g class="sp-ticks">${ticks}</g>
        <path d="M168 100h14" class="sp-limit" id="sp-limit" transform="rotate(243 100 100)"/>
        <text x="100" y="112" class="sp-num" id="sp-num">0</text>
        <text x="100" y="134" class="sp-unit">km/h</text>
        <path d="M66 163l-10 8 10 8z" class="sp-sig" id="sig-l"/>
        <path d="M134 163l10 8-10 8z" class="sp-sig" id="sig-r"/>
        <rect x="86" y="157" width="28" height="28" rx="8" class="sp-gearbg"/>
        <text x="100" y="178" class="sp-gear" id="sp-gear">P</text>
      </svg>
      <div class="limit" id="limit" role="img"><b id="limit-n">40</b></div>
      <span class="vh" id="speed-sr"></span>
    </div>
    <div class="mic">
      <button type="button" class="micb" id="mic-btn" aria-pressed="false" data-state="off" data-i18n-title="mic_btn"><span class="mic-ring" id="mic-ring"></span><span class="i-on">${ICON.mic}</span><span class="i-off">${ICON.micOff}</span></button>
      <span class="glass mic-state" id="mic-state"></span>
    </div>
  </div>
  <div class="bc">
    <p class="lockhint" id="lock-hint" hidden><span data-i18n="lock_hint"></span></p>
    <div class="caps" id="caps">
      <p class="cap you" id="cap-you" hidden><b data-i18n="you"></b><span></span></p>
      <p class="cap akari" id="cap-akari" hidden><b id="cap-name"></b><span></span></p>
    </div>
    <form class="glass sayf" id="say" autocomplete="off" hidden>
      <label class="vh" for="say-in" data-i18n="say_label"></label>
      <input id="say-in" type="text" enterkeyhint="send" maxlength="200" data-i18n-ph="say_ph">
      <button type="submit" class="hbtn" data-i18n-aria="send">${ICON.send}</button>
    </form>
    <span class="vh" id="cap-sr" role="log" aria-live="polite"></span>
  </div>
  <div class="br">
    <div class="pad" id="pad" role="group" data-i18n-aria="pad">
      <div class="grab" role="group" data-i18n-aria="wheel">
        <button type="button" class="glass pbtn hold" id="wheel-l" data-i18n-aria="wheel_l" data-i18n-title="wheel_l">${ICON.chevL}${ICON.wheel}<kbd>A</kbd></button>
        <button type="button" class="glass pbtn hold brake" id="hbrake" data-i18n-aria="handbrake" data-i18n-title="handbrake">${ICON.brake}<span data-i18n="handbrake_s"></span><kbd>Space</kbd></button>
        <button type="button" class="glass pbtn hold" id="wheel-r" data-i18n-aria="wheel_r" data-i18n-title="wheel_r">${ICON.wheel}${ICON.chevR}<kbd>D</kbd></button>
      </div>
      <div class="cmds">
        ${PAD.map(([cmd, arg, key, icon, kbd, cls]) => `<button type="button" class="glass pbtn ${cls}" data-cmd="${cmd}"${arg !== undefined ? ` data-arg="${arg}"` : ''}>${ICON[icon]}<span data-i18n="${key}"></span><kbd>${kbd}</kbd></button>`).join('')}
      </div>
    </div>
    <div class="br-row">
      <button type="button" class="glass hbtn" id="say-toggle" aria-expanded="false" aria-controls="say" data-i18n-aria="say_label" data-i18n-title="say_label">${ICON.key}</button>
      <button type="button" class="glass hbtn" id="pad-toggle" aria-expanded="true" aria-controls="pad" data-i18n-aria="pad_toggle" data-i18n-title="pad_toggle">${ICON.pad}</button>
    </div>
  </div>
</div>
<button type="button" class="glass fsp" id="fs-prompt" hidden>${ICON.fs}<span data-i18n="fs_prompt"></span></button>

<div class="overlay" id="loading" role="dialog" aria-modal="true" aria-labelledby="load-label">
  <div class="load-card">
    <img class="load-face" src="${ROOT}assets/ui/akari-portrait.webp" width="96" height="96" alt="" id="load-face">
    <p class="load-label" id="load-label"><span data-i18n="load_engine"></span> <b id="load-pct">0%</b></p>
    <div class="bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="0" id="load-bar" aria-labelledby="load-label"><i id="load-fill"></i></div>
    <p class="load-tip" id="load-tip"></p>
  </div>
</div>

<div class="overlay" id="msg" role="alertdialog" aria-modal="true" aria-labelledby="msg-title" aria-describedby="msg-body" hidden>
  <div class="glass card">
    <h2 id="msg-title"></h2>
    <div id="msg-body"></div>
    <div class="row"><button type="button" class="btn primary" id="msg-retry" data-i18n="retry"></button><button type="button" class="btn" id="msg-back" data-i18n="back_title"></button></div>
  </div>
</div>

<div class="overlay sheet" id="sheet" role="dialog" aria-modal="true" aria-labelledby="sheet-title" hidden>
  <div class="glass card wide">
    <div class="sheet-head"><h2 id="sheet-title" data-i18n="pause_title"></h2><button type="button" class="btn primary" id="resume" data-i18n="resume"></button></div>
    <div class="grid">
      <div class="field"><span class="lab" id="s-lang-lab" data-i18n="set_lang"></span>
        <div class="lp" id="s-lp">
          <button type="button" class="chip" id="s-lp-btn" aria-haspopup="listbox" aria-expanded="false" aria-controls="s-lp-list" aria-labelledby="s-lang-lab s-lp-cur"><svg class="flag" id="s-lp-flag" aria-hidden="true"><use href="#f-ja"/></svg><span id="s-lp-cur"></span>${ICON.chevR}</button>
          <ul class="lp-list" id="s-lp-list" role="listbox" tabindex="-1" aria-labelledby="s-lang-lab" hidden>
            ${[['ja', 'ja', '日本語'], ['en', 'en', 'English'], ['zh', 'zh-Hans', '中文'], ['ko', 'ko', '한국어'], ['vi', 'vi', 'Tiếng Việt']].map(([l, hl, n]) => `<li role="option" id="s-lp-${l}" data-lang="${l}" lang="${hl}" aria-selected="false"><svg class="flag" aria-hidden="true"><use href="#f-${l}"/></svg>${n}</li>`).join('')}
          </ul>
        </div>
      </div>
      <fieldset class="field seg"><legend class="lab" data-i18n="set_theme"></legend>
        <label><input type="radio" name="theme" value="light"><span data-i18n="theme_light"></span></label>
        <label><input type="radio" name="theme" value="dark"><span data-i18n="theme_dark"></span></label>
      </fieldset>
      <fieldset class="field seg"><legend class="lab" data-i18n="set_quality"></legend>
        ${['auto', 'low', 'medium', 'high'].map((q) => `<label><input type="radio" name="quality" value="${q}"><span data-i18n="q_${q}"></span></label>`).join('')}
      </fieldset>
      <div class="field"><label class="lab" for="tod"><span data-i18n="set_time"></span> <output id="tod-out" for="tod"></output></label>
        <input type="range" id="tod" min="0" max="24" step="0.5" value="14">
      </div>
      <div class="field"><label class="lab" for="vol"><span data-i18n="set_volume"></span> <output id="vol-out" for="vol"></output></label>
        <input type="range" id="vol" min="0" max="100" step="5" value="60">
      </div>
      <div class="field" id="sens-field" hidden><label class="lab" for="sens"><span data-i18n="set_mouse_sens"></span> <output id="sens-out" for="sens"></output></label>
        <input type="range" id="sens" min="0.2" max="3" step="0.1" value="1">
      </div>
      <div class="field"><span class="lab" data-i18n="hud_dest"></span>
        <button type="button" class="chip" id="s-dest">${ICON.pin}<span id="s-dest-name"></span></button>
      </div>
      <div class="field"><span class="lab" data-i18n="cam"></span>
        <button type="button" class="chip" id="s-cam">${ICON.cam}<span id="s-cam-name"></span></button>
      </div>
      <label class="field switch full"><input type="checkbox" role="switch" id="voice-on"><span class="knob" aria-hidden="true"></span><span><b data-i18n="set_voice"></b><small data-i18n="set_voice_d"></small></span></label>
      <div class="field"><label class="lab" for="mic-lang" data-i18n="set_mic_lang"></label>
        <select id="mic-lang"><option value="" data-i18n="mic_lang_auto"></option>${MIC_LANGS.map((c) => `<option value="${c}" lang="${c.slice(0, 2) === 'zh' ? 'zh-Hans' : c.slice(0, 2)}">${MIC_LANG_NAMES[c]}</option>`).join('')}</select>
        <small data-i18n="set_mic_lang_help"></small>
      </div>
      <div class="field"><label class="lab" for="live-voice" data-i18n="set_live_voice"></label>
        <select id="live-voice"></select>
        <small data-i18n="set_live_voice_help"></small>
      </div>
      <form class="field" id="name-form" autocomplete="off"><label class="lab" for="driver-name" data-i18n="set_name"></label>
        <div class="row"><input type="text" id="driver-name" maxlength="${DRIVER_NAME_MAX}" spellcheck="false" autocomplete="off" enterkeyhint="done"><button type="submit" class="btn" data-i18n="save"></button></div>
        <small id="name-help" data-i18n="set_name_help"></small>
      </form>
      <form class="field full" id="key-form" autocomplete="off"><label class="lab" for="api-key" data-i18n="set_key"></label>
        <div class="row"><input type="password" id="api-key" spellcheck="false" autocapitalize="off" autocomplete="off" data-i18n-ph="set_key_ph"><button type="submit" class="btn" data-i18n="save"></button></div>
        <small id="key-help" data-i18n="set_key_help"></small>
      </form>
      <div class="field full acct"><span class="lab" data-i18n="set_account"></span>
        <div class="row"><span id="s-user"></span><span class="stat"><span data-i18n="set_best"></span> <b id="s-best">0</b></span><span class="stat"><span data-i18n="set_trips"></span> <b id="s-trips">0</b></span></div>
        <div class="row"><div class="gbtn" id="s-gbtn"></div><button type="button" class="btn" id="s-signin" data-i18n="signin"></button><button type="button" class="btn" id="s-signout" data-i18n="signout" hidden></button></div>
      </div>
      <div class="field full keys"><span class="lab" data-i18n="shortcuts_h"></span>
        <p data-i18n="sc_drive"></p><p data-i18n="sc_speed"></p><p data-i18n="sc_grab"></p><p data-i18n="sc_misc"></p>
      </div>
    </div>
    <div class="row end"><button type="button" class="btn" id="s-mretry" data-i18n="m_retry" hidden></button><button type="button" class="btn" id="s-fs">${ICON.fs}<span data-i18n="fs_enter"></span></button><button type="button" class="btn danger" id="quit" data-i18n="quit"></button></div>
    <p class="attr" id="attr"></p>
  </div>
</div>

<div class="overlay sheet" id="dest-sheet" role="dialog" aria-modal="true" aria-labelledby="dest-title" hidden>
  <div class="glass card">
    <div class="sheet-head"><h2 id="dest-title" data-i18n="dest_title"></h2><button type="button" class="hbtn glass" id="dest-close" data-i18n-aria="close">${ICON.x}</button></div>
    <div class="dest-list" id="dest-list"></div>
  </div>
</div>`;

const $ = (id) => document.getElementById(id);

export class Hud {
  constructor(eng, assetsBase) {
    this.eng = eng;
    this.el = Object.fromEntries(['score', 'street', 'dest-name', 'dest-dist', 'lightbox', 'light-dist', 'turnbox', 'turn-ico', 'turn-dist', 'sp-val', 'sp-num',
      'sp-limit', 'sp-gear', 'sig-l', 'sig-r', 'limit', 'limit-n', 'speedo', 'mm', 'toasts', 'cap-you', 'cap-akari', 'cap-sr', 'speed-sr', 'mic-btn', 'mic-state', 'mic-ring', 'hint'].map((k) => [k, $(k)]));
    this.prev = {};
    this.capTimers = {};
    this.mmImg = null;
    const mi = eng.mapInfo?.minimap;
    if (mi?.image) this.mmImg = mi.image;
    else if (mi?.file) {
      const img = new Image(); img.decoding = 'async';
      img.onload = () => { this.mmImg = img; };
      img.src = `${assetsBase}map/${mi.file}`;
    }
    this.mmCtx = this.el.mm.getContext('2d');
    this.srAt = 0;
    this.relabel();
  }

  set(key, value, fn) { if (this.prev[key] !== value) { this.prev[key] = value; fn(value); } }

  /** Called every animation frame with eng.getState(). */
  update(st, now) {
    const e = this.el;
    const speed = Math.max(0, Math.round(st.speedKmh));
    this.set('speed', speed, (v) => { e['sp-num'].textContent = v; e['sp-val'].setAttribute('stroke-dasharray', `${Math.min(100, v)} 100`); });
    this.set('limit', st.limitKmh, (v) => {
      e['limit-n'].textContent = v || '–'; e.limit.setAttribute('aria-label', `${t('hud_limit')} ${v} km/h`);
      e['sp-limit'].setAttribute('transform', `rotate(${135 + 2.7 * Math.min(100, v || 0)} 100 100)`);
    });
    this.set('over', st.limitKmh > 0 && speed > st.limitKmh + 2, (v) => e.speedo.classList.toggle('over', v));
    this.set('gear', st.gear, (v) => { e['sp-gear'].textContent = v; });
    this.set('signal', st.signal, (v) => {
      e['sig-l'].classList.toggle('on', v === 'left' || v === 'hazard'); e['sig-r'].classList.toggle('on', v === 'right' || v === 'hazard');
      document.querySelector('#pad [data-cmd=signal]')?.setAttribute('aria-pressed', String(v === 'hazard'));
    });
    this.set('street', pickName(st.street) || t('hud_unnamed'), (v) => { e.street.textContent = v; });
    this.set('score', Math.round(st.score || 0), (v) => { e.score.textContent = v.toLocaleString(); });
    const light = st.light || 'none';
    this.set('light', light, (v) => { e.lightbox.dataset.light = v; });
    const ld = light === 'none' ? '' : `${Math.round(st.lightDistance / 5) * 5} m`;
    this.set('ld', ld, (v) => { e['light-dist'].textContent = v; e.lightbox.setAttribute('aria-label', `${t('light_' + light)} ${v}`); });
    const turn = st.nextTurn || null;
    this.set('turn', turn, (v) => {
      e.turnbox.hidden = !v;
      if (v) { e['turn-ico'].innerHTML = ICON[v === 'u_turn' ? 'uturn' : v] || ICON.straight; }
    });
    if (turn) this.set('td', `${turn} ${Math.round((st.intersectionDistance || 0) / 5) * 5} m`, (v) => { const m = v.slice(turn.length + 1); e['turn-dist'].textContent = m; e.turnbox.setAttribute('aria-label', `${t('next_' + turn)} ${m}`); });
    // Persistent hint while she is stuck waiting for the instructor (real engine: needsDirection / mode).
    this.set('hint', st.mode === 'crashed' ? 'hint_crashed' : st.needsDirection ? 'hint_need_dir' : '', (k) => { e.hint.hidden = !k; e.hint.textContent = k ? t(k) : ''; });
    const dest = st.dest;
    this.set('destId', dest?.id || '', (id) => {
      const p = this.eng.pois?.find((x) => x.id === id);
      e['dest-name'].textContent = id ? pickName(p?.name) || id : t('hud_free');
    });
    this.set('destDist', dest ? (dest.distance >= 1000 ? `${(dest.distance / 1000).toFixed(1)} km` : `${Math.round(dest.distance / 10) * 10} m`) : '', (v) => { e['dest-dist'].textContent = v; });
    if (now - this.srAt > 5000) { this.srAt = now; this.set('sr', `${t('hud_speed')} ${Math.round(speed / 5) * 5} km/h`, (v) => { e['speed-sr'].textContent = v; }); }
    this.drawMinimap(st);
  }

  /** Re-render language (and driver name) dependent bits after a locale switch or a rename. */
  relabel() { this.prev = {}; $('cap-name').textContent = driverName(); }

  drawMinimap(st) {
    const cv = this.el.mm, g = this.mmCtx, css = cv.clientWidth || 132, dpr = Math.min(window.devicePixelRatio || 1, 2);
    if (cv.width !== Math.round(css * dpr)) { cv.width = cv.height = Math.round(css * dpr); }
    const size = cv.width, c = size / 2, ppm = size / 280, a = (-st.headingDeg * Math.PI) / 180, [px, pz] = st.pos || [0, 0];
    const dark = document.documentElement.dataset.theme === 'dark';
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.fillStyle = dark ? '#1c2030' : '#e8e4dc'; g.fillRect(0, 0, size, size);
    const mi = this.eng.mapInfo?.minimap;
    g.save(); g.translate(c, c * 1.25); g.rotate(a); g.scale(ppm, ppm); g.translate(-px, -pz);
    if (this.mmImg && mi) {
      if (dark) g.filter = 'invert(1) hue-rotate(180deg) brightness(.9) contrast(.9)';
      g.imageSmoothingQuality = 'high';
      g.drawImage(this.mmImg, mi.minX, mi.minZ, mi.maxX - mi.minX, mi.maxZ - mi.minZ);
      g.filter = 'none';
    }
    g.restore();
    // POIs + destination (clamped to the rim when off-map)
    const rim = c - 9 * dpr, cy = c * 1.25;
    for (const p of this.eng.pois || []) {
      const isDest = st.dest?.id === p.id; if (!isDest && !this.mmImg) continue;
      const dx = (p.x - px) * ppm, dz = (p.z - pz) * ppm;
      let x = dx * Math.cos(a) - dz * Math.sin(a), y = dx * Math.sin(a) + dz * Math.cos(a);
      const far = Math.max(Math.abs(x) / rim, Math.abs(y + (cy - c)) / rim);
      if (!isDest && far > 1) continue;
      if (far > 1) { const k = Math.min(rim / Math.abs(x || 1e-6), (y < 0 ? rim + (cy - c) : rim - (cy - c)) / Math.abs(y || 1e-6)); x *= k; y *= k; }
      g.beginPath(); g.arc(c + x, cy + y, (isDest ? 6 : 3) * dpr, 0, 7);
      g.fillStyle = isDest ? '#e11d48' : dark ? '#b9a5ff' : '#6d28d9'; g.fill();
      if (isDest) { g.lineWidth = 2.5 * dpr; g.strokeStyle = '#fff'; g.stroke(); }
    }
    // player arrow
    g.save(); g.translate(c, cy); g.beginPath(); g.moveTo(0, -9 * dpr); g.lineTo(6.5 * dpr, 7 * dpr); g.lineTo(0, 3.5 * dpr); g.lineTo(-6.5 * dpr, 7 * dpr); g.closePath();
    g.fillStyle = '#1463ff'; g.strokeStyle = '#fff'; g.lineWidth = 2 * dpr; g.lineJoin = 'round'; g.stroke(); g.fill(); g.restore();
    // north marker
    const nx = c + Math.sin(a) * (c - 12 * dpr), ny = c - Math.cos(a) * (c - 12 * dpr);
    g.font = `800 ${11 * dpr}px system-ui,sans-serif`; g.textAlign = 'center'; g.textBaseline = 'middle';
    g.lineWidth = 3 * dpr; g.strokeStyle = dark ? '#1c2030' : '#fff'; g.strokeText('N', nx, ny);
    g.fillStyle = '#e11d48'; g.fillText('N', nx, ny);
  }

  toast(text, kind = 'info') {
    const box = this.el.toasts;
    while (box.children.length >= 3) box.firstChild.remove();
    const el = document.createElement('div'); el.className = `toast glass ${kind}`; el.textContent = text;
    box.append(el);
    setTimeout(() => { el.classList.add('out'); setTimeout(() => el.remove(), 350); }, 2800);
  }

  caption(who, text, final) {
    const el = this.el[who === 'you' ? 'cap-you' : 'cap-akari'];
    el.hidden = !text; el.lastElementChild.textContent = text;
    clearTimeout(this.capTimers[who]);
    if (final) {
      if (who === 'akari' && text) this.el['cap-sr'].textContent = `${driverName()}: ${text}`;
      this.capTimers[who] = setTimeout(() => { el.hidden = true; }, who === 'you' ? 3500 : Math.min(9000, 3000 + text.length * 90));
    } else this.capTimers[who] = setTimeout(() => { el.hidden = true; }, 12000);
  }

  /** state: off | connecting | listening | muted | error | textonly */
  setMic(state, label) {
    const b = this.el['mic-btn'];
    b.dataset.state = state; b.setAttribute('aria-pressed', String(state === 'listening'));
    b.setAttribute('aria-label', `${t('mic_btn')}: ${label}`);
    this.el['mic-state'].textContent = label;
  }
  setMicLevel(v) { this.el['mic-ring'].style.transform = `scale(${1 + v * 0.7})`; this.el['mic-ring'].style.opacity = String(Math.min(1, 0.15 + v)); }
}
