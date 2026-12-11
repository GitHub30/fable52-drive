import { DurableObject } from 'cloudflare:workers';
// Cloudflare Worker for the game:
//   /live    WebSocket relay to the Gemini Live API for players who have not set their own key.
//   /scores  mission leaderboards (D1 database bound as DB, schema in schema.sql).
// The key lives only in the Worker secret GEMINI_API_KEY (never in this repo or in the browser).
//
//   wss://<worker>/live  ->  wss://generativelanguage.googleapis.com/ws/...BidiGenerateContent?key=<secret>
//
// Only pages served from the game's origins may connect (browser Origin check). Close codes and reasons are
// passed through so the client can still tell quota / bad-request failures apart.
// The Origin header is easy to forge outside a browser, so /live also only relays the game's own setup (allow-listed
// model and function declarations), caps a session at 20 minutes and rate-limits new sockets per IP (per isolate).
const UPSTREAM = 'https://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent';
const ALLOWED = [/^https:\/\/github30\.github\.io$/, /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/];
const MAX_MSG = 1 << 20; // 1 MiB per client frame (audio chunks are a few KB)

// ── /live guard rails (no bindings needed; the rate limit is best effort, per isolate) ──
// Only the game's own setup is relayed: the models of LIVE_MODELS in web/js/config.js (gemini-4-live first; the rest are
// the client's fallbacks when a model is unavailable) and only the functions Akari declares (web/js/persona.js TOOLS).
const LIVE_MODELS_OK = new Set([
  'models/gemini-4-live', 'models/gemini-3.8-live', 'models/gemini-3.1-flash-live-preview', 'models/gemini-2.5-flash-native-audio-latest',
]);
const TOOL_NAMES_OK = new Set([
  'start_driving', 'stop_car', 'emergency_stop', 'set_speed', 'faster', 'slower', 'turn_left', 'turn_right', 'go_straight', 'u_turn',
  'pull_over', 'reverse', 'turn_signal', 'horn', 'headlights', 'navigate_to', 'look_at', 'emote', 'get_driving_state',
]);
// Setup fields the client sends (web/js/live.js buildSetup); anything else is dropped before it reaches Gemini.
const SETUP_KEYS = ['model', 'generationConfig', 'systemInstruction', 'tools', 'inputAudioTranscription', 'outputAudioTranscription',
  'realtimeInputConfig', 'sessionResumption', 'contextWindowCompression'];
const MAX_SETUP = 64 * 1024;         // the setup frame (system prompt + declarations) is ~15 KB
const MAX_SESSION_MS = 20 * 60 * 1000; // one relayed socket lives at most 20 min (the client resumes with its handle)
const SETUP_WAIT_MS = 10000;          // the client sends its setup right after open
const RATE_WINDOW_MS = 10 * 60 * 1000, RATE_MAX = 20, MAX_CONCURRENT = 3; // per IP: new sockets per window, open at once
const ipLive = new Map(); // ip → { starts: number[], open: number }

function liveAdmit(ip, now = Date.now()) {
  if (ipLive.size > 5000) for (const [k, v] of ipLive) if (!v.open && !v.starts.some((t) => now - t < RATE_WINDOW_MS)) ipLive.delete(k);
  const e = ipLive.get(ip) || { starts: [], open: 0 };
  e.starts = e.starts.filter((t) => now - t < RATE_WINDOW_MS);
  ipLive.set(ip, e);
  if (e.open >= MAX_CONCURRENT || e.starts.length >= RATE_MAX) return null;
  e.starts.push(now); e.open++;
  let done = false;
  return () => { if (!done) { done = true; e.open = Math.max(0, e.open - 1); } };
}

