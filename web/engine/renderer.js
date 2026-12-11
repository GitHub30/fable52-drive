// Raw WebGPU renderer — no third-party libraries.
import { MAIN_WGSL, SHADOW_WGSL, SKY_WGSL, POST_WGSL, MIP_WGSL, MAX_JOINTS } from './shaders.js';
import { m4, v3, frustumPlanes, aabbVisible } from './math.js';

export const KINDS = { opaque: 0, glass: 1, window: 2, emissive: 3, skin: 4, hair: 5, cutout: 6, paint: 7, mirror: 8 };
const FRAME_FLOATS = 164; // see struct Frame in shaders.js
export const MIRRORS = 3; // left wing, right wing, rear-view
const INST_STRIDE = 80; // bytes: mat4 + tint
export const INST_FLOATS = 20;
const HDR = 'rgba16float';
const DEPTH = 'depth32float';

export class Renderer {
  static async create(canvas, quality) {
    if (!navigator.gpu) throw Object.assign(new Error('WebGPU is not available'), { code: 'NO_WEBGPU' });
    let adapter = await navigator.gpu.requestAdapter({ powerPreference: 'high-performance' });
    if (!adapter) adapter = await navigator.gpu.requestAdapter();
    if (!adapter) throw Object.assign(new Error('No WebGPU adapter'), { code: 'NO_WEBGPU' });
    const device = await adapter.requestDevice();
    const ctx = canvas.getContext('webgpu');
    if (!ctx) throw Object.assign(new Error('No WebGPU canvas context'), { code: 'NO_WEBGPU' });
    const r = new Renderer();
    r.canvas = canvas; r.device = device; r.ctx = ctx; r.adapter = adapter;
    r.format = navigator.gpu.getPreferredCanvasFormat();
    ctx.configure({ device, format: r.format, alphaMode: 'opaque' });
    r.lost = false;
    let nerr = 0;
    device.addEventListener('uncapturederror', (e) => { if (nerr++ < 6) console.error('[gpu]', e.error && e.error.message); });
    device.lost.then((info) => { r.lost = true; r.onLost && r.onLost(info); });
    r.init(quality);
    return r;
  }

