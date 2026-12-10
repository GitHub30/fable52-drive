// Service-worker check: starts its own server (port 8766), registers the SW (localhost needs ?sw=1), then KILLS the
// server (CDP offline emulation does not cover the worker's own fetches) and reloads the shell from cache.
//   NODE_PATH=/tmp/kd-test/node_modules node tools/web/sw-test.mjs
import { createRequire } from 'node:module';
import { readdirSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
const require = createRequire(process.env.NODE_PATH ? process.env.NODE_PATH + '/' : import.meta.url);
const puppeteer = require('puppeteer-core');
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
const base = 'http://localhost:8766/';
const server = spawn(process.execPath, [path.join(path.dirname(fileURLToPath(import.meta.url)), 'serve.mjs'), '8766', '--gzip'], { stdio: 'ignore' });
await new Promise((r) => setTimeout(r, 800));
const root = path.join(os.homedir(), '.cache/puppeteer/chrome');
const b = await puppeteer.launch({ executablePath: path.join(root, readdirSync(root).sort().pop(), 'chrome-linux64/chrome'), headless: 'new', args: ['--no-sandbox'] });
const p = await b.newPage();
const errs = []; p.on('pageerror', (e) => errs.push(e.message));
await p.goto(base + '?sw=1', { waitUntil: 'networkidle0' });
await p.evaluate(() => navigator.serviceWorker.ready);
await p.waitForFunction(() => navigator.serviceWorker.controller || navigator.serviceWorker.ready.then((r) => r.active?.state === 'activated'), { timeout: 15000 });
await new Promise((r) => setTimeout(r, 1500));
const cached = await p.evaluate(async () => { const out = {}; for (const k of await caches.keys()) out[k] = (await (await caches.open(k)).keys()).length; return out; });
console.log('caches:', JSON.stringify(cached));
server.kill(); await new Promise((r) => setTimeout(r, 500));
await p.reload({ waitUntil: 'load' });
const h1 = await p.$eval('h1', (e) => e.textContent.trim());
console.log('offline reload h1:', h1);
await p.evaluate(() => localStorage.setItem('kd.voice', '0'));
await p.click('#start');
await p.waitForSelector('#loading[hidden]', { timeout: 15000 }).catch(() => {});
const outcome = await p.evaluate(() => (document.getElementById('msg').hidden ? 'game running' : 'localized error screen: ' + document.getElementById('msg-title').textContent));
console.log('offline start →', outcome, '| game shell css loaded:', await p.evaluate(() => !!document.querySelector('link[href$="css/game.css"]')?.sheet));
const reg = await p.evaluate(async () => { const r = await navigator.serviceWorker.getRegistration(); await r.unregister(); for (const k of await caches.keys()) await caches.delete(k); return r.scope; });
console.log('scope:', reg, errs.length ? 'ERRORS ' + errs.join('; ') : 'no page errors');
await b.close();
