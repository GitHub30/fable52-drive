// Online leaderboard client (Cloudflare Worker, see SCORES_API in config.js). Loaded lazily by missions.js / app.js.
// Everything here is best-effort: the game never waits on it, and every failure resolves to { ok:false, error }.
import { SCORES_API, NICK_MAX, K, store } from './config.js';
import { getProfile } from './auth.js';

export const BOARD_RE = /^[a-z0-9_]{1,32}$/;
const TIMEOUT_MS = 6000;
const CACHE_MS = 30000;
const cache = new Map(); // board → { at, scores }

/** Leaderboard names: NFKC, no control / markup characters, collapsed spaces, ≤ NICK_MAX characters. */
export function cleanNick(s) {
  const v = String(s ?? '').normalize('NFKC').replace(/[\p{C}<>"'`\\]/gu, '').replace(/\s+/g, ' ').trim();
  return [...v].slice(0, NICK_MAX).join('').trim();
}
export const getNick = () => cleanNick(store.get(K.nick, ''));
export const setNick = (v) => { v = cleanNick(v); store.set(K.nick, v || null); return v; };
/** The name shown on the leaderboard: the Google given name when signed in, else the nickname ('' = none yet). */
export function playerName() {
  const p = getProfile();
  return cleanNick(p?.given_name || p?.name || '') || getNick();
}

async function call(path, init = {}) {
  if (typeof navigator !== 'undefined' && navigator.onLine === false) return { ok: false, error: 'offline' };
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(`${SCORES_API}${path}`, { ...init, signal: ctl.signal, mode: 'cors', credentials: 'omit' });
    let body = null;
    try { body = await res.json(); } catch { /* not JSON */ }
    if (!res.ok) return { ok: false, status: res.status, error: (body && body.error) || (res.status === 429 ? 'rate_limited' : `http_${res.status}`) };
    return { ok: true, body: body || {} };
  } catch (err) {
    return { ok: false, error: err?.name === 'AbortError' ? 'timeout' : 'network' };
  } finally { clearTimeout(timer); }
}

const num = (v, d = 0) => (Number.isFinite(Number(v)) ? Number(v) : d);
/** → { ok, scores:[{name, score, timeMs, stars, at}] } sorted by score desc, time asc. */
export async function fetchScores(board, { limit = 50, fresh = false } = {}) {
  if (!BOARD_RE.test(board)) return { ok: false, error: 'bad_board', scores: [] };
  const hit = cache.get(board);
  if (!fresh && hit && Date.now() - hit.at < CACHE_MS) return { ok: true, scores: hit.scores };
  const r = await call(`/scores?mission=${encodeURIComponent(board)}&limit=${Math.max(1, Math.min(50, limit | 0))}`);
  if (!r.ok) return { ok: false, error: r.error, scores: hit?.scores || [] };
  const scores = (Array.isArray(r.body.scores) ? r.body.scores : [])
    .map((s) => ({ name: cleanNick(s?.name) || '???', score: Math.round(num(s?.score)), timeMs: Math.round(num(s?.timeMs)), stars: Math.max(0, Math.min(3, num(s?.stars) | 0)), at: num(s?.at) }))
    .sort((a, b) => b.score - a.score || a.timeMs - b.timeMs);
  cache.set(board, { at: Date.now(), scores });
  return { ok: true, scores };
}

/** → { ok, rank } (rank: 1-based or null). Never throws. */
export async function submitScore({ board, name, score, timeMs, stars }) {
  name = cleanNick(name);
  if (!BOARD_RE.test(board) || !name) return { ok: false, error: !name ? 'no_name' : 'bad_board' };
  const payload = {
    mission: board, name,
    score: Math.max(0, Math.min(100000, Math.round(num(score)))),
    timeMs: Math.max(0, Math.round(num(timeMs))),
    stars: Math.max(0, Math.min(3, Math.round(num(stars)))),
  };
  const r = await call('/scores', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(payload) });
  if (!r.ok) return { ok: false, error: r.error };
  cache.delete(board);
  if (r.body.ok === false) return { ok: false, error: r.body.error || 'rejected' };
  const rank = Number.isInteger(r.body.rank) && r.body.rank > 0 ? r.body.rank : null;
  return { ok: true, rank };
}

/** Free drive: submit the session score when it beats what this device already sent. Fire-and-forget. */
export function submitFreeBest(score) {
  score = Math.round(score || 0);
  const name = playerName();
  if (!name || score <= 0 || score <= num(store.get(K.freeSubmitted, 0))) return Promise.resolve({ ok: false, error: 'skipped' });
  return submitScore({ board: 'free', name, score, timeMs: 0, stars: 0 }).then((r) => {
    if (r.ok) store.set(K.freeSubmitted, String(score));
    return r;
  });
}
