// Central configuration. The only place where keys / ids / model names live.
export const SITE_URL = 'https://github30.github.io/fable52-drive/';
// Site root as an absolute URL (this file is <root>/js/config.js). Everything the scripts load is addressed from
// here, never relative to the document, because the per-language entry pages live one level down (en/, zh/, …).
export const ROOT = new URL('../', import.meta.url).href;

// No key ships with the game. Without a player key (Settings), Live goes through the Cloudflare Worker relay in
// workers/live-proxy/, which holds the shared key as a secret.
export const LIVE_PROXY = 'wss://kd-live-proxy.6j.workers.dev/live';

export const LIVE_ENDPOINT =
  'wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent';

// Tried in order; the first one that answers `setupComplete` wins (verified with tools/web/live-probe.mjs).
export const LIVE_MODELS = [
  'models/gemini-4-live',
  'models/gemini-3.8-live',
  'models/gemini-3.1-flash-live-preview',
  'models/gemini-2.5-flash-native-audio-latest',
];
export const LIVE_VOICE = 'Leda'; // bright, youthful female preset voice

export const GOOGLE_CLIENT_ID = '628607829305-vaq4a7km6nbpht6jgoll3h6m8t5uhe21.apps.googleusercontent.com';
export const GIS_SRC = 'https://accounts.google.com/gsi/client';

export const MIC_SAMPLE_RATE = 16000;
export const OUT_SAMPLE_RATE = 24000;
// Languages the player can pick for speech recognition (Settings → Microphone language); '' = follow the UI language.
export const MIC_LANGS = ['ja-JP', 'en-US', 'zh-CN', 'ko-KR', 'vi-VN'];
export const DRIVER_NAME_MAX = 12; // characters of a custom driver name (Settings)

// localStorage keys
export const K = {
  theme: 'kd.theme', lang: 'kd.lang', quality: 'kd.quality', voice: 'kd.voice', apiKey: 'kd.geminiKey',
  profile: 'kd.profile', scores: 'kd.scores', pad: 'kd.pad', time: 'kd.time', volume: 'kd.volume',
  micLang: 'kd.micLang', driverName: 'kd.driverName', mouseSens: 'kd.mouseSens',
};

export const store = {
  get(k, d = null) { try { const v = localStorage.getItem(k); return v === null ? d : v; } catch { return d; } },
  set(k, v) { try { v === null || v === undefined ? localStorage.removeItem(k) : localStorage.setItem(k, v); } catch { /* private mode */ } },
  json(k, d = null) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } },
  setJson(k, v) { this.set(k, JSON.stringify(v)); },
};

export const getApiKey = () => (store.get(K.apiKey, '') || '').trim(); // '' = use LIVE_PROXY
