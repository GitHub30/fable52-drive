// Cloudflare Worker for the game:
//   /live    WebSocket relay to the Gemini Live API for players who have not set their own key.
//   /scores  mission leaderboards (D1 database bound as DB, schema in schema.sql).
// The key lives only in the Worker secret GEMINI_API_KEY (never in this repo or in the browser).
//
//   wss://<worker>/live  ->  wss://generativelanguage.googleapis.com/ws/...BidiGenerateContent?key=<secret>
//
// Only pages served from the game's origins may connect (browser Origin check). Close codes and reasons are
// passed through so the client can still tell quota / bad-request failures apart.
const UPSTREAM = 'https://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent';
const ALLOWED = [/^https:\/\/github30\.github\.io$/, /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/];
const MAX_MSG = 1 << 20; // 1 MiB per client frame (audio chunks are a few KB)

const okCode = (c) => (c === 1000 || (c >= 1001 && c <= 1014 && ![1004, 1005, 1006].includes(c)) || (c >= 3000 && c <= 4999) ? c : 1011);
const cut = (s) => String(s || '').slice(0, 120); // close reasons are limited to 123 bytes

const MISSION = /^[a-z0-9_]{1,32}$/;
const cors = (origin) => ({
  'Access-Control-Allow-Origin': origin, 'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type', 'Access-Control-Max-Age': '86400', Vary: 'Origin',
});
const json = (obj, status, origin) => new Response(JSON.stringify(obj), { status, headers: { 'content-type': 'application/json', ...cors(origin) } });
const cleanName = (s) => String(s ?? '').normalize('NFKC').replace(/[^\p{L}\p{M}\p{N} ._\-・]/gu, ' ').replace(/\s+/g, ' ').trim().slice(0, 16);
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
    if (!MISSION.test(mission)) return json({ ok: false, error: 'bad mission' }, 400, origin);
    const limit = Math.min(100, Math.max(1, parseInt(url.searchParams.get('limit') || '50', 10) || 50));
    const { results } = await env.DB.prepare(BEST).bind(mission, limit).all();
    return new Response(JSON.stringify({ scores: results }), { headers: { 'content-type': 'application/json', 'Cache-Control': 'public, max-age=15', ...cors(origin) } });
  }
  if (req.method !== 'POST') return json({ ok: false, error: 'method' }, 405, origin);
  if ((req.headers.get('content-length') | 0) > 2048) return json({ ok: false, error: 'too large' }, 413, origin);
  let b;
  try { b = await req.json(); } catch { return json({ ok: false, error: 'bad json' }, 400, origin); }
  const mission = String(b?.mission || ''), name = cleanName(b?.name);
  const score = int(b?.score, 0, 100000), timeMs = int(b?.timeMs, 0, 86400000), stars = int(b?.stars, 0, 3);
  if (!MISSION.test(mission) || !name || score === null || timeMs === null || stars === null) return json({ ok: false, error: 'invalid' }, 400, origin);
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

    const up = await fetch(`${UPSTREAM}?key=${encodeURIComponent(env.GEMINI_API_KEY)}`, { headers: { Upgrade: 'websocket' } });
    const server = up.webSocket;
    if (!server) return new Response('upstream refused', { status: 502 });
    server.accept();

    const [client, mine] = Object.values(new WebSocketPair());
    mine.accept();
    let open = true;
    const closeBoth = (code, reason) => {
      if (!open) return;
      open = false;
      try { mine.close(okCode(code), cut(reason)); } catch { /* already closed */ }
      try { server.close(okCode(code), cut(reason)); } catch { /* already closed */ }
    };
    mine.addEventListener('message', (ev) => {
      const size = typeof ev.data === 'string' ? ev.data.length : ev.data.byteLength;
      if (size > MAX_MSG) return closeBoth(1009, 'message too large');
      try { server.send(ev.data); } catch { closeBoth(1011, 'upstream send failed'); }
    });
    server.addEventListener('message', (ev) => { try { mine.send(ev.data); } catch { closeBoth(1011, 'client send failed'); } });
    mine.addEventListener('close', (ev) => closeBoth(ev.code, ev.reason));
    server.addEventListener('close', (ev) => closeBoth(ev.code, ev.reason));
    mine.addEventListener('error', () => closeBoth(1011, 'client error'));
    server.addEventListener('error', () => closeBoth(1011, 'upstream error'));

    return new Response(null, { status: 101, webSocket: client });
  },
};
