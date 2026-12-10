// Development stand-in for web/engine/engine.js (same API, 2D canvas, fake physics on a street grid).
// Used only with ?mock=1 (or when the real engine fails to import on localhost). Never precached.
const GRID = 120, HALF = 600, ROAD_W = 14;
const NAMES = [
  { ja: '御堂筋', en: 'Midosuji', zh: '御堂筋', ko: '미도스지', vi: 'Midosuji' },
  { ja: '曽根崎通', en: 'Sonezaki-dori', zh: '曾根崎通', ko: '소네자키도리', vi: 'Sonezaki-dori' },
  { ja: '扇町通', en: 'Ogimachi-dori', zh: '扇町通', ko: '오기마치도리', vi: 'Ogimachi-dori' },
  { ja: '四つ橋筋', en: 'Yotsubashi-suji', zh: '四桥筋', ko: '요쓰바시스지', vi: 'Yotsubashi-suji' },
  { ja: '新御堂筋', en: 'Shin-Midosuji', zh: '新御堂筋', ko: '신미도스지', vi: 'Shin-Midosuji' },
];
const POIS = [
  { id: 'hep_five', kind: 'landmark', x: 240, z: -120, name: { ja: 'HEP FIVE', en: 'HEP FIVE', zh: 'HEP FIVE', ko: 'HEP FIVE', vi: 'HEP FIVE' } },
  { id: 'umeda_sky', kind: 'landmark', x: -480, z: -360, name: { ja: '梅田スカイビル', en: 'Umeda Sky Building', zh: '梅田蓝天大厦', ko: '우메다 스카이 빌딩', vi: 'Umeda Sky Building' } },
  { id: 'osaka_station', kind: 'station', x: 0, z: 0, name: { ja: '大阪駅', en: 'Osaka Station', zh: '大阪站', ko: '오사카역', vi: 'Ga Osaka' } },
  { id: 'ohatsu_tenjin', kind: 'shrine', x: 360, z: 360, name: { ja: 'お初天神', en: 'Ohatsu Tenjin Shrine', zh: '露天神社', ko: '오하쓰 텐진', vi: 'Đền Ohatsu Tenjin' } },
  // ids used by the missions (js/missions.js), laid out on the mock street grid
  { id: 'herbis_plaza', kind: 'shopping', x: -120, z: -240, name: { ja: 'ハービスPLAZA', en: 'Herbis Plaza', zh: 'Herbis PLAZA', ko: '허비스 PLAZA', vi: 'Herbis Plaza' } },
  { id: 'kitashinchi', kind: 'landmark', x: 240, z: 240, name: { ja: '北新地', en: 'Kitashinchi', zh: '北新地', ko: '기타신치', vi: 'Kitashinchi' } },
  { id: 'hankyu_dept', kind: 'shopping', x: 120, z: -120, name: { ja: '阪急うめだ本店', en: 'Hankyu Umeda Main Store', zh: '阪急梅田总店', ko: '한큐 우메다 본점', vi: 'Hankyu Umeda' } },
  { id: 'chayamachi_nu', kind: 'shopping', x: 240, z: -360, name: { ja: '茶屋町・NU茶屋町', en: 'Chayamachi / NU Chayamachi', zh: '茶屋町', ko: '차야마치', vi: 'Chayamachi' } },
  { id: 'grand_front', kind: 'shopping', x: -120, z: -360, name: { ja: 'グランフロント大阪', en: 'Grand Front Osaka', zh: '大阪 Grand Front', ko: '그랜드 프론트 오사카', vi: 'Grand Front Osaka' } },
];
const DIRS = [[0, -1], [1, 0], [0, 1], [-1, 0]]; // N E S W (x east, z south)

function makeMinimap() {
  const c = document.createElement('canvas'); c.width = c.height = 512;
  const g = c.getContext('2d'), s = 512 / (HALF * 2 + 80);
  g.fillStyle = '#e9e4da'; g.fillRect(0, 0, 512, 512);
  g.fillStyle = '#d2cabb';
  for (let x = -HALF; x < HALF; x += GRID) for (let z = -HALF; z < HALF; z += GRID) g.fillRect((x + HALF + 40 + 14) * s, (z + HALF + 40 + 14) * s, (GRID - 28) * s, (GRID - 28) * s);
  g.strokeStyle = '#fff'; g.lineWidth = ROAD_W * s;
  for (let v = -HALF; v <= HALF; v += GRID) {
    g.beginPath(); g.moveTo((v + HALF + 40) * s, 40 * s); g.lineTo((v + HALF + 40) * s, (HALF * 2 + 40) * s); g.stroke();
    g.beginPath(); g.moveTo(40 * s, (v + HALF + 40) * s); g.lineTo((HALF * 2 + 40) * s, (v + HALF + 40) * s); g.stroke();
  }
  return c;
}

