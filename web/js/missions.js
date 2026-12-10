// Missions mode (lazy-loaded): mission data, progress (localStorage), the title-screen mission menu and ranking view,
// and the in-game mission runner (briefing card → goal tracking from getState()/events → result screen).
// Mission goals only use the public engine API (getState, events, command, setDestination, setTimeOfDay).
import { K, store, ROOT } from './config.js';
import { t, pickName, driverName, applyI18n, onLangChange } from './i18n.js';
import { fetchScores, submitScore, playerName, setNick, BOARD_RE } from './scores.js';

const d = document;
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const REACH_M = 35; // a landmark counts as reached within this many metres (all POIs sit on the road graph)

/**
 * kind: odometer | reach | signals | sequence | pullover | checkpoints.
 * limit / par in seconds. maxRed: red-light runs allowed (one more fails). maxCol: collisions that fail.
 * `ai`: what the driver is told about the mission (Japanese, like the rest of the prompt).
 */
export const MISSIONS = [
  { id: 'first_100m', kind: 'odometer', target: 100, overshoot: 260, limit: 120, par: 45, maxRed: 1,
    ai: 'スタート地点から発進して、ちょうど100m走ったところでピタッと止まる。距離のメーターは60mから先は見えなくなるので目測勝負。止まる場所はお兄ちゃんが「止まって」で決める' },
  { id: 'herbis_tea', kind: 'reach', poi: 'herbis_plaza', limit: 240, par: 120, maxRed: 0,
    ai: 'ハービスPLAZAまで行ってお茶する。信号無視は1回でもアウト' },
  { id: 'signal_x4', kind: 'signals', count: 4, limit: 300, par: 150, maxRed: 0,
    ai: '信号のある交差点を4つ、信号無視なしで通過する。行き先はどこでもいい' },
  { id: 'zigzag', kind: 'sequence', seq: ['left', 'right', 'right', 'left'], maxWrong: 3, limit: 300, par: 150, maxRed: 1,
    ai: '交差点を「左→右→右→左」の順番で曲がる。お兄ちゃんの指示どおりに曲がる。違う方向に曲がるとミス' },
  { id: 'hep_rush', kind: 'reach', poi: 'hep_five', limit: 210, par: 120, maxRed: 1,
    ai: 'HEP FIVEの赤い観覧車の前で友達と待ち合わせ。3分半以内に着かないと置いていかれる' },
  { id: 'night_shinchi', kind: 'reach', poi: 'kitashinchi', tod: 21, lights: true, maxCol: 2, limit: 300, par: 150, maxRed: 1,
    ai: '夜9時。夜の北新地まで走る。暗いのでヘッドライトを点けるのを忘れずに（点けてと言われたら headlights を呼ぶ）。暗くてちょっと怖い' },
  { id: 'sky_rendezvous', kind: 'reach', poi: 'umeda_sky', hurry: true, overMax: 25, limit: 480, par: 270, maxRed: 1,
    ai: '梅田スカイビルの空中庭園で友達と待ち合わせているのに遅刻しそうで、めちゃくちゃ焦っている。隙あらばスピードを上げたがり、自分から faster を呼んでしまうこともある。でもお兄ちゃんに「スピード落として」と言われたら、言い訳しつつちゃんと slower か set_speed で落とす。制限速度オーバーが合計25秒を超えたら失敗' },
  { id: 'ohatsu_pullover', kind: 'pullover', poi: 'ohatsu_tenjin', within: 30, limit: 300, par: 150, maxRed: 1,
    ai: 'お初天神（露天神社）でお参りするので、神社の前で「路肩に寄せて」停める（pull_over）。目標から30m以内に寄せて止まれたら成功' },
  { id: 'umeda_loop', kind: 'checkpoints', cps: ['hankyu_dept', 'hep_five', 'chayamachi_nu', 'grand_front', 'osaka_station'], limit: 900, par: 540, maxRed: 1, maxCol: 3,
    ai: '梅田一周ドライブ。阪急うめだ本店 → HEP FIVE → 茶屋町 → グランフロント大阪 → 大阪駅 の順にチェックポイントを回る' },
];
export const missionById = (id) => MISSIONS.find((m) => m.id === id) || null;
export const missionIndex = (id) => MISSIONS.findIndex((m) => m.id === id);
for (const m of MISSIONS) if (!BOARD_RE.test(m.id)) throw new Error(`bad mission id ${m.id}`);

// ── progress ────────────────────────────────────────────────────────────────────
export const getProgress = () => { const p = store.json(K.missions, {}); return p && typeof p === 'object' ? p : {}; };
const unlockAll = () => new URLSearchParams(location.search).get('unlock') === '1';
export function isUnlocked(i, prog = getProgress()) { return i <= 0 || unlockAll() || (prog[MISSIONS[i - 1]?.id]?.stars || 0) > 0; }
function saveResult(id, { success, stars, score, timeMs }) {
  const all = getProgress(), p = all[id] || { stars: 0, best: 0, time: 0, clears: 0, tries: 0 };
  p.tries = (p.tries || 0) + 1;
  let newBest = false;
  if (success) {
    p.clears = (p.clears || 0) + 1;
    p.stars = Math.max(p.stars || 0, stars);
    if (score > (p.best || 0)) { p.best = score; p.time = timeMs; newBest = true; }
  }
  all[id] = p; store.setJson(K.missions, all);
  return { newBest, unlockedNext: success && !(getProgress()[id]?.clears > 1) };
}

