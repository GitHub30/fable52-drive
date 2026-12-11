// WGSL shaders for the Umeda renderer (forward PBR, cascaded shadows, analytic sky, HDR post).
export const MAX_JOINTS = 96;

const COMMON = /* wgsl */`
struct Frame {
  viewProj: mat4x4f,
  invViewProj: mat4x4f,
  shadowMat: array<mat4x4f, 2>,
  camPos: vec4f,      // w = time (s)
  sunDir: vec4f,      // w = night factor 0..1
  sunColor: vec4f,    // w = exposure
  skyZenith: vec4f,   // w = cloud cover
  skyHorizon: vec4f,  // w = fog density
  ground: vec4f,      // w = 1 when the camera is inside the cabin
  carPos: vec4f,      // w = headlights on
  carDir: vec4f,      // w = brake light
  misc: vec4f,        // x = shadow texel, y = lit-window probability, z = street-light glow, w = unused
  mirrorVP: array<mat4x4f, 3>, // view-projection of each mirror camera (left wing, right wing, rear-view)
  mirrorC: array<vec4f, 3>,    // main pass: mirror centres in world space, mirrorC[0].w = 1 when the images are valid
                               // mirror pass: mirrorC[1].w = 1 and mirrorC[2] = plane (n, d) clipping what lies behind the glass
  hair: vec4f,        // xyz = world displacement of hair tips (flex 1) from the engine's hair spring, w = unused
};
struct Mat {
  color: vec4f,
  params: vec4f,      // roughness, metallic, texture layer (-1 none), kind
  emissive: vec4f,    // rgb, strength
};
@group(0) @binding(0) var<uniform> F: Frame;
@group(0) @binding(1) var shadowTex: texture_depth_2d_array;
@group(0) @binding(2) var shadowSamp: sampler_comparison;
@group(0) @binding(3) var albedoTex: texture_2d_array<f32>;
@group(0) @binding(4) var albedoSamp: sampler;
@group(0) @binding(5) var mirrorTex: texture_2d_array<f32>;
@group(1) @binding(0) var<uniform> M: Mat;

fn hash21(p: vec2f) -> f32 {
  var q = fract(p * vec2f(123.34, 456.21));
  q += dot(q, q + 45.32);
  return fract(q.x * q.y);
}
fn vnoise(p: vec2f) -> f32 {
  let i = floor(p); let f = fract(p);
  let u = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash21(i), hash21(i + vec2f(1, 0)), u.x), mix(hash21(i + vec2f(0, 1)), hash21(i + vec2f(1, 1)), u.x), u.y);
}
fn fbm(p0: vec2f) -> f32 {
  var p = p0; var a = 0.5; var s = 0.0;
  for (var i = 0; i < 5; i++) { s += a * vnoise(p); p = p * 2.03 + vec2f(17.1, 9.2); a *= 0.5; }
  return s;
}
// Analytic sky radiance used for the sky dome, ambient light and reflections.
fn skyBase(d: vec3f) -> vec3f {
  let h = clamp(d.y, 0.0, 1.0);
  var c = mix(F.skyHorizon.rgb, F.skyZenith.rgb, 1.0 - exp(-h * 3.2));
  c = mix(c, F.ground.rgb, (1.0 - smoothstep(-0.12, 0.0, d.y)));
  let s = max(dot(d, F.sunDir.xyz), 0.0);
  c += F.sunColor.rgb * (pow(s, 6.0) * 0.035 + pow(s, 48.0) * 0.12) * (1.0 - F.sunDir.w);
  return c;
}
`;