  init(quality) {
    const d = this.device;
    this.meshes = new Map();
    this.materials = [];
    this.matData = new Float32Array(0);
    this.objects = [];
    this.texLayers = new Map();
    this.instCap = 4096;
    this.inst = new Float32Array(this.instCap * INST_FLOATS);
    this.instBuf = d.createBuffer({ size: this.instCap * INST_STRIDE, usage: GPUBufferUsage.VERTEX | GPUBufferUsage.COPY_DST });
    this.frameData = new Float32Array(FRAME_FLOATS);
    this.frameBuf = d.createBuffer({ size: FRAME_FLOATS * 4, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
    // one frame uniform per mirror camera: a queue write between passes of one encoder would not take effect in between
    this.mirrorBufs = Array.from({ length: MIRRORS }, () => d.createBuffer({ size: FRAME_FLOATS * 4, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST }));
    this.mirrorData = Array.from({ length: MIRRORS }, () => new Float32Array(FRAME_FLOATS));
    this.mirrorFrame = 0;
    this.noMirror = d.createTexture({ size: [1, 1, 1], format: HDR, usage: GPUTextureUsage.TEXTURE_BINDING });
    this.shadowUBufs = [0, 1].map(() => d.createBuffer({ size: 64, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST }));
    this.jointBuf = d.createBuffer({ size: MAX_JOINTS * 64, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
    this.jointData = new Float32Array(MAX_JOINTS * 16);
    for (let i = 0; i < MAX_JOINTS; i++) this.jointData.set(m4.ident(), i * 16);
    d.queue.writeBuffer(this.jointBuf, 0, this.jointData);
    this.postBuf = d.createBuffer({ size: 16, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
    this.postBuf2 = d.createBuffer({ size: 16, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
    this.postBuf3 = d.createBuffer({ size: 16, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
    d.queue.writeBuffer(this.postBuf2, 0, new Float32Array([1, 0, 0, 1]));
    d.queue.writeBuffer(this.postBuf3, 0, new Float32Array([1, 0, 0, 0]));
    this.linear = d.createSampler({ magFilter: 'linear', minFilter: 'linear', mipmapFilter: 'linear', addressModeU: 'clamp-to-edge', addressModeV: 'clamp-to-edge' });
    this.setQuality(quality);
  }

  setQuality(q) {
    const table = {
      low: { msaa: 1, shadow: 1024, scale: 0.7, dprCap: 1, aniso: 2, tex: 512, bloom: false, mirror: null },
      medium: { msaa: 4, shadow: 2048, scale: 1, dprCap: 1.25, aniso: 8, tex: 1024, bloom: true, mirror: [256, 128], mirrorEvery: 2 },
      high: { msaa: 4, shadow: 4096, scale: 1, dprCap: 2, aniso: 16, tex: 1024, bloom: true, mirror: [448, 224], mirrorEvery: 1 },
    };
    const prev = this.q;
    this.q = table[q] || table.medium;
    this.qualityName = table[q] ? q : 'medium';
    if (prev && (prev.msaa !== this.q.msaa || prev.shadow !== this.q.shadow)) { this.buildPipelines(); this.buildShadowTargets(); }
    if (prev && String(prev.mirror) !== String(this.q.mirror)) this.buildMirrorTargets();
    if (prev) this.buildFrameBG();
    this.size = null;
  }

  // ------------------------------------------------------------------ textures
  async loadTextures(names, base, onProgress) {
    const d = this.device;
    const size = this.q.tex;
    const layers = Math.max(1, names.length);
    const mips = Math.floor(Math.log2(size)) + 1;
    this.texArray = d.createTexture({
      size: [size, size, layers], format: 'rgba8unorm-srgb', mipLevelCount: mips,
      usage: GPUTextureUsage.TEXTURE_BINDING | GPUTextureUsage.COPY_DST | GPUTextureUsage.RENDER_ATTACHMENT,
    });
    let done = 0;
    const loadOne = async (name, layer) => {
      try {
        const res = await fetch(`${base}tex/${name}.webp`);
        if (!res.ok) throw new Error(res.status);
        const bmp = await createImageBitmap(await res.blob(), {
          colorSpaceConversion: 'none', premultiplyAlpha: 'none', resizeWidth: size, resizeHeight: size, resizeQuality: 'high',
        });
        d.queue.copyExternalImageToTexture({ source: bmp }, { texture: this.texArray, origin: [0, 0, layer] }, [size, size]);
        bmp.close();
        this.texLayers.set(name, layer);
      } catch (e) {
        console.warn('[engine] texture missing:', name);
      }
      onProgress && onProgress(++done / names.length);
    };
    // limited concurrency keeps memory in check on phones
    const queue = names.map((n, i) => [n, i]);
    await Promise.all([0, 1, 2, 3].map(async () => { while (queue.length) { const [n, i] = queue.shift(); await loadOne(n, i); } }));
    this.genMips(this.texArray, layers, mips);
    this.albedoSamp = d.createSampler({
      magFilter: 'linear', minFilter: 'linear', mipmapFilter: 'linear', addressModeU: 'repeat', addressModeV: 'repeat', maxAnisotropy: this.q.aniso,
    });
    this.buildFrameBG();
  }

  genMips(tex, layers, mips) {
    const d = this.device;
    const mod = d.createShaderModule({ code: MIP_WGSL });
    const pipe = d.createRenderPipeline({
      layout: 'auto', vertex: { module: mod, entryPoint: 'vs' },
      fragment: { module: mod, entryPoint: 'fs', targets: [{ format: 'rgba8unorm-srgb' }] },
    });
    const enc = d.createCommandEncoder();
    for (let l = 0; l < layers; l++) {
      for (let m = 1; m < mips; m++) {
        const src = tex.createView({ dimension: '2d', baseArrayLayer: l, arrayLayerCount: 1, baseMipLevel: m - 1, mipLevelCount: 1 });
        const dst = tex.createView({ dimension: '2d', baseArrayLayer: l, arrayLayerCount: 1, baseMipLevel: m, mipLevelCount: 1 });
        const bg = d.createBindGroup({ layout: pipe.getBindGroupLayout(0), entries: [{ binding: 0, resource: src }, { binding: 1, resource: this.linear }] });
        const p = enc.beginRenderPass({ colorAttachments: [{ view: dst, loadOp: 'clear', storeOp: 'store' }] });
        p.setPipeline(pipe); p.setBindGroup(0, bg); p.draw(3); p.end();
      }
    }
    d.queue.submit([enc.finish()]);
  }

  // ------------------------------------------------------------------ meshes & materials
  /** Parses a UMSH buffer + sidecar JSON and uploads it. Returns the mesh record. */
  /** Registers a sidecar's materials once (streamed map tiles share them); returns the base material id. */
  addMaterials(json) {
    const matBase = this.materials.length;
    for (const m of (json.materials?.length ? json.materials : [{ name: 'default' }])) this.addMaterial(m);
    return matBase;
  }
  /** Frees a mesh's GPU buffers (streamed tiles going out of range). */
  removeMesh(mesh) {
    if (!mesh) return;
    mesh.vb?.destroy(); mesh.sb?.destroy(); mesh.ib?.destroy();
    if (this.meshes.get(mesh.name) === mesh) this.meshes.delete(mesh.name);
  }
  /** matBase: reuse materials registered with addMaterials (no new material ids: safe after buildMaterials). */
  addMesh(name, buf, json, matBase) {
    const d = this.device;
    const dv = new DataView(buf);
    if (dv.getUint32(0, true) !== 0x48534d55) throw new Error(`bad UMSH: ${name}`);
    const flags = dv.getUint32(8, true), vc = dv.getUint32(12, true), ic = dv.getUint32(16, true), sc = dv.getUint32(20, true);
    let o = 24;
    const shared = matBase !== undefined;
    if (!shared) matBase = this.addMaterials(json);
    const nMat = shared ? (json.materials?.length || 1) : this.materials.length - matBase;
    const subs = [];
    for (let i = 0; i < sc; i++) {
      const mi = dv.getUint32(o + 8, true);
      subs.push({
        start: dv.getUint32(o, true), count: dv.getUint32(o + 4, true),
        mat: matBase + Math.min(mi, nMat - 1),
        min: [dv.getFloat32(o + 12, true), dv.getFloat32(o + 16, true), dv.getFloat32(o + 20, true)],
        max: [dv.getFloat32(o + 24, true), dv.getFloat32(o + 28, true), dv.getFloat32(o + 32, true)],
      });
      o += 36;
    }
    const mk = (bytes, usage) => {
      const b = d.createBuffer({ size: Math.max(4, (bytes.byteLength + 3) & ~3), usage: usage | GPUBufferUsage.COPY_DST, mappedAtCreation: true });
      new Uint8Array(b.getMappedRange()).set(bytes);
      b.unmap();
      return b;
    };
    const vb = mk(new Uint8Array(buf, o, vc * 36), GPUBufferUsage.VERTEX);
    o += vc * 36;
    let sb = null;
    const skinned = (flags & 1) !== 0;
    if (skinned) { sb = mk(new Uint8Array(buf, o, vc * 8), GPUBufferUsage.VERTEX); o += vc * 8; }
    const ib = mk(new Uint8Array(buf, o, ic * 4), GPUBufferUsage.INDEX);
    const mn = [1e9, 1e9, 1e9], mx = [-1e9, -1e9, -1e9];
    for (const s of subs) for (let k = 0; k < 3; k++) { mn[k] = Math.min(mn[k], s.min[k]); mx[k] = Math.max(mx[k], s.max[k]); }
    const mesh = { name, vb, sb, ib, subs, skinned, json, matBase, min: mn, max: mx, tris: ic / 3 };
    this.meshes.set(name, mesh);
    return mesh;
  }

  addMaterial(m) {
    const id = this.materials.length;
    this.materials.push({
      name: m.name || `mat${id}`, kind: KINDS[m.kind] ?? 0, color: m.color || [1, 1, 1, 1], texture: m.texture || null,
      roughness: m.roughness ?? 0.6, metallic: m.metallic ?? 0, emissive: m.emissive || [0, 0, 0], strength: 1,
    });
    return id;
  }
  textureNames() { return [...new Set(this.materials.map((m) => m.texture).filter(Boolean))]; }

  /** (Re)builds the material uniform buffer; call after all meshes/textures are loaded. */
  buildMaterials() {
    const d = this.device;
    const align = Math.max(256, d.limits.minUniformBufferOffsetAlignment);
    this.matAlign = align;
    const n = Math.max(1, this.materials.length);
    this.matData = new Float32Array((n * align) / 4);
    this.matBuf = d.createBuffer({ size: n * align, usage: GPUBufferUsage.UNIFORM | GPUBufferUsage.COPY_DST });
    this.materials.forEach((m, i) => this.writeMaterial(i));
    d.queue.writeBuffer(this.matBuf, 0, this.matData);
    this.buildPipelines();
    this.matBG = d.createBindGroup({ layout: this.matLayout, entries: [{ binding: 0, resource: { buffer: this.matBuf, size: 48 } }] });
    this.jointBG = d.createBindGroup({ layout: this.jointLayout, entries: [{ binding: 0, resource: { buffer: this.jointBuf } }] });
    this.buildShadowTargets();
    this.buildMirrorTargets();
    this.buildFrameBG();
  }
  writeMaterial(i) {
    const m = this.materials[i];
    const o = (i * this.matAlign) / 4;
    const layer = m.texture && this.texLayers.has(m.texture) ? this.texLayers.get(m.texture) : -1;
    this.matData.set([m.color[0], m.color[1], m.color[2], m.color[3] ?? 1, m.roughness, m.metallic, layer, m.kind,
      m.emissive[0], m.emissive[1], m.emissive[2], m.strength], o);
  }
  /** Runtime tweak (lights on/off etc.). */
  setMaterial(i, patch) {
    const m = this.materials[i];
    if (!m) return;
    Object.assign(m, patch);
    this.writeMaterial(i);
    this.device.queue.writeBuffer(this.matBuf, i * this.matAlign, this.matData, (i * this.matAlign) / 4, 12);
  }
  findMaterials(mesh, pred) {
    const out = [];
    const n = (mesh.json.materials || []).length;
    for (let i = 0; i < n; i++) if (pred(this.materials[mesh.matBase + i].name)) out.push(mesh.matBase + i);
    return out;
  }

  // ------------------------------------------------------------------ pipelines
  buildPipelines() {
    const d = this.device;
    const main = d.createShaderModule({ code: MAIN_WGSL });
    const shadow = d.createShaderModule({ code: SHADOW_WGSL });
    const sky = d.createShaderModule({ code: SKY_WGSL });
    const post = d.createShaderModule({ code: POST_WGSL });
    const V = GPUShaderStage.VERTEX, Fg = GPUShaderStage.FRAGMENT;
    this.frameLayout = d.createBindGroupLayout({
      entries: [
        { binding: 0, visibility: V | Fg, buffer: { type: 'uniform' } },
        { binding: 1, visibility: Fg, texture: { sampleType: 'depth', viewDimension: '2d-array' } },
        { binding: 2, visibility: Fg, sampler: { type: 'comparison' } },
        { binding: 3, visibility: Fg, texture: { sampleType: 'float', viewDimension: '2d-array' } },
        { binding: 4, visibility: Fg, sampler: { type: 'filtering' } },
        { binding: 5, visibility: Fg, texture: { sampleType: 'float', viewDimension: '2d-array' } },
      ],
    });
    this.matLayout = d.createBindGroupLayout({ entries: [{ binding: 0, visibility: Fg, buffer: { type: 'uniform', hasDynamicOffset: true, minBindingSize: 48 } }] });
    this.jointLayout = d.createBindGroupLayout({ entries: [{ binding: 0, visibility: V, buffer: { type: 'uniform' } }] });
    this.shadowLayout = d.createBindGroupLayout({ entries: [{ binding: 0, visibility: V, buffer: { type: 'uniform' } }] });
    const meshBuf = {
      arrayStride: 36, attributes: [
        { shaderLocation: 0, offset: 0, format: 'float32x3' }, { shaderLocation: 1, offset: 12, format: 'float32x3' },
        { shaderLocation: 2, offset: 24, format: 'float32x2' }, { shaderLocation: 3, offset: 32, format: 'unorm8x4' }],
    };
    const instBuf = {
      arrayStride: INST_STRIDE, stepMode: 'instance', attributes: [
        { shaderLocation: 4, offset: 0, format: 'float32x4' }, { shaderLocation: 5, offset: 16, format: 'float32x4' },
        { shaderLocation: 6, offset: 32, format: 'float32x4' }, { shaderLocation: 7, offset: 48, format: 'float32x4' },
        { shaderLocation: 8, offset: 64, format: 'float32x4' }],
    };
    const skinBuf = { arrayStride: 8, attributes: [{ shaderLocation: 9, offset: 0, format: 'uint8x4' }, { shaderLocation: 10, offset: 4, format: 'unorm8x4' }] };
    const posOnly = { arrayStride: 36, attributes: [{ shaderLocation: 0, offset: 0, format: 'float32x3' }] };
    const instPos = { arrayStride: INST_STRIDE, stepMode: 'instance', attributes: instBuf.attributes.slice(0, 4) };
    const msaa = this.q.msaa;
    const layoutMain = d.createPipelineLayout({ bindGroupLayouts: [this.frameLayout, this.matLayout, this.jointLayout] });
    const mk = (entry, buffers, cull, blend, a2c = false, hair = false) => d.createRenderPipeline({
      layout: layoutMain,
      vertex: hair ? { module: main, entryPoint: entry, buffers, constants: { HAIRFLEX: 1 } } : { module: main, entryPoint: entry, buffers },
      fragment: {
        module: main, entryPoint: 'fs', constants: { A2C: a2c ? 1 : 0 },
        targets: [{
          format: HDR,
          blend: blend ? { color: { srcFactor: 'src-alpha', dstFactor: 'one-minus-src-alpha' }, alpha: { srcFactor: 'one', dstFactor: 'one-minus-src-alpha' } } : undefined,
        }],
      },
      primitive: { topology: 'triangle-list', cullMode: cull, frontFace: 'ccw' },
      depthStencil: { format: DEPTH, depthWriteEnabled: !blend, depthCompare: 'greater' },
      multisample: { count: msaa, alphaToCoverageEnabled: a2c },
    });
    this.pipes = {
      opaque: mk('vs', [meshBuf, instBuf], 'back', false),
      twoSided: mk('vs', [meshBuf, instBuf], 'none', false),
      glass: mk('vs', [meshBuf, instBuf], 'none', true),
      skinned: mk('vsSkin', [meshBuf, instBuf, skinBuf], 'none', false),
    };
    // 'hair' (kind 5): two-sided, alpha-to-coverage with MSAA (soft, anti-aliased strand tips; see shaders.js A2C),
    // alpha test without; vertices sway with scene.hair (shaders.js HAIRFLEX)
    this.pipes.hair = mk('vs', [meshBuf, instBuf], 'none', false, msaa > 1, true);
    this.pipes.hairSkinned = mk('vsSkin', [meshBuf, instBuf, skinBuf], 'none', false, msaa > 1, true);
    const layoutShadow = d.createPipelineLayout({ bindGroupLayouts: [this.shadowLayout, this.jointLayout] });
    const mkS = (entry, buffers) => d.createRenderPipeline({
      layout: layoutShadow,
      vertex: { module: shadow, entryPoint: entry, buffers },
      primitive: { topology: 'triangle-list', cullMode: 'none' },
      depthStencil: { format: DEPTH, depthWriteEnabled: true, depthCompare: 'less', depthBias: 2, depthBiasSlopeScale: 2.5 },
    });
    this.pipes.shadow = mkS('vs', [posOnly, instPos]);
    this.pipes.shadowSkin = mkS('vsSkin', [posOnly, instPos, skinBuf]);
    this.pipes.sky = d.createRenderPipeline({
      layout: d.createPipelineLayout({ bindGroupLayouts: [this.frameLayout, this.matLayout] }),
      vertex: { module: sky, entryPoint: 'vs' },
      fragment: { module: sky, entryPoint: 'fs', targets: [{ format: HDR }] },
      depthStencil: { format: DEPTH, depthWriteEnabled: false, depthCompare: 'always' },
      multisample: { count: msaa },
    });
    this.postLayout = d.createBindGroupLayout({
      entries: [
        { binding: 0, visibility: Fg, buffer: { type: 'uniform' } },
        { binding: 1, visibility: Fg, texture: { sampleType: 'float' } },
        { binding: 2, visibility: Fg, sampler: { type: 'filtering' } },
        { binding: 3, visibility: Fg, texture: { sampleType: 'float' } },
      ],
    });
    const pl = d.createPipelineLayout({ bindGroupLayouts: [this.postLayout] });
    const mkP = (entry, format, blend) => d.createRenderPipeline({
      layout: pl, vertex: { module: post, entryPoint: 'vs' },
      fragment: { module: post, entryPoint: entry, targets: [{ format, blend }] },
    });
    this.pipes.post = mkP('fsPost', this.format);
    this.pipes.down = mkP('fsDown', HDR);
    this.pipes.up = mkP('fsUp', HDR, { color: { srcFactor: 'one', dstFactor: 'one' }, alpha: { srcFactor: 'one', dstFactor: 'one' } });
    this.size = null;
  }

  buildShadowTargets() {
    const d = this.device;
    const s = this.q.shadow;
    this.shadowTex?.destroy();
    this.shadowTex = d.createTexture({ size: [s, s, 2], format: DEPTH, usage: GPUTextureUsage.RENDER_ATTACHMENT | GPUTextureUsage.TEXTURE_BINDING });
    this.shadowViews = [0, 1].map((l) => this.shadowTex.createView({ dimension: '2d', baseArrayLayer: l, arrayLayerCount: 1 }));
    this.shadowSamp = d.createSampler({ compare: 'less', magFilter: 'linear', minFilter: 'linear' });
    this.shadowBGs = this.shadowUBufs.map((b) => d.createBindGroup({ layout: this.shadowLayout, entries: [{ binding: 0, resource: { buffer: b } }] }));
  }

  /** Render targets for the mirror cameras: one HDR array layer per mirror, sampled by the mirror material. */
  buildMirrorTargets() {
    const d = this.device;
    for (const t of this.mirrorTargets || []) t.destroy();
    this.mirrorTargets = []; this.mirrorTex = null;
    const res = this.q.mirror;
    if (!res) return;
    const RT = GPUTextureUsage.RENDER_ATTACHMENT, msaa = this.q.msaa;
    this.mirrorTex = d.createTexture({ size: [res[0], res[1], MIRRORS], format: HDR, usage: RT | GPUTextureUsage.TEXTURE_BINDING | GPUTextureUsage.COPY_SRC });
    const depth = d.createTexture({ size: res, format: DEPTH, sampleCount: msaa, usage: RT });
    const ms = msaa > 1 ? d.createTexture({ size: res, format: HDR, sampleCount: msaa, usage: RT }) : null;
    this.mirrorTargets = [this.mirrorTex, depth, ...(ms ? [ms] : [])];
    this.mirrorViews = Array.from({ length: MIRRORS }, (_, l) => this.mirrorTex.createView({ dimension: '2d', baseArrayLayer: l, arrayLayerCount: 1 }));
    this.mirrorDepthView = depth.createView(); this.mirrorMsView = ms ? ms.createView() : null;
    this.mirrorValid = new Array(MIRRORS).fill(false);
    this.mirrorVP = new Array(MIRRORS).fill(null);
  }

  buildFrameBG() {
    if (!this.frameLayout || !this.shadowTex || !this.texArray) return;
    const bg = (buf, mirror) => this.device.createBindGroup({
      layout: this.frameLayout, entries: [
        { binding: 0, resource: { buffer: buf } },
        { binding: 1, resource: this.shadowTex.createView({ dimension: '2d-array' }) },
        { binding: 2, resource: this.shadowSamp },
        { binding: 3, resource: this.texArray.createView({ dimension: '2d-array' }) },
        { binding: 4, resource: this.albedoSamp },
        { binding: 5, resource: mirror.createView({ dimension: '2d-array' }) },
      ],
    });
    this.frameBG = bg(this.frameBuf, this.mirrorTex || this.noMirror);
    // mirror passes must not sample the texture they render into
    this.mirrorBGs = this.mirrorBufs.map((b) => bg(b, this.noMirror));
  }

  resize() {
    const c = this.canvas;
    const dpr = Math.min(window.devicePixelRatio || 1, this.q.dprCap) * this.q.scale;
    const w = Math.max(16, Math.min(Math.round(c.clientWidth * dpr), 3840));
    const h = Math.max(16, Math.min(Math.round(c.clientHeight * dpr), 2160));
    if (this.size && this.size[0] === w && this.size[1] === h) return;
    this.size = [w, h];
    c.width = w; c.height = h;
    const d = this.device;
    const RT = GPUTextureUsage.RENDER_ATTACHMENT, TB = GPUTextureUsage.TEXTURE_BINDING;
    for (const t of this.targets || []) t.destroy();
    const msaa = this.q.msaa;
    const hdr = d.createTexture({ size: [w, h], format: HDR, usage: RT | TB });
    const depth = d.createTexture({ size: [w, h], format: DEPTH, sampleCount: msaa, usage: RT });
    const ms = msaa > 1 ? d.createTexture({ size: [w, h], format: HDR, sampleCount: msaa, usage: RT }) : null;
    const b = [4, 8, 16].map((k) => d.createTexture({ size: [Math.max(1, w >> Math.log2(k)), Math.max(1, h >> Math.log2(k))], format: HDR, usage: RT | TB }));
    this.targets = [hdr, depth, ...b, ...(ms ? [ms] : [])];
    this.hdrView = hdr.createView(); this.depthView = depth.createView(); this.msView = ms ? ms.createView() : null;
    this.bloomViews = b.map((t) => t.createView());
    const bg = (buf, src, bloom) => d.createBindGroup({
      layout: this.postLayout, entries: [
        { binding: 0, resource: { buffer: buf } }, { binding: 1, resource: src }, { binding: 2, resource: this.linear }, { binding: 3, resource: bloom }],
    });
    this.bgDown = [bg(this.postBuf2, this.hdrView, this.bloomViews[2]), bg(this.postBuf3, this.bloomViews[0], this.bloomViews[2]), bg(this.postBuf3, this.bloomViews[1], this.bloomViews[0])];
    this.bgUp = [bg(this.postBuf3, this.bloomViews[2], this.bloomViews[0]), bg(this.postBuf3, this.bloomViews[1], this.bloomViews[2])];
    this.bgPost = bg(this.postBuf, this.hdrView, this.bloomViews[0]);
  }

  /** Debug/screenshot helper: renders `scene` into an offscreen texture and returns a PNG-ready 2D canvas. */
  async capture(scene) {
    this.resize();
    const d = this.device, [w, h] = this.size;
    const tex = d.createTexture({ size: [w, h], format: this.format, usage: GPUTextureUsage.RENDER_ATTACHMENT | GPUTextureUsage.COPY_SRC });
    this.render({ ...scene, captureView: tex.createView() });
    const bpr = Math.ceil((w * 4) / 256) * 256;
    const buf = d.createBuffer({ size: bpr * h, usage: GPUBufferUsage.COPY_DST | GPUBufferUsage.MAP_READ });
    const enc = d.createCommandEncoder();
    enc.copyTextureToBuffer({ texture: tex }, { buffer: buf, bytesPerRow: bpr }, [w, h]);
    d.queue.submit([enc.finish()]);
    await buf.mapAsync(GPUMapMode.READ);
    const src = new Uint8Array(buf.getMappedRange());
    const cv = document.createElement('canvas');
    cv.width = w; cv.height = h;
    const c2 = cv.getContext('2d'), img = c2.createImageData(w, h), bgra = this.format.startsWith('bgra');
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) {
      const i = y * bpr + x * 4, o = (y * w + x) * 4;
      img.data[o] = src[i + (bgra ? 2 : 0)]; img.data[o + 1] = src[i + 1]; img.data[o + 2] = src[i + (bgra ? 0 : 2)]; img.data[o + 3] = 255;
    }
    c2.putImageData(img, 0, 0);
    buf.unmap(); buf.destroy(); tex.destroy();
    return cv;
  }

  ensureInstances(n) {
    if (n <= this.instCap) return;
    while (this.instCap < n) this.instCap *= 2;
    const old = this.inst;
    this.inst = new Float32Array(this.instCap * INST_FLOATS);
    this.inst.set(old);
    this.instBuf.destroy();
    this.instBuf = this.device.createBuffer({ size: this.instCap * INST_STRIDE, usage: GPUBufferUsage.VERTEX | GPUBufferUsage.COPY_DST });
    this.instDirtyAll = true;
  }
  uploadInstances(start, count) {
    if (count <= 0) return;
    this.device.queue.writeBuffer(this.instBuf, start * INST_STRIDE, this.inst, start * INST_FLOATS, count * INST_FLOATS);
  }

  // ------------------------------------------------------------------ frame
  /**
   * scene: { view, proj, camPos, time, sunDir, sunColor, night, zenith, horizon, ground, fog, cloud, exposure, inCabin,
   *          carPos, carDir, headlights, litWindows, streetGlow, shadowCenterNear, shadowRadiusNear, shadowCenterFar, shadowRadiusFar,
   *          objects: [{ mesh, first, count, world:boolean, shadow:0|1|2|3 (bit0 near, bit1 far), maxDist }] }
   */
  render(scene) {
    if (this.lost || !this.frameBG) return;
    this.resize();
    const d = this.device;
    const [w, h] = this.size;
    const vp = m4.mul(scene.proj, scene.view);
    const ivp = m4.inv(vp);
    const planes = frustumPlanes(vp);
    const shadowsOn = scene.sunColor[0] + scene.sunColor[1] + scene.sunColor[2] > 0.02;
    // shadow cascades: light-space ortho boxes around a centre, texel-snapped
    const sm = [];
    const cfg = [[scene.shadowCenterNear, scene.shadowRadiusNear, 30], [scene.shadowCenterFar, scene.shadowRadiusFar, 700]];
    for (const [c, rad, depth] of cfg) {
      const up = Math.abs(scene.sunDir[1]) > 0.98 ? [1, 0, 0] : [0, 1, 0];
      const lv = m4.lookAt([0, 0, 0], v3.mul(scene.sunDir, -1), up);
      const lc = m4.point(lv, c);
      const texel = (rad * 2) / this.q.shadow;
      lc[0] = Math.round(lc[0] / texel) * texel; lc[1] = Math.round(lc[1] / texel) * texel;
      const lp = m4.ortho(lc[0] - rad, lc[0] + rad, lc[1] - rad, lc[1] + rad, -lc[2] - depth, -lc[2] + depth);
      sm.push(m4.mul(lp, lv));
    }
    const f = this.frameData;
    f.set(vp, 0); f.set(ivp, 16); f.set(sm[0], 32); f.set(sm[1], 48);
    f.set([...scene.camPos, scene.time], 64);
    f.set([...scene.sunDir, scene.night], 68);
    f.set([...scene.sunColor, shadowsOn ? 1 : 0], 72);
    f.set([...scene.zenith, scene.cloud], 76);
    f.set([...scene.horizon, scene.fog], 80);
    f.set([...scene.ground, scene.inCabin ? 1 : 0], 84);
    f.set([...scene.carPos, scene.headlights ? 1 : 0], 88);
    f.set([...scene.carDir, 0], 92);
    f.set([1 / this.q.shadow, scene.litWindows, scene.streetGlow, 0], 96);
    // mirror cameras (scene.mirrors: [{ view, proj, camPos, center, plane }] in world space, null when not drawn)
    const mirrors = this.mirrorTex && scene.mirrors ? scene.mirrors : null;
    const update = [];
    f.fill(0, 100);
    if (mirrors) {
      const every = this.q.mirrorEvery || 1;
      this.mirrorFrame++;
      for (let k = 0; k < MIRRORS; k++) {
        const mc = mirrors[k];
        if (!mc) { this.mirrorValid[k] = false; continue; }
        const mvp = m4.mul(mc.proj, mc.view);
        const c = mc.center, onScreen = aabbVisible(planes, [c[0] - 0.25, c[1] - 0.25, c[2] - 0.25], [c[0] + 0.25, c[1] + 0.25, c[2] + 0.25]);
        // off-screen mirrors are not redrawn; the rear-view mirror is refreshed every frame, the wing mirrors take
        // turns on cheaper settings
        if (!this.mirrorValid[k] || (onScreen && (every === 1 || k === 2 || (this.mirrorFrame + k) % every === 0))) {
          const md = this.mirrorData[k];
          md.set(f);
          md.set(mvp, 0); md.set(m4.inv(mvp), 16);
          md.set([...mc.camPos, scene.time], 64);
          md.fill(0, 100);
          // clip plane: only what lies in front of the glass is reflected (the housing behind it is not)
          if (mc.plane) { md[155] = 1; md.set(mc.plane, 156); }
          update.push({ k, planes: frustumPlanes(mvp), cam: mc.camPos });
          this.mirrorValid[k] = true;
          this.mirrorVP[k] = mvp;
        }
        // a mirror not refreshed this frame keeps the camera its image was rendered with
        f.set(this.mirrorVP[k], 100 + k * 16);
        f.set([...mc.center, 0], 148 + k * 4);
      }
      f[151] = this.mirrorValid.some(Boolean) ? 1 : 0;
    }
    f.set(scene.hair || [0, 0, 0, 0], 160);
    d.queue.writeBuffer(this.frameBuf, 0, f);
    for (const u of update) d.queue.writeBuffer(this.mirrorBufs[u.k], 0, this.mirrorData[u.k]);
    d.queue.writeBuffer(this.shadowUBufs[0], 0, sm[0]);
    d.queue.writeBuffer(this.shadowUBufs[1], 0, sm[1]);
    d.queue.writeBuffer(this.postBuf, 0, new Float32Array([scene.exposure, this.q.bloom ? 0.09 : 0, scene.time % 97, 0]));
    d.queue.writeBuffer(this.postBuf2, 0, new Float32Array([scene.exposure, 0, 0, 1]));
    if (scene.joints) d.queue.writeBuffer(this.jointBuf, 0, scene.joints);

    const enc = d.createCommandEncoder();
    const cam = scene.camPos;
    let drawn = 0, tris = 0;

    // --- shadow passes
    for (let ci = 0; ci < 2; ci++) {
      const pass = enc.beginRenderPass({ colorAttachments: [], depthStencilAttachment: { view: this.shadowViews[ci], depthClearValue: 1, depthLoadOp: 'clear', depthStoreOp: 'store' } });
      if (shadowsOn) {
        pass.setBindGroup(0, this.shadowBGs[ci]);
        pass.setBindGroup(1, this.jointBG);
        const [c, rad] = cfg[ci];
        for (const ob of scene.objects) {
          if (!(ob.shadow & (1 << ci)) || ob.count <= 0) continue;
          const m = ob.mesh;
          pass.setPipeline(m.skinned ? this.pipes.shadowSkin : this.pipes.shadow);
          pass.setVertexBuffer(0, m.vb);
          pass.setVertexBuffer(1, this.instBuf);
          if (m.skinned) pass.setVertexBuffer(2, m.sb);
          pass.setIndexBuffer(m.ib, 'uint32');
          for (const s of m.subs) {
            const k = this.materials[s.mat].kind;
            if (k === 1 || k === 3) continue;
            if (ob.world) {
              const r2 = rad + 60;
              if (s.min[0] > c[0] + r2 || s.max[0] < c[0] - r2 || s.min[2] > c[2] + r2 || s.max[2] < c[2] - r2) continue;
            }
            pass.drawIndexed(s.count, ob.count, s.start, 0, ob.first);
          }
        }
      }
      pass.end();
    }

    // draws every visible object into `pass`; mirror passes skip the mirror glass and cap the draw distance
    const drawScene = (pass, planes, cam, mirror) => {
      const glass = [];
      let curPipe = null, curMesh = null;
      const drawSub = (ob, s, pipe) => {
        const m = ob.mesh;
        if (curPipe !== pipe) { pass.setPipeline(pipe); curPipe = pipe; curMesh = null; }
        if (curMesh !== m) {
          pass.setVertexBuffer(0, m.vb); pass.setVertexBuffer(1, this.instBuf);
          if (m.skinned) pass.setVertexBuffer(2, m.sb);
          pass.setIndexBuffer(m.ib, 'uint32'); curMesh = m;
        }
        pass.setBindGroup(1, this.matBG, [s.mat * this.matAlign]);
        pass.drawIndexed(s.count, ob.count, s.start, 0, ob.first);
        drawn++; if (!mirror) tris += (s.count / 3) * ob.count;
      };
      for (const ob of scene.objects) {
        if (ob.count <= 0 || ob.hidden) continue;
        const m = ob.mesh;
        const maxDist = mirror ? Math.min(ob.maxDist || 1e9, 260) : ob.maxDist;
        for (const s of m.subs) {
          if (ob.world) {
            if (!aabbVisible(planes, s.min, s.max)) continue;
            if (maxDist) {
              const dx = Math.max(s.min[0] - cam[0], 0, cam[0] - s.max[0]), dz = Math.max(s.min[2] - cam[2], 0, cam[2] - s.max[2]);
              if (dx * dx + dz * dz > maxDist * maxDist) continue;
            }
          }
          const k = this.materials[s.mat].kind;
          if (k === 8 && mirror) continue;
          if (k === 1) { glass.push([ob, s]); continue; }
          drawSub(ob, s, k === 5 ? (m.skinned ? this.pipes.hairSkinned : this.pipes.hair)
            : m.skinned ? this.pipes.skinned : (k === 6 || ob.twoSided) ? this.pipes.twoSided : this.pipes.opaque);
        }
      }
      for (const [ob, s] of glass) drawSub(ob, s, this.pipes.glass);
    };

    // --- mirror cameras
    for (const u of update) {
      const color = this.mirrorMsView
        ? { view: this.mirrorMsView, resolveTarget: this.mirrorViews[u.k], loadOp: 'clear', storeOp: 'discard', clearValue: [0, 0, 0, 1] }
        : { view: this.mirrorViews[u.k], loadOp: 'clear', storeOp: 'store', clearValue: [0, 0, 0, 1] };
      const mp = enc.beginRenderPass({
        colorAttachments: [color],
        depthStencilAttachment: { view: this.mirrorDepthView, depthClearValue: 0, depthLoadOp: 'clear', depthStoreOp: 'discard' },
      });
      mp.setBindGroup(0, this.mirrorBGs[u.k]);
      mp.setBindGroup(1, this.matBG, [0]);
      mp.setPipeline(this.pipes.sky);
      mp.draw(3);
      mp.setBindGroup(2, this.jointBG);
      drawScene(mp, u.planes, u.cam, true);
      mp.end();
    }

    // --- main HDR pass
    const color = this.msView
      ? { view: this.msView, resolveTarget: this.hdrView, loadOp: 'clear', storeOp: 'discard', clearValue: [0, 0, 0, 1] }
      : { view: this.hdrView, loadOp: 'clear', storeOp: 'store', clearValue: [0, 0, 0, 1] };
    const pass = enc.beginRenderPass({
      colorAttachments: [color],
      depthStencilAttachment: { view: this.depthView, depthClearValue: 0, depthLoadOp: 'clear', depthStoreOp: 'discard' },
    });
    pass.setBindGroup(0, this.frameBG);
    pass.setBindGroup(1, this.matBG, [0]);
    pass.setPipeline(this.pipes.sky);
    pass.draw(3);
    pass.setBindGroup(2, this.jointBG);
    drawScene(pass, planes, cam, false);
    pass.end();

    // --- bloom pyramid + tone-mapping
    const quad = (view, pipe, bg, load) => {
      const p = enc.beginRenderPass({ colorAttachments: [{ view, loadOp: load || 'clear', storeOp: 'store', clearValue: [0, 0, 0, 1] }] });
      p.setPipeline(pipe); p.setBindGroup(0, bg); p.draw(3); p.end();
    };
    if (this.q.bloom) {
      quad(this.bloomViews[0], this.pipes.down, this.bgDown[0]);
      quad(this.bloomViews[1], this.pipes.down, this.bgDown[1]);
      quad(this.bloomViews[2], this.pipes.down, this.bgDown[2]);
      quad(this.bloomViews[1], this.pipes.up, this.bgUp[0], 'load');
      quad(this.bloomViews[0], this.pipes.up, this.bgUp[1], 'load');
    }
    quad(scene.captureView || this.ctx.getCurrentTexture().createView(), this.pipes.post, this.bgPost);
    d.queue.submit([enc.finish()]);
    this.stats = { draws: drawn, tris, w, h };
  }
}

/** Tiny helper to author procedural meshes in the same UMSH layout the loaders use. */
export class MeshBuilder {
  constructor() { this.v = []; this.i = []; this.subs = []; this.materials = []; this.start = 0; }
  material(m) { this.endSub(); this.materials.push(m); this.cur = this.materials.length - 1; return this; }
  endSub() {
    if (this.cur !== undefined && this.i.length > this.start) { this.subs.push({ start: this.start, count: this.i.length - this.start, mat: this.cur }); this.start = this.i.length; }
  }
  vert(p, n, uv, c) { this.v.push({ p, n, uv: uv || [0, 0], c: c || [255, 255, 255, 255] }); return this.v.length - 1; }
  quad(a, b, c, d, n, col) {
    const i0 = this.vert(a, n, [0, 0], col), i1 = this.vert(b, n, [1, 0], col), i2 = this.vert(c, n, [1, 1], col), i3 = this.vert(d, n, [0, 1], col);
    this.i.push(i0, i1, i2, i0, i2, i3);
  }
  box(cx, cy, cz, sx, sy, sz, col) {
    const x0 = cx - sx / 2, x1 = cx + sx / 2, y0 = cy - sy / 2, y1 = cy + sy / 2, z0 = cz - sz / 2, z1 = cz + sz / 2;
    this.quad([x0, y1, z1], [x1, y1, z1], [x1, y1, z0], [x0, y1, z0], [0, 1, 0], col);
    this.quad([x0, y0, z0], [x1, y0, z0], [x1, y0, z1], [x0, y0, z1], [0, -1, 0], col);
    this.quad([x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1], [0, 0, 1], col);
    this.quad([x1, y0, z0], [x0, y0, z0], [x0, y1, z0], [x1, y1, z0], [0, 0, -1], col);
    this.quad([x1, y0, z1], [x1, y0, z0], [x1, y1, z0], [x1, y1, z1], [1, 0, 0], col);
    this.quad([x0, y0, z0], [x0, y0, z1], [x0, y1, z1], [x0, y1, z0], [-1, 0, 0], col);
  }
  /** Cylinder/cone along +Y from y0 to y1. */
  cyl(cx, cz, y0, y1, r0, r1, seg, c0, c1) {
    const base = this.v.length;
    for (let k = 0; k <= seg; k++) {
      const a = (k / seg) * Math.PI * 2, x = Math.cos(a), z = Math.sin(a);
      this.vert([cx + x * r0, y0, cz + z * r0], [x, 0, z], [k / seg, 1], c0);
      this.vert([cx + x * r1, y1, cz + z * r1], [x, 0, z], [k / seg, 0], c1 || c0);
    }
    for (let k = 0; k < seg; k++) { const a = base + k * 2; this.i.push(a, a + 1, a + 3, a, a + 3, a + 2); }
  }
  /** Lumpy ellipsoid (tree canopy). */
  blob(cx, cy, cz, rx, ry, rz, seg, seed, colTop, colBot) {
    const base = this.v.length, rings = Math.max(3, seg >> 1);
    const rnd = (a, b) => { const s = Math.sin(a * 12.9898 + b * 78.233 + seed * 3.1) * 43758.5453; return s - Math.floor(s); };
    for (let j = 0; j <= rings; j++) {
      const ph = (j / rings) * Math.PI;
      for (let k = 0; k <= seg; k++) {
        const th = ((k % seg) / seg) * Math.PI * 2;
        const lump = j === 0 || j === rings ? 1 : 0.82 + 0.36 * rnd(j, k % seg);
        const n = [Math.sin(ph) * Math.cos(th), Math.cos(ph), Math.sin(ph) * Math.sin(th)];
        const t = n[1] * 0.5 + 0.5;
        const c = [0, 1, 2].map((q) => Math.round(colBot[q] + (colTop[q] - colBot[q]) * t));
        this.vert([cx + n[0] * rx * lump, cy + n[1] * ry * lump, cz + n[2] * rz * lump], n, [k / seg, j / rings], [...c, 255]);
      }
    }
    for (let j = 0; j < rings; j++) for (let k = 0; k < seg; k++) {
      const a = base + j * (seg + 1) + k, b = a + seg + 1;
      this.i.push(a, a + 1, b + 1, a, b + 1, b);
    }
  }
  /** Flat disc facing +Z (signal lenses). */
  disc(cx, cy, cz, r, seg, col) {
    const c = this.vert([cx, cy, cz], [0, 0, 1], [0.5, 0.5], col);
    const base = this.v.length;
    for (let k = 0; k <= seg; k++) {
      const a = (k / seg) * Math.PI * 2, x = Math.cos(a), y = Math.sin(a);
      this.vert([cx + x * r, cy + y * r, cz], [0, 0, 1], [0.5 + x * 0.5, 0.5 - y * 0.5], col);
    }
    for (let k = 0; k < seg; k++) this.i.push(c, base + k, base + k + 1);
  }
  build() {
    this.endSub();
    const vc = this.v.length, ic = this.i.length, sc = this.subs.length;
    const buf = new ArrayBuffer(24 + sc * 36 + vc * 36 + ic * 4);
    const dv = new DataView(buf);
    dv.setUint32(0, 0x48534d55, true); dv.setUint32(4, 1, true); dv.setUint32(8, 0, true);
    dv.setUint32(12, vc, true); dv.setUint32(16, ic, true); dv.setUint32(20, sc, true);
    let o = 24;
    for (const s of this.subs) {
      const mn = [1e9, 1e9, 1e9], mx = [-1e9, -1e9, -1e9];
      for (let k = s.start; k < s.start + s.count; k++) { const p = this.v[this.i[k]].p; for (let q = 0; q < 3; q++) { mn[q] = Math.min(mn[q], p[q]); mx[q] = Math.max(mx[q], p[q]); } }
      dv.setUint32(o, s.start, true); dv.setUint32(o + 4, s.count, true); dv.setUint32(o + 8, s.mat, true);
      for (let q = 0; q < 3; q++) { dv.setFloat32(o + 12 + q * 4, mn[q], true); dv.setFloat32(o + 24 + q * 4, mx[q], true); }
      o += 36;
    }
    for (const v of this.v) {
      for (let q = 0; q < 3; q++) { dv.setFloat32(o + q * 4, v.p[q], true); dv.setFloat32(o + 12 + q * 4, v.n[q], true); }
      dv.setFloat32(o + 24, v.uv[0], true); dv.setFloat32(o + 28, v.uv[1], true);
      for (let q = 0; q < 4; q++) dv.setUint8(o + 32 + q, v.c[q]);
      o += 36;
    }
    for (const i of this.i) { dv.setUint32(o, i, true); o += 4; }
    return { buf, json: { materials: this.materials } };
  }
}