/** First client frame → the setup JSON to forward, or { error } (close reason). */
function checkSetup(data) {
  if (typeof data !== 'string') return { error: 'setup must be a text frame' };
  if (data.length > MAX_SETUP) return { error: 'setup too large' };
  let msg;
  try { msg = JSON.parse(data); } catch { return { error: 'setup is not JSON' }; }
  const setup = msg && typeof msg === 'object' && !Array.isArray(msg) ? msg.setup : null;
  if (!setup || typeof setup !== 'object' || Object.keys(msg).length !== 1) return { error: 'first frame must be a setup' };
  if (!LIVE_MODELS_OK.has(setup.model)) return { error: 'model not allowed by proxy' };
  const out = {};
  for (const k of SETUP_KEYS) if (setup[k] !== undefined) out[k] = setup[k];
  // Tools: only function declarations of the game's own functions (no search / code execution / URL context…).
  const decls = [];
  for (const t of Array.isArray(setup.tools) ? setup.tools : []) {
    for (const f of Array.isArray(t?.functionDeclarations) ? t.functionDeclarations : []) {
      if (f && typeof f === 'object' && TOOL_NAMES_OK.has(f.name)) decls.push(f);
    }
  }
  if (decls.length) out.tools = [{ functionDeclarations: decls }]; else delete out.tools;
  return { json: JSON.stringify({ setup: out }) };
}
const isSetupFrame = (data) => typeof data === 'string' && /^\s*\{\s*"setup"\s*:/.test(data);

const okCode = (c) => (c === 1000 || (c >= 1001 && c <= 1014 && ![1004, 1005, 1006].includes(c)) || (c >= 3000 && c <= 4999) ? c : 1011);
const cut = (s) => String(s || '').slice(0, 120); // close reasons are limited to 123 bytes

// ── /scores ──
// Mission ids of web/js/missions.js MISSIONS (+ the free-drive board). Keep in sync with it.
// limit / par in seconds as in MISSIONS; minMs: fastest plausible clear; acc: the mission scores distance accuracy
// (odometer / pullover kinds, up to +1000); lights: +300 headlight bonus; parStars: 3 stars need a time within par.
const MISSIONS = {
  first_100m: { limit: 120, par: 45, minMs: 5000, acc: true },
  herbis_tea: { limit: 240, par: 120, minMs: 10000, parStars: true },
  signal_x4: { limit: 300, par: 150, minMs: 10000, parStars: true },
  zigzag: { limit: 300, par: 150, minMs: 10000, parStars: true },
  hep_rush: { limit: 210, par: 120, minMs: 10000, parStars: true },
  night_shinchi: { limit: 300, par: 150, minMs: 10000, parStars: true, lights: true },
  sky_rendezvous: { limit: 480, par: 270, minMs: 10000, parStars: true },
  ohatsu_pullover: { limit: 300, par: 150, minMs: 10000, acc: true },
  umeda_loop: { limit: 900, par: 540, minMs: 60000, parStars: true },
};
const FREE = 'free';
const FREE_MAX = 100000;
const knownBoard = (m) => m === FREE || Object.hasOwn(MISSIONS, m);
/** Is this result possible at all? Mirrors MissionRun.finish() in web/js/missions.js (score formula and star rules). */
function plausible(mission, score, timeMs, stars) {
  if (mission === FREE) return stars === 0 && timeMs === 0 && score > 0 && score <= FREE_MAX;
  if (!knownBoard(mission)) return false;
  const m = MISSIONS[mission];
  if (stars < 1 || stars > 3) return false;                       // only cleared missions are submitted
  if (timeMs < m.minMs || timeMs > m.limit * 1000 + 2000) return false;
  if (m.parStars && stars === 3 && timeMs > m.par * 1000 + 1000) return false;
  const timeBonus = Math.max(0, Math.round((1 - timeMs / (m.limit * 1000)) * 1500));
  const max = 1000 + stars * 500 + timeBonus + 2000 + (m.acc ? 1000 : 0) + (m.lights ? 300 : 0);
  return score >= 0 && score <= max + 1;
}

const cors = (origin) => ({
  'Access-Control-Allow-Origin': origin, 'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type', 'Access-Control-Max-Age': '86400', Vary: 'Origin',
});
const json = (obj, status, origin) => new Response(JSON.stringify(obj), { status, headers: { 'content-type': 'application/json', ...cors(origin) } });
// Leaderboard names. SAME RULE as cleanNick() in web/js/nick.js (the client cleans before posting and when matching
// its own row): NFKC, only letters / marks / digits / space . _ - ・, spaces collapsed, at most 16 code points.
const NICK_MAX = 16;
const cleanName = (s) => {
  const v = String(s ?? '').normalize('NFKC').replace(/[^\p{L}\p{M}\p{N} ._\-・]/gu, ' ').replace(/\s+/g, ' ').trim();
  return [...v].slice(0, NICK_MAX).join('').trim();
};
const int = (v, lo, hi) => (Number.isInteger(v) && v >= lo && v <= hi ? v : null);

async function ipHash(req) {
  const ip = req.headers.get('CF-Connecting-IP') || '0';
  const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode('kd-scores:' + ip));
  return [...new Uint8Array(buf)].slice(0, 12).map((b) => b.toString(16).padStart(2, '0')).join('');
}

