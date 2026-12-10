// Usage: node shot.mjs <url> <out.png> [waitMs] [js-to-eval-before-shot]
import { createRequire } from 'module';
const require = createRequire('/tmp/pt/');
const puppeteer = require('puppeteer-core');
import { readdirSync } from 'fs';
const root = process.env.HOME + '/.cache/puppeteer/chrome/';
const exe = root + readdirSync(root).filter((d) => d.startsWith('linux'))[0] + '/chrome-linux64/chrome';
const [url, out, wait = '3000', js = ''] = process.argv.slice(2);
const b = await puppeteer.launch({ protocolTimeout: 600000, executablePath: exe, headless: 'new', args: ['--no-sandbox', '--enable-unsafe-webgpu', '--enable-features=Vulkan', '--use-angle=swiftshader', '--use-webgpu-adapter=swiftshader', '--ignore-gpu-blocklist', '--window-size=1280,720'] });
const p = await b.newPage();
await p.setViewport({ width: +(process.env.W || 1280), height: +(process.env.H || 720) });
p.on('console', (m) => { const t = m.text(); if (!/texture missing/.test(t)) console.log('[console]', m.type(), t.slice(0, 600)); });
p.on('pageerror', (e) => console.log('[pageerror]', String(e).slice(0, 600)));
await p.goto(url, { waitUntil: 'load' });
try { await p.waitForFunction('window.__ready || window.__error', { timeout: 180000 }); } catch (e) { console.log('timeout waiting ready', await p.evaluate('JSON.stringify(window.__progress)')); }
const err = await p.evaluate('window.__error || ""');
if (err) console.log('ERROR', err);
if (js) console.log('eval:', JSON.stringify(await p.evaluate(js)));
await new Promise((r) => setTimeout(r, +wait));
if (process.env.POST) console.log('post:', JSON.stringify(await p.evaluate(process.env.POST)));
const data = process.env.SNAP ? await p.evaluate("eng._debug.snapshot()") : "";
if (data) { const { writeFileSync } = await import('fs'); writeFileSync(out.replace(/\.png$/, '.jpg'), Buffer.from(data.split(',')[1], 'base64')); }
else await p.screenshot({ path: out });
await b.close();
