// Generates the static per-language entry pages web/{en,zh,ko,vi}/index.html (+ web/sitemap.xml) from
// web/index.html and web/js/locales/*.js, so that every hreflang alternate is a real, crawlable page in its own
// language with a self-referencing canonical. Not a bundler: the pages are index.html with
//   - <html lang>, <title>, description, Open Graph / Twitter text, visible [data-i18n] text, aria-labels, JSON-LD translated,
//   - canonical + og:url pointing at themselves (the reciprocal hreflang set of index.html is kept as is),
//   - relative URLs prefixed with ../ (scripts address everything through ROOT in js/config.js, so no <base> is needed),
//   - the inline first-paint dictionaries swapped for "every language except this page's".
// Run after editing index.html or the locales (sync-inline-i18n.mjs runs it automatically):
//   node tools/web/build-lang-pages.mjs
import { readFile, writeFile, mkdir } from 'node:fs/promises';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';

const web = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../web');
const src = await readFile(path.join(web, 'index.html'), 'utf8');
const LANGS = ['ja', 'en', 'zh', 'ko', 'vi'];
const HTML_LANG = { ja: 'ja', en: 'en', zh: 'zh-Hans', ko: 'ko', vi: 'vi' };
const OG_LOCALE = { ja: 'ja_JP', en: 'en_US', zh: 'zh_CN', ko: 'ko_KR', vi: 'vi_VN' };
const dicts = {};
for (const l of LANGS) dicts[l] = (await import(pathToFileURL(path.join(web, `js/locales/${l}.js`)))).default;

