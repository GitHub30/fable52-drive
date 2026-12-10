// Google One Tap / Sign in with Google (Google Identity Services), loaded lazily.
// No backend: the ID token is decoded client-side only to show a name/avatar and to key local scores.
import { GOOGLE_CLIENT_ID, GIS_SRC, K, store } from './config.js';
import { getLang } from './i18n.js';

let gisPromise = null, initialized = false, onChange = () => {};
const subs = new Set();

export const getProfile = () => store.json(K.profile);
export const onAuthChange = (fn) => { subs.add(fn); return () => subs.delete(fn); };
const emit = () => { const p = getProfile(); onChange(p); for (const fn of subs) fn(p); };

function loadGis() {
  return (gisPromise ||= new Promise((resolve) => {
    if (window.google?.accounts?.id) return resolve(true);
    if (!navigator.onLine) return resolve(false);
    const s = document.createElement('script');
    s.src = GIS_SRC; s.async = true; s.defer = true;
    s.onload = () => resolve(!!window.google?.accounts?.id);
    s.onerror = () => { gisPromise = null; resolve(false); }; // blocked by an extension / offline
    document.head.append(s);
  }));
}

export function decodeJwt(token) {
  const b64 = token.split('.')[1].replace(/-/g, '+').replace(/_/g, '/');
  const bytes = Uint8Array.from(atob(b64 + '='.repeat((4 - (b64.length % 4)) % 4)), (c) => c.charCodeAt(0));
  return JSON.parse(new TextDecoder().decode(bytes));
}

function onCredential(resp) {
  try {
    const c = decodeJwt(resp.credential);
    if (c.aud !== GOOGLE_CLIENT_ID || (c.exp && c.exp * 1000 < Date.now() - 300e3)) return;
    store.setJson(K.profile, { sub: c.sub, name: c.name, given_name: c.given_name, picture: c.picture, email: c.email });
    emit();
  } catch (err) { console.warn('[auth] bad credential', err); }
}

async function ensureInit() {
  if (!(await loadGis())) return false;
  if (!initialized) {
    try {
      google.accounts.id.initialize({
        client_id: GOOGLE_CLIENT_ID,
        callback: onCredential,
        auto_select: true,
        cancel_on_tap_outside: true,
        use_fedcm_for_prompt: true,
        use_fedcm_for_button: true,
        itp_support: true,
        context: 'signin',
        ux_mode: 'popup',
      });
      initialized = true;
    } catch (err) { console.warn('[auth] init failed', err); return false; }
  }
  return true;
}

export function initAuth(opts = {}) { if (opts.onChange) onChange = opts.onChange; }

/** Show One Tap. FedCM-compatible: no reliance on the deprecated prompt-moment notification getters. */
export async function promptOneTap() {
  if (getProfile() || !(await ensureInit())) return false;
  try { google.accounts.id.prompt(); return true; } catch { return false; }
}

/** Render the official button as the explicit fallback. Resolves false when GIS is blocked. */
export async function renderButton(el) {
  if (!(await ensureInit())) return false;
  try {
    el.textContent = '';
    google.accounts.id.renderButton(el, {
      type: 'standard', theme: document.documentElement.dataset.theme === 'dark' ? 'filled_black' : 'outline',
      size: 'large', shape: 'pill', text: 'signin_with', logo_alignment: 'left',
      locale: { zh: 'zh_CN' }[getLang()] || getLang(), width: Math.min(288, el.clientWidth || 288),
    });
    return true;
  } catch { return false; }
}

export function signOut() {
  const p = getProfile();
  store.set(K.profile, null);
  try { window.google?.accounts?.id?.disableAutoSelect(); } catch { /* not loaded */ }
  emit();
}

// ── per-user local scores ────────────────────────────────────────────────────
const uid = () => getProfile()?.sub || 'guest';
export function getScores() { return store.json(K.scores, {})[uid()] || { best: 0, trips: 0, byDest: {} }; }
/** Returns true when `score` is a new personal best. */
export function recordScore(score, { arrivedAt = null } = {}) {
  const all = store.json(K.scores, {}), s = all[uid()] || { best: 0, trips: 0, byDest: {} };
  score = Math.round(score);
  const isBest = score > (s.best || 0);
  if (isBest) s.best = score;
  if (arrivedAt) { s.trips = (s.trips || 0) + 1; s.byDest ||= {}; s.byDest[arrivedAt] = Math.max(s.byDest[arrivedAt] || 0, score); }
  s.updated = Date.now();
  all[uid()] = s; store.setJson(K.scores, all);
  return isBest;
}
