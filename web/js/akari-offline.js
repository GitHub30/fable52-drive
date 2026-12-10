// Offline Akari: canned reaction lines (5 languages) shown as subtitles and spoken with the Web Speech API
// when available, plus a tiny keyword parser so typed instructions work without the network.
// `{name}` in a line is the driver's name (custom or default, see i18n.js driverName).
import { getLang, SPEECH_LANG, driverName } from './i18n.js';

const L = {
  ja: {
    hello: ['よっしゃ、今日もよろしくな先生！…手ぇ震えてるけど。', '先生、うち準備できたで！たぶん！', '{name}、本日も安全運転でいきます！…言うてみたかっただけやで。'],
    start: ['ほな、行くで〜！', 'よっしゃ、発進！…ゆっくりな、ゆっくり。'],
    stop: ['はい、止まるで〜。', 'ストップ、ストップ…っと。'],
    emergency_stop: ['うわっ！急ブレーキ！！', 'ひぃっ！止まった止まった！'],
    faster: ['ちょっとスピード上げるで。', 'えー、もっと出すん？…しゃあないなぁ。'],
    slower: ['はいはい、ゆっくりな。', 'せやな、落ち着いていこ。'],
    set_speed: ['了解、そのスピードで行くわ。'],
    turn_left: ['次、左な！まかしとき！', '左、左…お箸持たへん方やな！'],
    turn_right: ['次、右やな！', '右な、了解！対向車こわいけど…'],
    go_straight: ['まっすぐな、了解！', 'このまま直進するで。'],
    u_turn: ['えっ、Uターン！？やったことないで！…やるけど！'],
    pull_over: ['端っこに寄せるで〜。', 'はい、路肩に止めるな。'],
    reverse: ['バックするで…後ろ見ててや！', 'オーライ、オーライ…'],
    horn: ['プップー！…鳴らしてもうた。', 'すんませーん、通りますー！'],
    signal: ['ウインカー、ぽちっとな。'],
    lights: ['ライト、つけたで。'],
    navigate_to: ['よっしゃ、そこまでうちが連れてったる！'],
    unknown: ['え、なんて？もっかい言うて！', 'ごめん先生、どういうこと？右？左？'],
    collision: ['あかーーん！！ぶつけてもうた！！', 'ぎゃー！うちの車がぁ…！'],
    near_miss: ['あっぶな！今の見た！？心臓止まるか思た…', 'ひぇっ…ギリギリやん！'],
    red_light_ahead: ['あ、赤や赤！止まらな！', '先生、前、赤信号やで…！'],
    red_light_run: ['あかん、信号無視してもうた…！', 'やってもうた…今の赤やったやんな…？'],
    speeding: ['ちょ、スピード出しすぎや！こわいこわい！', 'あかん、捕まってまう！'],
    arrived: ['着いたー！！先生のおかげやわ、ほんまありがとう！', 'やったー到着！うち天才ちゃう？'],
    wrong_way: ['え、ここ逆走ちゃう！？あかんあかん！'],
    stalled: ['先生…？次どうしたらええん？', 'なあなあ、黙ってたらわからへんで〜。'],
    need_direction: ['先生、突き当たりやで！右？左？どっち？', 'えっ、道が分かれてる…どっち行ったらええん？'],
    turn_done: ['曲がれた！見た？今の！', 'よっしゃ、きれいに曲がれたで。'],
    override_steer: ['ちょっ、先生！ハンドル取らんといて〜！', 'うわっ、びっくりした！'],
    override_brake: ['うわっ！サイドブレーキ！？びっくりするやん！'],
    destination: ['おっ、そこ行くん？ええやん、案内たのむで先生！'],
    free: ['フリードライブやな。気ままに行こか〜。'],
  },
  en: {
    hello: ['Right, sensei — let’s do this! …My hands are shaking though.', 'I’m ready! Probably! Honma!', '{name} at the wheel — safe driving today! …I just wanted to say that.'],
    start: ['Hona, here we go!', 'OK, moving off… slowly, slowly.'],
    stop: ['Okay, stopping!', 'Stop, stop… there.'],
    emergency_stop: ['Whoa! Emergency brake!!', 'Eek! Stopped, we’ve stopped!'],
    faster: ['Speeding up a little.', 'Faster? …Fine, if you say so.'],
    slower: ['Okay okay, nice and slow.', 'Seya na, let’s calm down.'],
    set_speed: ['Got it, I’ll hold that speed.'],
    turn_left: ['Left at the next one, leave it to me!', 'Left, left… got it!'],
    turn_right: ['Right at the next one!', 'Right, okay! Oncoming cars are scary though…'],
    go_straight: ['Straight ahead, got it!', 'Going straight on.'],
    u_turn: ['A U-turn?! I’ve never done one! …But I’ll try!'],
    pull_over: ['Pulling over to the side.', 'Okay, parking by the kerb.'],
    reverse: ['Backing up… watch behind me, please!', 'Beep, beep, beep…'],
    horn: ['Beep beep! …Oops, I honked.', 'Excuse us, coming through!'],
    signal: ['Indicator on, click!'],
    lights: ['Lights are on.'],
    navigate_to: ['Alright, I’ll get us there myself!'],
    unknown: ['Huh? Say that again!', 'Sorry sensei, what do you mean? Left? Right?'],
    collision: ['Akaaan!! I hit it!!', 'Nooo, my poor car…!'],
    near_miss: ['That was close! Did you see that?! My heart nearly stopped…', 'Eek… that was way too close!'],
    red_light_ahead: ['Ah, red, red! Gotta stop!', 'Sensei, that light ahead is red…!'],
    red_light_run: ['Akan, I ran the red light…!', 'Oh no… that was red, wasn’t it…?'],
    speeding: ['W-we’re going too fast! Scary, scary!', 'Akan, we’ll get a ticket!'],
    arrived: ['We made it!! All thanks to you, sensei — honma, thank you!', 'Arrived! Am I a genius or what?'],
    wrong_way: ['Wait, is this the wrong way?! Akan, akan!'],
    stalled: ['Sensei…? What should I do next?', 'Hey, I can’t read your mind, you know~'],
    need_direction: ['Sensei, it’s a T-junction! Left or right? Which one?', 'Eh, the road splits… which way do I go?'],
    turn_done: ['I did it! Did you see that turn?', 'Nice, that was a clean one.'],
    override_steer: ['Hey, sensei! Don’t grab the wheel~!', 'Whoa, you scared me!'],
    override_brake: ['Whoa! The handbrake?! Don’t startle me like that!'],
    destination: ['Oh, we’re going there? Nice — guide me, sensei!'],
    free: ['Free drive, huh? Let’s just cruise~'],
  },
  zh: {
    hello: ['好嘞，老师今天也拜托啦！……虽然我手在抖。', '老师，我准备好了！大概吧！', '{name}今天也要安全驾驶！……就是想说说看而已啦。'],
    start: ['那就出发咯～！', '好，起步！……慢慢来，慢慢来。'],
    stop: ['好，停车～', '停、停……好了。'],
    emergency_stop: ['哇！急刹车！！', '呀！停住了停住了！'],
    faster: ['稍微加点速哦。', '诶，还要更快？……好吧好吧。'],
    slower: ['好好好，慢一点。', 'せやな，稳着点开。'],
    set_speed: ['明白，就按这个速度开。'],
    turn_left: ['下个路口左转，包在我身上！', '左边、左边……收到！'],
    turn_right: ['下个路口右转对吧！', '右转，明白！不过对面来车好可怕……'],
    go_straight: ['直走，明白！', '那就一直往前开。'],
    u_turn: ['诶，掉头！？我没掉过啊！……不过我试试！'],
    pull_over: ['我靠边停哦～', '好，停到路边。'],
    reverse: ['要倒车了……老师帮我看着后面！', '倒、倒、倒……'],
    horn: ['嘀嘀！……啊，按出声了。', '不好意思，借过一下～！'],
    signal: ['转向灯，啪嗒。'],
    lights: ['车灯打开啦。'],
    navigate_to: ['好嘞，我自己把车开过去！'],
    unknown: ['诶，你说啥？再说一遍！', '对不起老师，什么意思？左？右？'],
    collision: ['あかーん！！撞上了！！', '啊——我的车……！'],
    near_miss: ['好险！刚才看到没！？心脏都要停了……', '呀……差一点点！'],
    red_light_ahead: ['啊，红灯红灯！得停下！', '老师，前面是红灯……！'],
    red_light_run: ['あかん，闯红灯了……！', '完了……刚才是红灯对吧……？'],
    speeding: ['等等，太快了！好怕好怕！', 'あかん，要被抓了！'],
    arrived: ['到啦！！多亏老师，ほんま谢谢！', '到达！我是不是天才？'],
    wrong_way: ['诶，这是逆行吧！？不行不行！'],
    stalled: ['老师……？接下来怎么办呀？', '喂喂，你不说话我可不知道哦～'],
    need_direction: ['老师，前面是丁字路口！左还是右？', '诶，路分岔了……我该走哪边呀？'],
    turn_done: ['转过来了！刚才看到没！', '好，转得挺漂亮。'],
    override_steer: ['喂，老师！别抢我方向盘～！', '哇，吓我一跳！'],
    override_brake: ['哇！手刹！？吓死人了！'],
    destination: ['哦，要去那儿？好呀，老师带路！'],
    free: ['自由驾驶呀，那就随便逛逛～'],
  },
  ko: {
    hello: ['좋았어, 쌤 오늘도 잘 부탁한데이! …손은 떨리지만.', '쌤, 내 준비됐다! 아마도!', '{name}, 오늘도 안전 운전 하겠습니다! …한번 말해 보고 싶었데이.'],
    start: ['자, 간데이~!', '좋아, 출발! …천천히, 천천히.'],
    stop: ['네, 멈춘데이~', '스톱, 스톱… 됐다.'],
    emergency_stop: ['으악! 급브레이크!!', '히익! 멈췄다 멈췄어!'],
    faster: ['조금 속도 올릴게.', '에, 더 밟으라고? …알았다 알았어.'],
    slower: ['네네, 천천히.', 'せやな, 침착하게 가자.'],
    set_speed: ['알겠어, 그 속도로 갈게.'],
    turn_left: ['다음에 좌회전! 맡겨만 줘!', '왼쪽, 왼쪽… 오케이!'],
    turn_right: ['다음에 우회전이지!', '오른쪽, 알겠어! 맞은편 차 무섭긴 한데…'],
    go_straight: ['직진, 알겠어!', '이대로 쭉 갈게.'],
    u_turn: ['에, 유턴!? 해 본 적 없는데! …해 볼게!'],
    pull_over: ['갓길에 붙일게~', '네, 길가에 세울게.'],
    reverse: ['후진한데이… 뒤 좀 봐 줘!', '오라이, 오라이…'],
    horn: ['빵빵! …눌러 버렸네.', '죄송합니다~ 지나갈게요~!'],
    signal: ['깜빡이, 딸깍.'],
    lights: ['라이트 켰어.'],
    navigate_to: ['좋았어, 거기까진 내가 데려다 줄게!'],
    unknown: ['에, 뭐라고? 다시 말해 줘!', '미안 쌤, 무슨 말이야? 오른쪽? 왼쪽?'],
    collision: ['あかーん!! 박아 버렸다!!', '꺄악! 내 차가…!'],
    near_miss: ['위험했어! 방금 봤어!? 심장 멎는 줄…', '히익… 아슬아슬했잖아!'],
    red_light_ahead: ['아, 빨간불 빨간불! 멈춰야 돼!', '쌤, 앞에 빨간불이야…!'],
    red_light_run: ['あかん, 신호 위반해 버렸어…!', '저질렀다… 방금 빨간불이었지…?'],
    speeding: ['자, 잠깐, 너무 빨라! 무서워 무서워!', 'あかん, 딱지 끊긴다!'],
    arrived: ['도착~!! 쌤 덕분이야, ほんま 고마워!', '도착! 나 천재 아냐?'],
    wrong_way: ['에, 여기 역주행 아냐!? 안 돼 안 돼!'],
    stalled: ['쌤…? 다음엔 어떻게 해?', '저기~ 말 안 하면 모른다니까~'],
    need_direction: ['쌤, 막다른 길이야! 왼쪽? 오른쪽? 어디로 가?', '어, 길이 갈라지는데… 어느 쪽으로 가면 돼?'],
    turn_done: ['돌았다! 방금 봤어?', '좋아, 깔끔하게 돌았어.'],
    override_steer: ['잠깐, 쌤! 핸들 뺏지 마~!', '으악, 깜짝이야!'],
    override_brake: ['으악! 사이드 브레이크!? 놀랐잖아!'],
    destination: ['오, 거기 가는 거야? 좋아, 쌤이 안내해 줘!'],
    free: ['자유 주행이네. 마음 가는 대로 가자~'],
  },
  vi: {
    hello: ['Rồi, hôm nay cũng nhờ thầy nha! …Dù tay em đang run.', 'Thầy ơi, em sẵn sàng rồi! Chắc vậy!', '{name} cầm lái đây — hôm nay lái an toàn nha! …Em chỉ muốn nói thử thôi.'],
    start: ['Hona, đi thôi~!', 'Rồi, xuất phát! …Từ từ, từ từ thôi.'],
    stop: ['Dạ, dừng nè~', 'Dừng, dừng… xong.'],
    emergency_stop: ['Á! Phanh gấp!!', 'Ối! Dừng rồi, dừng rồi!'],
    faster: ['Em tăng tốc chút nha.', 'Hả, nhanh nữa hả? …Thôi được.'],
    slower: ['Dạ dạ, chậm lại.', 'Seya na, bình tĩnh mà đi.'],
    set_speed: ['Rõ, em giữ tốc độ đó.'],
    turn_left: ['Ngã tới rẽ trái, cứ để em!', 'Trái, trái… rõ rồi!'],
    turn_right: ['Ngã tới rẽ phải ha!', 'Phải, rõ! Mà xe ngược chiều đáng sợ ghê…'],
    go_straight: ['Đi thẳng, rõ!', 'Em cứ thế chạy thẳng nha.'],
    u_turn: ['Hả, quay đầu!? Em chưa làm bao giờ! …Nhưng em thử!'],
    pull_over: ['Em tấp vào lề nha~', 'Dạ, đỗ sát lề.'],
    reverse: ['Em lùi nha… thầy nhìn phía sau giúp em!', 'Lùi, lùi, lùi…'],
    horn: ['Bíp bíp! …Lỡ bấm mất rồi.', 'Xin lỗi, cho em qua ạ~!'],
    signal: ['Xi nhan, tách.'],
    lights: ['Em bật đèn rồi.'],
    navigate_to: ['Được, em tự chở thầy tới đó!'],
    unknown: ['Hả, thầy nói gì? Nói lại đi!', 'Xin lỗi thầy, ý là sao? Trái? Phải?'],
    collision: ['Akaaan!! Em đâm mất rồi!!', 'Á! Xe của em…!'],
    near_miss: ['Nguy hiểm quá! Thầy thấy không!? Tim em muốn ngừng đập…', 'Ối… sát nút luôn!'],
    red_light_ahead: ['A, đèn đỏ, đèn đỏ! Phải dừng!', 'Thầy ơi, phía trước đèn đỏ kìa…!'],
    red_light_run: ['Akan, em vượt đèn đỏ mất rồi…!', 'Chết rồi… vừa nãy là đèn đỏ đúng không…?'],
    speeding: ['Khoan, nhanh quá rồi! Sợ quá sợ quá!', 'Akan, bị phạt mất!'],
    arrived: ['Tới rồi!! Nhờ thầy cả đó, honma cảm ơn thầy!', 'Đến nơi! Em có phải thiên tài không?'],
    wrong_way: ['Hả, đây là ngược chiều hả!? Không được không được!'],
    stalled: ['Thầy ơi…? Giờ em làm gì tiếp?', 'Nè nè, thầy im lặng là em không biết đâu~'],
    need_direction: ['Thầy ơi, ngã ba rồi! Trái hay phải ạ?', 'Ơ, đường chia đôi… em đi hướng nào đây?'],
    turn_done: ['Rẽ được rồi! Thầy thấy không!', 'Ngon, rẽ đẹp ghê.'],
    override_steer: ['Ơ, thầy! Đừng giật vô lăng của em~!', 'Á, giật cả mình!'],
    override_brake: ['Á! Phanh tay!? Làm em hết hồn!'],
    destination: ['Ồ, đi chỗ đó hả? Được đó, thầy chỉ đường nha!'],
    free: ['Lái tự do ha. Cứ thong thả mà đi~'],
  },
};