const SITE = /<link rel="canonical" href="([^"]+)">/.exec(src)?.[1];
if (!SITE || !SITE.endsWith('/')) throw new Error('canonical URL not found in index.html');
const pageUrl = (l) => (l === 'ja' ? SITE : `${SITE}${l}/`);
const esc = (s) => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
const attr = (s) => esc(s).replace(/"/g, '&quot;');

/** Replace exactly `n` occurrences (default 1) or fail loudly: a silent miss would ship a half-translated page. */
function sub(html, what, re, to, n = 1) {
  const g = new RegExp(re.source, re.flags.includes('g') ? re.flags : re.flags + 'g');
  const count = (html.match(g) || []).length;
  if (count !== n) throw new Error(`${what}: expected ${n} replacement(s), got ${count}`);
  return html.replace(g, to); // string `to` keeps its $1… semantics
}
const meta = (html, sel, value, n = 1) => sub(html, sel, new RegExp(`(<meta ${sel} content=")[^"]*(">)`, 'g'), (_, a, b) => a + attr(value) + b, n);

// Keys of the first-paint dictionary = what sync-inline-i18n.mjs put into index.html.
const inlineRe = /(<script type="application\/json" id="i18n-inline">)([\s\S]*?)(<\/script>)/;
const inlineKeys = Object.keys(Object.values(JSON.parse(inlineRe.exec(src)[2]))[0]);

function build(lang) {
  const D = dicts[lang], url = pageUrl(lang);
  const need = (k) => { if (typeof D[k] !== 'string') throw new Error(`[${lang}] missing locale key ${k}`); return D[k]; };
  let h = src;
  h = sub(h, 'doctype', /^<!doctype html>\n/, `<!doctype html>\n<!-- Generated from ../index.html by tools/web/build-lang-pages.mjs. Do not edit. -->\n`);
  h = sub(h, 'html lang', /<html lang="ja"/, `<html lang="${HTML_LANG[lang]}"`);
  h = sub(h, 'title', /<title>[^<]*<\/title>/, `<title>${esc(need('meta_title'))}</title>`);
  h = meta(h, 'name="description"', need('meta_desc'));
  h = meta(h, 'property="og:site_name"', need('title'));
  h = meta(h, 'name="application-name"', need('title'));
  h = meta(h, 'property="og:title"', need('meta_title'));
  h = meta(h, 'name="twitter:title"', need('meta_title'));
  h = meta(h, 'property="og:description"', need('meta_desc'));
  h = meta(h, 'name="twitter:description"', need('meta_desc'));
  h = meta(h, 'property="og:image:alt"', need('og_image_alt'));
  h = meta(h, 'name="twitter:image:alt"', need('og_image_alt'));
  h = meta(h, 'property="og:url"', url);
  h = meta(h, 'property="og:locale"', OG_LOCALE[lang]);
  { let i = 0; const others = LANGS.filter((l) => l !== lang); h = meta(h, 'property="og:locale:alternate"', '', 4).replace(/(<meta property="og:locale:alternate" content=")(">)/g, (_, a, b) => a + OG_LOCALE[others[i++]] + b); }
  h = sub(h, 'canonical', /<link rel="canonical" href="[^"]+">/, `<link rel="canonical" href="${url}">`);
  for (const l of LANGS) if (!h.includes(`<link rel="alternate" hreflang="${HTML_LANG[l]}" href="${pageUrl(l)}">`)) throw new Error(`index.html lacks the hreflang alternate for ${l}`);
  if (!h.includes(`<link rel="alternate" hreflang="x-default" href="${SITE}">`)) throw new Error('index.html lacks hreflang x-default');

  // inline scripts: this page's own language is the static one
  h = sub(h, "P='ja'", /\bP='ja'/g, `P='${lang}'`, 2);
  const inline = Object.fromEntries(LANGS.filter((l) => l !== lang).map((l) => [l, Object.fromEntries(inlineKeys.map((k) => [k, dicts[l][k]]))]));
  h = sub(h, 'inline i18n', inlineRe, (_, a, __, b) => a + JSON.stringify(inline).replace(/</g, '\\u003c') + b);

  // visible text + aria-labels
  h = h.replace(/(<[a-z0-9]+\b[^>]*\bdata-i18n="(\w+)"[^>]*>)([^<]*)/g, (_, tag, key) => tag + esc(need(key)));
  h = h.replace(/<[a-z0-9]+\b[^>]*\bdata-i18n-aria="(\w+)"[^>]*>/g, (tag, key) => sub(tag, `aria-label of ${key}`, /aria-label="[^"]*"/, `aria-label="${attr(need(key))}"`));
  // language picker state
  h = sub(h, 'picker selected', /(id="lp-ja"[^>]*aria-selected=")true/, '$1false');
  h = sub(h, 'picker select', new RegExp(`(id="lp-${lang}"[^>]*aria-selected=")false`), '$1true');
  const label = new RegExp(`id="lp-${lang}"[^>]*>(?:<svg[\\s\\S]*?</svg>)?([^<]+)</li>`).exec(h)?.[1];
  if (!label) throw new Error(`picker label for ${lang} not found`);
  h = sub(h, 'picker label', /(<span class="lp-cur" id="lp-cur">)[^<]*/, `$1${label}`);
  h = sub(h, 'picker flag', /(id="lp-flag"[^>]*><use href="#f-)ja/, `$1${lang}`);

  // JSON-LD
  h = sub(h, 'json-ld', /(<script type="application\/ld\+json">)([\s\S]*?)(<\/script>)/, (_, a, json, b) => {
    const ld = JSON.parse(json), ja = dicts.ja;
    for (const n of ld['@graph']) {
      const type = [].concat(n['@type']);
      if (type.includes('VideoGame')) {
        n.name = D.title; n.alternateName = LANGS.filter((l) => l !== lang).map((l) => dicts[l].title);
        n.url = url; n.description = D.meta_desc;
      } else if (type.includes('BreadcrumbList')) {
        n.itemListElement = [{ '@type': 'ListItem', position: 1, name: ja.title, item: SITE }, { '@type': 'ListItem', position: 2, name: D.title, item: url }];
      } else if (type.includes('HowTo')) {
        n.name = `${D.title} — ${need('steps_h')}`; n.inLanguage = HTML_LANG[lang];
        n.step.forEach((s, i) => { s.text = need(`step${i + 1}`); });
      } else if (type.includes('FAQPage')) {
        n.inLanguage = HTML_LANG[lang];
        n.mainEntity.forEach((q, i) => { q.name = need(`faq_q${i + 1}`); q.acceptedAnswer.text = need(`faq_a${i + 1}`); });
      }
    }
    ld['@graph'].push({ '@type': 'WebPage', '@id': `${url}#webpage`, url, name: D.meta_title, description: D.meta_desc, inLanguage: HTML_LANG[lang], isPartOf: { '@id': `${SITE}#website` }, about: { '@id': `${SITE}#game` } });
    return `${a}\n${JSON.stringify(ld).replace(/</g, '\\u003c')}\n${b}`;
  });

  // the page lives one directory down: relative URLs → ../
  h = h.replace(/\b(href|src|srcset)="([^"]+)"/g, (m, name, v) => {
    if (/^(?:[a-z][a-z0-9+.-]*:|\/|#)/i.test(v)) return m; // absolute, root-relative or same-document
    if (/[\s,]/.test(v)) throw new Error(`cannot rewrite ${m}`);
    return `${name}="../${v}"`;
  });
  return h;
}

for (const lang of LANGS.filter((l) => l !== 'ja')) {
  const html = build(lang);
  await mkdir(path.join(web, lang), { recursive: true });
  await writeFile(path.join(web, lang, 'index.html'), html);
  console.log(`${lang}/index.html  ${Buffer.byteLength(html)} bytes`);
}

// sitemap.xml: all five pages, each with the full reciprocal alternate set
const sitemapFile = path.join(web, 'sitemap.xml');
const old = await readFile(sitemapFile, 'utf8').catch(() => '');
const lastmod = process.env.LASTMOD || /<lastmod>([^<]+)<\/lastmod>/.exec(old)?.[1] || new Date().toISOString().slice(0, 10);
const alternates = [...LANGS.map((l) => `    <xhtml:link rel="alternate" hreflang="${HTML_LANG[l]}" href="${pageUrl(l)}"/>`), `    <xhtml:link rel="alternate" hreflang="x-default" href="${SITE}"/>`].join('\n');
const sitemap = `<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:xhtml="http://www.w3.org/1999/xhtml" xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">
${LANGS.map((l) => `  <url>
    <loc>${pageUrl(l)}</loc>
    <lastmod>${lastmod}</lastmod>
    <changefreq>weekly</changefreq>
    <priority>${l === 'ja' ? '1.0' : '0.9'}</priority>
${alternates}
    <image:image><image:loc>${SITE}og.jpg</image:loc></image:image>
  </url>`).join('\n')}
</urlset>
`;
await writeFile(sitemapFile, sitemap);
console.log(`sitemap.xml  ${LANGS.length} urls (lastmod ${lastmod})`);