const BEST = `SELECT name, score, time_ms AS timeMs, stars, at FROM (
  SELECT *, ROW_NUMBER() OVER (PARTITION BY name ORDER BY score DESC, time_ms ASC) AS rn FROM scores WHERE mission = ?1
) WHERE rn = 1 ORDER BY score DESC, time_ms ASC LIMIT ?2`;

async function scores(req, env, url, origin) {
  if (req.method === 'OPTIONS') return new Response(null, { status: 204, headers: cors(origin) });
  if (!env.DB) return json({ ok: false, error: 'not configured' }, 503, origin);
  if (req.method === 'GET') {
    const mission = url.searchParams.get('mission') || '';
    if (!knownBoard(mission)) return json({ ok: false, error: 'bad mission' }, 400, origin);
    const limit = Math.min(100, Math.max(1, parseInt(url.searchParams.get('limit') || '50', 10) || 50));
    const { results } = await env.DB.prepare(BEST).bind(mission, limit).all();
    return new Response(JSON.stringify({ scores: results }), { headers: { 'content-type': 'application/json', 'Cache-Control': 'public, max-age=15', ...cors(origin) } });
  }
  if (req.method !== 'POST') return json({ ok: false, error: 'method' }, 405, origin);
  if ((req.headers.get('content-length') | 0) > 2048) return json({ ok: false, error: 'too large' }, 413, origin);
  let b;
  try { b = await req.json(); } catch { return json({ ok: false, error: 'bad json' }, 400, origin); }
  const mission = String(b?.mission || ''), name = cleanName(b?.name);
  const score = int(b?.score, 0, FREE_MAX), timeMs = int(b?.timeMs, 0, 86400000), stars = int(b?.stars, 0, 3);
  if (!knownBoard(mission) || !name || score === null || timeMs === null || stars === null) return json({ ok: false, error: 'invalid' }, 400, origin);
  if (!plausible(mission, score, timeMs, stars)) return json({ ok: false, error: 'implausible' }, 400, origin);
  const ip = await ipHash(req), now = Date.now();
  const recent = await env.DB.prepare('SELECT COUNT(*) AS n FROM scores WHERE ip = ?1 AND at > ?2').bind(ip, now - 10 * 60 * 1000).first();
  if ((recent?.n || 0) >= 20) return json({ ok: false, error: 'rate limited' }, 429, origin);
  await env.DB.prepare('INSERT INTO scores (mission, name, score, time_ms, stars, at, ip) VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7)')
    .bind(mission, name, score, timeMs, stars, now, ip).run();
  const { results } = await env.DB.prepare(BEST).bind(mission, 100).all();
  const i = results.findIndex((r) => r.name === name && r.score === score && r.timeMs === timeMs);
  return json({ ok: true, rank: i >= 0 ? i + 1 : null }, 200, origin);
}

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const origin = req.headers.get('Origin') || '';
    if (url.pathname === '/' || url.pathname === '/health') return new Response('ok', { headers: { 'content-type': 'text/plain' } });
    if (url.pathname === '/scores') {
      if (!ALLOWED.some((r) => r.test(origin))) return new Response('forbidden origin', { status: 403 });
      try { return await scores(req, env, url, origin); } catch (e) { return json({ ok: false, error: 'server' }, 500, origin); }
    }
    if (url.pathname !== '/live') return new Response('not found', { status: 404 });
    if (!ALLOWED.some((r) => r.test(origin))) return new Response('forbidden origin', { status: 403 });
    if ((req.headers.get('Upgrade') || '').toLowerCase() !== 'websocket') return new Response('expected websocket', { status: 426 });
    if (!env.GEMINI_API_KEY) return new Response('proxy not configured', { status: 503 });

    // Per-IP budget. A refusal is still a WebSocket close with a reason, so the game can tell the player (its
    // closeKind() maps "rate limit" to the quota message) instead of retrying blindly.
    const release = liveAdmit(req.headers.get('CF-Connecting-IP') || '0');
    if (!release) {
      const [c, s] = Object.values(new WebSocketPair());
      console.log(JSON.stringify({ ev: 'live_refused', reason: 'rate' }));
      s.accept(); s.close(1013, 'proxy rate limit exceeded, try again later');
      return new Response(null, { status: 101, webSocket: c });
    }

    // Gemini refuses some Cloudflare locations ("User location is not supported", e.g. a player in Japan whose ISP
    // routes to the Hong Kong data centre). Then the upstream socket is opened by the LiveRelay Durable Object, which
    // is pinned to western North America; colos that failed once go there directly for the rest of the isolate's life.
    const colo = req.cf?.colo || '';
    let viaRelay = (badColos.has(colo) || url.searchParams.get('relay') === '1') && !!env.LIVE; // ?relay=1: force it (diagnostics)
    let server;
    try { server = await openUpstream(env, viaRelay); }
    catch (e) { release(); console.log(JSON.stringify({ ev: 'live_refused', reason: 'upstream', colo, err: String(e).slice(0, 120) })); return new Response('upstream refused', { status: 502 }); }

    const [client, mine] = Object.values(new WebSocketPair());
    mine.accept();
    let open = true, setupDone = false, setupJson = '', gotUpstream = false;
    const timers = [];
    const t0 = Date.now();
    let model = '', side = '';
    const closeBoth = (code, reason) => {
      if (!open) return;
      open = false; release();
      // Diagnostics for Workers Logs: no IP, no content; only how and why the session ended.
      console.log(JSON.stringify({ ev: 'live_close', side, code, reason: cut(reason), setupDone, model, colo, viaRelay, ms: Date.now() - t0 }));
      for (const t of timers) clearTimeout(t);
      try { mine.close(okCode(code), cut(reason)); } catch { /* already closed */ }
      try { server.close(okCode(code), cut(reason)); } catch { /* already closed */ }
    };
    const attach = (sv) => {
      sv.addEventListener('message', (ev) => { if (sv !== server) return; gotUpstream = true; try { mine.send(ev.data); } catch { closeBoth(1011, 'client send failed'); } });
      sv.addEventListener('close', async (ev) => {
        if (sv !== server || !open) return;
        if (!gotUpstream && !viaRelay && env.LIVE && /location is not supported/i.test(ev.reason || '')) {
          badColos.add(colo); viaRelay = true;
          console.log(JSON.stringify({ ev: 'live_reroute', colo }));
          try { server = await openUpstream(env, true); } catch (e) { side = 'upstream'; return closeBoth(1011, 'relay unavailable'); }
          attach(server);
          if (setupJson) try { server.send(setupJson); } catch { closeBoth(1011, 'upstream send failed'); }
          return;
        }
        side ||= 'upstream'; closeBoth(ev.code, ev.reason);
      });
      sv.addEventListener('error', () => { if (sv !== server) return; side ||= 'upstream'; closeBoth(1011, 'upstream error'); });
    };
    attach(server);
    timers.push(setTimeout(() => { if (!setupDone) closeBoth(1008, 'no setup received'); }, SETUP_WAIT_MS));
    timers.push(setTimeout(() => closeBoth(1000, 'proxy session time limit'), MAX_SESSION_MS));
    mine.addEventListener('message', (ev) => {
      if (!open) return;
      const size = typeof ev.data === 'string' ? ev.data.length : ev.data.byteLength;
      if (size > MAX_MSG) return closeBoth(1009, 'message too large');
      let data = ev.data;
      if (!setupDone) {
        const r = checkSetup(data);
        if (r.error) return closeBoth(1008, r.error);
        setupDone = true; data = setupJson = r.json; model = String(JSON.parse(data).setup.model || '');
      } else if (isSetupFrame(data)) return closeBoth(1008, 'only one setup per session');
      try { server.send(data); } catch { /* a reroute is in progress or the socket is gone; close handlers decide */ }
    });
    mine.addEventListener('close', (ev) => { side ||= 'client'; closeBoth(ev.code, ev.reason); });
    mine.addEventListener('error', () => { side ||= 'client'; closeBoth(1011, 'client error'); });

    return new Response(null, { status: 101, webSocket: client });
  },
};