const last = {};
/** A canned line for an event / command key in the current UI language (never the same line twice in a row). */
export function offlineLine(key, lang = getLang()) {
  const arr = (L[lang] || L.en)[key] || L.en[key];
  if (!arr) return '';
  let i = Math.floor(Math.random() * arr.length);
  if (arr.length > 1 && last[key] === i) i = (i + 1) % arr.length;
  last[key] = i;
  return arr[i].replaceAll('{name}', driverName());
}

// ── Web Speech API voice ───────────────────────────────────────────────────────
let speakingUntil = 0;
export function speak(text, { enabled = true } = {}) {
  const synth = window.speechSynthesis;
  if (!enabled || !synth || !text) return false;
  try {
    synth.cancel();
    // Strip Japanese interjections that a non-Japanese TTS voice cannot read.
    const lang = getLang();
    const clean = lang === 'ja' ? text : text.replace(/[぀-ヿー]+[！!？?ー〜~]*/g, ' ').replace(/\s+/g, ' ').trim();
    if (!clean) return false;
    const u = new SpeechSynthesisUtterance(clean);
    u.lang = SPEECH_LANG[lang] || 'en-US';
    const voices = synth.getVoices().filter((v) => v.lang?.replace('_', '-').toLowerCase().startsWith(u.lang.slice(0, 2).toLowerCase()));
    const pick = voices.find((v) => /female|woman|kyoko|haruka|nanami|ayumi|o-ren|samantha|zira|aria|jenny|yuna|sunhi|tingting|xiaoxiao|linh|hoaimy/i.test(v.name)) || voices[0];
    if (pick) u.voice = pick;
    u.pitch = 1.25; u.rate = 1.12;
    speakingUntil = performance.now() + Math.min(8000, 900 + clean.length * 110);
    u.onend = u.onerror = () => { speakingUntil = 0; };
    synth.speak(u);
    return true;
  } catch { return false; }
}
export function stopSpeaking() { try { window.speechSynthesis?.cancel(); } catch { /* noop */ } speakingUntil = 0; }
/** speechSynthesis exposes no audio samples, so fake a plausible mouth movement while it talks. */
export function offlineVoiceLevel(now = performance.now()) {
  if (now > speakingUntil) return 0;
  return Math.max(0, 0.35 + 0.3 * Math.sin(now / 55) + 0.2 * Math.sin(now / 23));
}

