// End-to-end smoke test of the real page + real engine in headless Chrome (software WebGPU).
import { createRequire } from 'module';
import { readdirSync, writeFileSync } from 'fs';
const require = createRequire('/tmp/pt/');
const puppeteer = require('puppeteer-core');
const root = process.env.HOME + '/.cache/puppeteer/chrome/';
const exe = root + readdirSync(root).filter((d) => d.startsWith('linux'))[0] + '/chrome-linux64/chrome';
const url = process.argv[2] || 'http://localhost:8940/fable52-drive/';
const b = await puppeteer.launch({ protocolTimeout: 600000, executablePath: exe, headless: 'new', args: ['--no-sandbox', '--enable-unsafe-webgpu', '--enable-features=Vulkan', '--use-angle=swiftshader', '--use-webgpu-adapter=swiftshader', '--ignore-gpu-blocklist', '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'] });
const p = await b.newPage();
await p.setViewport({ width: 1280, height: 720 });
const errs = [];
p.on('console', (m) => { if (m.type() === 'error' || m.type() === 'warning') errs.push(m.type() + ': ' + m.text().slice(0, 300)); });
p.on('pageerror', (e) => errs.push('pageerror: ' + String(e).slice(0, 400)));
p.on('requestfailed', (r) => errs.push('reqfail: ' + r.url().slice(0, 120)));
await p.evaluateOnNewDocument((q) => { try { for (const k of Object.keys(localStorage)) if (/quality/i.test(k)) localStorage.removeItem(k); } catch {} window.__Q = q; }, process.env.Q || 'low');
await p.goto(url, { waitUntil: 'networkidle2' });
await p.evaluate((q) => { for (const k of ['kd.quality', 'quality', 'kd:quality']) localStorage.setItem(k, q); }, process.env.Q || 'low');
await p.screenshot({ path: '/tmp/app-title.png' });
await p.click('#start');
const t0 = Date.now();
let state = null;
while (Date.now() - t0 < 240000) {
  await new Promise((r) => setTimeout(r, 3000));
  state = await p.evaluate(() => ({ cls: document.documentElement.className + ' | ' + document.body.className, txt: document.body.innerText.replace(/\s+/g, ' ').slice(0, 300) }));
  if (await p.evaluate(() => !!document.querySelector('canvas') && getComputedStyle(document.querySelector('canvas')).display !== 'none' && document.querySelector('canvas').width > 300)) break;
}
await new Promise((r) => setTimeout(r, 15000));
await p.keyboard.press('KeyW').catch(() => {});
await new Promise((r) => setTimeout(r, 8000));
await p.screenshot({ path: '/tmp/app-game.png' });
console.log(JSON.stringify(await p.evaluate(() => ({ txt: document.body.innerText.replace(/\s+/g, ' ').slice(0, 900) }))));
console.log('ERRORS:\n' + [...new Set(errs)].slice(0, 25).join('\n'));
await b.close();
