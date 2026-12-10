// Minimal static server for web/ (dev + Lighthouse). `python3 -m http.server` (3.14) answers "/?lang=en" with a
// directory listing instead of index.html, which breaks the ?lang= / ?mock= URLs; this one behaves like GitHub Pages.
//   node tools/web/serve.mjs [port=8765] [--gzip] [--prefix=/fable52-drive/]
import http from 'node:http';
import { createReadStream, readFileSync, statSync, existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import zlib from 'node:zlib';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../web');
const port = Number(process.argv[2]) || 8765;
const gzip = process.argv.includes('--gzip');
const prefix = (process.argv.find((a) => a.startsWith('--prefix=')) || '--prefix=/').slice(9);
const TYPES = { html: 'text/html; charset=utf-8', js: 'text/javascript; charset=utf-8', mjs: 'text/javascript; charset=utf-8', css: 'text/css; charset=utf-8',
  json: 'application/json', webmanifest: 'application/manifest+json', svg: 'image/svg+xml', png: 'image/png', jpg: 'image/jpeg', webp: 'image/webp', ico: 'image/x-icon',
  wasm: 'application/wasm', txt: 'text/plain; charset=utf-8', xml: 'application/xml', bin: 'application/octet-stream', umsh: 'application/octet-stream' };
const TEXT = /^(text\/|application\/(json|manifest\+json|xml|wasm)|image\/svg)/;

http.createServer((req, res) => {
  let p = decodeURIComponent(new URL(req.url, 'http://x').pathname);
  if (!p.startsWith(prefix)) { res.writeHead(302, { Location: prefix }); return res.end(); }
  p = '/' + p.slice(prefix.length);
  let file = path.join(root, p);
  if (!file.startsWith(root)) { res.writeHead(403); return res.end(); }
  if (existsSync(file) && statSync(file).isDirectory()) {
    // like GitHub Pages: "/en" → "/en/" (the per-language pages use ../ relative URLs)
    if (!p.endsWith('/')) { const u = new URL(req.url, 'http://x'); res.writeHead(301, { Location: u.pathname + '/' + u.search }); return res.end(); }
    file = path.join(file, 'index.html');
  }
  let status = 200;
  if (!existsSync(file)) { file = path.join(root, '404.html'); status = 404; }
  const type = TYPES[path.extname(file).slice(1)] || 'application/octet-stream';
  const headers = { 'Content-Type': type, 'Cache-Control': 'max-age=600', 'Last-Modified': statSync(file).mtime.toUTCString() };
  // Small text files are gzipped in one piece (like a CDN) so the HTML reaches the parser in a single chunk.
  if (gzip && TEXT.test(type) && /\bgzip\b/.test(req.headers['accept-encoding'] || '') && statSync(file).size < 4e6) {
    const body = zlib.gzipSync(readFileSync(file), { level: 9 });
    res.writeHead(status, { ...headers, 'Content-Encoding': 'gzip', Vary: 'Accept-Encoding', 'Content-Length': body.length });
    return res.end(body);
  }
  res.writeHead(status, { ...headers, 'Content-Length': statSync(file).size });
  createReadStream(file).pipe(res);
}).listen(port, () => console.log(`serving ${root} at http://localhost:${port}${prefix}`));
