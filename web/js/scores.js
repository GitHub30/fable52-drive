// Online leaderboard client (Cloudflare Worker, see SCORES_API in config.js). Loaded lazily by missions.js / app.js.
// Everything here is best-effort: the game never waits on it, and every failure resolves to { ok:false, error }.
import { SCORES_API, NICK_MAX, K, store } from './config.js';
import { getProfile } from './auth.js';
import { cleanNick as clean } from './nick.js';

export const BOARD_RE = /^[a-z0-9_]{1,32}$/;
const TIMEOUT_MS = 6000;
const CACHE_MS = 30000;
const cache = new Map(); // board → { at, scores }

/** Leaderboard names: the same rule as the Worker (see nick.js), so the name we post is the name the board shows. */
export const cleanNick = (s) => clean(s, NICK_MAX);
export const getNick = () => cleanNick(store.get(K.nick, ''));
/** Store a nickname. A name that cleans to nothing is rejected ('' returned, the stored nickname is kept). */
export const setNick = (v) => { v = cleanNick(v); if (v) store.set(K.nick, v); return v; };
/** The name shown on the leaderboard: the Google given name when signed in, else the nickname ('' = none yet). */
export function playerName() {
  const p = getProfile();
  return cleanNick(p?.given_name || p?.name || '') || getNick();
}

async function call(path, init = {}) {
  const { keepalive = false } = init;
  if (typeof navigator !== 'undefined' && navigator.onLine === false) return { ok: false, error: 'offline' };
  // A keepalive request (sent while the page is being hidden / unloaded) must not be aborted by our timer.
  const ctl = new AbortController(), timer = keepalive ? 0 : setTimeout(() => ctl.abort(), TIMEOUT_MS);
  try {
    const res = await fetch(`${SCORES_API}${path}`, { ...init, ...(keepalive ? {} : { signal: ctl.signal }), mode: 'cors', credentials: 'omit' });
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
  const r = await call(`/scores?mission=${encodeURIComponent(board)}&limit=${Math.max(1, Math.min(50, limit | 0))}`, fresh ? { cache: 'no-store' } : {});
  if (!r.ok) return { ok: false, error: r.error, scores: hit?.scores || [] };
  const scores = (Array.isArray(r.body.scores) ? r.body.scores : [])
    .map((s) => ({ name: cleanNick(s?.name) || '???', score: Math.round(num(s?.score)), timeMs: Math.round(num(s?.timeMs)), stars: Math.max(0, Math.min(3, num(s?.stars) | 0)), at: num(s?.at) }))
    .sort((a, b) => b.score - a.score || a.timeMs - b.timeMs);
  cache.set(board, { at: Date.now(), scores });
  return { ok: true, scores };
}

/** → { ok, rank } (rank: 1-based or null). Never throws. `keepalive`: the request outlives the page (pagehide). */
export async function submitScore({ board, name, score, timeMs, stars }, { keepalive = false } = {}) {
  name = cleanNick(name);
  if (!BOARD_RE.test(board) || !name) return { ok: false, error: !name ? 'no_name' : 'bad_board' };
  const payload = {
    mission: board, name,
    score: Math.max(0, Math.min(100000, Math.round(num(score)))),
    timeMs: Math.max(0, Math.round(num(timeMs))),
    stars: Math.max(0, Math.min(3, Math.round(num(stars)))),
  };
  // keepalive: a CORS-safelisted content type (no preflight, which a page that is going away may never get to finish);
  // the Worker parses the body as JSON either way.
  const r = await call('/scores', { method: 'POST', keepalive, headers: { 'Content-Type': keepalive ? 'text/plain;charset=UTF-8' : 'application/json' }, body: JSON.stringify(payload) });
  if (!r.ok) return { ok: false, error: r.error };
  cache.delete(board);
  if (r.body.ok === false) return { ok: false, error: r.body.error || 'rejected' };
  const rank = Number.isInteger(r.body.rank) && r.body.rank > 0 ? r.body.rank : null;
  return { ok: true, rank };
}

let freeInFlight = 0; // highest free-drive score sent during this page's life (pagehide + quit must not post it twice)
/** Free drive: submit the session score when it beats what this device already sent. Fire-and-forget.
 *  `keepalive`: called while the page is being hidden or unloaded (the request survives the page). */
export function submitFreeBest(score, { keepalive = false } = {}) {
  score = Math.min(100000, Math.round(score || 0));
  const name = playerName();
  if (!name || score <= 0 || score <= Math.max(freeInFlight, num(store.get(K.freeSubmitted, 0)))) return Promise.resolve({ ok: false, error: 'skipped' });
  freeInFlight = score;
  return submitScore({ board: 'free', name, score, timeMs: 0, stars: 0 }, { keepalive }).then((r) => {
    if (r.ok) store.set(K.freeSubmitted, String(score));
    else if (freeInFlight === score) freeInFlight = 0; // failed: a later attempt may retry it
    return r;
  });
}
