// Probe of the Gemini Live wire protocol (raw WebSocket, no SDK).
// Usage: GEMINI_API_KEY=... node tools/web/live-probe.mjs [model] [--text "..."] [--variant N]
// Prints every distinct server message shape, counts audio bytes, answers tool calls.
const KEY = process.env.GEMINI_API_KEY;
if (!KEY) { console.error('set GEMINI_API_KEY'); process.exit(2); }
const args = process.argv.slice(2);
const opt = (n, d) => { const i = args.indexOf('--' + n); return i >= 0 ? args[i + 1] : d; };
const model = args[0] && !args[0].startsWith('--') ? args[0] : 'models/gemini-4-live';
const text = opt('text', '発進して、次の交差点を左に曲がって。');
const mode = opt('mode', 'realtime');      // realtime | client
const extra = JSON.parse(opt('extra', '{}')); // merged into setup
const noLang = args.includes('--nolang');
const URL_ = 'wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?key=' + KEY;

const fn = (name, description, properties, required) => ({
  name, description,
  ...(properties ? { parameters: { type: 'OBJECT', properties, ...(required ? { required } : {}) } } : {}),
});
const setup = {
  model,
  generationConfig: {
    responseModalities: ['AUDIO'],
    speechConfig: {
      voiceConfig: { prebuiltVoiceConfig: { voiceName: opt('voice', 'Leda') } },
      ...(noLang ? {} : { languageCode: 'ja-JP' }),
    },
  },
  systemInstruction: { parts: [{ text: 'あなたは大阪出身の22歳「あかり」。免許取りたてで運転中。関西弁で1文だけ短く返事する。運転の指示を受けたら必ず対応する関数を呼ぶ。' }] },
  tools: [{ functionDeclarations: [
    fn('start_driving', '車を発進させる'),
    fn('stop_car', '車を止める'),
    fn('turn_left', '次の交差点で左折する'),
    fn('turn_right', '次の交差点で右折する'),
    fn('set_speed', '目標速度を設定する', { kmh: { type: 'NUMBER', description: 'km/h' } }, ['kmh']),
    fn('get_driving_state', '現在の速度・信号・道路名を取得する'),
  ] }],
  inputAudioTranscription: {},
  outputAudioTranscription: {},
  realtimeInputConfig: { automaticActivityDetection: { silenceDurationMs: 600 } },
  sessionResumption: {},
  contextWindowCompression: { slidingWindow: {} },
  ...extra,
};

const ws = new WebSocket(URL_);
ws.binaryType = 'arraybuffer';
const t0 = Date.now();
const log = (...a) => console.log(((Date.now() - t0) / 1000).toFixed(2).padStart(6), ...a);
let audioBytes = 0, audioChunks = 0, mime = null, outText = '', inText = '', turns = 0, shapes = new Set();
const decode = async (d) => typeof d === 'string' ? d : d instanceof Blob ? await d.text() : new TextDecoder().decode(d);
const shape = (o, p = '') => Object.entries(o).flatMap(([k, v]) =>
  v && typeof v === 'object' && !Array.isArray(v) ? shape(v, p + k + '.') : [p + k + (Array.isArray(v) ? '[]' : '')]);