// ── helpers ─────────────────────────────────────────────────────────────────────
export const fmtTime = (ms) => { const s = Math.max(0, Math.floor(ms / 1000)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`; };
const fmtDist = (m) => (m >= 1000 ? `${(m / 1000).toFixed(1)} km` : `${Math.max(0, Math.round(m / 5) * 5)} m`);
const starsHtml = (n, big = false) => `<span class="mstars${big ? ' big' : ''}" role="img" aria-label="${esc(t('m_stars_aria', { n }))}">${[1, 2, 3].map((i) => `<i class="${i <= n ? 'on' : ''}" aria-hidden="true">★</i>`).join('')}</span>`;
const poiName = (pois, id) => pickName(pois?.find((p) => p.id === id)?.name) || id;
const titleOf = (m) => t(`m_${m.id}_t`);

let cssPromise = null;
export function loadCss() {
  return (cssPromise ||= new Promise((res) => {
    const href = `${ROOT}css/missions.css`;
    if (d.querySelector(`link[href="${href}"]`)) return res();
    const l = d.createElement('link'); l.rel = 'stylesheet'; l.href = href; l.onload = l.onerror = () => res(); d.head.append(l);
  }));
}

/** Whether respawn() can work with this engine (else a retry reloads the game). */
export const canRespawn = (eng) => typeof eng?.respawn === 'function' || (typeof eng?._debug?.wasm?.spawn === 'function' && !!eng?.mapInfo?.spawn);

/** Put the car back on the spawn point without reloading the engine. false = not possible (caller restarts the game). */
export function respawn(eng) {
  try {
    if (typeof eng.respawn === 'function') { eng.respawn(); return true; }
    const w = eng._debug?.wasm, sp = eng.mapInfo?.spawn;
    if (w && typeof w.spawn === 'function' && sp) { w.spawn(sp.x, sp.z, sp.headingDeg ?? 0); return true; }
  } catch (err) { console.warn('[missions] respawn failed', err); }
  return false;
}

/** Modal dialog with focus trap, Esc to close, inert background. Returns { el, close }. */
function modal(html, { parent = d.body, inert = [], label, onClose, cls = '', escClose = true } = {}) {
  const prevFocus = d.activeElement;
  const el = d.createElement('div');
  el.className = `mo ${cls}`; el.setAttribute('role', 'dialog'); el.setAttribute('aria-modal', 'true');
  if (label) el.setAttribute('aria-labelledby', label);
  el.innerHTML = html;
  parent.append(el);
  const inerted = inert.filter((x) => x && !x.inert);
  for (const x of inerted) x.inert = true;
  let closed = false;
  const close = (focusBack = true) => {
    if (closed) return; closed = true;
    el.remove(); for (const x of inerted) x.inert = false;
    if (focusBack && prevFocus?.isConnected) prevFocus.focus?.();
    onClose?.();
  };
  el.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && escClose) { e.preventDefault(); e.stopPropagation(); close(); return; }
    if (e.key !== 'Tab') return;
    const f = [...el.querySelectorAll('button,input,select,a[href],[tabindex="0"]')].filter((x) => !x.disabled && x.offsetParent !== null);
    if (!f.length) return;
    const first = f[0], last = f[f.length - 1];
    if (e.shiftKey && d.activeElement === first) { last.focus(); e.preventDefault(); }
    else if (!e.shiftKey && d.activeElement === last) { first.focus(); e.preventDefault(); }
  });
  return { el, close };
}

// ── leaderboard list ─────────────────────────────────────────────────────────────
/** Render a leaderboard into `box`. `mine`: { score, timeMs } of the entry just submitted (highlighted). */
export async function renderBoard(box, board, { limit = 50, mine = null, fresh = false } = {}) {
  box.setAttribute('aria-busy', 'true');
  box.innerHTML = `<p class="rk-msg">${esc(t('rk_loading'))}</p>`;
  const r = await fetchScores(board, { limit: 50, fresh });
  box.removeAttribute('aria-busy');
  if (!box.isConnected) return r;
  const me = playerName().toLowerCase();
  if (!r.scores.length) { box.innerHTML = `<p class="rk-msg">${esc(t(r.ok ? 'rk_empty' : 'rk_error'))}</p>`; return r; }
  let marked = false;
  const rows = r.scores.slice(0, limit).map((s, i) => {
    const own = !!me && s.name.toLowerCase() === me;
    const just = !marked && own && mine && s.score === mine.score && Math.abs(s.timeMs - mine.timeMs) < 2;
    if (just) marked = true;
    return `<li class="${own ? 'own' : ''}${just ? ' just' : ''}"${just ? ' aria-current="true"' : ''}><b class="rk-n">${i + 1}</b><span class="rk-name"><span>${esc(s.name)}</span>${own ? `<em>${esc(t('rk_you'))}</em>` : ''}</span>${board === 'free' ? '' : `<span class="rk-st">${starsHtml(s.stars)}</span><span class="rk-time">${s.timeMs ? fmtTime(s.timeMs) : ''}</span>`}<b class="rk-score">${s.score.toLocaleString()}</b></li>`;
  }).join('');
  box.innerHTML = `${r.ok ? '' : `<p class="rk-msg">${esc(t('rk_error'))}</p>`}<ol class="rk-list">${rows}</ol>`;
  box.querySelector('.just')?.scrollIntoView?.({ block: 'nearest' });
  return r;
}

const nickFormHtml = (id) => `<form class="rk-nick" id="${id}" autocomplete="off">
  <label class="lab" for="${id}-in" data-i18n="rk_nick"></label>
  <div class="row"><input id="${id}-in" type="text" maxlength="16" spellcheck="false" autocomplete="nickname" enterkeyhint="done" data-i18n-ph="rk_nick_ph"><button type="submit" class="btn" data-i18n="rk_nick_save"></button></div>
  <small data-i18n="rk_nick_help"></small>
</form>`;

// ── title screen: mission menu & ranking ────────────────────────────────────────
/** `play(id)`: start the mission (boot starts the game). */
export async function openMenu({ play, focusId } = {}) {
  await loadCss();
  const prog = getProgress();
  const cards = MISSIONS.map((m, i) => {
    const open = isUnlocked(i, prog), p = prog[m.id];
    return `<li><button type="button" class="mcard${open ? '' : ' locked'}" data-id="${m.id}"${open ? '' : ' disabled aria-disabled="true"'}>
      <span class="mc-no">${i + 1}</span>
      <span class="mc-body"><b class="mc-t">${esc(titleOf(m))}</b><span class="mc-g">${esc(open ? t(`m_${m.id}_g`) : t('m_locked'))}</span></span>
      <span class="mc-side">${open ? starsHtml(p?.stars || 0) : '<span class="mc-lock" aria-hidden="true">🔒</span>'}${p?.best ? `<small>${esc(t('m_best', { n: p.best.toLocaleString() }))}</small>` : ''}</span>
    </button></li>`;
  }).join('');
  const done = MISSIONS.filter((m) => prog[m.id]?.stars).length, stars = MISSIONS.reduce((s, m) => s + (prog[m.id]?.stars || 0), 0);
  const { el, close } = modal(`<div class="mcard-wrap glass2">
    <div class="mo-head"><h2 id="mm-h" data-i18n="m_menu_h"></h2><span class="mo-sum">${done}/${MISSIONS.length} · ★ ${stars}/${MISSIONS.length * 3}</span><button type="button" class="mo-x" id="mm-x" data-i18n-aria="close">✕</button></div>
    <p class="mo-sub" data-i18n="m_menu_sub"></p>
    <ol class="mlist">${cards}</ol>
    <div class="mo-foot"><button type="button" class="btn" id="mm-rank" data-i18n="ranking"></button></div>
  </div>`, { label: 'mm-h', inert: [d.getElementById('title')], cls: 'mo-title' });
  applyI18n(el);
  el.querySelector('#mm-x').onclick = () => close();
  el.querySelector('#mm-rank').onclick = () => { close(false); openRanking({ board: MISSIONS.find((m, i) => isUnlocked(i) && !getProgress()[m.id]?.stars)?.id || MISSIONS[0].id, back: () => openMenu({ play }) }); };
  el.querySelector('.mlist').addEventListener('click', (e) => {
    const b = e.target.closest('.mcard'); if (!b || b.disabled) return;
    close(false); play?.(b.dataset.id);
  });
  (el.querySelector(focusId ? `.mcard[data-id="${focusId}"]` : '.mcard:not([disabled])') || el.querySelector('#mm-x')).focus();
  return close;
}

export async function openRanking({ board = MISSIONS[0].id, back } = {}) {
  await loadCss();
  const opts = [...MISSIONS.map((m, i) => `<option value="${m.id}">${i + 1}. ${esc(titleOf(m))}</option>`), `<option value="free">${esc(t('rk_free'))}</option>`].join('');
  const { el, close } = modal(`<div class="mcard-wrap glass2">
    <div class="mo-head"><h2 id="rk-h" data-i18n="ranking"></h2><button type="button" class="mo-x" id="rk-x" data-i18n-aria="close">✕</button></div>
    <div class="field"><label class="lab" for="rk-board" data-i18n="rk_board"></label><select id="rk-board">${opts}</select></div>
    <p class="rk-as" id="rk-as"></p>
    ${nickFormHtml('rk-nick')}
    <div class="rk-box" id="rk-box" aria-live="polite"></div>
    ${back ? '<div class="mo-foot"><button type="button" class="btn" id="rk-back" data-i18n="m_all"></button></div>' : ''}
  </div>`, { label: 'rk-h', inert: [d.getElementById('title')], cls: 'mo-title' });
  applyI18n(el);
  const sel = el.querySelector('#rk-board'), box = el.querySelector('#rk-box');
  sel.value = BOARD_RE.test(board) && [...sel.options].some((o) => o.value === board) ? board : MISSIONS[0].id;
  const renderName = () => {
    const n = playerName();
    el.querySelector('#rk-as').textContent = n ? t('rk_as', { name: n }) : '';
    el.querySelector('#rk-nick-in').value = n;
  };
  renderName();
  el.querySelector('#rk-nick').addEventListener('submit', (e) => { e.preventDefault(); setNick(el.querySelector('#rk-nick-in').value); renderName(); renderBoard(box, sel.value); });
  sel.addEventListener('change', () => renderBoard(box, sel.value));
  el.querySelector('#rk-x').onclick = () => close();
  if (back) el.querySelector('#rk-back').onclick = () => { close(false); back(); };
  renderBoard(box, sel.value);
  sel.focus();
  return close;
}

// ── in-game runner ───────────────────────────────────────────────────────────────
/**
 * One mission attempt inside a running game. `app` provides: eng, hud, akari, game (the #game element),
 * offlineLine(key), restart(id) (full engine restart when respawn is impossible), toMenu(id), toTitle().
 */
export class MissionRun {
  constructor(app, id) {
    this.app = app;
    this.m = missionById(id) || MISSIONS[0];
    this.phase = 'idle'; this.ui = null; this.box = null; this.offLang = null;
    this.savedTod = null;
  }

  get modalOpen() { return !!this.ui; }

  // ── lifecycle ──
  begin() {
    loadCss();
    this.mountBox();
    this.offLang = onLangChange(() => { this.prevBox = ''; this.renderBox(true); });
    this.showBriefing();
  }

  dispose() {
    this.phase = 'idle';
    this.ui?.close(false); this.ui = null;
    this.box?.remove(); this.box = null;
    this.offLang?.(); this.offLang = null;
    try { this.app.akari.setMission(''); } catch { /* gone */ }
  }

  mountBox() {
    const box = this.box = d.createElement('div');
    box.className = 'mbox glass'; box.id = 'mbox';
    box.innerHTML = '<b class="mb-t"></b><span class="mb-g"></span><span class="mb-p"></span><span class="mb-time"></span>';
    this.app.game.querySelector('#hud')?.append(box);
    this.prevBox = '';
    this.renderBox(true);
  }

  /** Retry in place (car back to the start, no briefing). */
  restart() {
    this.ui?.close(false); this.ui = null;
    this.go();
  }

  showBriefing() {
    this.phase = 'brief';
    const m = this.m, i = missionIndex(m.id), app = this.app;
    const rules = this.rules(), star3 = this.star3Text();
    this.ui = modal(`<div class="glass card mcard-brief">
      <p class="mb-no">${esc(t('m_no', { n: i + 1 }))}</p>
      <h2 id="mbr-h">${esc(titleOf(m))}</h2>
      <div class="mb-say"><img src="${ROOT}assets/ui/akari-portrait.webp" width="56" height="56" alt=""><p class="bubble2"><b>${esc(driverName())}</b>${esc(t(`m_${m.id}_b`))}</p></div>
      <dl class="mb-dl">
        <dt>${esc(t('m_goal'))}</dt><dd>${esc(t(`m_${m.id}_g`))}</dd>
        <dt>${esc(t('m_rules'))}</dt><dd>${esc(rules.join(' / '))}</dd>
        <dt>${esc(t('m_star3'))}</dt><dd>${esc(star3)}</dd>
      </dl>
      <div class="row end"><button type="button" class="btn" id="mbr-menu">${esc(t('m_all'))}</button><button type="button" class="btn primary" id="mbr-go">${esc(t('m_go'))}</button></div>
    </div>`, { parent: app.game, inert: [app.game.querySelector('#hud')], label: 'mbr-h', cls: 'overlay', escClose: false });
    this.ui.el.querySelector('#mbr-go').onclick = () => { this.ui.close(false); this.ui = null; this.go(); };
    this.ui.el.querySelector('#mbr-menu').onclick = () => app.toMenu(m.id);
    this.ui.el.querySelector('#mbr-go').focus();
  }

  rules() {
    const m = this.m, r = [];
    r.push(t('m_rule_time', { t: fmtTime(m.limit * 1000) }));
    r.push(t('m_rule_crash'));
    if ((m.maxRed ?? 1) === 0) r.push(t('m_rule_red1')); else r.push(t('m_rule_red', { n: (m.maxRed ?? 1) + 1 }));
    r.push(t('m_rule_col', { n: m.maxCol ?? 3 }));
    if (m.overMax) r.push(t('m_rule_over', { n: m.overMax }));
    if (m.maxWrong) r.push(t('m_rule_turns', { n: m.maxWrong }));
    if (m.overshoot) r.push(t('m_rule_overshoot', { n: m.overshoot }));
    return r;
  }

  star3Text() {
    const m = this.m;
    if (m.kind === 'odometer') return t('m_star_acc', { n: 10 });
    if (m.kind === 'pullover') return `${t('m_star_dist', { n: 12 })} / ${t('m_star_clean')}`;
    const parts = [t('m_star_clean'), t('m_star_par', { t: fmtTime(m.par * 1000) })];
    if (m.lights) parts.push(t('m_star_lights'));
    return parts.join(' / ');
  }

  /** Start (or restart in place) the attempt. */
  go() {
    const { eng, akari } = this.app, m = this.m;
    respawn(eng);
    try { eng.setOverride({ steer: null, brake: 0 }); eng.command('signal', 'off'); } catch { /* optional */ }
    const savedTime = parseFloat(store.get(K.time, ''));
    eng.setTimeOfDay(m.tod ?? (Number.isFinite(savedTime) ? savedTime : 12));
    const dest = m.kind === 'checkpoints' ? m.cps[0] : m.poi || null;
    try { eng.setDestination(dest); } catch { /* unknown id on an old map */ }
    let st = {}; try { st = eng.getState(); } catch { /* not ready */ }
    this.s = {
      t: 0, startScore: st.score || 0, col: 0, red: 0, near: 0, wrong: 0, over: 0, odo: 0, lastPos: null, moved: false,
      signals: 0, sig: null, stopCmd: false, seq: 0, wrongTurns: 0, cp: 0, lights: false, pulling: false, hurryAt: 10, slowAt: -99,
      warned30: false, result: null, best: Infinity,
    };
    this.phase = 'run';
    this.prevBox = ''; this.renderBox(true);
    const pois = eng.pois || [];
    akari.setMission(`ミッション「${t(`m_${m.id}_t`)}」（${m.ai}）に挑戦中。`);
    akari.narrate({ type: 'mission', key: 'mission_start', emote: 'proud',
      text: `[ミッション開始: ${m.ai}。${dest ? `目的地は「${pois.find((p) => p.id === dest)?.name?.ja || dest}」。` : ''}お兄ちゃんの指示を待つ。意気込みを強気に一言だけ言う（まだ発進しない、関数も呼ばない）]` });
    this.app.hud.toast(titleOf(m), 'good');
  }

  // ── per frame ──
  tick(st, dt) {
    if (this.phase !== 'run' || !st) return;
    const s = this.s, m = this.m, { eng } = this.app;
    s.t += dt * 1000;
    const pos = st.pos || [0, 0], speed = st.speedKmh || 0;
    if (s.lastPos) { const step = Math.hypot(pos[0] - s.lastPos[0], pos[1] - s.lastPos[1]); if (step < 40) s.odo += step; }
    s.lastPos = [pos[0], pos[1]];
    if (speed > 3) s.moved = true;
    if (st.limitKmh > 0 && speed > st.limitKmh + 3) s.over += dt;

    // signalised intersections passed (approach → light behind us), shared by the "signals" goal
    const light = st.light || 'none', ld = st.lightDistance ?? 0;
    if (light !== 'none' && ld < 14 && speed > 2) { if (!s.sig) s.sig = { red: false, ld }; else s.sig.ld = ld; }
    else if (s.sig && (light === 'none' || ld > s.sig.ld + 15)) {
      if (!s.sig.red) { s.signals++; if (m.kind === 'signals' && s.signals <= m.count) this.app.hud.toast(t('m_toast_signal', { n: s.signals, total: m.count }), 'good'); }
      s.sig = null;
    }

    // hurry: she steps on it by herself now and then
    if (m.hurry && s.moved && st.gear === 'D' && s.t / 1000 > s.hurryAt) {
      s.hurryAt = s.t / 1000 + 13 + Math.random() * 6;
      if (speed > 8 && speed < (st.limitKmh || 40) + 15 && s.t / 1000 - s.slowAt > 6) {
        try { eng.command('faster'); } catch { /* noop */ }
        this.app.hud.toast(t('m_toast_hurry', { name: driverName() }), 'warn');
        this.app.akari.narrate({ type: 'mission', key: 'hurry', emote: 'happy', text: '[ミッション: 遅刻しそうで焦って、思わずアクセルを踏み込んだ（自分で速度を上げた）。「急がな！」と焦る一言。お兄ちゃんに止められたら言い訳しつつ従う]' });
      }
    }

    // goals
    const dist = (id) => { const p = (eng.pois || []).find((x) => x.id === id); return p ? Math.hypot(p.x - pos[0], p.z - pos[1]) : Infinity; };
    switch (m.kind) {
      case 'odometer':
        // Only a stop the player asked for counts (not her waiting at a red light).
        if (s.moved && s.stopCmd && speed < 0.5 && s.odo >= 20) return this.finish(true, null, { err: Math.abs(s.odo - m.target) });
        if (s.odo > m.overshoot) return this.finish(false, 'overshoot');
        break;
      case 'reach':
        if (dist(m.poi) <= REACH_M) return this.finish(true);
        break;
      case 'signals':
        if (s.signals >= m.count) return this.finish(true);
        break;
      case 'sequence':
        if (s.seq >= m.seq.length) return this.finish(true);
        break;
      case 'pullover': {
        const dd = dist(m.poi);
        s.best = Math.min(s.best, dd);
        if (s.pulling && s.moved && speed < 0.5 && st.gear !== 'R') {
          s.pulling = false;
          if (dd <= m.within) return this.finish(true, null, { err: dd });
          this.app.hud.toast(t('m_toast_far', { n: Math.round(dd) }), 'warn');
          this.app.akari.narrate({ type: 'mission', key: 'mission_fail', text: `[ミッション: 路肩に止めたけど、神社まで${Math.round(dd)}mもあって遠すぎた。言い訳して、もう一回やる気を見せる]` });
        }
        break;
      }
      case 'checkpoints': {
        if (dist(m.cps[s.cp]) <= REACH_M) {
          const pois = eng.pois || [], name = poiName(pois, m.cps[s.cp]);
          s.cp++;
          if (s.cp >= m.cps.length) return this.finish(true);
          const next = m.cps[s.cp], nextJa = pois.find((p) => p.id === next)?.name?.ja || next;
          try { eng.setDestination(next); } catch { /* noop */ }
          this.app.hud.toast(t('m_toast_cp', { name }), 'good');
          this.app.akari.narrate({ type: 'mission', key: 'mission_cp', emote: 'happy', text: `[ミッション: チェックポイント「${pois.find((p) => p.id === m.cps[s.cp - 1])?.name?.ja || name}」を通過！あと${m.cps.length - s.cp}か所。次は「${nextJa}」。はしゃぐ一言]` });
        }
        break;
      }
      default: break;
    }
    // fail conditions that depend on time / continuous state
    if (m.overMax && s.over > m.overMax) return this.finish(false, 'over');
    if (s.t > m.limit * 1000) return this.finish(false, 'timeout');
    if (!s.warned30 && m.limit * 1000 - s.t < 30000) { s.warned30 = true; this.app.hud.toast(t('m_toast_30s'), 'warn'); }
    this.renderBox();
  }

  onEvent(ev) {
    if (this.phase !== 'run') return;
    const s = this.s, m = this.m;
    switch (ev.type) {
      case 'collision':
        s.col++;
        if ((ev.severity || 0) >= 0.7) return this.finish(false, 'crash');
        if (s.col >= (m.maxCol ?? 3)) return this.finish(false, 'collisions');
        break;
      case 'red_light_run':
        s.red++; if (s.sig) s.sig.red = true;
        if (s.red > (m.maxRed ?? 1)) return this.finish(false, 'red');
        break;
      case 'near_miss': s.near++; break;
      case 'wrong_way': s.wrong++; if (s.wrong >= 2) return this.finish(false, 'wrong'); break;
      case 'turn_done':
        if (m.kind === 'sequence' && (ev.dir === 'left' || ev.dir === 'right')) {
          const want = m.seq[s.seq];
          if (ev.dir === want) {
            s.seq++;
            if (s.seq < m.seq.length) this.app.hud.toast(t('m_toast_turn_ok', { n: s.seq, total: m.seq.length }), 'good');
          } else {
            s.wrongTurns++;
            this.app.hud.toast(t('m_toast_turn_bad', { n: s.wrongTurns, max: m.maxWrong }), 'bad');
            if (s.wrongTurns >= m.maxWrong) return this.finish(false, 'turns');
            this.app.akari.narrate({ type: 'mission', key: 'mission_fail', emote: 'angry', text: `[ミッション: 次は${want === 'left' ? '左' : '右'}に曲がるはずやったのに${ev.dir === 'left' ? '左' : '右'}に曲がってしまった（ミス${s.wrongTurns}回目）。言い訳する一言]` });
          }
        }
        break;
      case 'arrived':
        if (m.kind === 'reach' && ev.poiId === m.poi) this.finish(true);
        break;
      default: break;
    }
    this.renderBox();
  }

  /** Commands from any source (voice tool calls, pad, keys, typed text). */
  onCommand(cmd, arg, source, res) {
    if (this.phase !== 'run' || !res?.ok) return;
    const s = this.s;
    if (cmd === 'lights' && arg !== false && arg !== 'false') s.lights = true;
    if (cmd === 'pull_over') s.pulling = true;
    if (cmd === 'stop' || cmd === 'emergency_stop' || cmd === 'pull_over' || (cmd === 'set_speed' && Number(arg) <= 0)) s.stopCmd = true;
    if (cmd === 'start' || cmd === 'faster' || (cmd === 'set_speed' && Number(arg) > 0)) s.stopCmd = false;
    if (cmd === 'start' || cmd === 'faster' || cmd === 'set_speed' || cmd === 'navigate_to') { if (cmd !== 'set_speed' || Number(arg) > 0) s.pulling = false; }
    if (cmd === 'slower' || cmd === 'stop' || cmd === 'emergency_stop' || cmd === 'set_speed') s.slowAt = s.t / 1000;
  }

  // ── tracker ──
  renderBox(force = false) {
    if (!this.box) return;
    const m = this.m, s = this.s, st = this.app.state || {};
    let prog = '';
    if (s && this.phase !== 'brief') {
      const pos = st.pos || [0, 0], pois = this.app.eng.pois || [];
      const dist = (id) => { const p = pois.find((x) => x.id === id); return p ? Math.hypot(p.x - pos[0], p.z - pos[1]) : 0; };
      switch (m.kind) {
        case 'odometer': prog = s.odo < 60 ? t('m_prog_odo', { n: Math.round(s.odo) }) : t('m_prog_odo_hidden'); break;
        case 'reach': prog = t('m_prog_dist', { d: fmtDist(dist(m.poi)) }); break;
        case 'signals': prog = t('m_prog_signals', { n: Math.min(s.signals, m.count), total: m.count }); break;
        case 'sequence': prog = m.seq.map((dir, i) => `${i < s.seq ? '✓' : i === s.seq ? '▶' : '·'}${t(dir === 'left' ? 'c_left' : 'c_right')}`).join(' '); break;
        case 'pullover': prog = t('m_prog_pull', { d: fmtDist(dist(m.poi)) }); break;
        case 'checkpoints': prog = t('m_prog_cp', { n: Math.min(s.cp + 1, m.cps.length), total: m.cps.length, name: poiName(pois, m.cps[Math.min(s.cp, m.cps.length - 1)]) }); break;
        default: break;
      }
      if (m.overMax) prog += ` · ${t('m_prog_over', { n: Math.floor(s.over), max: m.overMax })}`;
    }
    const time = s ? `${fmtTime(s.t)} / ${fmtTime(m.limit * 1000)}` : fmtTime(m.limit * 1000);
    const key = `${titleOf(m)}|${prog}|${time}|${s && m.limit * 1000 - s.t < 30000}`;
    if (!force && key === this.prevBox) return;
    this.prevBox = key;
    const [tt, g, p, tm] = this.box.children;
    tt.textContent = titleOf(m); g.textContent = t(`m_${m.id}_g`); p.textContent = prog; p.hidden = !prog; tm.textContent = `⏱ ${time}`;
    this.box.classList.toggle('late', !!s && m.limit * 1000 - s.t < 30000);
  }

  // ── result ──
  finish(success, reason = null, extra = {}) {
    if (this.phase !== 'run') return;
    this.phase = 'result';
    const { eng, akari } = this.app, m = this.m, s = this.s;
    try { eng.command('stop'); } catch { /* noop */ }
    try { eng.setDestination(null); } catch { /* noop */ }
    let st = {}; try { st = eng.getState(); } catch { /* gone */ }
    const timeMs = Math.round(s.t), clean = s.col === 0 && s.red === 0;
    let stars = 0, score = 0;
    if (success) {
      if (m.kind === 'odometer') stars = extra.err <= 10 ? 3 : extra.err <= 25 ? 2 : 1;
      else if (m.kind === 'pullover') stars = extra.err <= 12 && clean ? 3 : clean || extra.err <= 20 ? 2 : 1;
      else { stars = clean ? 2 : 1; if (stars === 2 && timeMs <= m.par * 1000 && (!m.lights || s.lights)) stars = 3; }
      const engDelta = Math.max(0, Math.min(2000, Math.round((st.score || 0) - s.startScore)));
      const timeBonus = Math.max(0, Math.round((1 - timeMs / (m.limit * 1000)) * 1500));
      const accuracy = extra.err != null ? Math.max(0, Math.round(1000 - extra.err * (m.kind === 'odometer' ? 15 : 30))) : 0;
      score = 1000 + stars * 500 + timeBonus + engDelta + accuracy + (m.lights && s.lights ? 300 : 0)
        - s.col * 150 - s.red * 200 - s.near * 30 - Math.round(s.over * 10) - s.wrongTurns * 100;
      score = Math.max(0, Math.min(100000, Math.round(score)));
    }
    const res = this.result = { success, reason, stars, score, timeMs, err: extra.err };
    const saved = saveResult(m.id, res);
    akari.setMission('');
    akari.narrate(success
      ? { type: 'mission', key: 'mission_clear', emote: 'proud', text: `[ミッション成功: 「${t(`m_${m.id}_t`)}」をクリアした！星${stars}つ、タイム${fmtTime(timeMs)}。大げさに喜んでドヤる一言]` }
      : { type: 'mission', key: 'mission_fail', emote: 'angry', text: `[ミッション失敗: 「${t(`m_${m.id}_t`)}」。理由: ${REASON_JA[reason] || reason}。悔しがって言い訳する一言]` });
    this.renderBox(true);
    this.showResult(res, saved);
  }

  showResult(res, saved) {
    const m = this.m, app = this.app, i = missionIndex(m.id), next = MISSIONS[i + 1];
    const canNext = !!next && isUnlocked(i + 1);
    const s = this.s, line = app.offlineLine(res.success ? 'mission_clear' : 'mission_fail');
    const name = playerName();
    this.ui = modal(`<div class="glass card wide mres ${res.success ? 'ok' : 'ng'}">
      <div class="mr-head">
        <div><p class="mb-no">${esc(t('m_no', { n: i + 1 }))} · ${esc(titleOf(m))}</p><h2 id="mr-h">${esc(t(res.success ? 'm_clear' : 'm_fail'))}</h2></div>
        ${res.success ? starsHtml(res.stars, true) : ''}
      </div>
      <div class="mr-grid">
        <div class="mr-left">
          ${res.success ? `<p class="mr-score"><span>${esc(t('m_score'))}</span><b>${res.score.toLocaleString()}</b>${saved.newBest ? `<em>${esc(t('m_newbest'))}</em>` : ''}</p>` : `<p class="mr-reason">${esc(t('m_reason_' + res.reason))}</p>`}
          <p class="mr-stats"><span>${esc(t('m_timeL'))} <b>${fmtTime(res.timeMs)}</b></span>${res.err != null ? `<span>${esc(t('m_err'))} <b>${Math.round(res.err)} m</b></span>` : ''}<span>${esc(t('m_detail', { c: s.col, r: s.red, n: s.near }))}</span></p>
          <div class="mb-say"><img src="${ROOT}assets/ui/akari-portrait.webp" width="48" height="48" alt=""><p class="bubble2"><b>${esc(driverName())}</b>${esc(line)}</p></div>
          ${res.success && i + 1 < MISSIONS.length && saved.unlockedNext ? `<p class="mr-unlock">${esc(t('m_unlocked', { name: titleOf(next) }))}</p>` : ''}
        </div>
        <div class="mr-right">
          <h3 class="lab">${esc(t('ranking'))}</h3>
          <p class="rk-post" id="mr-post" role="status"></p>
          ${res.success && !name ? nickFormHtml('mr-nick') : ''}
          <div class="rk-box" id="mr-board" aria-live="polite"></div>
        </div>
      </div>
      <div class="row end">
        <button type="button" class="btn" id="mr-title">${esc(t('back_title'))}</button>
        <button type="button" class="btn" id="mr-menu">${esc(t('m_all'))}</button>
        <button type="button" class="btn${res.success && canNext ? '' : ' primary'}" id="mr-retry">${esc(t('m_retry'))}</button>
        ${canNext ? `<button type="button" class="btn${res.success ? ' primary' : ''}" id="mr-next">${esc(t('m_next'))}</button>` : ''}
      </div>
    </div>`, { parent: app.game, inert: [app.game.querySelector('#hud')], label: 'mr-h', cls: 'overlay', escClose: false });
    const el = this.ui.el;
    applyI18n(el);
    el.querySelector('#mr-title').onclick = () => app.toTitle();
    el.querySelector('#mr-menu').onclick = () => app.toMenu(m.id);
    el.querySelector('#mr-retry').onclick = () => app.retry(m.id);
    el.querySelector('#mr-next')?.addEventListener('click', () => app.retry(next.id));
    (el.querySelector(res.success && canNext ? '#mr-next' : '#mr-retry')).focus();
    const box = el.querySelector('#mr-board'), post = el.querySelector('#mr-post');
    const submit = async (nm) => {
      post.textContent = t('rk_posting');
      const r = await submitScore({ board: m.id, name: nm, score: res.score, timeMs: res.timeMs, stars: res.stars });
      if (!box.isConnected) return;
      post.textContent = r.ok ? (r.rank ? t('rk_posted', { n: r.rank }) : t('rk_posted_norank')) : t(r.error === 'rate_limited' ? 'rk_rate' : 'rk_post_fail');
      renderBoard(box, m.id, { limit: 10, mine: r.ok ? { score: res.score, timeMs: res.timeMs } : null, fresh: true });
    };
    if (res.success && name) submit(name);
    else renderBoard(box, m.id, { limit: 10 });
    el.querySelector('#mr-nick')?.addEventListener('submit', (e) => {
      e.preventDefault();
      const nm = setNick(el.querySelector('#mr-nick-in').value);
      if (!nm) return;
      e.target.remove(); submit(nm);
    });
  }
}

const REASON_JA = {
  crash: '激しくぶつかった', collisions: 'ぶつかりすぎた', red: '信号無視をした', wrong: '逆走を続けた', timeout: '時間切れ',
  over: 'スピード出しすぎ', turns: '曲がる方向を間違えすぎた', overshoot: '止まらずに走り過ぎた',
};
