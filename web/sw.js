// Service worker: versioned precache of the app shell and offline fallback to it.
//  - code (HTML, js/, css/, engine/*.js, engine/*.wasm, manifest) and the map data the simulation loads with it
//    (assets/map/*.json, *.bin — their format follows sim.wasm): NETWORK-FIRST. The cache answers only when the network
//    FAILS (offline, DNS, connection reset), never because it is slow: a timeout fallback could pair a fresh module
//    with a stale one (or new map data with an old sim.wasm) right after a deploy;
//  - the rest of assets/ and other binaries (large, immutable in practice): stale-while-revalidate.
// Cross-origin traffic (Gemini Live WebSocket, Google Identity Services, avatars) is never touched.
const VERSION = 'v2'; // replaced with the commit SHA by .github/workflows/pages.yml on deploy
const LANG_PAGES = ['en/', 'zh/', 'ko/', 'vi/'];
const SHELL = `kd-shell-${VERSION}`;
const RUNTIME = `kd-runtime-${VERSION}`;
const PRECACHE = [
  './', ...LANG_PAGES, 'manifest.webmanifest', 'css/game.css',
  'js/boot.js', 'js/config.js', 'js/i18n.js', 'js/app.js', 'js/hud.js', 'js/mapview.js', 'js/akari.js', 'js/akari-offline.js', 'js/persona.js',
  'js/live.js', 'js/mic-worklet.js', 'js/auth.js', 'js/missions.js', 'js/scores.js', 'js/nick.js', 'css/missions.css',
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

/** Network first; a cached copy answers only when the network request fails (not when it is merely slow). */
async function networkFirst(req, cacheName, event, key = req) {
  const cache = await caches.open(cacheName);
  // Sub-resources are revalidated with the server (cheap 304s) so the 10-minute HTTP cache cannot serve old code either.
  const net = (req.mode === 'navigate' ? fetch(req) : fetch(req, { cache: 'no-cache' }))
    .then((res) => { if (okToCache(res)) event.waitUntil(cache.put(key, res.clone()).catch(() => {})); return res; });
  try {
    return await net;
  } catch {
    const hit = await cache.match(key) || await caches.match(key, { ignoreSearch: req.mode === 'navigate' });
    if (hit) return hit;
    throw new Error('offline');
  }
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
  const mapData = /^assets\/map\/[^/]+\.(?:json|bin)$/.test(path); // read by sim.wasm: must match the deployed engine
  if (code || mapData) { // shell + engine code + map data: always the deployed version when online
    e.respondWith(networkFirst(req, engine || mapData ? RUNTIME : SHELL, e).catch(() => Response.error()));
    return;
  }
  const heavy = engine || path.startsWith('assets/');
  e.respondWith(staleWhileRevalidate(req, heavy ? RUNTIME : SHELL, e).catch(async () => (await caches.match(req)) || Response.error()));
});

self.addEventListener('message', (e) => { if (e.data === 'skipWaiting') self.skipWaiting(); });