ws.onopen = () => { log('open; frame type sent: text JSON'); ws.send(JSON.stringify({ setup })); };
ws.onerror = (e) => log('ERROR', e.message || e.type);
ws.onclose = (e) => {
  log('close', e.code, JSON.stringify(e.reason));
  log('SUMMARY', JSON.stringify({ model, audioChunks, audioBytes, seconds: +(audioBytes / 2 / 24000).toFixed(2), mime, outText, inText, turns }));
  log('SHAPES', [...shapes].sort().join('\n        '));
  process.exit(audioBytes > 0 ? 0 : 1);
};
ws.onmessage = async (ev) => {
  await 0;
  const frame = typeof ev.data === 'string' ? 'text' : 'binary';
  const m = JSON.parse(await decode(ev.data));
  for (const s of shape(m)) shapes.add(s);
  if (m.setupComplete) {
    log('setupComplete (frame=' + frame + ')', JSON.stringify(m));
    if (mode === 'client') ws.send(JSON.stringify({ clientContent: { turns: [{ role: 'user', parts: [{ text }] }], turnComplete: true } }));
    else ws.send(JSON.stringify({ realtimeInput: { text } }));
    return;
  }
  const sc = m.serverContent;
  if (sc) {
    for (const p of sc.modelTurn?.parts || []) {
      if (p.inlineData) { audioChunks++; pcm.push(Buffer.from(p.inlineData.data, 'base64')); audioBytes += Buffer.from(p.inlineData.data, 'base64').length; if (mime !== p.inlineData.mimeType) { mime = p.inlineData.mimeType; log('audio mime', mime); } }
      else log('part', JSON.stringify(p).slice(0, 300));
    }
    if (sc.outputTranscription) outText += sc.outputTranscription.text || '';
    if (sc.inputTranscription) inText += sc.inputTranscription.text || '';
    const rest = { ...sc }; delete rest.modelTurn; delete rest.outputTranscription; delete rest.inputTranscription;
    if (Object.keys(rest).length) log('serverContent', JSON.stringify(rest));
    if (sc.turnComplete) turns++;
  }
  bump();
  if (m.toolCall) {
    log('toolCall', JSON.stringify(m.toolCall));
    // Finding: gemini-4-live emits one toolCall message per call; answering each separately makes the
    // model speak once per response (duplicate lines). So responses are batched and flushed together.
    for (const c of m.toolCall.functionCalls) pending.push({
      id: c.id, name: c.name, ...(opt('sched', '') ? { scheduling: opt('sched', '') } : {}),
      response: c.name === 'get_driving_state' ? { result: { speedKmh: 32, limitKmh: 40, street: '御堂筋', light: 'red', lightDistance: 40 } } : { result: { ok: true, message: 'ok' } },
    });
    if (args.includes('--nobatch')) flush(); else { clearTimeout(flushT); flushT = setTimeout(flush, 120); }
  }
  for (const k of Object.keys(m)) if (!['serverContent', 'toolCall', 'setupComplete'].includes(k)) log(k, JSON.stringify(m[k]).slice(0, 260));
};
// Script: after each period of 3 s silence from the server run the next step.
const pcm = [], pending = [];
let flushT = null;
function flush() { if (pending.length) { log('-> toolResponse x' + pending.length); ws.send(JSON.stringify({ toolResponse: { functionResponses: pending.splice(0) } })); } }
const maxSteps = +opt('steps', 9);
let step = 0, idle = null;
function bump() { clearTimeout(idle); idle = setTimeout(next, 3000); }
function next() {
  step++;
  if (step > maxSteps) return ws.close(1000);
  if (step === 1 && args.includes('--ctx')) {
    // Silent context: clientContent with turnComplete:false must NOT trigger a reply; the next question should use it.
    log('-> silent context via clientContent turnComplete:false, wait 2.5 s, then ask');
    ws.send(JSON.stringify({ clientContent: { turns: [{ role: 'user', parts: [{ text: '[状況] 道路:曽根崎通 速度:27km/h 制限:50 信号:青 目的地:HEP FIVEまで320m' }] }], turnComplete: false } }));
    setTimeout(() => { log('-> ask'); ws.send(JSON.stringify({ realtimeInput: { text: '関数は呼ばずに答えて。今どの道路を走ってて、目的地まであと何メートル？' } })); bump(); }, 2500);
  } else if (step === 1) {
    log('-> step 2: context event + question (realtimeInput.text)');
    ws.send(JSON.stringify({ realtimeInput: { text: '[イベント: 赤信号まで40m] いま何キロ出てる？' } }));
  } else if (step === 2 && args.includes('--echo') && pcm.length) {
    // Feed the model's own 24 kHz speech back as 16 kHz mic audio to verify realtimeInput.audio + inputTranscription.
    const src = new Int16Array(Buffer.concat(pcm).buffer.slice(0));
    const n = Math.floor(src.length * 2 / 3), dst = new Int16Array(n + 16000 * 2);
    for (let i = 0; i < n; i++) { const x = i * 1.5, a = Math.floor(x); dst[i] = src[a] + (src[Math.min(a + 1, src.length - 1)] - src[a]) * (x - a); }
    log('-> step 3: sending', (n / 16000).toFixed(1), 's of 16 kHz PCM as realtimeInput.audio (100 ms chunks) + 2 s silence');
    for (let o = 0; o < dst.length; o += 1600)
      ws.send(JSON.stringify({ realtimeInput: { audio: { data: Buffer.from(dst.buffer, o * 2, Math.min(1600, dst.length - o) * 2).toString('base64'), mimeType: 'audio/pcm;rate=16000' } } }));
    ws.send(JSON.stringify({ realtimeInput: { audioStreamEnd: true } }));
  } else ws.close(1000);
  bump();
}
setTimeout(() => { log('timeout'); ws.close(1000); }, +opt('timeout', 60000));