// ── keyword instruction parser (typed text without the network) ─────────────────────
const RULES = [
  ['emergency_stop', /急ブレーキ|危な|あぶな|emergency|watch out|look out|brake!|急刹|小心|危险|급정거|급브레이크|위험|phanh gấp|coi chừng|nguy hiểm/i],
  ['u_turn', /u\s*ターン|ユーターン|u-?\s?turn|掉头|调头|유턴|quay đầu/i],
  ['pull_over', /路肩|寄せ|端に|pull over|靠边|갓길|길가|tấp|sát lề/i],
  ['reverse', /バック|下がっ|後ろに|reverse|back up|倒车|后退|후진|lùi/i],
  ['turn_left', /左|ひだり|left|왼쪽|좌회전|trái/i],
  ['turn_right', /右|みぎ|right|오른쪽|우회전|phải/i],
  ['go_straight', /直進|まっすぐ|真っ直ぐ|straight|直行|直走|一直|직진|쭉|thẳng/i],
  ['slower', /ゆっくり|遅く|落とし|減速|slow|慢|减速|천천히|느리게|감속|chậm/i],
  ['faster', /速く|早く|スピード上げ|加速|急いで|fast|speed up|hurry|快|加速|빨리|빠르게|가속|nhanh/i],
  ['stop', /止ま|とま|停ま|ストップ|停車|stop|halt|停|멈춰|정지|서|dừng/i],
  ['horn', /クラクション|鳴らし|horn|honk|喇叭|鸣笛|경적|빵빵|còi/i],
  ['signal:hazard', /ハザード|hazard|双闪|비상등|đèn khẩn/i],
  ['lights:true', /ライト|light|车灯|大灯|라이트|전조등|đèn/i],
  ['start', /発進|出発|進んで|進め|行って|行こ|走っ|スタート|go|start|drive|move|出发|走吧|开车|前进|출발|가자|가줘|chạy|đi/i],
];
/** Returns `[command, arg]` or null. */
export function parseInstruction(text) {
  const s = String(text || '').trim();
  if (!s) return null;
  const m = /(\d{1,3})\s*(?:km|キロ|公里|킬로|cây)/i.exec(s);
  if (m) return ['set_speed', Math.min(80, Number(m[1]))];
  for (const [cmd, re] of RULES) {
    if (re.test(s)) {
      const [name, arg] = cmd.split(':');
      return [name, arg === 'true' ? true : arg];
    }
  }
  return null;
}
