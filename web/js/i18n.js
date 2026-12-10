// Tiny i18n runtime. Locale dictionaries live in ./locales/<lang>.js and are loaded on demand.
import { K, store, MIC_LANGS } from './config.js';

export const LOCALES = ['ja', 'en', 'zh', 'ko', 'vi'];
export const HTML_LANG = { ja: 'ja', en: 'en', zh: 'zh-Hans', ko: 'ko', vi: 'vi' };
export const BCP47 = { ja: 'ja-JP', en: 'en-US', zh: 'cmn-CN', ko: 'ko-KR', vi: 'vi-VN' };
export const SPEECH_LANG = { ja: 'ja-JP', en: 'en-US', zh: 'zh-CN', ko: 'ko-KR', vi: 'vi-VN' };

const dicts = {};
let lang = 'ja';
const listeners = new Set();

export function detectLang() {
  const q = new URLSearchParams(location.search).get('lang');
  const norm = (s) => { s = (s || '').toLowerCase().slice(0, 2); return LOCALES.includes(s) ? s : null; };
  return norm(q) || norm(store.get(K.lang)) || (navigator.languages || [navigator.language]).map(norm).find(Boolean) || 'en';
}

export const getLang = () => lang;
export const onLangChange = (fn) => { listeners.add(fn); return () => listeners.delete(fn); };

export async function loadLocale(l) {
  if (!dicts[l]) dicts[l] = (await import(`./locales/${l}.js`)).default;
  return dicts[l];
}

/** Translate. Falls back to English, then Japanese, then the key itself. `{var}` placeholders; a `{name}` that the
 *  caller does not pass is the driver's name (see driverName). */
export function t(key, vars) {
  let s = dicts[lang]?.[key] ?? dicts.en?.[key] ?? dicts.ja?.[key] ?? key;
  if (vars) for (const k in vars) s = s.replaceAll(`{${k}}`, vars[k]);
  if (s.includes('{name}')) s = s.replaceAll('{name}', driverName());
  return s;
}

/** The driver's display name: the player's own (Settings; stored already sanitised) or the localized default. */
export const customDriverName = () => (store.get(K.driverName, '') || '').trim();
export const driverName = () => customDriverName() || t('akari');

/** BCP-47 code the player's speech is transcribed in: the Settings choice, else the UI language. */
export function micLang() {
  const v = store.get(K.micLang, '');
  return MIC_LANGS.includes(v) ? v : SPEECH_LANG[lang] || 'en-US';
}

/** Pick the best string from a `{ja,en,zh,ko,vi}` name object (streets, POIs). */
export function pickName(obj) {
  if (!obj) return '';
  if (typeof obj === 'string') return obj;
  return obj[lang] || obj.en || obj.ja || Object.values(obj)[0] || '';
}

/** Apply translations to `[data-i18n]` (text), `[data-i18n-aria]`, `[data-i18n-title]`, `[data-i18n-ph]`. */
export function applyI18n(root = document) {
  // Only touch nodes whose text really changes: rewriting identical text would dirty layout for the whole page.
  for (const el of root.querySelectorAll('[data-i18n]')) { const v = t(el.dataset.i18n); if (el.textContent !== v) el.textContent = v; }
  for (const el of root.querySelectorAll('[data-i18n-aria]')) { const v = t(el.dataset.i18nAria); if (el.getAttribute('aria-label') !== v) el.setAttribute('aria-label', v); }
  for (const el of root.querySelectorAll('[data-i18n-title]')) el.title = t(el.dataset.i18nTitle);
  for (const el of root.querySelectorAll('[data-i18n-ph]')) el.placeholder = t(el.dataset.i18nPh);
}

export async function setLang(l, { persist = true } = {}) {
  if (!LOCALES.includes(l)) l = 'en';
  await loadLocale(l);
  lang = l;
  if (persist) store.set(K.lang, l);
  const d = document;
  d.documentElement.lang = HTML_LANG[l];
  if (d.title !== t('meta_title')) d.title = t('meta_title');
  d.querySelector('meta[name=description]')?.setAttribute('content', t('meta_desc'));
  applyI18n(d);
  for (const fn of listeners) fn(l);
  return l;
}
