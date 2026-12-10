// Cloudflare Worker: WebSocket relay to the Gemini Live API for players who have not set their own key.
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

export default {
  async fetch(req, env) {
    const url = new URL(req.url);
    const origin = req.headers.get('Origin') || '';
    if (url.pathname === '/' || url.pathname === '/health') return new Response('ok', { headers: { 'content-type': 'text/plain' } });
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
