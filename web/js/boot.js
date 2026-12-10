// Title-screen bootstrap. Must stay tiny: everything heavy is import()-ed on demand.
import { K, store, ROOT } from './config.js';
import { LOCALES, setLang, getLang, t, onLangChange } from './i18n.js';

const d = document, root = d.documentElement, $ = (id) => d.getElementById(id);
const params = new URLSearchParams(location.search);

// ── theme ────────────────────────────────────────────────────────────────
const THEME_COLORS = { light: '#fff4ec', dark: '#12131b' };
export function setTheme(theme, persist = true) {
  root.dataset.theme = theme;
  if (persist) store.set(K.theme, theme);
  for (const m of d.querySelectorAll('meta[name=theme-color]')) m.content = THEME_COLORS[theme];
  $('theme').setAttribute('aria-pressed', String(theme === 'dark'));
  d.dispatchEvent(new CustomEvent('kd:theme', { detail: theme }));
}
export const getTheme = () => root.dataset.theme || 'light';
$('theme').addEventListener('click', () => setTheme(getTheme() === 'dark' ? 'light' : 'dark'));
$('theme').setAttribute('aria-pressed', String(getTheme() === 'dark'));
if (store.get(K.theme)) setTheme(getTheme(), false);
matchMedia('(prefers-color-scheme:dark)').addEventListener('change', (e) => {
  if (!store.get(K.theme)) setTheme(e.matches ? 'dark' : 'light', false);
});

// ── language listbox (WAI-ARIA collapsible listbox pattern) ──────────────────
export function mountLangPicker(btn, list, { flag, cur } = {}) {
  const opts = [...list.querySelectorAll('[role=option]')];
  let act = 0, typed = '', typedAt = 0;
  const setAct = (i) => {
    act = (i + opts.length) % opts.length;
    opts.forEach((o, j) => o.classList.toggle('act', j === act));
    list.setAttribute('aria-activedescendant', opts[act].id);
    opts[act].scrollIntoView?.({ block: 'nearest' });
  };
  const sync = () => {
    const l = getLang();
    for (const o of opts) o.setAttribute('aria-selected', String(o.dataset.lang === l));
    const sel = opts.find((o) => o.dataset.lang === l) || opts[0];
    if (cur) cur.textContent = sel.textContent.trim();
    flag?.querySelector('use').setAttribute('href', '#f-' + sel.dataset.lang);
  };
  const open = () => {
    list.hidden = false; btn.setAttribute('aria-expanded', 'true');
    setAct(Math.max(0, opts.findIndex((o) => o.getAttribute('aria-selected') === 'true')));
    list.focus();
  };
  const close = (focusBtn = true) => {
    if (list.hidden) return;
    list.hidden = true; btn.setAttribute('aria-expanded', 'false');
    if (focusBtn) btn.focus();
  };
  const choose = (o) => { close(); setLang(o.dataset.lang); };
  btn.addEventListener('click', () => (list.hidden ? open() : close()));
  btn.addEventListener('keydown', (e) => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); open(); }
  });
  list.addEventListener('keydown', (e) => {
    const k = e.key;
    if (k === 'ArrowDown') setAct(act + 1);
    else if (k === 'ArrowUp') setAct(act - 1);
    else if (k === 'Home') setAct(0);
    else if (k === 'End') setAct(opts.length - 1);
    else if (k === 'Enter' || k === ' ') choose(opts[act]);
    else if (k === 'Escape') close();
    else if (k === 'Tab') { close(false); return; }
    else if (k.length === 1) {
      const now = Date.now(); typed = now - typedAt > 600 ? k : typed + k; typedAt = now;
      const i = opts.findIndex((o) => o.textContent.trim().toLowerCase().startsWith(typed.toLowerCase()));
      if (i >= 0) setAct(i);
      return;
    } else return;
    e.preventDefault(); e.stopPropagation();
  });
  list.addEventListener('click', (e) => { const o = e.target.closest('[role=option]'); if (o) choose(o); });
  list.addEventListener('pointermove', (e) => { const o = e.target.closest('[role=option]'); if (o) setAct(opts.indexOf(o)); });
  list.addEventListener('focusout', (e) => { if (!list.contains(e.relatedTarget) && e.relatedTarget !== btn) close(false); });
  sync();
  return onLangChange(sync);
}

