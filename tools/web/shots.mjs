// Headless-Chrome smoke test + screenshots for the web shell (uses the mock engine).
//   node tools/web/serve.mjs 8765 --gzip &   then:
//   NODE_PATH=/tmp/kd-test/node_modules node tools/web/shots.mjs [baseUrl] [outDir]
// Needs puppeteer-core and a Chrome under ~/.cache/puppeteer (npx @puppeteer/browsers install chrome@stable --path ~/.cache/puppeteer).
import { createRequire } from 'node:module';
import { readdirSync, mkdirSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
const require = createRequire(process.env.NODE_PATH ? process.env.NODE_PATH + '/' : import.meta.url);
const puppeteer = require('puppeteer-core');

const base = process.argv[2] || 'http://localhost:8765/';
const out = process.argv[3] || '/tmp/kd-shots';
mkdirSync(out, { recursive: true });
const root = path.join(os.homedir(), '.cache/puppeteer/chrome');
const chrome = process.env.CHROME || path.join(root, readdirSync(root).sort().pop(), 'chrome-linux64/chrome');
const only = process.env.ONLY ? process.env.ONLY.split(',') : null;

const browser = await puppeteer.launch({ executablePath: chrome, headless: 'new', args: ['--no-sandbox', '--use-fake-ui-for-media-stream', '--use-fake-device-for-media-stream', '--autoplay-policy=no-user-gesture-required'] });
const problems = [];
async function page(name, { w, h, dpr = 1, mobile = false, scheme = 'light', lang = 'ja-JP', query = '', touch = false }, fn) {
  if (only && !only.includes(name)) return;
  const ctx = await browser.createBrowserContext();
  const p = await ctx.newPage();
  await p.setViewport({ width: w, height: h, deviceScaleFactor: dpr, isMobile: mobile, hasTouch: touch || mobile });
  await p.emulateMediaFeatures([{ name: 'prefers-color-scheme', value: scheme }]);
  await p.setExtraHTTPHeaders({ 'Accept-Language': lang });
  await p.evaluateOnNewDocument((l) => { Object.defineProperty(navigator, 'languages', { get: () => [l, l.slice(0, 2)] }); Object.defineProperty(navigator, 'language', { get: () => l }); }, lang);
  // Google Identity Services logs its own errors on an unauthorised origin (localhost) / without a Google account: not ours.
  const gis = (s) => /accounts\.google\.com|GSI_LOGGER|Provider's accounts list|FedCM/.test(s);
  let lastGis403 = false;
  p.on('console', (m) => {
    if (!['error', 'warning'].includes(m.type())) return;
    const text = m.text(), loc = m.location()?.url || '';
    if (gis(text) || gis(loc) || (lastGis403 && /status of 403/.test(text))) { lastGis403 = false; return; }
    problems.push(`[${name}] console.${m.type()}: ${text}`);
  });
  p.on('pageerror', (e) => problems.push(`[${name}] pageerror: ${e.message}`));
  p.on('requestfailed', (r) => gis(r.url()) || problems.push(`[${name}] requestfailed: ${r.url()} ${r.failure()?.errorText}`));
  p.on('response', (r) => { if (r.status() >= 400) { if (gis(r.url())) lastGis403 = true; else problems.push(`[${name}] HTTP ${r.status()}: ${r.url()}`); } });
  await p.goto(base + query, { waitUntil: 'networkidle0' });
  const shot = (suffix = '') => p.screenshot({ path: path.join(out, `${name}${suffix}.png`) });
  try { await fn(p, shot); } catch (e) { problems.push(`[${name}] TEST FAILED: ${e.message}`); await shot('-fail').catch(() => {}); }
  await ctx.close();
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const startGame = async (p) => { await p.click('#start'); await p.waitForSelector('#hud:not([hidden])', { timeout: 15000 }); await p.waitForSelector('#loading[hidden]', { timeout: 15000 }); };

// ── title screen: themes, languages ──
await page('title-light', { w: 1366, h: 768 }, async (p, shot) => { await shot(); });
await page('title-dark', { w: 1366, h: 768, scheme: 'dark' }, async (p, shot) => { await shot(); });
await page('title-mobile', { w: 412, h: 823, dpr: 2, mobile: true }, async (p, shot) => { await shot(); });
await page('title-mobile-dark-en', { w: 412, h: 823, dpr: 2, mobile: true, scheme: 'dark', lang: 'en-US' }, async (p, shot) => { await shot(); });
for (const [l, expect] of [['en', 'Teach a Kansai Beauty to Drive'], ['zh', '教关西美女开车'], ['ko', '간사이 미녀에게 운전 가르치기'], ['vi', 'Dạy người đẹp Kansai lái xe'], ['ja', '関西美女に運転を教える']]) {
  await page(`title-${l}`, { w: 1024, h: 700, query: `?lang=${l}` }, async (p, shot) => {
    const got = await p.$eval('h1', (e) => e.textContent.trim().replace(/\u200b/g, '')), hl = await p.evaluate(() => document.documentElement.lang);
    if (got !== expect) throw new Error(`h1 = ${got}`);
    if (!hl.startsWith(l)) throw new Error(`html lang = ${hl}`);
    const untranslated = await p.$$eval('[data-i18n]', (els) => els.filter((e) => !e.textContent.trim()).map((e) => e.dataset.i18n));
    if (untranslated.length) throw new Error('empty strings: ' + untranslated.join(','));
    await p.click('#about summary'); await shot();
  });
}
// ── static per-language entry pages (en/, zh/, ko/, vi/): must stay in their language for a Japanese browser ──
for (const [l, expect] of [['en', 'Teach a Kansai Beauty to Drive'], ['zh', '教关西美女开车'], ['ko', '간사이 미녀에게 운전 가르치기'], ['vi', 'Dạy người đẹp Kansai lái xe']]) {
  await page(`page-${l}`, { w: 1024, h: 700, lang: 'ja-JP', query: `${l}/` }, async (p, shot) => {
    const got = await p.$eval('h1', (e) => e.textContent.trim().replace(/\u200b/g, '')), hl = await p.evaluate(() => document.documentElement.lang);
    if (got !== expect) throw new Error(`h1 = ${got}`);
    if (!hl.startsWith(l)) throw new Error(`html lang = ${hl}`);
    const head = await p.evaluate(() => ({ canonical: document.querySelector('link[rel=canonical]').href, alts: document.querySelectorAll('link[rel=alternate][hreflang]').length,
      manifest: document.querySelector('link[rel=manifest]').href, title: document.title, bg: document.querySelector('.bg img').naturalWidth, ld: JSON.parse(document.querySelector('script[type="application/ld+json"]').textContent)['@graph'].length }));
    if (!head.canonical.endsWith(`/${l}/`)) throw new Error('canonical = ' + head.canonical);
    if (head.alts !== 6) throw new Error('hreflang alternates = ' + head.alts);
    if (new URL(head.manifest).pathname !== new URL('manifest.webmanifest', base).pathname) throw new Error('manifest = ' + head.manifest);
    if (!head.bg) throw new Error('title background did not load');
    if (/関西美女/.test(head.title)) throw new Error('title not translated: ' + head.title);
    await shot();
    // ?lang= still overrides the page language
    await p.goto(`${base}${l}/?lang=ja`, { waitUntil: 'networkidle0' });
    if (await p.$eval('h1', (e) => e.textContent.trim().replace(/\u200b/g, '')) !== '関西美女に運転を教える') throw new Error('?lang=ja did not override the page language');
    // …and the game starts from the sub-directory (css, assets, engine all resolve to the site root)
    await p.goto(`${base}${l}/?mock=1`, { waitUntil: 'networkidle0' });
    await p.evaluate(() => localStorage.setItem('kd.voice', '0'));
    await startGame(p);
    await p.keyboard.press('ArrowUp'); await sleep(2000);
    if (!(await p.$eval('#sp-num', (e) => +e.textContent) > 5)) throw new Error('car did not move');
    if (!await p.evaluate(() => !!document.querySelector('link[href$="css/game.css"]')?.sheet)) throw new Error('game.css not applied');
    await shot('-game');
  });
}
// keyboard: language listbox + theme toggle
await page('keyboard', { w: 1024, h: 700, lang: 'en-US' }, async (p, shot) => {
  await p.focus('#lp-btn'); await p.keyboard.press('Enter');
  if (await p.$eval('#lp-list', (e) => e.hidden)) throw new Error('listbox did not open');
  await shot('-listbox');
  await p.keyboard.press('ArrowDown'); await p.keyboard.press('ArrowDown'); await p.keyboard.press('Enter');
  await p.waitForFunction(() => document.documentElement.lang === 'ko', { timeout: 3000 });
  if (await p.evaluate(() => document.activeElement.id) !== 'lp-btn') throw new Error('focus not returned to button');
  await p.keyboard.press('Tab'); await p.keyboard.press('Enter');
  if (await p.evaluate(() => document.documentElement.dataset.theme) !== 'dark') throw new Error('theme toggle by keyboard failed');
  await p.keyboard.press('Tab'); await p.keyboard.press('Tab');
  if (await p.evaluate(() => document.activeElement.id) !== 'start') throw new Error('tab order: expected #start, got ' + await p.evaluate(() => document.activeElement.id));
  await shot('-focus');
});
// ── game with mock engine ──
await page('game-desktop', { w: 1366, h: 768, query: '?mock=1' }, async (p, shot) => {
  await p.evaluate(() => localStorage.setItem('kd.voice', '0'));
  await startGame(p);
  await p.keyboard.press('ArrowUp'); await sleep(2500);
  await p.keyboard.press('ArrowLeft'); await sleep(2500);
  const st = await p.$eval('#sp-num', (e) => +e.textContent);
  if (!(st > 5)) throw new Error('car did not move, speed=' + st);
  await shot();
  await p.click('#dest-btn'); await sleep(200); await shot('-dest');
  await p.click('.dest-item[data-id=hep_five]'); await sleep(300);
  await p.keyboard.down('a'); await sleep(200); await p.keyboard.up('a');
  await p.keyboard.down(' '); await sleep(300); await p.keyboard.up(' ');
  await p.keyboard.press('c');
  await p.keyboard.press('t'); await p.keyboard.type('次を右に曲がって'); await p.keyboard.press('Enter'); await sleep(600);
  if (await p.$eval('#turnbox', (e) => e.hidden)) throw new Error('typed instruction did not set a turn');
  await p.keyboard.press('Escape'); await p.keyboard.press('Escape'); await sleep(300);
  if (await p.$eval('#sheet', (e) => e.hidden)) throw new Error('Esc did not open the pause sheet');
  await shot('-sheet');
  await p.click('input[name=theme][value=dark]'); await sleep(200); await shot('-sheet-dark');
  await p.keyboard.press('Escape'); await sleep(2500); await shot('-dark');
  await p.keyboard.press('Escape'); await p.click('#quit'); await sleep(300);
  if (await p.$eval('#title', (e) => getComputedStyle(e).display === 'none')) throw new Error('quit did not return to title');
});
await page('game-phone-landscape', { w: 844, h: 390, dpr: 2, mobile: true, scheme: 'dark', lang: 'en-US', query: '?mock=1' }, async (p, shot) => {
  await p.evaluate(() => localStorage.setItem('kd.voice', '0'));
  await startGame(p);
  await p.tap('[data-cmd=start]'); await sleep(2500); await p.tap('[data-cmd=turn_right]'); await sleep(1500); await shot();
  await p.tap('#pause-btn'); await sleep(300); await shot('-sheet');
});
await page('game-phone-portrait-rot', { w: 390, h: 844, dpr: 2, mobile: true, lang: 'ko-KR', query: '?mock=1' }, async (p, shot) => {
  await p.evaluate(() => localStorage.setItem('kd.voice', '0'));
  await startGame(p);
  if (!await p.$eval('#game', (e) => e.classList.contains('rot'))) throw new Error('portrait auto-rotation not applied');
  await p.tap('[data-cmd=start]'); await sleep(3000); await shot();
});
await page('nogpu', { w: 1024, h: 700, lang: 'vi-VN', query: '?mock=1&mockerr=nogpu' }, async (p, shot) => {
  await p.click('#start'); await p.waitForSelector('#msg:not([hidden])'); await shot();
  // back to title: no loading-tip timer may survive (it used to throw every 3.5 s), and Start must work again
  await p.click('#msg-back'); await sleep(4200);
  if (await p.$eval('#title', (e) => getComputedStyle(e).display === 'none')) throw new Error('back to title failed');
  await p.click('#start'); await p.waitForSelector('#msg:not([hidden])', { timeout: 5000 });
});
// engine-driven states the mock does not simulate: hints, automatic quality drop, keyboard focus rules, GPU loss
await page('game-events', { w: 1280, h: 720, lang: 'en-US', query: '?mock=1' }, async (p, shot) => {
  await p.evaluate(() => localStorage.setItem('kd.voice', '0'));
  await startGame(p);
  const hint = () => p.$eval('#hint', (e) => (e.hidden ? '' : e.textContent));
  await p.evaluate(() => { window.__kdMock.state = { needsDirection: true, mode: 'hold', nextTurn: 'u_turn' }; }); await sleep(200);
  if (await hint() !== 'Left or right? Tell her which way') throw new Error('needsDirection hint = ' + await hint());
  if (!/U-turn/.test(await p.$eval('#turnbox', (e) => e.getAttribute('aria-label') || ''))) throw new Error('u_turn label missing');
  await p.evaluate(() => { window.__kdMock.state = { mode: 'crashed' }; }); await sleep(200);
  if (!/reverse/.test(await hint())) throw new Error('crashed hint = ' + await hint());
  await shot('-hint');
  await p.evaluate(() => { window.__kdMock.state = {}; }); await sleep(200);
  if (await hint()) throw new Error('hint not cleared');
  // automatic quality drop → no blur, "Auto" stays selected and shows the effective level
  await p.evaluate(() => { window.__kdMock.state = { quality: 'low' }; window.__kdMock.emit({ type: 'quality', quality: 'low' }); }); await sleep(100);
  if (!await p.$eval('#game', (e) => e.classList.contains('noblur'))) throw new Error('noblur not applied on automatic low quality');
  const q = await p.evaluate(() => ({ checked: document.querySelector('input[name=quality]:checked')?.value, label: document.querySelector('input[name=quality][value=auto] + span').textContent }));
  if (q.checked !== 'auto' || !/Low/.test(q.label)) throw new Error('quality radio not synced: ' + JSON.stringify(q));
  // keyboard focus on a HUD button: Space activates it (no handbrake) and driving keys are ignored
  await p.keyboard.press('ArrowUp'); await sleep(1500);
  await p.focus('#cam-btn'); await p.keyboard.press('Tab'); await p.keyboard.down('Shift'); await p.keyboard.press('Tab'); await p.keyboard.up('Shift');
  if (await p.evaluate(() => document.activeElement.id) !== 'cam-btn') throw new Error('focus setup failed');
  const cam0 = await p.$eval('#s-cam-name', (e) => e.textContent);
  await p.keyboard.down(' ');
  if (await p.$eval('#hbrake', (e) => e.classList.contains('held'))) throw new Error('Space pulled the handbrake while a button had keyboard focus');
  await p.keyboard.up(' '); await sleep(100);
  if (await p.$eval('#s-cam-name', (e) => e.textContent) === cam0) throw new Error('Space did not activate the focused button');
  await p.keyboard.press('ArrowLeft'); await sleep(200);
  if (!await p.$eval('#turnbox', (e) => e.hidden)) throw new Error('driving shortcut fired while a button had keyboard focus');
  await p.keyboard.press('Escape'); // releases the focus…
  if (!await p.$eval('#sheet', (e) => e.hidden)) throw new Error('Esc opened the sheet instead of releasing focus');
  await p.keyboard.press('ArrowLeft'); await sleep(200); // …and the keys drive again
  if (await p.$eval('#turnbox', (e) => e.hidden)) throw new Error('driving shortcut dead after releasing focus');
  // destination sheet open: no driving keys
  await p.click('#dest-btn'); await sleep(200); await p.keyboard.press('ArrowDown'); await p.keyboard.down(' ');
  if (await p.$eval('#hbrake', (e) => e.classList.contains('held'))) throw new Error('handbrake fired behind the destination sheet');
  await p.keyboard.up(' '); await sleep(200);
  if (!await p.$eval('#dest-sheet', (e) => e.hidden)) await p.keyboard.press('Escape');
  if (!(await p.$eval('#sp-num', (e) => +e.textContent) > 5)) throw new Error('ArrowDown stopped the car behind the destination sheet');
  // volume slider persists
  await p.keyboard.press('Escape'); await sleep(200);
  await p.$eval('#vol', (e) => { e.value = 25; e.dispatchEvent(new Event('input', { bubbles: true })); });
  if (await p.evaluate(() => localStorage.getItem('kd.volume')) !== '0.25' || await p.$eval('#vol-out', (e) => e.textContent) !== '25%') throw new Error('volume not stored');
  await shot('-sheet'); await p.keyboard.press('Escape');
  // GPU device lost → localized message with Retry → a fresh game
  await p.evaluate(() => window.__kdMock.emit({ type: 'gpu_lost' }));
  await p.waitForSelector('#msg:not([hidden])', { timeout: 3000 });
  if (!/graphics device/i.test(await p.$eval('#msg-body', (e) => e.textContent)) || await p.$eval('#msg-retry', (e) => e.hidden)) throw new Error('gpu_lost message / retry missing');
  await shot('-gpulost');
  await p.click('#msg-retry');
  await p.waitForSelector('#hud:not([hidden])', { timeout: 15000 }); await p.waitForSelector('#loading[hidden]', { timeout: 15000 });
  await p.keyboard.press('ArrowUp'); await sleep(2000);
  if (!(await p.$eval('#sp-num', (e) => +e.textContent) > 5)) throw new Error('game did not restart after gpu_lost');
  await p.keyboard.press('Escape'); await p.click('#quit'); await sleep(4000); // no stray timers after quit
});
// voice path against the real Gemini Live API (fake microphone device); opt-in because it uses quota
if (process.env.LIVE === '1') await page('game-live', { w: 1280, h: 720, query: '?mock=1' }, async (p, shot) => {
  await startGame(p);
  await p.waitForFunction(() => document.querySelector('#mic-btn').dataset.state === 'listening', { timeout: 20000 });
  await sleep(6000); await shot();
  await p.keyboard.press('t'); await p.keyboard.type('発進して、次の交差点を右に曲がって'); await p.keyboard.press('Enter');
  await sleep(9000); await shot('-after');
  const s = await p.evaluate(() => ({ speed: +document.querySelector('#sp-num').textContent, turn: !document.querySelector('#turnbox').hidden, cap: document.querySelector('#cap-sr').textContent, mic: document.querySelector('#mic-state').textContent }));
  console.log('live result:', JSON.stringify(s));
  if (!(s.speed > 0)) throw new Error('Akari did not start the car via function call');
});

await browser.close();
console.log(problems.length ? 'PROBLEMS:\n' + problems.join('\n') : 'no console errors, no failed requests, all checks passed');
console.log('screenshots in', out);
process.exit(problems.length ? 1 : 0);