export async function createEngine(canvas, opts = {}) {
  const q = new URLSearchParams(location.search);
  if (q.get('mockerr') === 'nogpu') throw Object.assign(new Error('WebGPU is not available'), { code: 'NO_WEBGPU' });
  for (let i = 0; i <= 5; i++) { opts.onProgress?.(i / 5, ['wasm', 'map', 'city', 'car', 'akari', 'ready'][i]); await new Promise((r) => setTimeout(r, 60)); }

  const ctx = canvas.getContext('2d');
  const emit = (ev) => { try { opts.onEvent?.(ev); } catch (e) { console.error(e); } };
  // Test hooks (tools/web/shots.mjs): inject engine events / extra getState() fields the mock does not simulate
  // itself (gpu_lost, quality, needsDirection, mode…).
  const hook = window.__kdMock = { emit, state: {}, teleport: null };
  const mm = makeMinimap();
  const S = {
    x: 0, z: 60, dir: 0, heading: 0, speed: 0, target: 0, gear: 'P', signal: 'off', pending: null, steerO: null, brakeO: 0,
    score: 0, stress: 0.15, tod: 14, cam: 'passenger', dest: null, lookX: 0, lookY: 0, voice: 0, quality: opts.quality || 'auto',
    lastStreet: -1, stoppedFor: 0, wasMoving: false, lastCmdAt: 0, speedingAt: 0, warnedLight: null, reverseLeft: 0, t: 0, lights: false,
  };
  let raf = 0, running = false, lastT = 0, disposed = false, fps = 60;

  const streetIdx = () => (S.dir % 2 === 0 ? Math.abs(Math.round(S.x / GRID)) : Math.abs(Math.round(S.z / GRID)) + 2) % NAMES.length;
  const limit = () => (streetIdx() === 0 ? 50 : 40);
  const hasLight = (ix, iz) => (ix + iz) % 2 === 0;
  function lightAt(ix, iz, forDir) {
    if (!hasLight(ix, iz)) return 'none';
    const ph = (S.t + (ix * 7 + iz * 13)) % 24, ns = ph < 10 ? 'green' : ph < 12 ? 'yellow' : 'red', ew = ph < 12 ? 'red' : ph < 22 ? 'green' : 'yellow';
    return forDir % 2 === 0 ? ns : ew;
  }
  function nextNode() {
    const [dx, dz] = DIRS[S.dir];
    const along = dx ? S.x * dx : S.z * dz, n = Math.ceil((along + 0.01) / GRID) * GRID, dist = n - along;
    const nx = dx ? n * dx : S.x, nz = dz ? n * dz : S.z;
    return { dist, ix: Math.round(nx / GRID), iz: Math.round(nz / GRID), nx, nz };
  }
  const addScore = (delta, reason) => { S.score = Math.max(0, S.score + delta); emit({ type: 'score', delta, reason, total: S.score }); };

  function step(dt) {
    S.t += dt;
    // speed control
    let target = S.gear === 'D' ? S.target : 0;
    const node = nextNode(), light = lightAt(node.ix, node.iz, S.dir);
    if (S.gear === 'D' && (light === 'red' || light === 'yellow') && node.dist < 45 && node.dist > 4 && S.stress < 0.75) target = Math.min(target, Math.max(0, (node.dist - 9) * 1.2));
    if (S.pending && S.pending !== 'straight' && node.dist < 30) target = Math.min(target, 18);
    if (S.brakeO > 0) target = 0;
    const acc = S.brakeO > 0 ? 40 : target > S.speed ? 9 : 16;
    S.speed += Math.sign(target - S.speed) * Math.min(Math.abs(target - S.speed), acc * dt);
    if (S.gear === 'R') {
      const d = Math.min(S.reverseLeft, 2 * dt); S.reverseLeft -= d;
      S.x -= DIRS[S.dir][0] * d; S.z -= DIRS[S.dir][1] * d;
      if (S.reverseLeft <= 0) { S.gear = 'P'; S.signal = 'off'; }
    }
    let move = (S.speed / 3.6) * dt;
    // red light detection
    if (light === 'red' && S.speed > 25 && node.dist < 60 && S.warnedLight !== `${node.ix},${node.iz}`) { S.warnedLight = `${node.ix},${node.iz}`; emit({ type: 'red_light_ahead', distance: node.dist }); }
    if (move >= node.dist && S.speed > 1) {
      if (light === 'red') { emit({ type: 'red_light_run' }); addScore(-80, 'red_light_run'); S.stress = Math.min(1, S.stress + 0.3); }
      S.x = node.nx; S.z = node.nz; move -= node.dist;
      let turn = S.pending;
      const edge = (d) => Math.abs(S.x + DIRS[d][0] * GRID) > HALF || Math.abs(S.z + DIRS[d][1] * GRID) > HALF;
      let nd = turn === 'left' ? (S.dir + 3) % 4 : turn === 'right' ? (S.dir + 1) % 4 : turn === 'u' ? (S.dir + 2) % 4 : S.dir;
      if (edge(nd)) { nd = [(S.dir + 1) % 4, (S.dir + 3) % 4, (S.dir + 2) % 4].find((d) => !edge(d)); turn = turn || 'auto'; }
      if (nd !== S.dir) {
        S.dir = nd;
        if (turn !== 'auto') { emit({ type: 'turn_done', dir: turn === 'u' ? 'u_turn' : turn }); addScore(S.signal === turn ? 30 : 10, S.signal === turn ? 'signal' : 'clean_turn'); }
        if (S.signal === 'left' || S.signal === 'right') S.signal = 'off';
      }
      S.pending = null;
    }
    S.x += DIRS[S.dir][0] * move; S.z += DIRS[S.dir][1] * move;
    // smooth heading
    const want = S.dir * 90; let dh = ((want - S.heading + 540) % 360) - 180;
    S.heading = (S.heading + Math.sign(dh) * Math.min(Math.abs(dh), 140 * dt) + 360) % 360;
    // player grabbing the wheel just wobbles the car here
    if (S.steerO) { S.heading = (S.heading + S.steerO * 25 * dt + 360) % 360; S.stress = Math.min(1, S.stress + dt * 0.2); }
    // events
    const si = streetIdx();
    if (si !== S.lastStreet) { S.lastStreet = si; emit({ type: 'street_changed', street: NAMES[si] }); }
    if (S.speed > limit() + 8 && S.t - S.speedingAt > 8) { S.speedingAt = S.t; emit({ type: 'speeding', speedKmh: S.speed, limitKmh: limit() }); addScore(-20, 'speeding'); }
    if (S.speed < 0.5) {
      if (S.wasMoving) { S.wasMoving = false; S.stoppedFor = 0; emit({ type: 'stopped' }); if (light === 'red' && node.dist < 14) addScore(40, 'stop_at_red'); }
      S.stoppedFor += dt;
      if (S.stoppedFor > 14 && S.t - S.lastCmdAt > 14) { S.stoppedFor = -20; emit({ type: 'stalled' }); }
    } else { S.wasMoving = true; if (Math.floor(S.t) % 12 === 0 && Math.floor(S.t - dt) % 12 !== 0 && S.speed <= limit() + 3) addScore(10, 'safe_driving'); }
    if (S.dest) {
      const p = POIS.find((x) => x.id === S.dest);
      if (p && Math.hypot(p.x - S.x, p.z - S.z) < 26) { emit({ type: 'arrived', poiId: p.id }); addScore(300, 'arrived'); S.dest = null; S.target = 0; }
    }
    S.stress = Math.max(0.05, S.stress - dt * 0.03);
  }

  function draw() {
    const w = canvas.width, h = canvas.height, night = S.tod < 6 || S.tod > 18.5, dusk = !night && (S.tod < 7.5 || S.tod > 17);
    const sky = ctx.createLinearGradient(0, 0, 0, h * 0.5);
    if (night) { sky.addColorStop(0, '#0a1024'); sky.addColorStop(1, '#27304f'); } else if (dusk) { sky.addColorStop(0, '#5b6fb0'); sky.addColorStop(1, '#ffb27a'); } else { sky.addColorStop(0, '#6fb1ee'); sky.addColorStop(1, '#d8ecfb'); }
    ctx.fillStyle = sky; ctx.fillRect(0, 0, w, h);
    // pseudo-3D ground: top-down map, heading-up, squashed vertically with the car near the bottom
    ctx.save();
    ctx.beginPath(); ctx.rect(0, h * 0.42, w, h * 0.58); ctx.clip();
    ctx.fillStyle = night ? '#1d2230' : '#b9c2b0'; ctx.fillRect(0, h * 0.42, w, h);
    const s = Math.min(w, h * 2) / 170;
    ctx.translate(w / 2 + S.lookX * 0.4, h * 0.86); ctx.scale(1, 0.55); ctx.rotate((-S.heading * Math.PI) / 180); ctx.scale(s, s); ctx.translate(-S.x, -S.z);
    ctx.strokeStyle = night ? '#3a4152' : '#6f757e'; ctx.lineWidth = ROAD_W; ctx.lineCap = 'square';
    for (let v = -HALF; v <= HALF; v += GRID) { ctx.beginPath(); ctx.moveTo(v, -HALF); ctx.lineTo(v, HALF); ctx.moveTo(-HALF, v); ctx.lineTo(HALF, v); ctx.stroke(); }
    ctx.strokeStyle = 'rgba(255,255,255,.75)'; ctx.lineWidth = 0.35; ctx.setLineDash([4, 5]);
    for (let v = -HALF; v <= HALF; v += GRID) { ctx.beginPath(); ctx.moveTo(v, -HALF); ctx.lineTo(v, HALF); ctx.moveTo(-HALF, v); ctx.lineTo(HALF, v); ctx.stroke(); }
    ctx.setLineDash([]);
    for (let ix = -5; ix <= 5; ix++) for (let iz = -5; iz <= 5; iz++) {
      if (Math.abs(ix * GRID - S.x) > 260 || Math.abs(iz * GRID - S.z) > 260) continue;
      ctx.fillStyle = night ? '#2b3145' : '#d9d3c7';
      ctx.fillRect(ix * GRID + 11, iz * GRID + 11, GRID - 22, GRID - 22);
      const l = lightAt(ix, iz, S.dir);
      if (l !== 'none') { ctx.fillStyle = { green: '#27c46b', yellow: '#f5b915', red: '#ef3340' }[l]; ctx.beginPath(); ctx.arc(ix * GRID, iz * GRID, 3, 0, 7); ctx.fill(); }
    }
    for (const p of POIS) { ctx.fillStyle = p.id === S.dest ? '#e11d48' : '#7c3aed'; ctx.beginPath(); ctx.arc(p.x, p.z, 5, 0, 7); ctx.fill(); }
    ctx.restore();
    // car bonnet + dashboard silhouette
    ctx.fillStyle = '#e94f64'; ctx.beginPath(); ctx.ellipse(w / 2, h * 1.02, w * 0.34, h * 0.14, 0, Math.PI, 0); ctx.fill();
    ctx.fillStyle = 'rgba(0,0,0,.35)'; ctx.font = `${Math.max(12, h * 0.022)}px system-ui`; ctx.textAlign = 'center';
    ctx.fillStyle = night ? 'rgba(255,255,255,.55)' : 'rgba(0,0,0,.45)';
    ctx.fillText(`MOCK ENGINE · cam:${S.cam} · q:${S.quality} · ${S.tod.toFixed(1)}h · mouth:${S.voice.toFixed(2)}`, w / 2, h * 0.39);
  }

  function frame(t) {
    if (!running) return;
    const dt = Math.min(0.1, (t - lastT) / 1000 || 0.016); lastT = t; fps += (1 / dt - fps) * 0.05;
    step(dt); draw();
    raf = requestAnimationFrame(frame);
  }
  function resize() {
    const dpr = Math.min(devicePixelRatio || 1, 2), w = Math.round(canvas.clientWidth * dpr), h = Math.round(canvas.clientHeight * dpr);
    if (w && h && (canvas.width !== w || canvas.height !== h)) { canvas.width = w; canvas.height = h; if (!running && !disposed) draw(); }
  }
  const ro = new ResizeObserver(resize); ro.observe(canvas); resize();

  const ok = (message = 'ok') => ({ ok: true, message });
  const eng = {
    pois: POIS,
    mapInfo: {
      origin: { lat: 34.702485, lon: 135.495951 }, bounds: { minX: -HALF, maxX: HALF, minZ: -HALF, maxZ: HALF }, streetNames: ['', ...NAMES],
      minimap: { file: null, image: mm, minX: -HALF - 40, maxX: HALF + 40, minZ: -HALF - 40, maxZ: HALF + 40 },
      meshes: [], spawn: { x: 0, z: 60, headingDeg: 0 }, attribution: '© OpenStreetMap contributors (ODbL) / 国土交通省 PLATEAU / 国土地理院',
    },
    start() { if (running || disposed) return; running = true; lastT = performance.now(); raf = requestAnimationFrame(frame); setTimeout(() => emit({ type: 'ready' }), 0); },
    pause() { running = false; cancelAnimationFrame(raf); },
    resume() { if (!running && !disposed) { running = true; lastT = performance.now(); raf = requestAnimationFrame(frame); } },
    dispose() { running = false; disposed = true; cancelAnimationFrame(raf); ro.disconnect(); if (window.__kdMock === hook) delete window.__kdMock; },
    resize,
    command(name, arg) {
      S.lastCmdAt = S.t; S.stoppedFor = Math.max(0, S.stoppedFor);
      switch (name) {
        case 'start': S.gear = 'D'; if (S.target < 10) S.target = 30; return ok('発進した');
        case 'stop': S.target = 0; return ok('停止する');
        case 'emergency_stop': S.target = 0; S.speed = Math.min(S.speed, 4); S.stress = Math.min(1, S.stress + 0.25); return ok('急停止した');
        case 'set_speed': if (!(arg >= 0)) return { ok: false, message: 'km/h が必要' }; S.target = Math.min(80, Number(arg)); if (S.target > 0) S.gear = 'D'; return ok(`目標 ${S.target} km/h`);
        case 'faster': S.gear = 'D'; S.target = Math.min(80, S.target + 10); return ok(`目標 ${S.target} km/h`);
        case 'slower': S.target = Math.max(0, S.target - 10); return ok(`目標 ${S.target} km/h`);
        case 'turn_left': S.pending = 'left'; S.signal = 'left'; return ok('次の交差点を左折する');
        case 'turn_right': S.pending = 'right'; S.signal = 'right'; return ok('次の交差点を右折する');
        case 'go_straight': S.pending = 'straight'; if (S.signal !== 'hazard') S.signal = 'off'; return ok('次の交差点を直進する');
        case 'u_turn': S.pending = 'u'; S.signal = 'right'; return ok('次の交差点でUターンする');
        case 'pull_over': S.target = 0; S.signal = 'hazard'; return ok('路肩に停車する');
        case 'reverse': if (S.speed > 3) return { ok: false, message: '走行中はバックできない。先に止まること' }; S.gear = 'R'; S.reverseLeft = Number(arg) || 5; return ok('バックする');
        case 'signal': if (!['left', 'right', 'hazard', 'off'].includes(arg)) return { ok: false, message: 'bad signal' }; S.signal = arg; return ok();
        case 'horn': return ok('プップー');
        case 'lights': S.lights = !!arg; return ok();
        case 'navigate_to': if (!POIS.some((p) => p.id === arg)) return { ok: false, message: 'そんな目的地は知らない' }; S.dest = arg; S.gear = 'D'; S.target = 30; return ok('向かう');
        case 'look_at': case 'emote': return ok();
        default: return { ok: false, message: `unknown command ${name}` };
      }
    },
    /** Back to the spawn point, parked (used by missions for an in-place retry). */
    respawn() { Object.assign(S, { x: 0, z: 60, dir: 0, heading: 0, speed: 0, target: 0, gear: 'P', signal: 'off', pending: null, reverseLeft: 0, stoppedFor: 0, wasMoving: false }); },
    setOverride({ steer, brake } = {}) { if (steer !== undefined) S.steerO = steer; if (brake !== undefined) S.brakeO = brake || 0; },
    look(dx, dy) { S.lookX = Math.max(-300, Math.min(300, S.lookX + dx)); S.lookY += dy; },
    setCamera(c) { S.cam = c; },
    setTimeOfDay(h) { S.tod = h; if (!running && !disposed) draw(); },
    setQuality(qv) { S.quality = qv; },
    setDestination(id) { S.dest = id || null; },
    setVoiceLevel(v) { S.voice = v; },
    getState() {
      const node = nextNode(), light = lightAt(node.ix, node.iz, S.dir), p = S.dest && POIS.find((x) => x.id === S.dest);
      return {
        speedKmh: S.speed, limitKmh: limit(), gear: S.gear, signal: S.signal, steer: S.steerO || 0, pos: [S.x, S.z], headingDeg: S.heading,
        street: NAMES[streetIdx()], light, lightDistance: light === 'none' ? 0 : node.dist,
        nextTurn: S.pending === 'u' ? 'right' : S.pending, intersectionDistance: node.dist,
        dest: p ? { id: p.id, distance: Math.hypot(p.x - S.x, p.z - S.z), bearingDeg: (Math.atan2(p.x - S.x, -(p.z - S.z)) * 180) / Math.PI } : null,
        score: S.score, stress: S.stress, timeOfDay: S.tod, fps, ...hook.state,
      };
    },
  };
  // test hook: put the car somewhere on the grid (x, z on a street line; dir 0..3 = N E S W)
  hook.teleport = (x, z, dir = S.dir) => { Object.assign(S, { x, z, dir, heading: dir * 90 }); };
  return eng;
}