export const MAIN_WGSL = COMMON + /* wgsl */`
struct Joints { m: array<mat4x4f, ${MAX_JOINTS}> };
@group(2) @binding(0) var<uniform> J: Joints;

struct VIn {
  @location(0) pos: vec3f, @location(1) nrm: vec3f, @location(2) uv: vec2f, @location(3) col: vec4f,
  @location(4) m0: vec4f, @location(5) m1: vec4f, @location(6) m2: vec4f, @location(7) m3: vec4f,
  @location(8) tint: vec4f,
};
struct VOut {
  @builtin(position) clip: vec4f,
  @location(0) wpos: vec3f, @location(1) nrm: vec3f, @location(2) uv: vec2f, @location(3) col: vec4f,
  @location(4) tint: vec4f, @location(5) lpos: vec3f,
};
// 1 in the 'hair' pipelines: vertex colour alpha is the strand stiffness (1 rigid, the default for every mesh; hair
// tips 0), so flex = 1 - alpha and the vertex moves by flex^2 x F.hair. The part along the strand normal (which
// points away from the head / body) may only move outward, at most 8 mm: swinging hair does not enter the body.
override HAIRFLEX: f32 = 0.0;
fn finish(v: VIn, lp: vec4f, ln: vec3f) -> VOut {
  let model = mat4x4f(v.m0, v.m1, v.m2, v.m3);
  var o: VOut;
  var wp = model * lp;
  o.nrm = (model * vec4f(ln, 0.0)).xyz;
  if (HAIRFLEX > 0.5) {
    let f = 1.0 - v.col.a;
    let n = normalize(o.nrm);
    var d = F.hair.xyz * (f * f);
    let dn = dot(d, n);
    d -= n * (dn - clamp(dn, 0.0, 0.008));
    wp = vec4f(wp.xyz + d, wp.w);
  }
  o.clip = F.viewProj * wp;
  o.wpos = wp.xyz;
  o.uv = v.uv; o.col = v.col; o.tint = v.tint; o.lpos = lp.xyz;
  return o;
}
@vertex fn vs(v: VIn) -> VOut { return finish(v, vec4f(v.pos, 1.0), v.nrm); }
@vertex fn vsSkin(v: VIn, @location(9) joints: vec4u, @location(10) weights: vec4f) -> VOut {
  let s = J.m[joints.x] * weights.x + J.m[joints.y] * weights.y + J.m[joints.z] * weights.z + J.m[joints.w] * weights.w;
  return finish(v, s * vec4f(v.pos, 1.0), (s * vec4f(v.nrm, 0.0)).xyz);
}

fn shadowPcf(p: vec4f, layer: i32, bias: f32) -> f32 {
  let uv = p.xy * vec2f(0.5, -0.5) + 0.5;
  let texel = F.misc.x;
  var s = 0.0;
  for (var y = -1; y <= 1; y++) {
    for (var x = -1; x <= 1; x++) {
      s += textureSampleCompareLevel(shadowTex, shadowSamp, uv + vec2f(f32(x), f32(y)) * texel * 1.2, layer, p.z - bias);
    }
  }
  return s / 9.0;
}
// The near cascade only holds the player's car (fine detail); the far cascade holds the whole world. Inside the
// near box both apply, or buildings / overpasses would cast no shadow in a square around the car.
fn shadowAt(wp: vec3f, n: vec3f, ndl: f32) -> f32 {
  var vis = 1.0;
  let pf = F.shadowMat[1] * vec4f(wp + n * (0.35 + 0.6 * (1.0 - ndl)), 1.0);
  let inFar = max(abs(pf.x), abs(pf.y)) <= 0.99 && pf.z >= 0.0 && pf.z <= 1.0;
  let pn = F.shadowMat[0] * vec4f(wp + n * 0.012, 1.0);
  let inNear = max(abs(pn.x), abs(pn.y)) <= 0.96 && pn.z >= 0.0 && pn.z <= 1.0;
  // textureSampleCompareLevel is allowed in non-uniform control flow, so only sample the cascades that apply
  if (inFar) { vis = shadowPcf(pf, 1, 0.0009); }
  if (inNear && vis > 0.001) { vis = min(vis, shadowPcf(pn, 0, 0.0012)); }
  return vis;
}
fn dGGX(nh: f32, a: f32) -> f32 { let a2 = a * a; let d = nh * nh * (a2 - 1.0) + 1.0; return a2 / (3.14159 * d * d + 1e-6); }
fn vSmith(nv: f32, nl: f32, a: f32) -> f32 { let k = a * 0.5 + 0.0001; return 0.25 / ((nv * (1.0 - k) + k) * (nl * (1.0 - k) + k)); }

struct FOut { @location(0) color: vec4f };
// 1 in the pipelines drawn with alpha-to-coverage (MSAA on): the 'hair' kind then turns its texture alpha into an
// anti-aliased coverage edge instead of a hard alpha test, so fine strand tips stay soft instead of stair-stepped
override A2C: f32 = 0.0;

@fragment fn fs(i: VOut, @builtin(front_facing) front: bool) -> FOut {
  let kind = i32(M.params.w + 0.5);
  let layer = i32(max(M.params.z, 0.0) + 0.5);
  let tex = textureSample(albedoTex, albedoSamp, i.uv, layer);
  let aw = fwidth(tex.a);   // (derivatives in uniform control flow, before any discard)
  let hasTex = step(-0.5, M.params.z);
  if (F.mirrorC[1].w > 0.5 && dot(F.mirrorC[2].xyz, i.wpos) + F.mirrorC[2].w < 0.0) { discard; }
  let t = mix(vec4f(1.0), tex, hasTex);
  var base = M.color.rgb * t.rgb;
  var alpha = M.color.a;
  var rough = M.params.x;
  var metal = M.params.y;
  var emissive = M.emissive.rgb * M.emissive.w;
  var N = normalize(i.nrm);
  if (!front) { N = -N; }
  let Vv = F.camPos.xyz - i.wpos;
  let dist = length(Vv);
  let V = Vv / max(dist, 1e-4);
  let night = F.sunDir.w;
  var ao = i.col.rgb;

  if (kind == 3) {
    if (i.tint.a > 1.5) { emissive = i.tint.rgb * t.rgb * (i.tint.a - 2.0); base = i.tint.rgb * t.rgb * 0.06 + 0.015; }
    else if (i.tint.a > 1.1) {
      // NPC lamps: the sim packs braking (bit 0) and the indicator (bits 1-2: 1 left, 2 right, 3 hazard) into
      // tint.a = 1.25 + 0.02 * state. Model space: +X = the vehicle's left, +Z = forward.
      let st = u32(round((i.tint.a - 1.25) * 50.0));
      let e = M.emissive.rgb;
      let amber = e.r > 0.05 && e.g > e.r * 0.2 && e.g < e.r * 0.75 && e.b < e.r * 0.15;
      let red = e.r > 0.05 && e.g < e.r * 0.15 && e.b < e.r * 0.15;
      if (amber) {
        let sig = (st >> 1u) & 3u;
        let side = (sig == 1u && i.lpos.x > 0.0) || (sig == 2u && i.lpos.x < 0.0) || sig == 3u;
        let blink = step(0.5, fract(F.camPos.w * 1.5));
        emissive = select(e * 0.04, e * 3.0 * blink, side);
      } else if (red && i.lpos.z < -1.2) {
        emissive = e * select(0.55, 2.6, (st & 1u) == 1u);
      }
    }
  }
  // per-instance colour: alpha 1 tints every material (trees ...); NPC cars send alpha 1.25 = tint only the paint (7)
  else if (kind == 7 || i.tint.a < 1.1) { base *= i.tint.rgb; }
  if (kind == 5 && A2C > 0.5) {
    // alpha-to-coverage: the 0.42 iso-line of the texture alpha, widened to ~1.3 px so the MSAA samples resolve it
    alpha = clamp((t.a * M.color.a - 0.42) / max(aw * 1.3, 1e-4) + 0.5, 0.0, 1.0);
    if (alpha < 0.01) { discard; }
  } else if (kind == 6 || kind == 5) { alpha = t.a * M.color.a; if (alpha < 0.42) { discard; } }
  var glass = 0.0;
  if (kind == 2) {
    // building facade: texture alpha marks glazing
    glass = (1.0 - smoothstep(0.25, 0.75, tex.a)) * hasTex;
    rough = mix(rough, 0.06, glass);
    metal = mix(metal, 0.0, glass);
    base = mix(base, base * 0.55, glass);
    let cell = floor(i.uv * 4.0);
    let r = hash21(cell + vec2f(3.7, 1.3));
    let lit = step(r, F.misc.y);
    let warm = mix(vec3f(1.0, 0.78, 0.48), vec3f(0.82, 0.9, 1.0), step(0.72, hash21(cell + 9.1)));
    emissive += warm * glass * lit * (0.35 + 1.4 * hash21(cell + 5.5)) * mix(0.25, 1.3, night);
  }
  base *= ao;

  let L = F.sunDir.xyz;
  let nl = max(dot(N, L), 0.0);
  let nv = max(dot(N, V), 1e-3);
  let H = normalize(L + V);
  let nh = max(dot(N, H), 0.0);
  let vh = max(dot(V, H), 0.0);
  var sh = 1.0;
  if (F.sunColor.a > 0.0) { sh = shadowAt(i.wpos, N, nl); }
  let aoL = dot(ao, vec3f(0.3333));

  var F0 = mix(vec3f(0.04), base, metal);
  if (kind == 2) { F0 = mix(F0, vec3f(0.07), glass); }
  let a = max(rough * rough, 0.003);
  let fres = F0 + (1.0 - F0) * pow(1.0 - vh, 5.0);
  let spec = fres * dGGX(nh, a) * vSmith(nv, nl, a);
  var diffuse = base * (1.0 - metal) / 3.14159;
  var wrap = nl;
  if (kind == 4) {       // skin: wrapped diffuse with a warm terminator
    wrap = max((dot(N, L) + 0.35) / 1.35, 0.0);
    diffuse = diffuse * mix(vec3f(1.0, 0.55, 0.45), vec3f(1.0), smoothstep(0.0, 0.5, wrap));
  }
  var col = (diffuse * wrap + spec * nl) * F.sunColor.rgb * sh * 3.14159;

  // ambient: sky hemisphere + street-level artificial glow at night
  let hemi = mix(F.ground.rgb, mix(F.skyHorizon.rgb, F.skyZenith.rgb, 0.5), N.y * 0.5 + 0.5);
  let street = vec3f(1.0, 0.8, 0.55) * F.misc.z * (1.0 - smoothstep(2.0, 40.0, i.wpos.y));
  col += base * (1.0 - metal) * (hemi + street) * mix(0.55, 1.0, aoL);

  // reflections of the analytic sky
  let R = reflect(-V, N);
  let fr = F0 + (max(vec3f(1.0 - rough), F0) - F0) * pow(1.0 - nv, 5.0);
  var env = skyBase(R);
  let inCabin = F.ground.w;
  var occ = aoL * aoL * mix(1.0, sh * 0.6 + 0.4, 0.5);
  col += env * fr * occ * (1.0 - rough * 0.85);
  if (kind == 7 && rough < 0.6) {       // clear coat (car paint; rough 'paint' is tinted cloth on pedestrians)
    let fc = 0.04 + 0.96 * pow(1.0 - nv, 5.0);
    col = col * (1.0 - fc * 0.5) + env * fc * occ + F.sunColor.rgb * sh * nl * dGGX(nh, 0.002) * 0.02;
  }
  if (kind == 8 && F.mirrorC[0].w > 0.5) {
    // mirror glass: the mirror camera sits at the eye reflected in the mirror plane, so projecting this fragment
    // with it gives the reflected view along the eye ray (see Renderer.render / engine mirrorCams)
    var k = 0;
    var best = 1e9;
    for (var m = 0; m < 3; m++) {
      let dm = distance(i.wpos, F.mirrorC[m].xyz);
      if (dm < best) { best = dm; k = m; }
    }
    let c = F.mirrorVP[k] * vec4f(i.wpos, 1.0);
    let uv = clamp(vec2f(c.x, -c.y) / max(c.w, 1e-4) * 0.5 + 0.5, vec2f(0.002), vec2f(0.998));
    let refl = textureSampleLevel(mirrorTex, albedoSamp, uv, k, 0.0).rgb;
    col = mix(col, refl * 0.82 + spec * nl * F.sunColor.rgb * sh * 0.2, step(0.0, c.w));
  }
  if (kind == 1) {       // transparent glass
    let fg = 0.04 + 0.96 * pow(1.0 - nv, 5.0);
    let refl = env * fg * mix(1.0, 0.25, inCabin);
    col = base * 0.02 + refl + spec * nl * F.sunColor.rgb * sh;
    alpha = clamp(mix(M.color.a, 1.0, fg) * mix(1.0, 0.55, inCabin), 0.03, 1.0);
  }

  // player headlights (single cone)
  if (F.carPos.w > 0.5) {
    let lp = F.carPos.xyz + vec3f(0.0, 0.7, 0.0) + F.carDir.xyz * 1.7;
    let tv = i.wpos - lp;
    let d = length(tv);
    let dir = tv / max(d, 1e-3);
    let cone = smoothstep(0.78, 0.97, dot(dir, normalize(F.carDir.xyz + vec3f(0.0, -0.07, 0.0))));
    col += base * vec3f(1.0, 0.95, 0.86) * 9.0 * cone * max(dot(N, -dir), 0.0) / (1.0 + 0.012 * d * d);
  }
  col += emissive;

  // aerial perspective
  let fog = 1.0 - exp(-dist * F.skyHorizon.w);
  let fogCol = skyBase(normalize(vec3f(-V.x, max(-V.y, 0.02) * 0.3, -V.z)));
  col = mix(col, fogCol, fog * (1.0 - inCabin * step(dist, 4.0)));
  var o: FOut;
  o.color = vec4f(col, alpha);
  return o;
}
`;

