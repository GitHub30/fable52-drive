// 「関西人に運転を教える」 engine: Rust/WASM simulation + raw WebGPU renderer. No third-party libraries.
import { Renderer, MeshBuilder, INST_FLOATS } from './renderer.js';
import { m4, v3, clamp, lerp, smooth } from './math.js';
import { MAX_JOINTS } from './shaders.js';

const CMD = {
  start: 1, stop: 2, emergency_stop: 3, set_speed: 4, faster: 5, slower: 6, turn_left: 7, turn_right: 8, go_straight: 9,
  u_turn: 10, pull_over: 11, reverse: 12, signal: 13, horn: 14, lights: 15, navigate_to: 16, look_at: 17, emote: 18,
};
const CMD_FAIL = ['ok', 'unknown command', 'the road is too narrow for that', 'not allowed on a one-way street', 'no destination set',
  'too fast to do that safely', 'already doing that'];
const SIGNALS = ['off', 'left', 'right', 'hazard'];
const LIGHTS = ['none', 'green', 'yellow', 'red'];
const TURNS = [null, 'left', 'right', 'straight', 'u_turn'];
const EMOTES = ['neutral', 'happy', 'scared', 'angry', 'proud'];
const SCORE_REASONS = ['safe_driving', 'arrived', 'red_light_run', 'near_miss', 'speeding', 'collision', 'wrong_way', 'clean_turn', 'grabbed_wheel'];
const I_CAR = 1, I_STEER = 2, I_WHEEL = 3, I_FERRIS = 7, I_NPC = 8, MAX_NPC = 96, I_PROPS = I_NPC + MAX_NPC;
// NPC vehicle kinds in sim order (engine-rs NPC_*): models/npc_<kind>.umsh (near LOD) + npc_<kind>_far.umsh.
// Missing files fall back to the far/near twin, then to the old low-poly LODs, then to a procedural box car.
// police / firetruck / st162 are rare and untinted (the sim sends a white tint); their `beacon` material flashes.
// half body width / length per NPC kind (as in the sim's veh_half_w / veh_len)
const VEH_W = [0.9, 0.74, 0.9, 1.25, 0.93, 1.13, 1.12, 1.25, 0.9, 0.96, 1.03], VEH_L = [4.61, 3.41, 4.61, 11.06, 5.0, 7.41, 8.2, 11.95, 4.91, 6.01, 5.63];
const NPC_KINDS = ['hybrid', 'kei', 'taxi', 'bus', 'minivan', 'evbus', 'truck_m', 'truck_l', 'police', 'firetruck', 'st162'];
const NPC_LEGACY = ['car_lod', 'van_lod', 'taxi_lod', 'bus_lod', 'van_lod', 'bus_lod', 'bus_lod', 'bus_lod', 'car_lod', 'bus_lod', 'bus_lod'];
// street trees: models/prop_tree_<species>{,_far,_shadow}.umsh (tools/blender/props/import_trees.py); procedural tree if missing
const TREE_SPECIES = ['broad', 'cherry'];
const TREE_CHERRY = 0.12;     // share of the untyped street trees drawn as cherry
const TREE_FAR = 700;         // trees beyond this are not drawn at all (the pool holds the nearest TREE_POOL per species)
const TREE_POOL = 5000;
const TREE_CELL = 250;         // grid cell (m) the trees are bucketed in
const TREE_NEAR = 60;         // trees closer than this to the camera use the leaf-card mesh, the rest the impostor
const NPC_NEAR2 = 55 * 55;   // NPCs closer than this to the player car use the detailed mesh
const LENS_X = [3.0, 3.7, 4.4], LENS_Y = 5.55, LENS_Z = 0.165; // signal lamp centres in the signal mesh's space
// pedestrian head on the same pole, facing +X (across the approach road): front plane x, lamp centres y (stop, walk)
const PED_X = 0.43, PED_Y = [3.06, 2.75];
const ARM_Y = 6.55, SIGN_X = 1.45, SIGN_Y = 6.15, SIGN_N = 8; // arm height; intersection-name plate centre (atlas of 8 names)

const url = (rel) => new URL(rel, import.meta.url).href;

async function fetchBuf(u, optional) {
  try {
    const r = await fetch(u);
    if (!r.ok) throw new Error(`${u}: HTTP ${r.status}`);
    return await r.arrayBuffer();
  } catch (e) { if (optional) return null; throw e; }
}
async function fetchJson(u, optional) {
  try {
    const r = await fetch(u);
    if (!r.ok) throw new Error(`${u}: HTTP ${r.status}`);
    return await r.json();
  } catch (e) { if (optional) return null; throw e; }
}

export async function createEngine(canvas, opts = {}) {
  const gpu = { R: null };
  try {
    return await build(canvas, opts, gpu);
  } catch (e) {
    try { gpu.R && gpu.R.device.destroy(); } catch { /* ignore */ } // do not leak the GPU device when loading fails
    throw e;
  }
}

