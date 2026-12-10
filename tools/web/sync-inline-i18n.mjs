// Keeps the inline first-paint strings in web/index.html in sync with web/js/locales/*.js, and inlines the
// tiny LQIP of the title background when the ART agent has delivered it. Not a bundler: it only rewrites
// two marked spots of index.html. Run after editing locales or index.html:
//   node tools/web/sync-inline-i18n.mjs
// It then runs build-lang-pages.mjs, which regenerates web/{en,zh,ko,vi}/index.html and web/sitemap.xml.
import { readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';

const web = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../web');
const file = path.join(web, 'index.html');
let html = await readFile(file, 'utf8');

// Keys needed before first paint = every data-i18n* key outside the collapsed .about-body block.
const visible = html.replace(/<div class="about-body">[\s\S]*?<\/details>/, '');
const keys = new Set(['meta_title', 'meta_desc']);
for (const m of visible.matchAll(/data-i18n(?:-aria)?="([\w]+)"/g)) keys.add(m[1]);

const out = {};
const ja = (await import(pathToFileURL(path.join(web, 'js/locales/ja.js')))).default;
for (const lang of ['en', 'zh', 'ko', 'vi']) {
  const dict = (await import(pathToFileURL(path.join(web, `js/locales/${lang}.js`)))).default;
  const missing = Object.keys(ja).filter((k) => !(k in dict)), extra = Object.keys(dict).filter((k) => !(k in ja));
  if (missing.length || extra.length) console.warn(`[${lang}] missing: ${missing.join(',') || '-'} extra: ${extra.join(',') || '-'}`);
  out[lang] = Object.fromEntries([...keys].map((k) => [k, dict[k]]));
}
for (const k of keys) if (!(k in ja)) console.warn(`key used in HTML but not in ja.js: ${k}`);
// Static Japanese text in the HTML must equal ja.js (it is what crawlers and no-JS users see).
for (const m of html.matchAll(/data-i18n="(\w+)"[^>]*>([^<]*)</g)) {
  if (ja[m[1]] !== undefined && m[2] && m[2] !== ja[m[1]]) console.warn(`HTML text differs from ja.js for "${m[1]}"`);
}
const json = JSON.stringify(out).replace(/</g, '\\u003c');
html = html.replace(/(<script type="application\/json" id="i18n-inline">)[\s\S]*?(<\/script>)/, (_, a, b) => a + json + b);

// LQIP → inline data URI behind the title background (if available and small).
try {
  const lqip = await readFile(path.join(web, 'assets/ui/title-bg-lqip.webp'));
  if (lqip.length <= 2500) {
    const rule = `.bg{background-image:url(data:image/webp;base64,${lqip.toString('base64')});background-size:cover;background-position:center}`;
    html = html.replace(/\/\*lqip\*\/[\s\S]*?\/\*\/lqip\*\//, `/*lqip*/${rule}/*/lqip*/`);
    console.log(`inlined LQIP (${lqip.length} bytes)`);
  } else console.warn(`LQIP is ${lqip.length} bytes (> 2500), not inlined`);
} catch { console.log('no LQIP yet (assets/ui/title-bg-lqip.webp) — gradient placeholder stays'); }

await writeFile(file, html);
console.log(`inline i18n: ${keys.size} keys × 4 locales = ${json.length} bytes`);

// The per-language entry pages (en/, zh/, ko/, vi/) and sitemap.xml are derived from index.html: rebuild them too.
await import('./build-lang-pages.mjs');
