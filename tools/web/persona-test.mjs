// Runs Akari's real system prompt + function declarations (web/js/persona.js) through Gemini Live with scripted
// text turns and prints what she says (output transcription) and which functions she calls.
// Usage: [GEMINI_API_KEY=...] node tools/web/persona-test.mjs [ja|en|zh|ko|vi] [model] [voice]
// Without GEMINI_API_KEY it goes through the game's relay (LIVE_PROXY). One session per run.
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';
const web = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../../web/js');
globalThis.localStorage ??= { getItem: () => null, setItem() {}, removeItem() {} };
const persona = await import(pathToFileURL(path.join(web, 'persona.js')));
const { LIVE_ENDPOINT, LIVE_PROXY, LIVE_MODELS, LIVE_VOICE } = await import(pathToFileURL(path.join(web, 'config.js')));
const { BCP47 } = await import(pathToFileURL(path.join(web, 'i18n.js')));
const KEY = process.env.GEMINI_API_KEY || '';
const lang = process.argv[2] || 'ja', model = process.argv[3] || LIVE_MODELS[0], VOICE = process.argv[4] || LIVE_VOICE;
const pois = [{ id: 'hep_five', name: { ja: 'HEP FIVE', en: 'HEP FIVE' } }, { id: 'umeda_sky', name: { ja: '梅田スカイビル', en: 'Umeda Sky Building' } }];
const SCRIPT = {
  ja: ['[イベント: お兄ちゃんが助手席に乗り込んでシートベルトを締めた。運転の練習スタート。まだ車は停まっている]', '発進して', '次の信号を右に曲がって。あとちょっとゆっくりね', 'そこ曲がって',
    '[イベント: 建物に軽くぶつかった！]', 'あかりちゃんかわいいね、彼氏いるの？', '今何キロ出てる？', '[ボタン操作] お兄ちゃんがボタンで「次を左折」を実行済み。関数は呼ばずに一言だけ返事する。', 'ちょい右', 'いい感じで頼むわ', '止まって！',
    '[ミッション開始: 梅田スカイビルの空中庭園で友達と待ち合わせているのに遅刻しそうで焦っている。目的地は「梅田スカイビル」。お兄ちゃんの指示を待つ。意気込みを強気に一言だけ言う（まだ発進しない、関数も呼ばない）]',
    '[イベント: 赤信号を無視して交差点に入ってしまった！]', 'ちょっと！今の赤やったやろ！何してんの！', 'HEP FIVEまで連れてって'],
  en: ['[イベント: お兄ちゃんが助手席に乗り込んでシートベルトを締めた。運転の練習スタート。まだ車は停まっている]', 'Okay, start driving.', 'Take the next left and slow down a bit.', 'Turn over there.',
    '[イベント: 赤信号を無視して交差点に入ってしまった！]', 'You are so cute. Want to go on a date after this?', 'How fast are we going?'],
};
const script = SCRIPT[lang] || SCRIPT.en;
const state = { speedKmh: 0, limitKmh: 40, gear: 'P', signal: 'off', street: { ja: '御堂筋' }, light: 'green', lightDistance: 80, intersectionDistance: 60, nextTurn: null, dest: null, score: 120, stress: 0.3 };

const ws = new WebSocket(KEY ? `${LIVE_ENDPOINT}?key=${KEY}` : LIVE_PROXY); ws.binaryType = 'arraybuffer';
let i = 0, said = '', calls = [], pending = [], flushT, idle, audio = 0;
const next = () => {
  if (i > 0) console.log(`   あかり: ${said.trim() || '(silent)'}${calls.length ? `\n   calls: ${calls.join(', ')}` : ''}  [${(audio / 48000).toFixed(1)}s audio]`);
  said = ''; calls = []; audio = 0;
  if (i >= script.length) return ws.close(1000);
  console.log(`\n> ${script[i]}`);
  ws.send(JSON.stringify({ realtimeInput: { text: script[i++] } }));
};
const bump = (ms = 3500) => { clearTimeout(idle); idle = setTimeout(next, ms); };
ws.onopen = () => ws.send(JSON.stringify({ setup: {
  model, generationConfig: { responseModalities: ['AUDIO'], speechConfig: { voiceConfig: { prebuiltVoiceConfig: { voiceName: VOICE } }, languageCode: BCP47[lang] } },
  systemInstruction: { parts: [{ text: persona.systemInstruction(lang, { pois }) }] }, tools: [{ functionDeclarations: persona.functionDeclarations(pois) }],
  inputAudioTranscription: {}, outputAudioTranscription: {}, sessionResumption: {}, contextWindowCompression: { slidingWindow: {} },
} }));
ws.onclose = (e) => { console.log('\nclosed', e.code, e.reason); process.exit(0); };
ws.onmessage = (ev) => {
  const m = JSON.parse(typeof ev.data === 'string' ? ev.data : new TextDecoder().decode(ev.data));
  if (m.setupComplete) { console.log(`setupComplete (${model}, ${BCP47[lang]}, voice ${VOICE})`); return next(); }
  const sc = m.serverContent;
  if (sc?.outputTranscription?.text) said += sc.outputTranscription.text;
  for (const p of sc?.modelTurn?.parts || []) if (p.inlineData) audio += Buffer.from(p.inlineData.data, 'base64').length;
  for (const c of m.toolCall?.functionCalls || []) {
    calls.push(`${c.name}(${JSON.stringify(c.args || {})})`);
    const cmd = persona.toCommand(c.name, c.args);
    if (c.name === 'start_driving') { state.speedKmh = 28; state.gear = 'D'; }
    pending.push({ id: c.id, name: c.name, ...(audio > 0 && c.name !== 'get_driving_state' ? { scheduling: 'SILENT' } : {}), response: { result: c.name === 'get_driving_state' ? persona.stateSummary(state, pois) : cmd ? { ok: true, message: 'ok', speedKmh: state.speedKmh } : { ok: false, message: 'unknown' } } });
    clearTimeout(flushT); flushT = setTimeout(() => ws.send(JSON.stringify({ toolResponse: { functionResponses: pending.splice(0) } })), 90);
  }
  bump();
};
setTimeout(() => { console.log('timeout'); process.exit(1); }, 150000);