export const SHADOW_WGSL = /* wgsl */`
struct SU { viewProj: mat4x4f };
@group(0) @binding(0) var<uniform> S: SU;
struct Joints { m: array<mat4x4f, ${MAX_JOINTS}> };
@group(1) @binding(0) var<uniform> J: Joints;
struct VIn { @location(0) pos: vec3f, @location(4) m0: vec4f, @location(5) m1: vec4f, @location(6) m2: vec4f, @location(7) m3: vec4f };
@vertex fn vs(v: VIn) -> @builtin(position) vec4f {
  return S.viewProj * mat4x4f(v.m0, v.m1, v.m2, v.m3) * vec4f(v.pos, 1.0);
}
@vertex fn vsSkin(v: VIn, @location(9) joints: vec4u, @location(10) weights: vec4f) -> @builtin(position) vec4f {
  let s = J.m[joints.x] * weights.x + J.m[joints.y] * weights.y + J.m[joints.z] * weights.z + J.m[joints.w] * weights.w;
  return S.viewProj * mat4x4f(v.m0, v.m1, v.m2, v.m3) * s * vec4f(v.pos, 1.0);
}
`;

export const SKY_WGSL = COMMON + /* wgsl */`
struct VOut { @builtin(position) clip: vec4f, @location(0) ndc: vec2f };
@vertex fn vs(@builtin(vertex_index) vi: u32) -> VOut {
  var o: VOut;
  let p = vec2f(f32((vi << 1u) & 2u), f32(vi & 2u)) * 2.0 - 1.0;
  o.clip = vec4f(p, 0.0, 1.0);
  o.ndc = p;
  return o;
}
@fragment fn fs(i: VOut) -> @location(0) vec4f {
  let far = F.invViewProj * vec4f(i.ndc, 0.0001, 1.0);
  let d = normalize(far.xyz / far.w - F.camPos.xyz);
  var c = skyBase(d);
  let night = F.sunDir.w;
  let s = dot(d, F.sunDir.xyz);
  // sun / moon disc
  let disc = smoothstep(0.99975, 0.99992, s);
  c += F.sunColor.rgb * disc * mix(60.0, 6.0, night);
  // stars
  if (night > 0.2 && d.y > 0.0) {
    let sp = d.xz / (d.y + 0.35) * 220.0;
    let h = hash21(floor(sp));
    c += vec3f(0.9, 0.95, 1.0) * step(0.9975, h) * night * smoothstep(0.0, 0.3, d.y) * 0.5;
  }
  // clouds on a virtual plane
  if (d.y > 0.01) {
    let uv = d.xz / (d.y + 0.08) * 0.55 + vec2f(F.camPos.w * 0.004, F.camPos.w * 0.0015);
    let n = fbm(uv * 1.6);
    let n2 = fbm(uv * 4.3 + 3.1);
    let cover = F.skyZenith.w;
    let dens = smoothstep(1.0 - cover, 1.0 - cover + 0.32, n * 0.75 + n2 * 0.25) * smoothstep(0.0, 0.16, d.y);
    let lit = F.sunColor.rgb * (0.55 + 0.45 * pow(max(s, 0.0), 3.0)) + mix(F.skyHorizon.rgb, F.skyZenith.rgb, 0.4) * 0.9
            + vec3f(0.5, 0.36, 0.25) * night * 0.12;
    let shade = mix(1.0, 0.62, smoothstep(0.3, 1.0, dens) * (1.0 - n2));
    c = mix(c, lit * shade, dens * 0.92);
  }
  return vec4f(c, 1.0);
}
`;