async function build(canvas, opts, gpu) {
  const base = new URL(opts.assetsBase || 'assets/', document.baseURI).href;
  const progress = (f, label) => { try { opts.onProgress && opts.onProgress(clamp(f, 0, 1), label); } catch { /* ignore */ } };
  const emit = (ev) => { try { opts.onEvent && opts.onEvent(ev); } catch (e) { console.error(e); } };
  progress(0, 'gpu');

  // "auto" starts at high on every device and only steps down if the frame rate stays low (watchdog below)
  let quality = opts.quality && opts.quality !== 'auto' ? opts.quality : 'high';
  let autoQuality = !opts.quality || opts.quality === 'auto';
  const R = gpu.R = await Renderer.create(canvas, quality);

  // ---------------------------------------------------------------- simulation (Rust → WASM)
  progress(0.03, 'wasm');
  const wasmUrl = url('./sim.wasm');
  let wasm;
  try {
    wasm = (await WebAssembly.instantiateStreaming(fetch(wasmUrl), {})).instance.exports;
  } catch {
    wasm = (await WebAssembly.instantiate(await fetchBuf(wasmUrl), {})).instance.exports;
  }
  const put = (buf) => {
    const p = wasm.alloc(buf.byteLength);
    new Uint8Array(wasm.memory.buffer, p, buf.byteLength).set(new Uint8Array(buf));
    return p;
  };

  progress(0.06, 'map');
  const [mapInfo0, pois0, props0, roads, colliders] = await Promise.all([
    fetchJson(`${base}map/map.json`, true), fetchJson(`${base}map/pois.json`, true), fetchJson(`${base}map/props.json`, true),
    fetchBuf(`${base}map/roads.bin`), fetchBuf(`${base}map/colliders.bin`, true).catch(() => null),
  ]);
  const mapInfo = mapInfo0 || { meshes: ['ground', 'city'], streetNames: [''], spawn: { x: 0, z: 60, headingDeg: 90 } };
  const pois = pois0 || [];
  const props = props0 || {};
  const load = (fn, buf) => { const p = put(buf); const ok = fn(p, buf.byteLength); wasm.dealloc(p, buf.byteLength); return ok; };
  if (!load(wasm.load_roads, roads)) throw new Error('roads.bin rejected');
  if (colliders) load(wasm.load_colliders, colliders);
  const trafficByQ = { low: 22, medium: 40, high: 60 };
  wasm.init((Math.random() * 0xffffffff) >>> 0, trafficByQ[quality] ?? 40);
  const pedsByQ = { low: 18, medium: 34, high: 50 };
  wasm.set_peds?.(pedsByQ[quality] ?? 34);
  const sp = mapInfo.spawn || { x: 0, z: 0, headingDeg: 0 };
  wasm.spawn(sp.x, sp.z, sp.headingDeg);

  // ---------------------------------------------------------------- meshes
  const meshNames = [...(mapInfo.meshes || []), 'ferris'].map((n) => ['map/' + n, n]);
  const npcNames = NPC_KINDS.flatMap((k) => [`npc_${k}`, `npc_${k}_far`]);
  const treeNames = TREE_SPECIES.flatMap((k) => [`prop_tree_${k}`, `prop_tree_${k}_far`, `prop_tree_${k}_shadow`]);
  const modelNames = ['car_body', 'car_interior', 'car_steering', 'car_wheel', 'akari', ...npcNames, ...treeNames].map((n) => ['models/' + n, n]);
  const all = [...new Map([...meshNames, ...modelNames].map((e) => [e[1], e])).values()];
  let loaded = 0;
  const meshes = {};
  const fetchMesh = async ([path, name]) => {
    const [buf, json] = await Promise.all([fetchBuf(`${base}${path}.umsh`, true), fetchJson(`${base}${path}.json`, true)]);
    if (buf && json) meshes[name] = { buf, json };
    progress(0.08 + 0.5 * (++loaded / all.length), 'meshes');
  };
  await Promise.all(all.map(fetchMesh));
  // old low-poly traffic models only for kinds whose new models are missing
  const legacy = [...new Set(NPC_KINDS.flatMap((k, i) => (meshes[`npc_${k}`] || meshes[`npc_${k}_far`] ? [] : [NPC_LEGACY[i], 'car_lod', 'taxi_lod'])))];
  if (legacy.length) {
    const extra = legacy.map((n) => ['models/' + n, n]);
    all.push(...extra);
    await Promise.all(extra.map(fetchMesh));
  }
  // upload in a stable order so material ids are deterministic
  for (const [, name] of all) {
    if (!meshes[name]) continue;
    try { meshes[name] = R.addMesh(name, meshes[name].buf, meshes[name].json); } catch (e) { console.warn('[engine] bad mesh', name, e); delete meshes[name]; }
  }

  // streamed map: the city is cut into square tiles (gzip UMSH per mesh kind) that are loaded around the car and
  // dropped behind it; their materials are registered once here so the material table never changes afterwards
  const tileCfg = mapInfo.tiles || null;
  const tileIndex = tileCfg ? await fetchJson(`${base}map/${tileCfg.index}`, true) : null;
  const tileMats = {};
  if (tileIndex) {
    for (const n of tileCfg.meshes) {
      const j = await fetchJson(`${base}map/${n}.json`, true);
      if (j) tileMats[n] = { json: j, base: R.addMaterials(j) };
    }
  }

  // procedural street furniture
  const P = buildProps();
  for (const k of Object.keys(P)) meshes[k] = R.addMesh(k, P[k].buf, P[k].json);
  let boxCar = null;
  const npcMesh = NPC_KINDS.map((k, i) => {
    const old = meshes[NPC_LEGACY[i]] || meshes.car_lod || meshes.taxi_lod || meshes.van_lod;
    const near = meshes[`npc_${k}`] || meshes[`npc_${k}_far`] || old || (boxCar ||= R.addMesh('car_lod', ...fallbackCar()));
    return { near, far: meshes[`npc_${k}_far`] || near };
  });

  progress(0.6, 'textures');
  await R.loadTextures(R.textureNames(), base, (f) => progress(0.6 + 0.36 * f, 'textures'));
  R.buildMaterials();

  // ---------------------------------------------------------------- static instances
  const body = meshes.car_body, carJson = body?.json || {};
  const A = Object.assign({
    wheel_fl: [0.74, 0.31, 1.275], wheel_fr: [-0.74, 0.31, 1.275], wheel_rl: [0.74, 0.31, -1.275], wheel_rr: [-0.74, 0.31, -1.275],
    steering_pivot: [-0.36, 0.9, 0.47], steering_axis: [0, 0.4226, -0.9063], passenger_eye: [0.36, 1.18, -0.13], driver_eye: [-0.36, 1.17, -0.03],
  }, carJson.anchors || {});
  const akari = meshes.akari;
  const rig = akari ? buildRig(akari.json, A) : null;

  // ---------------------------------------------------------------- mirrors
  // Car-local glass rectangles (left wing, right wing, rear-view). Each glass is aimed at whoever looks at it, the
  // way a driver sets a mirror: its normal halves the angle between the eye and the direction it should show
  // (back, a little outward). The glass mesh itself does not turn; only the reflected image follows the viewer.
  // `wide` widens the view like convex wing glass (and a rear-view mirror larger than the modelled one).
  const mirrorDefs = [[A.mirror_l, 0.085, 0.055, 1, 1.9], [A.mirror_r, 0.085, 0.055, -1, 1.9], [A.mirror_in, 0.095, 0.05, 0, 1.4]]
    .map(([c, hw, hh, side, wide]) => (c ? { c, hw: hw * 1.3, hh: hh * 1.3, wide, look: v3.norm([side * 0.16, side ? -0.035 : -0.015, -1]) } : null));
  /** One camera per mirror: the viewer's eye reflected in the glass plane, framing the glass with an off-axis frustum. */
  function mirrorCams(carM, eye) {
    if (!mirrorDefs.some(Boolean)) return null;
    const eyeL = m4.point(m4.inv(carM), eye);
    return mirrorDefs.map((md) => {
      if (!md) return null;
      const nl = v3.norm(v3.add(v3.norm(v3.sub(eyeL, md.c)), md.look));
      const ul = v3.norm(v3.cross([0, 1, 0], nl)), vl = v3.cross(nl, ul);
      const c = m4.point(carM, md.c), n = v3.norm(m4.dir(carM, nl)), u = m4.dir(carM, v3.mul(ul, md.hw)), v = m4.dir(carM, v3.mul(vl, md.hh));
      const dd = v3.dot(v3.sub(eye, c), n);
      if (dd < 0.02) return null; // looking at the back of the glass
      const e2 = v3.sub(eye, v3.mul(n, 2 * dd));
      const view = m4.lookAt(e2, c, m4.dir(carM, [0, 1, 0]));
      let l = 1e9, r = -1e9, b = 1e9, t = -1e9, zmin = 1e9;
      for (const [su, sv] of [[1, 1], [1, -1], [-1, 1], [-1, -1]]) {
        const q = m4.point(view, v3.add(c, v3.add(v3.mul(u, su), v3.mul(v, sv))));
        const z = Math.max(-q[2], 1e-3);
        l = Math.min(l, q[0] / z); r = Math.max(r, q[0] / z); b = Math.min(b, q[1] / z); t = Math.max(t, q[1] / z); zmin = Math.min(zmin, z);
      }
      const cx = (l + r) / 2, cy = (b + t) / 2, wx = (r - l) / 2 * md.wide, wy = (t - b) / 2 * md.wide;
      l = cx - wx; r = cx + wx; b = cy - wy; t = cy + wy;
      const near = Math.max(0.02, zmin * 0.5);
      // reversed-Z infinite off-axis perspective (same depth convention as m4.persp)
      const proj = new Float32Array([2 / (r - l), 0, 0, 0, 0, 2 / (t - b), 0, 0, (r + l) / (r - l), (t + b) / (t - b), 0, -1, 0, 0, near, 0]);
      return { view, proj, camPos: e2, center: c, plane: [n[0], n[1], n[2], -v3.dot(n, c)] };
    });
  }

  const inst = () => R.inst;
  const setInst = (i, m, tint) => { const a = inst(); a.set(m, i * INST_FLOATS); a.set(tint || [1, 1, 1, 1], i * INST_FLOATS + 16); };
  setInst(0, m4.ident());
  const ferris = mapInfo.ferris || null;
  const ferrisAxis = meshes.ferris?.json?.axis || [0, 0, 1];
  const ferrisYaw = (mapInfo.ferris?.yawDeg || 0) * Math.PI / 180;

  let nProps = I_PROPS;
  const range = (list, fn) => { const first = nProps; R.ensureInstances(nProps + list.length + 8); for (const it of list) fn(nProps++, it); return { first, count: list.length }; };
  const hash = (x, z) => { const s = Math.sin(x * 12.9898 + z * 78.233) * 43758.5453; return s - Math.floor(s); };
  // imported tree models (a species needs its near mesh; impostor and shadow hull fall back to it)
  const treeSp = TREE_SPECIES.map((k) => {
    const near = meshes[`prop_tree_${k}`];
    return near && { near, far: meshes[`prop_tree_${k}_far`] || near, shadow: meshes[`prop_tree_${k}_shadow`] || meshes[`prop_tree_${k}_far`] || near, height: near.json?.dims?.height || 7.5 };
  });
  const treeList = props.trees || [];
  const useTreeModels = !!treeSp[0];
  let trees = { first: 0, count: 0 };
  const treeGroups = [];
  if (useTreeModels) {
    // per species: all instances in one slot range; draw() reorders it near-first / far-last as the camera moves
    const bySp = TREE_SPECIES.map(() => []);
    for (const t of treeList) {
      const sp = treeSp[1] && t.kind !== 'ginkgo' && hash(t.z + 3.1, t.x) < TREE_CHERRY ? 1 : 0;
      bySp[sp].push({ x: t.x, z: t.z, h: t.h, m: null, tint: null });
    }
    bySp.forEach((list, sp) => {
      if (!list.length) return;
      // a fixed pool per species, filled with the trees within TREE_FAR of the camera by partitionTrees(); the trees
      // sit in a coarse grid (a city has hundreds of thousands) and get their matrices when first drawn
      const cap = Math.min(list.length, TREE_POOL);
      const g = range(Array(cap).fill(0), (i) => setInst(i, m4.ident()));
      const cells = new Map();
      for (const t of list) {
        const key = `${Math.floor(t.x / TREE_CELL)},${Math.floor(t.z / TREE_CELL)}`;
        let c = cells.get(key); if (!c) cells.set(key, (c = [])); c.push(t);
      }
      treeGroups.push({ ...g, cap, cells, sp });
    });
  } else {
    trees = range(treeList, (i, t) => {
      const h = (t.h || 7) / 7, r = hash(t.x, t.z);
      const m = m4.mul(m4.trans(t.x, 0, t.z), m4.mul(m4.rotY(r * 6.28), m4.scale(h * (0.85 + r * 0.3), h, h * (0.85 + r * 0.3))));
      setInst(i, m, [0.8 + r * 0.35, 0.85 + hash(t.z, t.x) * 0.3, 0.75 + r * 0.2, 1]);
    });
  }
  // Street furniture on a city-sized map: every signal is registered with the sim (it keeps all their states), but
  // only the nearest ones are drawn, from fixed-size instance pools refilled as the car moves (lamps likewise).
  const lampList = props.lamps || [];
  const NL = Math.min(lampList.length, 700);
  const lamps = range(Array(NL).fill(0), (i) => setInst(i, m4.ident()));
  const sigList = (props.signals || []).filter((s) => Number.isFinite(s.x) && Number.isFinite(s.z));
  const sigMats = sigList.map((s) => m4.mul(m4.trans(s.x, 0, s.z), m4.rotY(Math.PI - (s.headingDeg || 0) * Math.PI / 180)));
  sigList.forEach((s) => wasm.add_signal_prop(s.node >>> 0, (s.headingDeg || 0) + 180));
  const sigName = sigList.map((s) => (Math.imul(s.node >>> 0, 2654435761) >>> 0) % SIGN_N);
  const NS = Math.min(sigList.length, 220);
  R.ensureInstances(nProps + NS * (7 + SIGN_N) + 8);
  const signals = { first: nProps, count: 0 }; nProps += NS;
  const lenses = { first: nProps, count: 0 }; nProps += NS * 3;
  const pedStop = { first: nProps, count: 0 }; nProps += NS;
  const pedWalk = { first: nProps, count: 0 }; nProps += NS;
  const signGroups = Array.from({ length: SIGN_N }, (_, g) => { const r = { g, first: nProps, count: 0 }; nProps += NS; return r; });
  let sigPool = [], poolAt = null;
  /** Refills the signal and lamp pools with the nearest ones (after ~40 m of movement). */
  function refillPools(x, z, force) {
    if (!force && poolAt && (poolAt[0] - x) ** 2 + (poolAt[1] - z) ** 2 < 1600) return;
    poolAt = [x, z];
    const near = (list, n, r) => {
      const c = [];
      list.forEach((q, k) => { const d = (q.x - x) ** 2 + (q.z - z) ** 2; if (d < r * r) c.push([d, k]); });
      c.sort((p, q) => p[0] - q[0]);
      return c.slice(0, n).map((e) => e[1]);
    };
    sigPool = near(sigList, NS, 520);
    sigPool.forEach((k, j) => {
      const m = sigMats[k];
      setInst(signals.first + j, m);
      for (let l = 0; l < 3; l++) setInst(lenses.first + j * 3 + l, m4.mul(m, m4.trans(LENS_X[l], LENS_Y, LENS_Z)), [0, 0, 0, 2]);
      setInst(pedStop.first + j, m4.mul(m, m4.trans(PED_X + 0.006, PED_Y[0], 0)), [1, 1, 1, 2]);
      setInst(pedWalk.first + j, m4.mul(m, m4.trans(PED_X + 0.006, PED_Y[1], 0)), [1, 1, 1, 2]);
    });
    signals.count = sigPool.length; lenses.count = sigPool.length * 3; pedStop.count = pedWalk.count = sigPool.length;
    for (const g of signGroups) g.count = 0;
    for (const k of sigPool) { const g = signGroups[sigName[k]]; setInst(g.first + g.count++, sigMats[k]); }
    const lp = near(lampList, NL, 650);
    lp.forEach((k, j) => setInst(lamps.first + j, m4.trans(lampList[k].x, 0, lampList[k].z)));
    lamps.count = lp.length;
    for (const ob of poolObs) { const src = ob.src; ob.first = src.first; ob.count = src.count; }
    R.uploadInstances(lamps.first, nProps - lamps.first);
  }
  const poolObs = [];
  // pedestrians: body, legs (2) and arms (2) per person, posed every frame from the sim
  const MAX_PED = 120;
  R.ensureInstances(nProps + MAX_PED * 5 + 8);
  const pedBody = { first: nProps, count: 0 }, pedLeg = { first: nProps + MAX_PED, count: 0 }, pedArm = { first: nProps + MAX_PED * 3, count: 0 };
  nProps += MAX_PED * 5;
  // underbodies for cars knocked loose (the models have no floor, which shows when they tumble)
  const MAX_LOOSE = 12;
  R.ensureInstances(nProps + MAX_LOOSE + 8);
  const under = { first: nProps, count: 0 };
  nProps += MAX_LOOSE;
  R.uploadInstances(0, nProps);

  // ---------------------------------------------------------------- render objects
  const objects = [];
  const add = (mesh, o) => { if (mesh) { const ob = Object.assign({ mesh, first: 0, count: 1, world: false, shadow: 0 }, o); objects.push(ob); return ob; } return null; };
  // --- tile streaming
  const tiles = new Map();
  const TILE = tileCfg?.size || 800, tileR = { low: 1000, medium: 1300, high: 1700 }[quality] ?? 1300;
  let tileCheckAt = -1;
  const fetchGz = async (url) => {
    const res = await fetch(url);
    if (!res.ok) throw new Error(`${res.status} ${url}`);
    return new Response(res.body.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
  };
  /** UMSQ (quantized streaming tile, see tools/map/common.py quantize) -> UMSH layout for R.addMesh */
  function decodeUMSQ(buf) {
    const dv = new DataView(buf), u8 = new Uint8Array(buf);
    if (dv.getUint32(0, true) !== 0x51534d55) return buf;          // already UMSH
    const flags = dv.getUint32(8, true), nv = dv.getUint32(12, true), ni = dv.getUint32(16, true), ns = dv.getUint32(20, true);
    const h = []; for (let k = 0; k < 10; k++) h.push(dv.getFloat64(24 + 8 * k, true));
    let o = 104;
    const out = new ArrayBuffer(24 + 36 * ns + 36 * nv + 4 * ni), ov = new DataView(out);
    new Uint32Array(out, 0, 6).set([0x48534d55, 1, flags, nv, ni, ns]);
    new Uint8Array(out, 24, 36 * ns).set(u8.subarray(o, o + 36 * ns)); o += 36 * ns;
    const vf = new Float32Array(out, 24 + 36 * ns, nv * 9), vb = new Uint8Array(out, 24 + 36 * ns, nv * 36);
    // x y z u v: byte-planed u16 -> origin + q * step, into floats 0, 1, 2, 6, 7 of each 9-float vertex
    const slot = [0, 1, 2, 6, 7];
    for (let k = 0; k < 5; k++) {
      const O = h[2 * k], st = h[2 * k + 1], sl = slot[k], lo = o, hi = o + nv;
      for (let i = 0; i < nv; i++) vf[i * 9 + sl] = O + (u8[lo + i] | (u8[hi + i] << 8)) * st;
      o += 2 * nv;
    }
    const sn = new Int8Array(buf, o, 2 * nv); o += 2 * nv;
    for (let i = 0; i < nv; i++) {
      let x = sn[2 * i] / 127, y = sn[2 * i + 1] / 127; const z = 1 - Math.abs(x) - Math.abs(y), t = Math.max(-z, 0);
      x -= x >= 0 ? t : -t; y -= y >= 0 ? t : -t;
      const l = Math.hypot(x, y, z) || 1;
      vf[i * 9 + 3] = x / l; vf[i * 9 + 4] = y / l; vf[i * 9 + 5] = z / l;
    }
    for (let i = 0; i < nv; i++) { const s0 = o + 4 * i, d0 = i * 36 + 32; vb[d0] = u8[s0]; vb[d0 + 1] = u8[s0 + 1]; vb[d0 + 2] = u8[s0 + 2]; vb[d0 + 3] = u8[s0 + 3]; }
    o += 4 * nv;
    const ix = new Uint32Array(out, 24 + 36 * ns + 36 * nv, ni);
    let acc = 0;
    for (let i = 0; i < ni; i++) {
      const zz = (u8[o + i] | (u8[o + ni + i] << 8) | (u8[o + 2 * ni + i] << 16) | (u8[o + 3 * ni + i] << 24)) >>> 0;
      acc += (zz >>> 1) ^ -(zz & 1);
      ix[i] = acc;
    }
    return out;
  }
  async function loadTile(key) {
    const t = { state: 'loading', obs: [], meshes: [] };
    tiles.set(key, t);
    const [tx, tz] = key.split(','), ent = tileIndex.tiles[key];
    try {
      const colP = ent.col ? fetchGz(`${base}map/tiles/col_${tx}_${tz}.bin.gz`).catch((err) => { console.warn('[engine] colliders', key, err); return null; }) : null;
      const bufs = await Promise.all(tileCfg.meshes.map((n) => (ent[n] && tileMats[n] ? fetchGz(`${base}map/tiles/${n}_${tx}_${tz}.${tileIndex.format === 'umsq' ? 'umsq' : 'umsh'}.gz`).then((b) => [n, decodeUMSQ(b)]) : null)));
      const col = await colP;
      if (tiles.get(key) !== t) return; // dropped while loading
      if (col) { t.col = col; collidersDirty = true; }
      for (const e of bufs) {
        if (!e) continue;
        const m = R.addMesh(`${e[0]}@${key}`, e[1], tileMats[e[0]].json, tileMats[e[0]].base);
        t.meshes.push(m);
        t.obs.push(add(m, { world: true, shadow: e[0] === 'ground' ? 0 : 2, maxDist: e[0] === 'ground' ? 1400 : 0 }));
      }
      t.state = 'ready';
    } catch (err) {
      console.warn('[engine] tile', key, err);
      t.state = 'failed';
    }
  }
  /** Building colliders of the loaded tiles, merged into one COLU blob for the sim (after a tile came or went). */
  let collidersDirty = false;
  function refreshColliders() {
    if (!collidersDirty) return;
    collidersDirty = false;
    const parts = [...tiles.values()].map((t) => t.col).filter(Boolean).map((b) => new DataView(b));
    let nc = 0, np = 0;
    for (const v of parts) { nc += v.getUint32(8, true); np += v.getUint32(12, true); }
    const out = new ArrayBuffer(16 + nc * 28 + np * 8), ov = new DataView(out), u8 = new Uint8Array(out);
    ov.setUint32(0, 0x4c4f4355, true); ov.setUint32(4, 2, true); ov.setUint32(8, nc, true); ov.setUint32(12, np, true);
    let ci = 0, pi = 0;
    for (const v of parts) {
      const c = v.getUint32(8, true), n = v.getUint32(12, true), src = new Uint8Array(v.buffer);
      for (let k = 0; k < c; k++) {
        const so = 16 + k * 28, d0 = 16 + (ci + k) * 28;
        u8.set(src.subarray(so, so + 28), d0);
        ov.setUint32(d0, v.getUint32(so, true) + pi, true);
      }
      u8.set(src.subarray(16 + c * 28, 16 + c * 28 + n * 8), 16 + nc * 28 + pi * 8);
      ci += c; pi += n;
    }
    load(wasm.load_colliders, out);
  }
  function unloadTile(key) {
    const t = tiles.get(key);
    tiles.delete(key);
    if (!t) return;
    if (t.col) collidersDirty = true;
    for (const ob of t.obs) { const i = objects.indexOf(ob); if (i >= 0) objects.splice(i, 1); }
    for (const m of t.meshes) R.removeMesh(m);
  }
  /** Loads the nearest missing tiles (a few at a time) and drops those well out of range. Returns the pending loads. */
  function updateTiles(x, z, radius = tileR, maxLoads = 3) {
    if (!tileIndex) return [];
    const want = [];
    for (const key of Object.keys(tileIndex.tiles)) {
      const [tx, tz] = key.split(',').map(Number);
      const d = Math.hypot(Math.max(Math.abs(x - (tx + 0.5) * TILE) - TILE / 2, 0), Math.max(Math.abs(z - (tz + 0.5) * TILE) - TILE / 2, 0));
      if (d > radius + 450 && tiles.has(key) && tiles.get(key).state !== 'loading') unloadTile(key);
      else if (d < radius && !tiles.has(key)) want.push([d, key]);
    }
    want.sort((p, q) => p[0] - q[0]);
    let busy = [...tiles.values()].filter((t) => t.state === 'loading').length;
    const started = [];
    for (const [, key] of want) { if (busy >= maxLoads) break; started.push(loadTile(key)); busy++; }
    return started;
  }
  for (const n of mapInfo.meshes || []) add(meshes[n], { world: true, shadow: n === 'ground' ? 0 : 2, maxDist: n === 'ground' ? 1400 : 0 });
  add(meshes.backdrop, { world: true, shadow: 0 });
  const obFerris = add(meshes.ferris, { first: I_FERRIS, shadow: 2 });
  if (!useTreeModels) add(P && meshes.tree, { ...trees, shadow: 2 });
  for (const g of treeGroups) {
    const m = treeSp[g.sp];
    // leaf cards are not alpha-tested in the shadow pass, so shadows come from the hidden convex-hull mesh
    g.near = add(m.near, { first: g.first, count: 0, shadow: 0 });
    g.far = add(m.far, { first: g.first, count: g.count, shadow: 0 });
    g.shadow = add(m.shadow, { first: g.first, count: g.count, shadow: 2, hidden: true });
  }
  let treeAt = null;
  const partitionTrees = (cx, cz) => {
    if (treeAt && (treeAt[0] - cx) ** 2 + (treeAt[1] - cz) ** 2 < 64) return;
    treeAt = [cx, cz];
    const a = inst(), n2 = TREE_NEAR * TREE_NEAR, f2 = TREE_FAR * TREE_FAR;
    const c0x = Math.floor((cx - TREE_FAR) / TREE_CELL), c1x = Math.floor((cx + TREE_FAR) / TREE_CELL);
    const c0z = Math.floor((cz - TREE_FAR) / TREE_CELL), c1z = Math.floor((cz + TREE_FAR) / TREE_CELL);
    for (const g of treeGroups) {
      const near = [], far = [];
      const sp = treeSp[g.sp];
      for (let gx = c0x; gx <= c1x; gx++) for (let gz = c0z; gz <= c1z; gz++) {
        const cell = g.cells.get(`${gx},${gz}`);
        if (!cell) continue;
        for (const t of cell) {
          const d = (t.x - cx) ** 2 + (t.z - cz) ** 2;
          if (d >= f2) continue;
          if (!t.m) {
            const r = hash(t.x, t.z), h = g.sp === 1 ? Math.min(t.h || 7, 8.5) : (t.h || 7);
            const k = h / sp.height, w = k * (0.85 + r * 0.3), q = hash(t.z, t.x);
            t.m = m4.mul(m4.trans(t.x, 0, t.z), m4.mul(m4.rotY(r * 6.28), m4.scale(w, k, w)));
            t.tint = [0.86 + r * 0.22, 0.88 + q * 0.2, 0.84 + r * 0.16, 1];
          }
          if (d < n2) near.push(t); else far.push([d, t]);
        }
      }
      if (near.length + far.length > g.cap) far.sort((p, q) => p[0] - q[0]);
      let i = g.first;
      const end = g.first + g.cap;
      for (const t of near) { if (i >= end) break; a.set(t.m, i * INST_FLOATS); a.set(t.tint, i * INST_FLOATS + 16); i++; }
      const lo = i;
      for (const [, t] of far) { if (i >= end) break; a.set(t.m, i * INST_FLOATS); a.set(t.tint, i * INST_FLOATS + 16); i++; }
      g.near.count = lo - g.first;
      g.far.first = lo; g.far.count = i - lo;
      g.shadow.count = i - g.first;
      R.uploadInstances(g.first, i - g.first);
    }
  };
  for (const [mesh, src, shadow] of [[meshes.lamp, lamps, 0], [meshes.signal, signals, 2], [meshes.lens, lenses, 0], [meshes.ped_stop, pedStop, 0], [meshes.ped_walk, pedWalk, 0],
    ...signGroups.map((g) => [meshes[`signame${g.g}`], g, 0])]) {
    const ob = add(mesh, { first: src.first, count: src.count, shadow });
    if (ob) { ob.src = src; poolObs.push(ob); }
  }
  const obUnder = add(meshes.npc_under, { ...under, shadow: 0 });
  const obPed = [add(meshes.ped_body, { ...pedBody, shadow: 2 }), add(meshes.ped_leg, { ...pedLeg, shadow: 2 }), add(meshes.ped_arm, { ...pedArm, shadow: 2 })];
  // per kind: near-LOD instances, far-LOD instances, and every instance once more (far mesh, hidden) for shadows
  const npcObs = npcMesh.map((m) => ({
    near: add(m.near, { first: I_NPC, count: 0, shadow: 0 }),
    far: add(m.far, { first: I_NPC, count: 0, shadow: 0 }),
    shadow: add(m.far, { first: I_NPC, count: 0, shadow: 2, hidden: true }),
  }));
  const npcKindsSim = wasm.npc_type_count ? wasm.npc_type_count() : 4;
  const obBody = add(body || npcMesh[0].near, { first: I_CAR, shadow: 3 });
  const obInterior = add(meshes.car_interior, { first: I_CAR, shadow: 1 });
  add(meshes.car_steering, { first: I_STEER, shadow: 1 });
  if (body) add(meshes.car_wheel, { first: I_WHEEL, count: 4, shadow: 3 });
  const obAkari = add(akari, { first: I_CAR, shadow: 1 });

  // switchable light materials on the player car
  const lightMats = {};
  if (body) {
    for (const key of ['headlight', 'taillight', 'brakelight', 'indicator_fl', 'indicator_fr', 'indicator_rl', 'indicator_rr', 'reverse']) {
      lightMats[key] = R.findMaterials(body, (n) => n === key || n.startsWith(key));
    }
  }
  // emergency roof beacons (one shared material per mesh, so all of a kind flash together)
  const beaconMats = [...new Set(npcMesh.slice(8).flatMap((m) => [m.near, m.far]).flatMap((m) => R.findMaterials(m, (n) => n === 'beacon')))];
  let beaconOn = null;
  const lampMat = meshes.lamp ? R.findMaterials(meshes.lamp, (n) => n === 'lamp_head') : [];
  const screenMats = meshes.car_interior ? R.findMaterials(meshes.car_interior, (n) => n === 'screen' || n === 'cluster') : [];

  // ---------------------------------------------------------------- runtime state
  const S = () => new Float32Array(wasm.memory.buffer, wasm.state_ptr(), 40);
  let running = false, raf = 0, last = 0, simTime = 0, disposed = false;
  let camMode = 'passenger', lookYaw = -0.16, lookPitch = -0.04, lookIdle = 0;
  let timeOfDay = opts.timeOfDay ?? 12, voice = 0, voiceSm = 0;
  let chase = null, fps = 60, slowT = 0, orbitA = 0.6;
  let headYaw = 0, headPitch = 0, glanceT = 0, glanceDir = 0, mirrorT = 4, jaw = 0, blinkSeed = Math.random() * 10;
  const hairSpring = { d: [0, 0, 0], v: [0, 0, 0], t: -1, psi: 0, pitch: 0, roll: 0, yaw: 0 };
  let destId = null;
  const override = { steer: NaN, brake: 0 };
  const st = { street: null };

  const streetOf = (id) => { const s = (mapInfo.streetNames || [])[id | 0]; return s && typeof s === 'object' ? s : s ? { ja: s, en: s } : null; };

  function getState() {
    const s = S();
    const d = s[15] >= 0 && destId ? { id: destId, distance: s[15], bearingDeg: s[16] } : null;
    return {
      speedKmh: Math.abs(s[3]) * 3.6, limitKmh: Math.round(s[10]), gear: ['P', 'D', 'R'][s[8] | 0] || 'D', signal: SIGNALS[s[9] | 0],
      steer: -s[4] / 0.6, pos: [s[0], s[1]], headingDeg: ((s[2] * 180 / Math.PI) % 360 + 360) % 360, street: streetOf(s[19]),
      light: LIGHTS[s[11] | 0], lightDistance: s[12], nextTurn: TURNS[s[13] | 0], intersectionDistance: s[14], dest: d,
      score: Math.round(s[17]), stress: s[18], timeOfDay, fps: Math.round(fps), navigating: s[26] > 0.5, needsDirection: s[31] > 0.5,
      pendingInstruction: TURNS[s[30] | 0], headlights: s[23] > 0.5, mode: ['parked', 'drive', 'hold', 'pull_over', 'reverse', 'crashed'][s[29] | 0],
      arrived: s[33] > 0.5, odometer: s[24], quality: R.qualityName,
    };
  }

  function pumpEvents() {
    const n = wasm.drain_events();
    if (!n) return;
    // copy: an onEvent handler may call eng.command(), which can grow wasm memory and detach a view
    const e = new Float32Array(wasm.memory.buffer, wasm.events_ptr(), n * 4).slice();
    for (let i = 0; i < n; i++) {
      const [t, a, b, c] = [e[i * 4], e[i * 4 + 1], e[i * 4 + 2], e[i * 4 + 3]];
      switch (t) {
        case 1: thud(a); emit({ type: 'collision', severity: a, with: b > 1.5 ? 'person' : b > 0.5 ? 'car' : 'building' }); break;
        case 2: emit({ type: 'near_miss' }); break;
        case 3: emit({ type: 'red_light_ahead', distance: Math.round(a), noticed: b > 0.5 }); break;
        case 4: emit({ type: 'red_light_run' }); break;
        case 5: emit({ type: 'speeding', speedKmh: Math.round(a), limitKmh: Math.round(b) }); break;
        case 6: emit({ type: 'arrived', poiId: destId }); break;
        case 7: emit({ type: 'turn_done', dir: TURNS[a | 0] || 'straight' }); break;
        case 8: emit({ type: 'stopped' }); break;
        case 9: emit({ type: 'street_changed', street: streetOf(a) }); break;
        case 10: emit({ type: 'score', delta: Math.round(a), reason: SCORE_REASONS[b | 0] || 'other', total: Math.round(c) }); break;
        case 11: emit({ type: 'wrong_way' }); break;
        case 12: emit({ type: 'stalled' }); break;
        case 13: emit({ type: 'need_direction' }); break;
        case 14: emit({ type: 'override', kind: 'steer' }); break;
        default: break;
      }
    }
  }

  // ---------------------------------------------------------------- environment by time of day
  function environment(h) {
    const el = Math.sin(((h - 6) / 12) * Math.PI);                    // −1..1 (sun height proxy)
    const th = ((h - 6) / 12) * Math.PI;
    const elev = el * 1.05;
    let sunDir = v3.norm([Math.cos(elev) * Math.cos(th), Math.sin(elev), Math.cos(elev) * Math.sin(th) * 0.85 + 0.25]);
    const day = smooth(-0.08, 0.25, el), night = 1 - smooth(-0.22, 0.08, el);
    const golden = smooth(0.45, 0.0, Math.abs(el)) * (1 - night);
    const mix3 = (a, b, t) => a.map((x, i) => lerp(x, b[i], t));
    let sunColor = mix3([1.0, 0.96, 0.9], [1.0, 0.5, 0.22], golden).map((x) => x * 3.8 * smooth(-0.02, 0.2, el));
    let zenith = mix3(mix3([0.012, 0.018, 0.045], [0.1, 0.27, 0.7], day), [0.2, 0.26, 0.5], golden * 0.6);
    let horizon = mix3(mix3([0.05, 0.045, 0.06], [0.56, 0.71, 0.93], day), [1.0, 0.55, 0.3], golden * 0.85);
    let ground = mix3([0.02, 0.02, 0.024], [0.2, 0.2, 0.19], day);
    if (el < -0.02) {                                                  // moonlight
      sunDir = v3.norm([0.35, 0.8, -0.45]);
      sunColor = [0.09, 0.11, 0.17].map((x) => x * night);
    }
    return {
      sunDir, sunColor, zenith, horizon, ground, night,
      exposure: lerp(0.62, 1.45, night) * lerp(1, 1.15, golden), fog: lerp(0.0004, 0.00023, day), cloud: 0.42,
      litWindows: lerp(0.012, 0.46, night), streetGlow: 0.11 * night,
    };
  }

  // ---------------------------------------------------------------- frame
  const lensColors = [[0.0, 0.85, 0.72], [1.0, 0.68, 0.08], [1.0, 0.12, 0.08]]; // Japanese blue-green 青, amber, red
  let lastLightsKey = '', lastScene = null, freeCam = null, frozen = false;

  // clothes: tops and bottoms (tinted 'paint' cloth), picked per person from its variant number
  const PED_TOPS = [[0.92, 0.92, 0.9], [0.12, 0.13, 0.16], [0.55, 0.6, 0.66], [0.2, 0.28, 0.45], [0.62, 0.52, 0.4], [0.75, 0.3, 0.28],
    [0.3, 0.42, 0.32], [0.85, 0.78, 0.62], [0.42, 0.36, 0.5], [0.93, 0.85, 0.85]];
  const PED_BOTTOMS = [[0.1, 0.11, 0.14], [0.18, 0.24, 0.38], [0.45, 0.42, 0.38], [0.2, 0.2, 0.2], [0.62, 0.58, 0.5], [0.3, 0.25, 0.22]];
  function posePeds(a) {
    const n = Math.min(wasm.ped_count(), MAX_PED);
    const src = new Float32Array(wasm.memory.buffer, wasm.ped_ptr(), n * 8);
    for (let k = 0; k < n; k++) {
      const o = k * 8, x = src[o], z = src[o + 1], tx = src[o + 2], tz = src[o + 3], ph = src[o + 4], v = src[o + 5], vr = src[o + 6] | 0, mode = src[o + 7];
      const sc = 0.9 + ((vr * 7) % 11) / 55, startled = mode >= 10;
      const sw = Math.sin(ph) * 0.5 * Math.min(1, v / 1.1), bob = Math.abs(Math.cos(ph)) * 0.035 * Math.min(1, v / 1.1);
      // model space: +Z forward, +X the person's left (same convention as the cars)
      const base = new Float32Array([tz * sc, 0, -tx * sc, 0, 0, sc, 0, 0, tx * sc, 0, tz * sc, 0, x, bob, z, 1]);
      const top = PED_TOPS[vr % PED_TOPS.length], bot = PED_BOTTOMS[(vr >> 2) % PED_BOTTOMS.length];
      const put = (i, m, c) => { a.set(m, i * INST_FLOATS); a[i * INST_FLOATS + 16] = c[0]; a[i * INST_FLOATS + 17] = c[1]; a[i * INST_FLOATS + 18] = c[2]; a[i * INST_FLOATS + 19] = 1.25; };
      put(pedBody.first + k, base, top);
      put(pedLeg.first + k * 2, m4.mul(base, m4.mul(m4.trans(0.09, 0.9, 0), m4.rotX(-sw))), bot);
      put(pedLeg.first + k * 2 + 1, m4.mul(base, m4.mul(m4.trans(-0.09, 0.9, 0), m4.rotX(sw))), bot);
      const arm = startled ? -2.4 : sw * 0.8;
      put(pedArm.first + k * 2, m4.mul(base, m4.mul(m4.trans(0.205, 1.4, 0), m4.mul(m4.rotZ(startled ? 0.25 : 0.06), m4.rotX(startled ? arm : sw * 0.8)))), top);
      put(pedArm.first + k * 2 + 1, m4.mul(base, m4.mul(m4.trans(-0.205, 1.4, 0), m4.mul(m4.rotZ(startled ? -0.25 : -0.06), m4.rotX(startled ? arm : -sw * 0.8)))), top);
    }
    obPed[0].count = n; obPed[1].count = n * 2; obPed[2].count = n * 2;
    R.uploadInstances(pedBody.first, MAX_PED * 5);
  }

  function frame(now) {
    if (disposed) return;
    raf = requestAnimationFrame(frame);
    const dt = Math.min(0.1, Math.max(0, (now - last) / 1000) || 0.016); // rAF time can precede a performance.now() set in start()
    last = now;
    fps = lerp(fps, 1 / Math.max(dt, 1e-3), 0.05);
    if (running) {
      wasm.set_override(override.steer, override.brake);
      // advance by the real frame time in ≤ 1/60 s sub-steps: a fixed 60 Hz step without interpolation judders on
      // 90/120/144 Hz displays (the world moves on some frames and not on others)
      const n = Math.ceil(dt * 60 - 1e-6);
      for (let i = 0; i < n; i++) wasm.step(dt / n);
      simTime += dt;
      pumpEvents();
      // adaptive quality (auto mode only)
      if (autoQuality && simTime > 4) {
        slowT = fps < 24 ? slowT + dt : Math.max(0, slowT - dt);
        if (slowT > 5 && R.qualityName !== 'low') { setQuality(R.qualityName === 'high' ? 'medium' : 'low', true); slowT = 0; }
      }
    }
    if (!frozen) draw(dt, now / 1000);
  }

  function draw(dt, t) {
    const s = S();
    const env = environment(timeOfDay);
    const psi = s[2];
    const carM = m4.mul(m4.trans(s[0], 0, s[1]), m4.mul(m4.rotY(Math.PI - psi), m4.mul(m4.rotX(s[6]), m4.rotZ(s[7]))));
    const fwd = [Math.sin(psi), 0, -Math.cos(psi)];
    const carPos = [s[0], 0, s[1]];
    setInst(I_CAR, carM);
    // steering wheel
    const ax = v3.norm(A.steering_axis);
    const sy = v3.norm(v3.sub([0, 1, 0], v3.mul(ax, ax[1])));
    const sx = v3.cross(sy, ax);
    const basis = new Float32Array([sx[0], sx[1], sx[2], 0, sy[0], sy[1], sy[2], 0, ax[0], ax[1], ax[2], 0, A.steering_pivot[0], A.steering_pivot[1], A.steering_pivot[2], 1]);
    const wheelAng = -s[5];
    setInst(I_STEER, m4.mul(carM, m4.mul(basis, m4.rotZ(wheelAng))));
    // wheels
    const spin = s[22];
    [['wheel_fl', 1, 1], ['wheel_fr', -1, 1], ['wheel_rl', 1, 0], ['wheel_rr', -1, 0]].forEach(([k, side, front], i) => {
      let m = m4.mul(m4.trans(...A[k]), m4.rotY(front ? s[4] : 0));
      m = side > 0 ? m4.mul(m, m4.rotX(spin)) : m4.mul(m, m4.mul(m4.rotY(Math.PI), m4.rotX(-spin)));
      setInst(I_WHEEL + i, m4.mul(carM, m));
    });
    if (ferris) {
      const m = m4.mul(m4.trans(ferris.x, ferris.y, ferris.z), m4.mul(m4.rotY(ferrisYaw), m4.axis(ferrisAxis[0], ferrisAxis[1], ferrisAxis[2], t * 0.045)));
      setInst(I_FERRIS, m);
    } else if (obFerris) obFerris.count = 0;
    // traffic
    // the sim writes instances grouped by kind; within each kind put the near ones first, the far ones last
    const nNpc = Math.min(wasm.npc_count(), MAX_NPC);
    const src = new Float32Array(wasm.memory.buffer, wasm.npc_ptr(), nNpc * 24);
    const counts = new Uint32Array(wasm.memory.buffer, wasm.npc_type_counts_ptr(), npcKindsSim);
    const a = inst();
    let done = 0;
    npcObs.forEach((ob, k) => {
      const c = k < npcKindsSim ? Math.min(counts[k], nNpc - done) : 0, start = I_NPC + done;
      let lo = start, hi = start + c;
      for (let j = done; j < done + c; j++) {
        const dx = src[j * 24 + 12] - carPos[0], dz = src[j * 24 + 14] - carPos[2];
        a.set(src.subarray(j * 24, j * 24 + 20), (dx * dx + dz * dz < NPC_NEAR2 ? lo++ : --hi) * INST_FLOATS);
      }
      if (ob.near) { ob.near.first = start; ob.near.count = lo - start; }
      if (ob.far) { ob.far.first = lo; ob.far.count = start + c - lo; }
      if (ob.shadow) { ob.shadow.first = start; ob.shadow.count = c; }
      done += c;
    });
    R.uploadInstances(0, I_NPC + nNpc);
    if (obUnder) {
      let u = 0;
      for (let j = 0; j < nNpc && u < MAX_LOOSE; j++) {
        if (src[j * 24 + 22] >= 0) continue;
        const ty = src[j * 24 + 23] | 0, w = VEH_W[ty] * 1.7, l = VEH_L[ty] * 0.86, big = ty === 3 || ty === 5 || ty === 6 || ty === 7 || ty === 9 || ty === 10;
        const m = m4.mul(src.subarray(j * 24, j * 24 + 16), m4.mul(m4.trans(0, big ? 0.62 : 0.36, 0), m4.scale(w, big ? 0.55 : 0.3, l)));
        a.set(m, (under.first + u) * INST_FLOATS); a.set([1, 1, 1, 1], (under.first + u) * INST_FLOATS + 16);
        u++;
      }
      obUnder.count = u;
      if (u) R.uploadInstances(under.first, u);
    }
    if (wasm.ped_count && obPed[0]) posePeds(a);
    if (tileIndex && (t - tileCheckAt > 0.5 || t < tileCheckAt)) { tileCheckAt = t; updateTiles(...(camMode === 'free' && freeCam ? [freeCam.pos[0], freeCam.pos[2]] : [s[0], s[1]])); refreshColliders(); }
    // lights
    const lightsOn = s[23] > 0.5 || env.night > 0.6;
    const blink = (t * 1.5) % 1 < 0.5;
    const sig = s[9] | 0, braking = s[21] > 0.08 || Math.abs(s[3]) < 0.05;
    const key = `${lightsOn}|${blink ? sig : 0}|${braking}|${s[8]}|${env.night > 0.5}`;
    if (key !== lastLightsKey) {
      lastLightsKey = key;
      const set = (k, v) => (lightMats[k] || []).forEach((id) => R.setMaterial(id, { strength: v }));
      set('headlight', lightsOn ? 14 : 0.15);
      set('taillight', lightsOn ? 2.2 : 0.05);
      set('brakelight', braking ? 7 : lightsOn ? 0.6 : 0.02);
      const L = blink && (sig === 1 || sig === 3) ? 8 : 0.02, Rr = blink && (sig === 2 || sig === 3) ? 8 : 0.02;
      set('indicator_fl', L); set('indicator_rl', L); set('indicator_fr', Rr); set('indicator_rr', Rr);
      set('reverse', s[8] === 2 ? 5 : 0.02);
      lampMat.forEach((id) => R.setMaterial(id, { strength: env.night > 0.5 ? 9 : 0.02 }));
      screenMats.forEach((id) => R.setMaterial(id, { strength: env.night > 0.5 ? 0.9 : 1.6 }));
    }

    // beacons: double flash, ~1.4 Hz
    const ph = (t * 1.4) % 1, on = ph < 0.12 || (ph > 0.24 && ph < 0.36);
    if (on !== beaconOn && beaconMats.length) {
      beaconOn = on;
      beaconMats.forEach((id) => R.setMaterial(id, { strength: on ? 9 : 0.25 }));
    }

    audioUpdate(s, t);
    // driver animation
    voiceSm = lerp(voiceSm, voice, 0.35);
    if (rig) animateDriver(dt, t, s, wheelAng);
    const hairDisp = rig ? hairMotion(s, psi) : null;

    // camera
    const aspect = canvas.clientWidth / Math.max(1, canvas.clientHeight);
    let view, camPos, inCabin = false, fov = 1.05;
    lookIdle += dt;
    if (camMode === 'passenger' || camMode === 'hood') {
      const eye = camMode === 'hood' ? [0, 1.32, 0.75] : A.passenger_eye;
      const bob = [0, Math.sin(t * 7.1) * 0.0015 * Math.min(1, Math.abs(s[3]) / 8), clamp(-s[32] * 0.004, -0.02, 0.02)];
      const local = m4.mul(m4.trans(eye[0] + bob[0], eye[1] + bob[1], eye[2] + bob[2]), m4.mul(m4.rotY(Math.PI + lookYaw), m4.rotX(lookPitch)));
      const camM = m4.mul(carM, local);
      view = m4.inv(camM);
      camPos = [camM[12], camM[13], camM[14]];
      inCabin = camMode === 'passenger';
      if (camMode === 'hood') fov = 1.0;
    } else if (camMode === 'free' && freeCam) {
      camPos = freeCam.pos;
      view = m4.lookAt(camPos, freeCam.target, [0, 1, 0]);
      fov = freeCam.fov || 0.9;
    } else {
      const orbit = camMode === 'orbit';
      if (orbit) orbitA += dt * 0.12;
      const back = orbit ? [Math.sin(orbitA) * 7.5, 0, Math.cos(orbitA) * 7.5] : v3.mul(fwd, -7.2);
      const want = [s[0] + back[0], orbit ? 2.6 : 2.7, s[1] + back[2]];
      chase = chase ? v3.lerp(chase, want, 1 - Math.exp(-dt * (orbit ? 8 : 4.5))) : want;
      camPos = chase;
      view = m4.lookAt(camPos, [s[0] + fwd[0] * (orbit ? 0 : 3.5), 1.05, s[1] + fwd[2] * (orbit ? 0 : 3.5)], [0, 1, 0]);
      fov = 0.9;
    }
    // vertical fov grows on narrow (portrait-ish) viewports so the cabin stays readable
    const fovy = aspect < 1.3 ? fov * (1.3 / Math.max(aspect, 0.5)) ** 0.6 : fov;
    const proj = m4.persp(Math.min(fovy, 1.9), aspect, inCabin ? 0.06 : 0.25);
    if (obBody && body) obBody.hidden = false;
    if (obInterior) obInterior.hidden = false;
    if (obAkari) obAkari.hidden = false;

    // signal lenses: colour from the sim; the lit lamp grows with distance (up to 2.4x beyond ~100 m) so it still
    // reads as a light at 50-150 m on a phone screen instead of a sub-pixel dot
    refillPools(camPos[0], camPos[2]);
    if (sigPool.length) {
      const states = new Uint8Array(wasm.memory.buffer, wasm.signal_states_ptr(), sigList.length);
      const a = inst(), lit = 2 + (env.night > 0.5 ? 4.5 : 9);
      for (let j = 0; j < sigPool.length; j++) {
        const k = sigPool[j], sm = sigMats[k];
        for (let l = 0; l < 3; l++) {
          const on = states[k] === l + 1, c = lensColors[l], base = (lenses.first + j * 3 + l) * INST_FLOATS, o = base + 16;
          a[o] = c[0]; a[o + 1] = c[1]; a[o + 2] = c[2]; a[o + 3] = on ? lit : 2.04;
          const lx = sm[0] * LENS_X[l] + sm[4] * LENS_Y + sm[8] * LENS_Z + sm[12];
          const lz = sm[2] * LENS_X[l] + sm[6] * LENS_Y + sm[10] * LENS_Z + sm[14];
          const sc = on ? clamp(Math.hypot(lx - camPos[0], lz - camPos[2]) / 42, 1, 2.4) : 1;
          a.set(m4.mul(sm, m4.mul(m4.trans(LENS_X[l], LENS_Y, LENS_Z), m4.scale(sc, sc, 1))), base);
        }
      }
      R.uploadInstances(lenses.first, sigPool.length * 3);
      // pedestrian lamps: 1 walk, 2 walk flashing (1 Hz), 3 stop
      if (wasm.ped_states_ptr) {
        const ps = new Uint8Array(wasm.memory.buffer, wasm.ped_states_ptr(), sigList.length);
        const pl = 2 + (env.night > 0.5 ? 2.5 : 7), blink = t % 1 < 0.5;
        for (let j = 0; j < sigPool.length; j++) {
          const k = sigPool[j];
          a[(pedStop.first + j) * INST_FLOATS + 19] = ps[k] === 3 ? pl : 2.05;
          a[(pedWalk.first + j) * INST_FLOATS + 19] = ps[k] === 1 || (ps[k] === 2 && blink) ? pl : 2.05;
        }
        R.uploadInstances(pedStop.first, sigPool.length);
        R.uploadInstances(pedWalk.first, sigPool.length);
      }
    }
    if (treeGroups.length) partitionTrees(camPos[0], camPos[2]);
    lastScene = {
      view, proj, camPos, time: t, ...env, inCabin, carPos, carDir: fwd, headlights: lightsOn && env.night > 0.3,
      shadowCenterNear: [s[0], 0.8, s[1]], shadowRadiusNear: 4.2,
      shadowCenterFar: [camPos[0] + fwd[0] * 90, 0, camPos[2] + fwd[2] * 90], shadowRadiusFar: 210,
      joints: rig ? rig.out : null, objects, hair: hairDisp,
      // mirror images only matter close to the car (cabin, or a debug camera next to it)
      mirrors: (camPos[0] - s[0]) ** 2 + (camPos[2] - s[1]) ** 2 < 16 ? mirrorCams(carM, camPos) : null,
    };
    R.render(lastScene);
  }

  // ---------------------------------------------------------------- driver rig & animation
  function buildRig(json, anchors) {
    const joints = (json.joints || []).slice(0, MAX_JOINTS);
    if (!joints.length) return null;
    const idx = {};
    joints.forEach((j, i) => { idx[j.name] = i; });
    const rest = joints.map((j) => new Float32Array(j.rest));
    const ibm = joints.map((j) => new Float32Array(j.inverseBind));
    const parent = joints.map((j) => j.parent);
    const world = joints.map(() => m4.ident());
    const restWorld = joints.map(() => m4.ident());
    joints.forEach((j, i) => { restWorld[i] = parent[i] >= 0 ? m4.mul(restWorld[parent[i]], rest[i]) : new Float32Array(rest[i]); });
    const pos = (m) => [m[12], m[13], m[14]];
    return {
      joints, idx, rest, ibm, parent, world, restWorld, pos, out: new Float32Array(MAX_JOINTS * 16).fill(0),
      rot: new Map(), over: new Map(), anchors: Object.assign({}, json.anchors || {}),
      pivot: anchors.steering_pivot, axis: v3.norm(anchors.steering_axis),
    };
  }
  function fk(rg) {
    const { rest, parent, world, rot, over } = rg;
    for (let i = 0; i < rest.length; i++) {
      if (over.has(i)) { world[i] = over.get(i); continue; }
      let w = parent[i] >= 0 ? m4.mul(world[parent[i]], rest[i]) : new Float32Array(rest[i]);
      const r = rot.get(i);
      if (r) w = m4.mul(m4.about(r, [w[12], w[13], w[14]]), w);
      world[i] = w;
    }
  }
  // Akari's hair motion: a damped spring (car axes: x = left, y = up, z = forward) for the displacement of the hair
  // tips (vertex flex 1, see shaders.js HAIRFLEX), excited by the inertial force of the car's acceleration
  // (longitudinal from the sim, lateral = speed x yaw rate), pitch / roll rates (bumps), head turns (the tips lag),
  // plus a gentle idle sway. Runs on the sim clock (s[34]), so stills taken with the sim paused do not move.
  function hairMotion(s, psi) {
    const h = hairSpring, now = s[34];
    if (h.t < 0 || now < h.t || now - h.t > 1) { h.t = now; h.psi = psi; h.pitch = s[6]; h.roll = s[7]; h.yaw = headYaw; }
    const dt = now - h.t;
    if (dt > 0) {
      let dpsi = psi - h.psi; dpsi -= Math.round(dpsi / (2 * Math.PI)) * 2 * Math.PI;
      const pr = (s[6] - h.pitch) / dt, rr = (s[7] - h.roll) / dt;
      h.d[0] += (headYaw - h.yaw) * 0.05;
      h.t = now; h.psi = psi; h.pitch = s[6]; h.roll = s[7]; h.yaw = headYaw;
      const F = [clamp(s[3] * dpsi / dt, -9, 9) + clamp(rr, -2, 2) * 2, -Math.min(Math.abs(pr), 2) * 3, clamp(-s[32], -9, 9) - clamp(pr, -2, 2) * 2];
      const sway = [0.003 * Math.sin(now * 0.9) + 0.0015 * Math.sin(now * 2.3 + 1), 0, 0.002 * Math.sin(now * 0.7 + 2)];
      const W = 5.6, Z = 0.32, G = 0.006 * W * W;          // ~0.9 Hz, settles in ~2 s, 6 mm per m/s² held
      const n = Math.ceil(dt * 120);
      for (let k = 0; k < n; k++) {
        for (let i = 0; i < 3; i++) {
          h.v[i] += (-W * W * (h.d[i] - sway[i]) - 2 * Z * W * h.v[i] + G * F[i]) * (dt / n);
          h.d[i] += h.v[i] * (dt / n);
        }
      }
      const r = Math.hypot(h.d[0], h.d[1], h.d[2]);
      if (r > 0.045) for (let i = 0; i < 3; i++) { h.d[i] *= 0.045 / r; h.v[i] *= 0.5; }
    }
    const [x, y, z] = h.d, c = Math.cos(psi), sn = Math.sin(psi);
    // car left = [-cos psi, 0, -sin psi], forward = [sin psi, 0, -cos psi]; tips rise a little as they swing out
    return [-c * x + sn * z, y + (x * x + z * z) / 0.6, -sn * x - c * z, 0];
  }
  function animateDriver(dt, t, s, wheelAng) {
    const rg = rig, J = rg.idx;
    rg.rot.clear(); rg.over.clear();
    const speed = Math.abs(s[3]), stress = s[18];
    const talking = voiceSm > 0.04;
    // where is she looking?
    mirrorT -= dt; glanceT -= dt;
    let wantYaw = clamp(s[4] * 0.9, -0.5, 0.5), wantPitch = 0;
    if (mirrorT < 0) { mirrorT = 5 + Math.random() * 7 - stress * 3; glanceT = 0.7; glanceDir = Math.random() < 0.5 ? 0.42 : (Math.random() < 0.5 ? -0.75 : 0.95); }
    if ((talking || (s[27] | 0) === 1) && glanceT < -1.6 - speed * 0.25) { glanceT = speed > 2 ? 0.75 : 2.2; glanceDir = 1.05; }
    if (glanceT > 0) { wantYaw = glanceDir; wantPitch = glanceDir > 1 ? 0.03 : 0.06; }
    if (stress > 0.6) wantYaw += Math.sin(t * 9) * 0.05;
    const k = 1 - Math.exp(-dt * 7);
    headYaw = lerp(headYaw, wantYaw, k); headPitch = lerp(headPitch, wantPitch, k);
    const nod = talking ? Math.sin(t * 5.3) * 0.02 * Math.min(1, voiceSm * 3) : 0;
    const set = (name, m) => { if (J[name] !== undefined) rg.rot.set(J[name], m); };
    set('neck', m4.mul(m4.rotY(headYaw * 0.4), m4.rotX(-headPitch * 0.4)));
    set('head', m4.mul(m4.rotY(headYaw * 0.6), m4.mul(m4.rotX(-headPitch * 0.6 + nod), m4.rotZ(-s[7] * 1.5))));
    jaw = lerp(jaw, clamp(voiceSm * 1.6, 0, 1) * (0.55 + 0.45 * Math.sin(t * 23)), 0.5);
    set('jaw', m4.rotX(jaw * 0.2));
    const lean = m4.mul(m4.rotZ(s[7] * 2.2), m4.rotX(clamp(s[32] * 0.006, -0.05, 0.05) + Math.sin(t * 1.1) * 0.004));
    set('spine', lean);
    fk(rg);
    // arms: two-bone IK keeping the hands on the turning rim
    const hand = clamp(wheelAng, -1.25, 1.25);
    const Rw = m4.axis(rg.axis[0], rg.axis[1], rg.axis[2], hand);
    const RwP = m4.about(Rw, rg.pivot);
    for (const side of ['L', 'R']) {
      const iu = J['upperarm_' + side], iff = J['forearm_' + side], ih = J['hand_' + side];
      if (iu === undefined || iff === undefined || ih === undefined) continue;
      const pU = rg.pos(rg.world[iu]), pF = rg.pos(rg.world[iff]), pH = rg.pos(rg.world[ih]);
      const a = v3.len(v3.sub(pF, pU)), b = v3.len(v3.sub(pH, pF));
      let pT = m4.point(RwP, pH);
      let toT = v3.sub(pT, pU);
      let d = v3.len(toT);
      const maxR = (a + b) * 0.995;
      if (d > maxR) { toT = v3.mul(toT, maxR / d); d = maxR; pT = v3.add(pU, toT); }
      const dir = v3.mul(toT, 1 / d);
      // keep the elbow on the same side as in the rest pose (pole vector)
      let pole = v3.sub(pF, pU);
      pole = v3.sub(pole, v3.mul(dir, v3.dot(pole, dir)));
      pole = v3.len(pole) > 1e-4 ? v3.norm(pole) : [0, -1, 0];
      const x = (a * a - b * b + d * d) / (2 * d);
      const hgt = Math.sqrt(Math.max(0, a * a - x * x));
      const nF = v3.add(pU, v3.add(v3.mul(dir, x), v3.mul(pole, hgt)));
      const R1 = m4.fromTo(v3.norm(v3.sub(pF, pU)), v3.norm(v3.sub(nF, pU)));
      const wU = m4.mul(m4.about(R1, pU), rg.world[iu]);
      const fDir = v3.norm(m4.dir(R1, v3.sub(pH, pF)));
      const R2 = m4.mul(m4.fromTo(fDir, v3.norm(v3.sub(pT, nF))), R1);
      const wF = new Float32Array(m4.mul(R2, rg.world[iff]));
      const fb = m4.point(R2, pF);
      wF[12] += nF[0] - fb[0]; wF[13] += nF[1] - fb[1]; wF[14] += nF[2] - fb[2];
      const wH = new Float32Array(m4.mul(Rw, rg.world[ih]));
      const hb = m4.point(Rw, pH);
      wH[12] += pT[0] - hb[0]; wH[13] += pT[1] - hb[1]; wH[14] += pT[2] - hb[2];
      rg.over.set(iu, wU); rg.over.set(iff, wF); rg.over.set(ih, wH);
    }
    if (rg.over.size) fk(rg);
    for (let i = 0; i < rg.world.length; i++) m4.mul(rg.world[i], rg.ibm[i], rg.out.subarray(i * 16, i * 16 + 16));
  }

  // ---------------------------------------------------------------- procedural props
  function buildProps() {
    const out = {};
    let b = new MeshBuilder();
    b.material({ name: 'trunk', kind: 'opaque', color: [0.23, 0.17, 0.12, 1], roughness: 0.95 });
    b.cyl(0, 0, 0, 3.2, 0.2, 0.13, 7, [150, 150, 150, 255], [255, 255, 255, 255]);
    b.material({ name: 'leaves', kind: 'opaque', color: [0.3, 0.4, 0.17, 1], roughness: 0.9 });
    const top = [150, 190, 90], bot = [38, 60, 28];
    b.blob(0, 4.7, 0, 1.9, 2.1, 1.9, 9, 1, top, bot);
    b.blob(0.9, 4.0, 0.5, 1.3, 1.3, 1.3, 8, 2, top, bot);
    b.blob(-0.8, 4.2, -0.6, 1.4, 1.4, 1.4, 8, 3, top, bot);
    b.blob(0.1, 5.9, -0.2, 1.2, 1.3, 1.2, 8, 4, top, bot);
    out.tree = b.build();
    b = new MeshBuilder();
    b.material({ name: 'lamp_pole', kind: 'opaque', color: [0.32, 0.34, 0.35, 1], roughness: 0.45, metallic: 0.8 });
    b.cyl(0, 0, 0, 8.6, 0.11, 0.07, 8);
    b.cyl(0, 0, 8.6, 8.85, 0.36, 0.42, 10);
    b.material({ name: 'lamp_head', kind: 'emissive', color: [0.9, 0.9, 0.85, 1], emissive: [1.0, 0.86, 0.62], roughness: 0.4 });
    b.cyl(0, 0, 8.5, 8.6, 0.38, 0.36, 10);
    out.lamp = b.build();
    b = new MeshBuilder();
    // Japanese flat LED 3-lamp head (green · amber · red, drawn a little larger than life for readability) on an arm
    // over the approach lanes, front face textured from a Nano Banana 3 photo, plus a pedestrian head on the pole
    // facing across the approach road. Textured quads: centre, right and up axes, size; uv (0,0) = image top-left.
    const tquad = (c, r, u, w, h, n) => {
      const p = (sx, sy) => [0, 1, 2].map((q) => c[q] + r[q] * sx * w / 2 + u[q] * sy * h / 2);
      const i0 = b.vert(p(-1, 1), n, [0, 0]), i1 = b.vert(p(1, 1), n, [1, 0]), i2 = b.vert(p(1, -1), n, [1, 1]), i3 = b.vert(p(-1, -1), n, [0, 1]);
      b.i.push(i0, i3, i2, i0, i2, i1);
    };
    b.material({ name: 'signal_pole', kind: 'opaque', color: [0.58, 0.6, 0.6, 1], roughness: 0.5, metallic: 0.6 });
    b.cyl(0, 0, 0, ARM_Y + 0.35, 0.15, 0.11, 10);
    b.cyl(0, 0, ARM_Y + 0.35, ARM_Y + 0.42, 0.13, 0.02, 10);
    b.box(2.65, ARM_Y, 0, 5.3, 0.1, 0.1);                       // long thin overhanging arm
    b.box(0.55, ARM_Y - 0.22, 0, 0.9, 0.06, 0.06);              // brace
    b.box(LENS_X[1] - 0.6, (ARM_Y + LENS_Y + 0.45) / 2, 0, 0.05, ARM_Y - LENS_Y - 0.45, 0.05); // hangers
    b.box(LENS_X[1] + 0.6, (ARM_Y + LENS_Y + 0.45) / 2, 0, 0.05, ARM_Y - LENS_Y - 0.45, 0.05);
    b.box(SIGN_X, (ARM_Y + SIGN_Y + 0.3) / 2, 0, 0.9, ARM_Y - SIGN_Y - 0.3, 0.03);
    b.box(SIGN_X, SIGN_Y, -0.012, 1.12, 0.57, 0.02);            // name plate back
    b.box(0.22, PED_Y[0] + 0.2, 0, 0.18, 0.08, 0.08);
    b.box(0.22, PED_Y[1] - 0.2, 0, 0.18, 0.08, 0.08);
    b.material({ name: 'signal_button', kind: 'opaque', color: [0.92, 0.92, 0.88, 1], roughness: 0.5 });
    b.box(0.2, 1.2, 0, 0.12, 0.26, 0.17);                       // pedestrian push-button box
    b.material({ name: 'signal_box', kind: 'opaque', color: [0.66, 0.68, 0.68, 1], roughness: 0.55, metallic: 0.35 });
    b.box(LENS_X[1], LENS_Y, 0, 2.09, 0.9, 0.3);
    b.box(PED_X - 0.12, (PED_Y[0] + PED_Y[1]) / 2, 0, 0.24, 0.73, 0.55);
    for (const lx of LENS_X) b.box(lx, LENS_Y + 0.33, LENS_Z + 0.09, 0.62, 0.025, 0.18);
    for (const y of PED_Y) b.box(PED_X + 0.07, y + 0.15, 0, 0.14, 0.02, 0.36);
    b.material({ name: 'signal_face', kind: 'opaque', color: [1, 1, 1, 1], texture: 'sig_face', roughness: 0.5, metallic: 0.2 });
    tquad([LENS_X[1], LENS_Y, 0.152], [1, 0, 0], [0, 1, 0], 2.09, 0.9, [0, 0, 1]);
    b.material({ name: 'signal_ped', kind: 'opaque', color: [1, 1, 1, 1], texture: 'sig_ped', roughness: 0.5, metallic: 0.2 });
    tquad([PED_X + 0.002, (PED_Y[0] + PED_Y[1]) / 2, 0], [0, 0, -1], [0, 1, 0], 0.55, 0.73, [1, 0, 0]);
    out.signal = b.build();
    out.backdrop = distantCity(mapInfo.bounds || { minX: -830, maxX: 830, minZ: -830, maxZ: 830 });
    b = new MeshBuilder();
    b.material({ name: 'lens', kind: 'emissive', color: [1, 1, 1, 1], texture: 'sig_led', emissive: [1, 1, 1], roughness: 0.3 });
    b.disc(0, 0, 0, 0.27, 24);
    out.lens = b.build();
    // intersection-name plates: one mesh per atlas cell (same texture layer, different uv rectangle)
    for (let k = 0; k < SIGN_N; k++) {
      b = new MeshBuilder();
      b.material({ name: 'signal_name', kind: 'opaque', color: [1, 1, 1, 1], texture: 'sig_names', roughness: 0.45 });
      const u0 = (k % 2) / 2, v0 = Math.floor(k / 2) / 4, n = [0, 0, 1], X = SIGN_X, Y = SIGN_Y, w = 0.55, h = 0.275;
      const i0 = b.vert([X - w, Y + h, 0.001], n, [u0, v0]), i1 = b.vert([X + w, Y + h, 0.001], n, [u0 + 0.5, v0]);
      const i2 = b.vert([X + w, Y - h, 0.001], n, [u0 + 0.5, v0 + 0.25]), i3 = b.vert([X - w, Y - h, 0.001], n, [u0, v0 + 0.25]);
      b.i.push(i0, i3, i2, i0, i2, i1);
      out[`signame${k}`] = b.build();
    }
    // pedestrians (about 1.65 m; origin between the feet, +Z forward): body, one leg (pivot at the hip) and one
    // arm (pivot at the shoulder); 'paint' cloth takes each person's clothes colour from the instance tint
    const ell = (cx, cy, cz, rx, ry, rz, seg = 10) => {
      const base = b.v.length, rings = seg >> 1;
      for (let j = 0; j <= rings; j++) {
        const ph = (j / rings) * Math.PI;
        for (let k = 0; k <= seg; k++) {
          const th = (k / seg) * Math.PI * 2, nx = Math.sin(ph) * Math.cos(th), ny = Math.cos(ph), nz = Math.sin(ph) * Math.sin(th);
          b.vert([cx + nx * rx, cy + ny * ry, cz + nz * rz], [nx, ny, nz], [k / seg, j / rings]);
        }
      }
      for (let j = 0; j < rings; j++) for (let k = 0; k < seg; k++) { const p = base + j * (seg + 1) + k, q = p + seg + 1; b.i.push(p, p + 1, q + 1, p, q + 1, q); }
    };
    const SKIN = [0.86, 0.68, 0.56, 1], HAIR = [0.08, 0.06, 0.05, 1], SHOE = [0.12, 0.11, 0.1, 1];
    b = new MeshBuilder();
    b.material({ name: 'ped_cloth', kind: 'paint', color: [1, 1, 1, 1], roughness: 0.92 });
    ell(0, 1.17, 0, 0.19, 0.27, 0.12, 12);        // torso
    ell(0, 0.93, 0, 0.17, 0.11, 0.11, 10);        // hips
    ell(0.2, 1.36, 0, 0.07, 0.07, 0.07, 8);       // shoulders
    ell(-0.2, 1.36, 0, 0.07, 0.07, 0.07, 8);
    b.material({ name: 'ped_skin', kind: 'opaque', color: SKIN, roughness: 0.7 });
    b.cyl(0, 0, 1.4, 1.5, 0.05, 0.05, 8);
    ell(0, 1.58, 0.01, 0.09, 0.115, 0.105, 12);    // head
    b.material({ name: 'ped_hair', kind: 'opaque', color: HAIR, roughness: 0.65 });
    ell(0, 1.62, -0.012, 0.097, 0.1, 0.106, 12);
    out.ped_body = b.build();
    b = new MeshBuilder();
    b.material({ name: 'ped_cloth', kind: 'paint', color: [1, 1, 1, 1], roughness: 0.92 });
    b.cyl(0, 0, -0.84, 0.0, 0.05, 0.08, 8);
    b.material({ name: 'ped_shoe', kind: 'opaque', color: SHOE, roughness: 0.6 });
    ell(0, -0.86, 0.04, 0.055, 0.04, 0.12, 8);
    out.ped_leg = b.build();
    b = new MeshBuilder();
    b.material({ name: 'ped_cloth', kind: 'paint', color: [1, 1, 1, 1], roughness: 0.92 });
    b.cyl(0, 0, -0.56, 0.0, 0.04, 0.055, 8);
    b.material({ name: 'ped_skin', kind: 'opaque', color: SKIN, roughness: 0.7 });
    ell(0, -0.62, 0, 0.04, 0.06, 0.035, 8);
    out.ped_arm = b.build();
    b = new MeshBuilder();
    b.material({ name: 'npc_under', kind: 'opaque', color: [0.06, 0.06, 0.065, 1], roughness: 0.8, metallic: 0.3 });
    b.box(0, 0, 0, 1, 1, 1);
    out.npc_under = b.build();
    // pedestrian lamps (lit pictograms carry their own colour), facing +X like the head they sit in
    for (const n of ['stop', 'walk']) {
      b = new MeshBuilder();
      b.material({ name: `ped_${n}`, kind: 'emissive', color: [1, 1, 1, 1], texture: `sig_ped_${n}`, emissive: [1, 1, 1], roughness: 0.3 });
      tquad([0, 0, 0], [0, 0, -1], [0, 1, 0], 0.3, 0.26, [1, 0, 0]);
      out[`ped_${n}`] = b.build();
    }
    return out;
  }
  /** Greater Osaka beyond the surveyed area: a ground plane plus a procedural skyline ring so the horizon is never empty. */
  function distantCity(bd) {
    const b = new MeshBuilder();
    let seed = 1234567;
    const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
    const cx = (bd.minX + bd.maxX) / 2, cz = (bd.minZ + bd.maxZ) / 2, R0 = 5200;
    b.material({ name: 'far_ground', kind: 'opaque', color: [0.3, 0.31, 0.32, 1], roughness: 0.95 });
    b.quad([cx - R0, -0.3, cz - R0], [cx - R0, -0.3, cz + R0], [cx + R0, -0.3, cz + R0], [cx + R0, -0.3, cz - R0], [0, 1, 0]);
    const boxes = [];
    for (let ring = 0; ring < 3; ring++) {
      const step = [52, 78, 120][ring], r0 = [0, 1500, 2300][ring], r1 = [1500, 2300, 3600][ring];
      for (let x = cx - r1; x < cx + r1; x += step) for (let z = cz - r1; z < cz + r1; z += step) {
        const jx = x + (rnd() - 0.5) * step * 0.5, jz = z + (rnd() - 0.5) * step * 0.5, d = Math.hypot(jx - cx, jz - cz);
        const keep = rnd();
        if (d < r0 || d >= r1 || keep < 0.3) continue;
        if (jx > bd.minX - 25 && jx < bd.maxX + 25 && jz > bd.minZ - 25 && jz < bd.maxZ + 25) continue;
        const tower = rnd() < 0.045;
        const h = tower ? 55 + rnd() * 110 : 9 + rnd() * rnd() * 42;
        const w = step * (0.35 + rnd() * 0.3), l = step * (0.35 + rnd() * 0.3);
        boxes.push({ x: jx, z: jz, w, l, h, m: tower ? 2 : rnd() < 0.5 ? 0 : 1, sec: Math.floor(((Math.atan2(jz - cz, jx - cx) + Math.PI) / (2 * Math.PI)) * 8) % 8, t: 200 + Math.floor(rnd() * 55) });
      }
    }
    const tex = ['map_facade_office', 'map_facade_apartment', 'map_facade_glass'];
    for (let sec = 0; sec < 8; sec++) for (let m = 0; m < 3; m++) {
      const list = boxes.filter((q) => q.sec === sec && q.m === m);
      if (!list.length) continue;
      b.material({ name: `far_${m}`, kind: 'window', color: [1, 1, 1, 1], texture: tex[m], roughness: 0.7 });
      for (const q of list) {
        const x0 = q.x - q.w / 2, x1 = q.x + q.w / 2, z0 = q.z - q.l / 2, z1 = q.z + q.l / 2, h = q.h, c = [q.t, q.t, q.t, 255], cb = [q.t * 0.6, q.t * 0.6, q.t * 0.6, 255];
        const wall = (ax, az, bx, bz, n) => {
          const len = Math.hypot(bx - ax, bz - az) / 12.8, vv = h / 12.8;
          const i0 = b.vert([ax, 0, az], n, [0, vv], cb), i1 = b.vert([bx, 0, bz], n, [len, vv], cb), i2 = b.vert([bx, h, bz], n, [len, 0], c), i3 = b.vert([ax, h, az], n, [0, 0], c);
          b.i.push(i0, i1, i2, i0, i2, i3);
        };
        wall(x0, z1, x1, z1, [0, 0, 1]); wall(x1, z1, x1, z0, [1, 0, 0]); wall(x1, z0, x0, z0, [0, 0, -1]); wall(x0, z0, x0, z1, [-1, 0, 0]);
      }
    }
    b.material({ name: 'far_roof', kind: 'opaque', color: [0.42, 0.43, 0.44, 1], roughness: 0.9 });
    for (const q of boxes) b.quad([q.x - q.w / 2, q.h, q.z + q.l / 2], [q.x + q.w / 2, q.h, q.z + q.l / 2], [q.x + q.w / 2, q.h, q.z - q.l / 2], [q.x - q.w / 2, q.h, q.z - q.l / 2], [0, 1, 0]);
    return b.build();
  }
  function fallbackCar() {
    const b = new MeshBuilder();
    b.material({ name: 'paint', kind: 'paint', color: [0.8, 0.8, 0.8, 1], roughness: 0.4 });
    b.box(0, 0.62, 0, 1.7, 0.6, 4.0); b.box(0, 1.15, -0.2, 1.5, 0.5, 2.1);
    const m = b.build();
    return [m.buf, m.json];
  }

  // ---------------------------------------------------------------- cabin audio (synthesised, no samples)
  const audio = { ctx: null, vol: opts.volume ?? 0.6 };
  function audioInit() {
    if (audio.ctx || opts.audio === false) return;
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    try {
      const ctx = new AC();
      const master = ctx.createGain(); master.gain.value = audio.vol; master.connect(ctx.destination);
      const lp = ctx.createBiquadFilter(); lp.type = 'lowpass'; lp.frequency.value = 420; lp.connect(master);
      const eg = ctx.createGain(); eg.gain.value = 0; eg.connect(lp);
      const o1 = ctx.createOscillator(); o1.type = 'sawtooth'; o1.connect(eg); o1.start();
      const o2 = ctx.createOscillator(); o2.type = 'triangle'; o2.connect(eg); o2.start();
      const len = ctx.sampleRate * 2, nb = ctx.createBuffer(1, len, ctx.sampleRate), ch = nb.getChannelData(0);
      let b0 = 0;
      for (let i = 0; i < len; i++) { b0 = b0 * 0.97 + (Math.random() * 2 - 1) * 0.03; ch[i] = b0 * 6; }
      const noise = ctx.createBufferSource(); noise.buffer = nb; noise.loop = true;
      const ng = ctx.createGain(); ng.gain.value = 0; noise.connect(ng); ng.connect(master); noise.start();
      Object.assign(audio, { ctx, master, eg, o1, o2, ng, nb, lastBlink: false, hornT: 0 });
    } catch { /* audio is optional */ }
  }
  function blip(freq, dur, type, gain, sweep) {
    const a = audio; if (!a.ctx || a.ctx.state !== 'running') return;
    const t = a.ctx.currentTime, o = a.ctx.createOscillator(), g = a.ctx.createGain();
    o.type = type; o.frequency.setValueAtTime(freq, t);
    if (sweep) o.frequency.exponentialRampToValueAtTime(sweep, t + dur);
    g.gain.setValueAtTime(gain, t); g.gain.exponentialRampToValueAtTime(0.0001, t + dur);
    o.connect(g); g.connect(a.master); o.start(t); o.stop(t + dur + 0.02);
  }
  function thud(sev) {
    const a = audio; if (!a.ctx || a.ctx.state !== 'running') return;
    const t = a.ctx.currentTime, src = a.ctx.createBufferSource(), g = a.ctx.createGain(), f = a.ctx.createBiquadFilter();
    src.buffer = a.nb; f.type = 'lowpass'; f.frequency.value = 900;
    g.gain.setValueAtTime(0.5 + sev, t); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.5);
    src.connect(f); f.connect(g); g.connect(a.master); src.start(t, Math.random()); src.stop(t + 0.55);
    blip(90, 0.35, 'sine', 0.5 + sev * 0.4, 38);
  }
  function audioUpdate(s, t) {
    const a = audio; if (!a.ctx || a.ctx.state !== 'running') return;
    const now = a.ctx.currentTime, v = Math.abs(s[3]);
    const rpm = 0.22 + Math.min(1, ((v * 3.6) % 38) / 38 * 0.5 + v / 40) + s[20] * 0.25;
    a.o1.frequency.setTargetAtTime(38 + rpm * 62, now, 0.08);
    a.o2.frequency.setTargetAtTime(76 + rpm * 124, now, 0.08);
    // duck the cabin (engine, road noise, ticks) under Akari's voice so she is easy to hear
    a.duck = voiceSm > 0.03 ? 0.3 : Math.min(1, (a.duck ?? 1) + 0.02);
    a.master.gain.setTargetAtTime(a.vol * a.duck, now, voiceSm > 0.03 ? 0.05 : 0.25);
    a.eg.gain.setTargetAtTime(running ? 0.035 + s[20] * 0.05 : 0, now, 0.1);
    a.ng.gain.setTargetAtTime(running ? Math.min(0.16, v * 0.008) : 0, now, 0.15);
    const blinkOn = (s[9] | 0) !== 0 && (t * 1.5) % 1 < 0.5;
    if (blinkOn !== a.lastBlink) { a.lastBlink = blinkOn; if ((s[9] | 0) !== 0) blip(blinkOn ? 1900 : 1400, 0.03, 'square', 0.05); }
    if (s[25] > 0 && now > a.hornT) { a.hornT = now + 0.75; blip(415, 0.6, 'square', 0.12); blip(520, 0.6, 'square', 0.1); }
  }

  function setQuality(q, auto) {
    if (q === 'auto') { autoQuality = true; slowT = 0; return; }
    if (!['low', 'medium', 'high'].includes(q)) return;
    if (!auto) autoQuality = false; // an explicit choice is not overridden by the fps watchdog
    R.setQuality(q);
    wasm.set_traffic(trafficByQ[q]);
    wasm.set_peds?.(pedsByQ[q]);
    if (auto) emit({ type: 'quality', quality: q });
  }

  const onVis = () => { last = performance.now(); };
  document.addEventListener('visibilitychange', onVis);
  const ro = 'ResizeObserver' in window ? new ResizeObserver(() => { R.size = null; }) : null;
  ro && ro.observe(canvas);
  R.onLost = () => { if (!disposed) emit({ type: 'gpu_lost' }); };
  if (R.lost) queueMicrotask(R.onLost); // lost while loading: device.lost resolved before the handler existed

  // the tiles around the spawn point before the first frame; the rest streams in while driving
  if (tileIndex) {
    progress(0.97, 'map');
    for (let k = 0; k < 40; k++) {
      const p = updateTiles(sp.x, sp.z, Math.min(tileR, 900), 4);
      if (!p.length) break;
      await Promise.all(p);
    }
    refreshColliders();
  }
  progress(1, 'ready');
  last = performance.now();
  raf = requestAnimationFrame(frame);
  queueMicrotask(() => emit({ type: 'ready' }));

  const api = {
    pois, mapInfo,
    start() { running = true; last = performance.now(); audioInit(); audio.ctx && audio.ctx.resume().catch(() => {}); },
    pause() { running = false; audio.ctx && audio.ctx.suspend().catch(() => {}); },
    resume() { running = true; last = performance.now(); audio.ctx && audio.ctx.resume().catch(() => {}); },
    setVolume(v) { audio.vol = clamp(Number(v) || 0, 0, 1); if (audio.master) audio.master.gain.value = audio.vol * (audio.duck ?? 1); },
    dispose() { disposed = true; running = false; cancelAnimationFrame(raf); document.removeEventListener('visibilitychange', onVis); ro && ro.disconnect(); try { audio.ctx && audio.ctx.close(); } catch { /* ignore */ } try { R.device.destroy(); } catch { /* ignore */ } },
    resize() { R.size = null; },
    command(name, arg) {
      const code = Object.hasOwn(CMD, name) ? CMD[name] : 0;
      if (!code) return { ok: false, message: `unknown command: ${name}` };
      const pick = (list) => list.indexOf(String(arg).trim().toLowerCase());
      let a = 0;
      if (name === 'signal' || name === 'emote') {
        a = pick(name === 'signal' ? SIGNALS : EMOTES);
        if (a < 0) return { ok: false, message: `bad ${name}: ${arg}` };
      } else if (name === 'lights') a = arg === false || arg === 'off' || arg === 'false' || arg === 0 ? 0 : 1;
      else if (name === 'look_at') a = arg === 'player' ? 1 : 0;
      else if (name === 'navigate_to') {
        if (arg === null || arg === false || arg === 'off') a = 0;
        else { if (arg && arg !== true && !api.setDestination(arg)) return { ok: false, message: `unknown destination: ${arg}` }; a = 1; }
      } else if (typeof arg === 'number' && Number.isFinite(arg)) a = arg;
      else if (name === 'reverse') a = Number(arg) > 0 ? Number(arg) : 5;
      else if (name === 'set_speed') a = Number(arg) || 30;
      const r = wasm.command(code, a);
      return { ok: r === 0, message: CMD_FAIL[r] || 'failed' };
    },
    setOverride(o = {}) {
      if ('steer' in o) override.steer = o.steer === null || o.steer === undefined || Number.isNaN(o.steer) ? NaN : clamp(o.steer, -1, 1);
      if ('brake' in o) override.brake = clamp(o.brake || 0, 0, 1);
    },
    look(dx, dy) {
      lookIdle = 0;
      if (camMode === 'orbit' || camMode === 'chase') { orbitA -= dx * 0.005; return; }
      lookYaw = clamp(lookYaw - dx * 0.0035, -2.5, 1.7);
      lookPitch = clamp(lookPitch - dy * 0.003, -0.95, 0.75);
    },
    setCamera(m) { if (['passenger', 'chase', 'hood', 'orbit'].includes(m)) { camMode = m; chase = null; } },
    setTimeOfDay(h) { if (Number.isFinite(h)) timeOfDay = ((h % 24) + 24) % 24; },
    setQuality(q) { setQuality(q, false); },
    setDestination(id) {
      if (id === null || id === undefined) { destId = null; wasm.clear_dest(); return true; }
      const p = pois.find((x) => x.id === id);
      if (!p || !Number.isFinite(p.x) || !Number.isFinite(p.z)) return false;
      destId = id; wasm.set_dest(p.x, p.z);
      return true;
    },
    /** Put the player car back at the map spawn (or x/z/heading), parked, with no destination. */
    respawn(x, z, headingDeg) {
      const sp = mapInfo.spawn || { x: 0, z: 0, headingDeg: 0 };
      const ok = Number.isFinite(x) && Number.isFinite(z);
      destId = null; wasm.clear_dest();
      wasm.spawn(ok ? x : sp.x, ok ? z : sp.z, ok && Number.isFinite(headingDeg) ? headingDeg : sp.headingDeg);
      chase = null;
      return true;
    },
    setVoiceLevel(v) { voice = clamp(Number(v) || 0, 0, 1); },
    getState,
    /** Debug / testing hooks (not part of the public contract). */
    _debug: { R, wasm, step: (n = 1) => { for (let i = 0; i < n; i++) wasm.step(1 / 60); pumpEvents(); }, freeCam: (pos, target, fov) => { freeCam = { pos, target, fov }; camMode = 'free'; }, freeze: (v = true) => { frozen = v; }, tilesAt: async (x, z) => { for (let k = 0; k < 60; k++) { const p = updateTiles(x, z, tileR, 6); if (!p.length) break; await Promise.all(p); } refreshColliders(); return tiles.size; }, snapshot: async () => { draw(0.016, performance.now() / 1000); return (await R.capture(lastScene)).toDataURL('image/jpeg', 0.92); } },
  };
  return api;
}
