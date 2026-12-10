// Service worker: versioned precache of the app shell and offline fallback to it.
//  - code (HTML, js/, css/, engine/*.js, engine/*.wasm, manifest): NETWORK-FIRST with a short timeout, cache as the
//    fallback — after a deploy the new index.html never runs against stale modules (no version skew);
//  - assets/ and other binaries (large, immutable in practice): stale-while-revalidate.
// Cross-origin traffic (Gemini Live WebSocket, Google Identity Services, avatars) is never touched.
const VERSION = 'v2'; // replaced with the commit SHA by .github/workflows/pages.yml on deploy
const NET_TIMEOUT = 3500; // ms before a cached copy answers instead of a slow network
const LANG_PAGES = ['en/', 'zh/', 'ko/', 'vi/'];
const SHELL = `kd-shell-${VERSION}`;
const RUNTIME = `kd-runtime-${VERSION}`;
const PRECACHE = [
  './', ...LANG_PAGES, 'manifest.webmanifest', 'css/game.css',
  'js/boot.js', 'js/config.js', 'js/i18n.js', 'js/app.js', 'js/hud.js', 'js/akari.js', 'js/akari-offline.js', 'js/persona.js',
  'js/live.js', 'js/mic-worklet.js', 'js/auth.js', 'js/missions.js', 'js/scores.js', 'css/missions.css',
  'js/locales/ja.js', 'js/locales/en.js', 'js/locales/zh.js', 'js/locales/ko.js', 'js/locales/vi.js',
  'icons/favicon.svg', 'icons/icon-192.png', 'assets/ui/akari-portrait.webp', 'assets/ui/title-bg-800.webp',
];

self.addEventListener('install', (e) => {
  e.waitUntil((async () => {
    const cache = await caches.open(SHELL);
    // Tolerate individual misses (e.g. art not deployed yet) instead of failing the whole install.
    await Promise.all(PRECACHE.map((u) => cache.add(new Request(u, { cache: 'reload' })).catch(() => {})));
    await self.skipWaiting();
  })());
});

self.addEventListener('activate', (e) => {
  e.waitUntil((async () => {
    for (const k of await caches.keys()) if (k.startsWith('kd-') && k !== SHELL && k !== RUNTIME) await caches.delete(k);
    await self.clients.claim();
  })());
});

const okToCache = (res) => res && res.status === 200 && res.type === 'basic';

async function staleWhileRevalidate(req, cacheName, event) {
  const cache = await caches.open(cacheName);
  const hit = await cache.match(req, { ignoreSearch: req.mode === 'navigate' });
  const refresh = fetch(req).then((res) => { if (okToCache(res)) cache.put(req, res.clone()).catch(() => {}); return res; });
  if (hit) { event.waitUntil(refresh.catch(() => {})); return hit; }
  return refresh;
}

/** Network first; a cached copy answers when the network fails or takes longer than NET_TIMEOUT. */
async function networkFirst(req, cacheName, event, key = req) {
  const cache = await caches.open(cacheName);
  // Sub-resources are revalidated with the server (cheap 304s) so the 10-minute HTTP cache cannot serve old code either.
  const net = (req.mode === 'navigate' ? fetch(req) : fetch(req, { cache: 'no-cache' }))
    .then((res) => { if (okToCache(res)) cache.put(key, res.clone()).catch(() => {}); return res; });
  event.waitUntil(net.catch(() => {}));
  const cached = () => cache.match(key).then((hit) => hit || caches.match(key, { ignoreSearch: req.mode === 'navigate' }));
  let timer;
  const slow = new Promise((resolve) => { timer = setTimeout(async () => resolve((await cached()) || null), NET_TIMEOUT); });
  try {
    const res = await Promise.race([net, slow]);
    if (res) return res;
    return await net; // timed out with nothing cached: keep waiting for the network
  } catch {
    const hit = await cached();
    if (hit) return hit;
    throw new Error('offline');
  } finally { clearTimeout(timer); }
}

self.addEventListener('fetch', (e) => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (url.origin !== location.origin) return;            // Google / Gemini / anything third-party: network only
  if (req.headers.has('range')) return;                  // let the browser handle partial requests
  const scope = new URL(self.registration.scope).pathname;
  if (!url.pathname.startsWith(scope)) return;
  const path = url.pathname.slice(scope.length);
  if (path === 'sw.js' || path.startsWith('js/engine-mock')) return;

  if (req.mode === 'navigate') {
    // Entry pages ("", "en/", …, with any query string) are cached under their bare path.
    const page = path.replace(/index\.html$/, '');
    const key = page === '' || LANG_PAGES.includes(page) ? new URL(page || './', self.registration.scope).href : null;
    e.respondWith((key ? networkFirst(req, SHELL, e, key) : fetch(req)).catch(async () =>
      (key && await caches.match(key)) || (await caches.match(new URL('./', self.registration.scope).href))
        || new Response('Offline', { status: 503, headers: { 'Content-Type': 'text/plain; charset=utf-8' } })));
    return;
  }
  const engine = path.startsWith('engine/');
  const code = !path.startsWith('assets/') && /\.(?:m?js|css|wasm|html|webmanifest)$/.test(path);
  if (code) { // shell + engine code: always the deployed version when online
    e.respondWith(networkFirst(req, engine ? RUNTIME : SHELL, e).catch(() => Response.error()));
    return;
  }
  const heavy = engine || path.startsWith('assets/');
  e.respondWith(staleWhileRevalidate(req, heavy ? RUNTIME : SHELL, e).catch(async () => (await caches.match(req)) || Response.error()));
});

self.addEventListener('message', (e) => { if (e.data === 'skipWaiting') self.skipWaiting(); });