const badColos = new Set(); // Cloudflare colos whose egress Gemini refused (per isolate)

/** An accepted WebSocket to Gemini Live: directly from this colo, or through the LiveRelay Durable Object. */
async function openUpstream(env, viaRelay) {
  const up = viaRelay
    ? await env.LIVE.get(env.LIVE.newUniqueId(), { locationHint: 'wnam' }).fetch('https://relay/live', { headers: { Upgrade: 'websocket' } })
    : await fetch(`${UPSTREAM}?key=${encodeURIComponent(env.GEMINI_API_KEY)}`, { headers: { Upgrade: 'websocket' } });
  const ws = up.webSocket;
  if (!ws) throw new Error('status ' + up.status);
  ws.accept();
  return ws;
}

/** Durable Object (western North America): a plain pipe between the Worker and Gemini Live. All checks, limits and
 *  logging stay in the Worker; this only exists so the upstream connection comes from a location Gemini serves. */
export class LiveRelay extends DurableObject {
  async fetch() {
    const up = await fetch(`${UPSTREAM}?key=${encodeURIComponent(this.env.GEMINI_API_KEY)}`, { headers: { Upgrade: 'websocket' } });
    const server = up.webSocket;
    if (!server) return new Response('upstream refused', { status: 502 });
    server.accept();
    const [client, mine] = Object.values(new WebSocketPair());
    mine.accept();
    let open = true;
    const close = (code, reason) => {
      if (!open) return; open = false;
      try { mine.close(okCode(code), cut(reason)); } catch { /* closed */ }
      try { server.close(okCode(code), cut(reason)); } catch { /* closed */ }
    };
    mine.addEventListener('message', (ev) => { try { server.send(ev.data); } catch { close(1011, 'upstream send failed'); } });
    server.addEventListener('message', (ev) => { try { mine.send(ev.data); } catch { close(1011, 'client send failed'); } });
    mine.addEventListener('close', (ev) => close(ev.code, ev.reason));
    server.addEventListener('close', (ev) => close(ev.code, ev.reason));
    mine.addEventListener('error', () => close(1011, 'relay client error'));
    server.addEventListener('error', () => close(1011, 'upstream error'));
    return new Response(null, { status: 101, webSocket: client });
  }
}
