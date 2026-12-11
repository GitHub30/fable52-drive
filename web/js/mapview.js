// Full-screen city map (opened by tapping the minimap): north-up, drag to pan, wheel / pinch to zoom, tap a place to
// drive there. Draws the overview minimap image and, when zoomed in, the per-tile detail images (the same files the
// HUD minimap streams).
import { pickName } from './i18n.js';

const MIN_PPM = 0.02, MAX_PPM = 3;

export class MapView {
  /** opts: { canvas, eng, assetsBase, onPick(poiId), getState() } */
  constructor({ canvas, eng, assetsBase, onPick, getState }) {
    Object.assign(this, { cv: canvas, eng, base: assetsBase, onPick, getState });
    this.g = canvas.getContext('2d');
    this.mi = eng.mapInfo?.minimap || null;
    this.tiles = new Map();
    this.tileKeys = new Set(this.mi?.tiles?.keys || []);
    this.img = null;
    if (this.mi?.image) this.img = this.mi.image;
    else if (this.mi?.file) { const im = new Image(); im.decoding = 'async'; im.onload = () => { this.img = im; this.draw(); }; im.src = `${assetsBase}map/${this.mi.file}`; }
    this.cx = 0; this.cz = 0; this.ppm = 0.25; this.follow = true;
    this.ptrs = new Map(); this.raf = 0; this.open = false;
    const c = canvas;
    c.addEventListener('pointerdown', (e) => this.down(e));
    c.addEventListener('pointermove', (e) => this.move(e));
    for (const ev of ['pointerup', 'pointercancel', 'pointerleave']) c.addEventListener(ev, (e) => this.up(e));
    c.addEventListener('wheel', (e) => { e.preventDefault(); const r = c.getBoundingClientRect(); this.zoomAt(Math.exp(-e.deltaY * 0.0015), e.clientX - r.left, e.clientY - r.top); }, { passive: false });
  }
  show() {
    const st = this.getState();
    [this.cx, this.cz] = st.pos || [0, 0];
    this.follow = true; this.open = true;
    const loop = () => { if (!this.open) return; if (this.follow) [this.cx, this.cz] = this.getState().pos || [this.cx, this.cz]; this.draw(); this.raf = requestAnimationFrame(loop); };
    this.raf = requestAnimationFrame(loop);
  }
  hide() { this.open = false; cancelAnimationFrame(this.raf); this.ptrs.clear(); }
  recenter() { this.follow = true; }
  zoomBy(k) { const r = this.cv.getBoundingClientRect(); this.zoomAt(k, r.width / 2, r.height / 2); }
  // screen (css px) <-> world
  toWorld(sx, sy) { const r = this.cv.getBoundingClientRect(); return [this.cx + (sx - r.width / 2) / this.ppm, this.cz + (sy - r.height / 2) / this.ppm]; }
  zoomAt(k, sx, sy) {
    const [wx, wz] = this.toWorld(sx, sy);
    this.ppm = Math.min(MAX_PPM, Math.max(MIN_PPM, this.ppm * k));
    const [nx, nz] = this.toWorld(sx, sy);
    this.cx += wx - nx; this.cz += wz - nz;
    if (k !== 1) this.follow = false;
  }
  down(e) {
    this.cv.setPointerCapture?.(e.pointerId);
    this.ptrs.set(e.pointerId, { x: e.clientX, y: e.clientY, x0: e.clientX, y0: e.clientY, t0: performance.now() });
  }
  move(e) {
    const p = this.ptrs.get(e.pointerId); if (!p) return;
    const r = this.cv.getBoundingClientRect();
    if (this.ptrs.size === 1) {
      const dx = e.clientX - p.x, dy = e.clientY - p.y;
      if (Math.hypot(e.clientX - p.x0, e.clientY - p.y0) > 6) this.follow = false;
      this.cx -= dx / this.ppm; this.cz -= dy / this.ppm;
    } else if (this.ptrs.size === 2) {
      const [a, b] = [...this.ptrs.values()];
      const d0 = Math.hypot(a.x - b.x, a.y - b.y);
      p.x = e.clientX; p.y = e.clientY;
      const d1 = Math.hypot(a.x - b.x, a.y - b.y);
      if (d0 > 0) this.zoomAt(d1 / d0, (a.x + b.x) / 2 - r.left, (a.y + b.y) / 2 - r.top);
      return;
    }
    p.x = e.clientX; p.y = e.clientY;
  }
  up(e) {
    const p = this.ptrs.get(e.pointerId); if (!p) return;
    const single = this.ptrs.size === 1;
    this.ptrs.delete(e.pointerId);
    if (e.type !== 'pointerup' || !single) return;
    if (Math.hypot(e.clientX - p.x0, e.clientY - p.y0) < 8 && performance.now() - p.t0 < 500) {
      const r = this.cv.getBoundingClientRect(), hit = this.hit(e.clientX - r.left, e.clientY - r.top);
      if (hit) this.onPick?.(hit.id);
    }
  }
  /** the place under a tap (marker or its label) */
  hit(sx, sy) {
    let best = null, bd = 26;
    for (const q of this.labels || []) {
      const d = Math.hypot(q.x - sx, q.y - sy);
      if (d < bd || (sx >= q.lx && sx <= q.lx + q.lw && Math.abs(sy - q.y) < 12)) { best = q.p; bd = d; }
    }
    return best;
  }
  draw() {
    const cv = this.cv, g = this.g, dpr = Math.min(window.devicePixelRatio || 1, 2);
    const W = cv.clientWidth, H = cv.clientHeight; if (!W || !H) return;
    if (cv.width !== Math.round(W * dpr) || cv.height !== Math.round(H * dpr)) { cv.width = Math.round(W * dpr); cv.height = Math.round(H * dpr); }
    const dark = document.documentElement.dataset.theme === 'dark';
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.fillStyle = dark ? '#1c2030' : '#e8e4dc'; g.fillRect(0, 0, W, H);
    const ppm = this.ppm, ox = W / 2 - this.cx * ppm, oy = H / 2 - this.cz * ppm;
    const mi = this.mi;
    g.save(); g.setTransform(dpr * ppm, 0, 0, dpr * ppm, dpr * ox, dpr * oy);
    if (dark) g.filter = 'invert(1) hue-rotate(180deg) brightness(.9) contrast(.9)';
    g.imageSmoothingQuality = 'high';
    if (this.img && mi) g.drawImage(this.img, mi.minX, mi.minZ, mi.maxX - mi.minX, mi.maxZ - mi.minZ);
    const mt = mi?.tiles;
    if (mt && this.tileKeys.size && ppm > 0.12) {
      const S = mt.size, x0 = this.cx - W / 2 / ppm, x1 = this.cx + W / 2 / ppm, z0 = this.cz - H / 2 / ppm, z1 = this.cz + H / 2 / ppm;
      const want = new Set();
      for (let tx = Math.floor(x0 / S); tx <= Math.floor(x1 / S); tx++) {
        for (let tz = Math.floor(z0 / S); tz <= Math.floor(z1 / S); tz++) {
          const key = `${tx},${tz}`; if (!this.tileKeys.has(key)) continue;
          want.add(key);
          let im = this.tiles.get(key);
          if (!im) {
            im = new Image(); im.decoding = 'async'; im.ok = false; im.onload = () => { im.ok = true; };
            im.src = `${this.base}map/${mt.pattern.replace('{x}', tx).replace('{z}', tz)}`;
            this.tiles.set(key, im);
          }
          if (im.ok) g.drawImage(im, tx * S, tz * S, S + 0.5 / ppm, S + 0.5 / ppm);
        }
      }
      if (this.tiles.size > 80) for (const k of [...this.tiles.keys()]) if (!want.has(k)) this.tiles.delete(k);
    }
    g.filter = 'none'; g.restore();
    // places
    const st = this.getState(), dest = st.dest?.id;
    g.font = '700 12px system-ui,sans-serif'; g.textBaseline = 'middle';
    this.labels = [];
    const placed = [];
    for (const p of this.eng.pois || []) {
      const x = ox + p.x * ppm, y = oy + p.z * ppm;
      if (x < -40 || y < -20 || x > W + 40 || y > H + 20) continue;
      const isDest = dest === p.id;
      g.beginPath(); g.arc(x, y, isDest ? 8 : 5, 0, 7);
      g.fillStyle = isDest ? '#e11d48' : dark ? '#b9a5ff' : '#6d28d9'; g.fill();
      g.lineWidth = 2; g.strokeStyle = '#fff'; g.stroke();
      const name = pickName(p.name) || p.id, lw = g.measureText(name).width, lx = x + 10;
      const lab = { p, x, y, lx, lw };
      this.labels.push(lab);
      // labels only where they do not overlap one already drawn (the destination always)
      if (!isDest && (ppm < 0.05 || placed.some((q) => lx < q.lx + q.lw + 4 && q.lx < lx + lw + 4 && Math.abs(q.y - y) < 15))) continue;
      placed.push(lab);
      g.lineWidth = 3.5; g.strokeStyle = dark ? 'rgba(20,22,34,.9)' : 'rgba(255,255,255,.92)'; g.strokeText(name, lx, y);
      g.fillStyle = isDest ? '#e11d48' : dark ? '#e6e8f2' : '#1f2433'; g.fillText(name, lx, y);
    }
    // the car
    const [px, pz] = st.pos || [0, 0], a = (st.headingDeg || 0) * Math.PI / 180;
    g.save(); g.translate(ox + px * ppm, oy + pz * ppm); g.rotate(a);
    g.beginPath(); g.moveTo(0, -11); g.lineTo(8, 9); g.lineTo(0, 4.5); g.lineTo(-8, 9); g.closePath();
    g.fillStyle = '#1463ff'; g.strokeStyle = '#fff'; g.lineWidth = 2.5; g.lineJoin = 'round'; g.stroke(); g.fill(); g.restore();
    // scale bar
    const nice = [10, 20, 50, 100, 200, 500, 1000, 2000, 5000, 10000];
    const m = nice.find((v) => v * ppm >= 70) || 10000, len = m * ppm;
    g.fillStyle = dark ? '#e6e8f2' : '#1f2433'; g.fillRect(14, H - 18, len, 3);
    g.font = '700 11px system-ui,sans-serif'; g.textBaseline = 'bottom';
    g.fillText(m >= 1000 ? `${m / 1000} km` : `${m} m`, 14, H - 22);
  }
}
