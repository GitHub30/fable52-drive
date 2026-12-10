// Deploy step: append ?v=<version> to every relative .js / .css reference in the site so that a browser can never
// combine modules from two deploys (an old cached config.js with a new live.js fails to link: "does not provide an
// export named …"). Rewrites in place; run on the CI checkout only, never commit the result.
//
//   node tools/web/stamp-version.mjs <version> [webRoot=web]
import { readFileSync, writeFileSync, readdirSync, statSync } from 'node:fs';
import { join, extname } from 'node:path';

const [version, root = 'web'] = process.argv.slice(2);
if (!/^[\w.-]{4,40}$/.test(version || '')) { console.error('usage: stamp-version.mjs <version> [webRoot]'); process.exit(1); }

const walk = (dir) => readdirSync(dir).flatMap((n) => {
  const p = join(dir, n);
  if (n === 'assets' || n.startsWith('.')) return [];
  return statSync(p).isDirectory() ? walk(p) : [p];
});

// './x.js', '../engine/engine.js', `./locales/${l}.js` (module specifiers, new URL(...), worklets)
const jsRef = /(['"`])(\.{1,2}\/[^'"`\s?]+?\.js)(\1)/g;
// src="js/boot.js", href="../css/app.css", 'js/live.js' in the service worker precache list
const htmlRef = /((?:src|href)=")((?:\.\.\/)?(?:js|css|engine)\/[^"?]+\.(?:js|css))(")/g;
const swRef = /(['"])((?:js|css|engine)\/[^'"?]+\.(?:js|css))(\1)/g;

let files = 0, refs = 0;
const stamp = (re) => (m, a, path, b) => { refs++; return `${a}${path}?v=${version}${b}`; };
for (const f of walk(root)) {
  const ext = extname(f);
  if (!['.js', '.mjs', '.html'].includes(ext)) continue;
  const src = readFileSync(f, 'utf8');
  let out = src;
  if (ext === '.html') out = out.replace(htmlRef, stamp());
  else if (f.endsWith('sw.js')) out = out.replace(swRef, stamp());
  else out = out.replace(jsRef, stamp());
  if (out !== src) { writeFileSync(f, out); files++; }
}
console.log(`stamped ${refs} references in ${files} files with v=${version}`);