// ── account chip (Google Identity Services is loaded lazily, never during page load) ─────
let authMod = null;
const loadAuth = () => (authMod ||= import('./auth.js').then((m) => { m.initAuth({ onChange: renderAccount }); return m; }));
function renderAccount(profile) {
  const name = $('acct-name'), ico = $('acct-ico'), btn = $('acct');
  btn.querySelector('img')?.remove();
  if (profile) {
    name.removeAttribute('data-i18n'); name.textContent = profile.given_name || profile.name || '';
    if (profile.picture) {
      const img = new Image(30, 30); img.className = 'avatar'; img.alt = ''; img.referrerPolicy = 'no-referrer'; img.src = profile.picture;
      img.onerror = () => { img.remove(); ico.hidden = false; };
      ico.hidden = true; btn.prepend(img);
    }
  } else { name.dataset.i18n = 'signin'; name.textContent = t('signin'); ico.hidden = false; }
  $('signout').hidden = !profile; $('gbtn').hidden = !!profile;
  $('acct-msg').textContent = profile ? `${profile.name || ''}${profile.email ? ' · ' + profile.email : ''}` : t('signin_hint');
  if (profile) $('acct-msg').removeAttribute('data-i18n'); else $('acct-msg').dataset.i18n = 'signin_hint';
  renderBest(profile);
}
function renderBest(profile = store.json(K.profile)) {
  const s = store.json(K.scores, {})[profile?.sub || 'guest'];
  $('best').textContent = s && s.best > 0 ? t('best', { n: s.best.toLocaleString() }) : ''; // space is reserved in CSS (no layout shift)
}
const pop = $('acct-pop'), acct = $('acct');
const closePop = () => { pop.hidden = true; acct.setAttribute('aria-expanded', 'false'); };
acct.addEventListener('click', async () => {
  if (!pop.hidden) return closePop();
  pop.hidden = false; acct.setAttribute('aria-expanded', 'true');
  const m = await loadAuth();
  if (!m.getProfile()) {
    const ok = await m.renderButton($('gbtn'));
    if (ok) m.promptOneTap(); else if (!pop.hidden) $('acct-msg').textContent = t('signin_blocked');
  }
});
$('signout').addEventListener('click', async () => { (await loadAuth()).signOut(); closePop(); });
d.addEventListener('pointerdown', (e) => { if (!pop.hidden && !pop.contains(e.target) && !acct.contains(e.target)) closePop(); });
d.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !pop.hidden) { closePop(); acct.focus(); } });
// First real user interaction → load GIS + One Tap (keeps third-party code out of the initial load).
{
  const kick = () => {
    for (const ev of ['pointerdown', 'keydown', 'touchstart']) removeEventListener(ev, kick, true);
    if (!store.json(K.profile)) (window.requestIdleCallback || setTimeout)(() => loadAuth().then((m) => m.promptOneTap()));
  };
  for (const ev of ['pointerdown', 'keydown', 'touchstart']) addEventListener(ev, kick, { capture: true, passive: true });
}
{ const p = store.json(K.profile); if (p) renderAccount(p); else renderBest(null); }

// ── start ─────────────────────────────────────────────────────────────────────
const startBtn = $('start');
let starting = false;
async function start(mission = null) {
  if (starting) return;
  if (typeof mission !== 'string') mission = null; // click events
  starting = true; startBtn.setAttribute('aria-busy', 'true');
  // Fullscreen + orientation lock must be requested synchronously inside the user gesture.
  const fs = root.requestFullscreen || root.webkitRequestFullscreen;
  const fsDone = fs ? Promise.resolve(fs.call(root, { navigationUI: 'hide' })).catch(() => {}) : Promise.resolve();
  fsDone.then(() => screen.orientation?.lock?.('landscape')).catch(() => {});
  let app;
  try {
    app = await import('./app.js');
    await app.startGame({ mock: params.get('mock') === '1', setTheme, getTheme, mountLangPicker, mission, play: start });
  } catch (err) {
    console.warn('[boot] failed to start', err);
    // Tear the half-started game down (app keeps a live instance otherwise and every later Start would be ignored).
    try { app?.quit(); } catch (e) { console.warn('[boot] cleanup failed', e); }
    root.classList.remove('playing'); $('game').hidden = true;
    try { if (d.fullscreenElement || d.webkitFullscreenElement) Promise.resolve((d.exitFullscreen || d.webkitExitFullscreen)?.call(d)).catch(() => {}); } catch { /* noop */ }
  } finally { starting = false; startBtn.removeAttribute('aria-busy'); }
}
startBtn.addEventListener('click', () => start());
// Missions / ranking (missions.js is only fetched when one of these is used).
const loadMissions = () => import('./missions.js');
$('missions-btn').addEventListener('click', () => loadMissions().then((m) => m.openMenu({ play: start })).catch((err) => console.warn('[boot] missions failed', err)));
$('ranking-btn').addEventListener('click', () => loadMissions().then((m) => m.openRanking()).catch((err) => console.warn('[boot] ranking failed', err)));
for (const b of [$('missions-btn'), $('ranking-btn')]) b.addEventListener('pointerenter', () => { loadMissions().then((m) => m.loadCss()).catch(() => {}); }, { once: true });
d.addEventListener('kd:title', () => renderBest());
// Warm the HTTP cache for the game shell when the player shows intent.
startBtn.addEventListener('pointerenter', () => {
  for (const href of ['js/app.js', 'js/hud.js', 'js/live.js']) {
    const l = d.createElement('link'); l.rel = 'modulepreload'; l.href = ROOT + href; d.head.append(l);
  }
}, { once: true });

// ── PWA install + service worker ──────────────────────────────────────────────
let installEvt = null;
addEventListener('beforeinstallprompt', (e) => { e.preventDefault(); installEvt = e; $('install').hidden = false; });
$('install').addEventListener('click', async () => {
  if (!installEvt) return;
  installEvt.prompt(); await installEvt.userChoice.catch(() => {});
  installEvt = null; $('install').hidden = true;
});
addEventListener('appinstalled', () => { $('install').hidden = true; });
{
  const local = /^(localhost|127\.|\[::1\])/.test(location.host);
  if ('serviceWorker' in navigator && params.get('mock') !== '1' && params.get('sw') !== '0' && (!local || params.get('sw') === '1')) {
    const reg = () => navigator.serviceWorker.register(`${ROOT}sw.js`, { scope: ROOT }).catch(() => {});
    if (d.readyState === 'complete') setTimeout(reg, 1500); else addEventListener('load', () => setTimeout(reg, 1500), { once: true });
  }
}

// ── i18n ────────────────────────────────────────────────────────────────────
mountLangPicker($('lp-btn'), $('lp-list'), { flag: $('lp-flag'), cur: $('lp-cur') });
onLangChange(() => { renderAccount(authMod ? store.json(K.profile) : store.json(K.profile)); });
{
  const l = root.dataset.lang;
  setLang(LOCALES.includes(l) ? l : 'en', { persist: params.has('lang') });
}
if (params.get('autostart') === '1' && params.get('mock') === '1') start(/^[a-z0-9_]{1,32}$/.test(params.get('mission') || '') ? params.get('mission') : null);