export const POST_WGSL = /* wgsl */`
struct PU { p: vec4f };   // x = exposure, y = bloom strength, z = time, w = mode
@group(0) @binding(0) var<uniform> U: PU;
@group(0) @binding(1) var src: texture_2d<f32>;
@group(0) @binding(2) var samp: sampler;
@group(0) @binding(3) var bloom: texture_2d<f32>;
struct VOut { @builtin(position) clip: vec4f, @location(0) uv: vec2f };
@vertex fn vs(@builtin(vertex_index) vi: u32) -> VOut {
  var o: VOut;
  let p = vec2f(f32((vi << 1u) & 2u), f32(vi & 2u));
  o.clip = vec4f(p * 2.0 - 1.0, 0.0, 1.0);
  o.uv = vec2f(p.x, 1.0 - p.y);
  return o;
}
fn aces(x: vec3f) -> vec3f {
  let a = x * (x * 2.51 + 0.03);
  let b = x * (x * 2.43 + 0.59) + 0.14;
  return clamp(a / b, vec3f(0.0), vec3f(1.0));
}
// bright-pass + 4-tap downsample
@fragment fn fsDown(i: VOut) -> @location(0) vec4f {
  let ts = 1.0 / vec2f(textureDimensions(src));
  var c = vec3f(0.0);
  c += textureSampleLevel(src, samp, i.uv + ts * vec2f(-1.0, -1.0), 0.0).rgb;
  c += textureSampleLevel(src, samp, i.uv + ts * vec2f(1.0, -1.0), 0.0).rgb;
  c += textureSampleLevel(src, samp, i.uv + ts * vec2f(-1.0, 1.0), 0.0).rgb;
  c += textureSampleLevel(src, samp, i.uv + ts * vec2f(1.0, 1.0), 0.0).rgb;
  c *= 0.25;
  if (U.p.w > 0.5) {
    let l = max(c.r, max(c.g, c.b)) * U.p.x;
    c *= smoothstep(0.9, 2.2, l);
    c = min(c, vec3f(24.0));
  }
  return vec4f(c, 1.0);
}
@fragment fn fsPost(i: VOut) -> @location(0) vec4f {
  var c = textureSampleLevel(src, samp, i.uv, 0.0).rgb;
  c += textureSampleLevel(bloom, samp, i.uv, 0.0).rgb * U.p.y;
  c *= U.p.x;
  c = aces(c);
  // subtle filmic grade + vignette
  let q = i.uv - 0.5;
  c *= 1.0 - dot(q, q) * 0.32;
  c = pow(c, vec3f(1.0 / 2.2));
  let n = fract(sin(dot(i.clip.xy + U.p.z, vec2f(12.9898, 78.233))) * 43758.5453);
  c += (n - 0.5) / 255.0;
  return vec4f(c, 1.0);
}
// tent upsample-add used to accumulate the bloom pyramid
@fragment fn fsUp(i: VOut) -> @location(0) vec4f {
  let ts = 1.0 / vec2f(textureDimensions(src));
  var c = textureSampleLevel(src, samp, i.uv, 0.0).rgb * 4.0;
  c += textureSampleLevel(src, samp, i.uv + ts * vec2f(1.0, 0.0), 0.0).rgb * 2.0;
  c += textureSampleLevel(src, samp, i.uv - ts * vec2f(1.0, 0.0), 0.0).rgb * 2.0;
  c += textureSampleLevel(src, samp, i.uv + ts * vec2f(0.0, 1.0), 0.0).rgb * 2.0;
  c += textureSampleLevel(src, samp, i.uv - ts * vec2f(0.0, 1.0), 0.0).rgb * 2.0;
  c += textureSampleLevel(src, samp, i.uv + ts, 0.0).rgb + textureSampleLevel(src, samp, i.uv - ts, 0.0).rgb;
  c += textureSampleLevel(src, samp, i.uv + ts * vec2f(1.0, -1.0), 0.0).rgb + textureSampleLevel(src, samp, i.uv + ts * vec2f(-1.0, 1.0), 0.0).rgb;
  return vec4f(c / 16.0, 1.0);
}
`;

export const MIP_WGSL = /* wgsl */`
@group(0) @binding(0) var src: texture_2d<f32>;
@group(0) @binding(1) var samp: sampler;
struct VOut { @builtin(position) clip: vec4f, @location(0) uv: vec2f };
@vertex fn vs(@builtin(vertex_index) vi: u32) -> VOut {
  var o: VOut;
  let p = vec2f(f32((vi << 1u) & 2u), f32(vi & 2u));
  o.clip = vec4f(p * 2.0 - 1.0, 0.0, 1.0);
  o.uv = vec2f(p.x, 1.0 - p.y);
  return o;
}
@fragment fn fs(i: VOut) -> @location(0) vec4f { return textureSampleLevel(src, samp, i.uv, 0.0); }
`;
