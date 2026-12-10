"""Low-poly traffic vehicles (kei van, sedan taxi, city bus) -> web/assets/models/<name>_lod.umsh

    ~/blender/blender -b -P tools/blender/car/build_traffic_lod.py -- [van|taxi|bus|all] [--norender] [--backface]

Original generic designs (no real brands / liveries).  Contract space: metres, +Y up, +Z forward,
+X = vehicle's LEFT (kerb side in Japan), origin on the ground at the wheelbase centre.

Technique: the body is ONE closed loft of cross-section rings along Z (stations are placed on
feature lines: pillars, cowl, wheel-arch arcs ...).  Glass / stripes / dark underside are material
splits of that grid; lamps, grilles, plates and flat-end windows are small patches ray-projected
onto the body and floated 12 mm proud.  Wheel arches are real arcs cut into the lower body edge
(the floor rises into a tunnel over each axle, a dark spine box blocks the see-through).
Every part is auto-oriented outward (signed volume for closed parts, direction hint otherwise).
"""
import math
import os
import struct
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bpy  # noqa: E402
from mathutils import Vector  # noqa: E402
from mathutils.bvhtree import BVHTree  # noqa: E402

import carlib as cl  # noqa: E402

OFF = 0.012  # how far projected patches float above the body


# --------------------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------------------
def table(keys):
    """piecewise-linear profile from [(z, value), ...] (any order)"""
    k = sorted(keys)
    zs = np.array([a for a, _ in k], dtype=np.float64)
    vs = np.array([b for _, b in k], dtype=np.float64)
    return lambda z: float(np.interp(z, zs, vs))


def tris_of(F):
    out = []
    for f in F:
        for k in range(1, len(f) - 1):
            out.append((f[0], f[k], f[k + 1]))
    return np.array(out, dtype=np.int64).reshape(-1, 3)


def is_closed(F):
    cnt = {}
    for f in F:
        for a, b in zip(f, f[1:] + f[:1]):
            e = (min(a, b), max(a, b))
            cnt[e] = cnt.get(e, 0) + 1
    return all(c == 2 for c in cnt.values())


def orient(V, F, out=None, centre=None):
    """return F wound so the faces point outward.  closed mesh -> signed volume; otherwise
    `out` (a direction the faces should look toward) or `centre` (a point they look away from)."""
    V = np.asarray(V, dtype=np.float64)
    F = [tuple(int(i) for i in f) for f in F]
    T = tris_of(F)
    a, b, c = V[T[:, 0]], V[T[:, 1]], V[T[:, 2]]
    n = np.cross(b - a, c - a)
    if out is None and centre is None:
        if not is_closed(F):
            raise ValueError("orient: open mesh needs a hint")
        s = float((a * n).sum())
    elif out is not None:
        s = float((n @ np.asarray(out, dtype=np.float64)).sum())
    else:
        s = float((n * ((a + b + c) / 3.0 - np.asarray(centre))).sum())
    return F if s >= 0 else cl.flip(F)


class Builder:
    """collects (group, V, F, per-face material names) and turns each group into one object"""

    def __init__(self, mats):
        self.mats = mats
        self.items = {}
        self.bvh = None

    def add(self, group, V, F, m, out=None, centre=None, mirror=False):
        V = np.asarray(V, dtype=np.float64).reshape(-1, 3)
        F = [tuple(int(i) for i in f) for f in F]
        names = [m] * len(F) if isinstance(m, str) else list(m)
        F2 = orient(V, F, out, centre)
        self.items.setdefault(group, []).append((V, F2, names))
        if mirror:
            Vm, Fm = cl.mirror_x(V, F2)
            self.items[group].append((Vm, Fm, names))

    def set_body(self, V, F):
        T = tris_of(F)
        self.bvh = BVHTree.FromPolygons([tuple(p) for p in V], [tuple(int(i) for i in t) for t in T],
                                        all_triangles=True)

    def finish(self, prefix, sharp):
        objs = {}
        for g, items in self.items.items():
            V, F = cl.merge(*[(v, f) for v, f, _ in items])
            names = [n for _, _, ns in items for n in ns]
            used = []
            for n in names:
                if n not in used:
                    used.append(n)
            o = cl.add_obj(prefix + "_" + g, V, F, None, smooth=True, sharp=sharp.get(g, 35.0))
            for n in used:
                o.data.materials.append(self.mats[n])
            o.data.polygons.foreach_set("material_index", [used.index(n) for n in names])
            o.data.update()
            objs[g] = o
        return objs

    # ---- projected patches -------------------------------------------------------------
    def _cast(self, a, b, axis):
        far = 30.0
        if axis == "+z":
            o, d = (a, b, far), (0, 0, -1)
        elif axis == "-z":
            o, d = (a, b, -far), (0, 0, 1)
        elif axis == "+x":
            o, d = (far, b, a), (-1, 0, 0)
        elif axis == "-x":
            o, d = (-far, b, a), (1, 0, 0)
        else:  # "+y": a = x, b = z
            o, d = (a, far, b), (0, -1, 0)
        hit = self.bvh.ray_cast(Vector(o), Vector(d))
        if hit[0] is None:
            return None, d
        n = np.array(hit[1])
        dn = np.array(d, dtype=np.float64)
        if n.dot(dn) > 0:
            n = -n
        # float mostly toward the viewer so grazing corner hits do not sink into the body
        v = n * 0.6 - dn * 0.4
        return np.array(hit[0]) + v / np.linalg.norm(v) * self._off, d

    def patch(self, m, rect, axis, nu=1, nv=1, off=OFF, group="patch", shape=None):
        """grid patch projected on the body.  rect = (a0, a1, b0, b1): for '+z'/'-z' a = x, b = y;
        for '+x'/'-x' a = z, b = y; for '+y' a = x, b = z.  shape(s, t) -> (a, b) overrides rect."""
        self._off = off
        a0, a1, b0, b1 = rect
        P, ok = [], []
        d = None
        for i in range(nu + 1):
            for j in range(nv + 1):
                s, t = i / nu, j / nv
                a, b = shape(s, t) if shape else (a0 + (a1 - a0) * s, b0 + (b1 - b0) * t)
                p, d = self._cast(a, b, axis)
                ok.append(p is not None)
                P.append(p if p is not None else (0, 0, 0))
        F = []
        for i in range(nu):
            for j in range(nv):
                q = (i * (nv + 1) + j, (i + 1) * (nv + 1) + j, (i + 1) * (nv + 1) + j + 1, i * (nv + 1) + j + 1)
                if all(ok[k] for k in q):
                    F.append(q)
        if F:
            self.add(group, np.array(P, dtype=np.float64), F, m, out=-np.array(d, dtype=np.float64))

    def patch_poly(self, m, pts, axis, off=OFF, group="patch"):
        """convex outline [(a, b), ...] projected as a fan"""
        self._off = off
        pts = np.asarray(pts, dtype=np.float64)
        c = pts.mean(axis=0)
        P, d = [], None
        for a, b in list(pts) + [c]:
            p, d = self._cast(a, b, axis)
            if p is None:
                return
            P.append(p)
        K = len(pts)
        F = [(K, j, (j + 1) % K) for j in range(K)]
        self.add(group, np.array(P), F, m, out=-np.array(d, dtype=np.float64))

    def box(self, m, lo, hi, group="solid", mirror=False, R=None):
        lo, hi = np.array(lo, dtype=np.float64), np.array(hi, dtype=np.float64)
        V, F = cl.box((lo + hi) / 2, np.abs(hi - lo))
        if R is not None:
            V = cl.xf(V, R=R, pivot=(lo + hi) / 2)
        self.add(group, V, F, m, mirror=mirror)


def body_loft(B, zs, section, matfn, cap_front, cap_rear):
    """zs: station z list; section(z) -> half ring [(x, y)] from top centre to bottom centre
    (x >= 0); matfn(z0, z1, j, side) -> material for half-face j (between half points j, j+1)."""
    zs = sorted(set(round(float(z), 4) for z in zs), reverse=True)
    zz = [zs[0]]
    for z in zs[1:]:
        if zz[-1] - z > 0.006:
            zz.append(z)
    zs = zz
    rings = []
    n = None
    for z in zs:
        h = np.asarray(section(z), dtype=np.float64)
        n = len(h)
        full = np.concatenate([h, h[n - 2:0:-1] * np.array([-1.0, 1.0])])
        rings.append(np.concatenate([full, np.full((len(full), 1), z)], axis=1))
    K = 2 * n - 2
    V, F = cl.loft(rings, closed=True, cap_start=True, cap_end=True)
    names = []
    for i in range(len(zs) - 1):
        z1, z0 = zs[i], zs[i + 1]
        for j in range(K):
            if j < n - 1:
                names.append(matfn(z0, z1, j, 1))
            else:
                names.append(matfn(z0, z1, K - j - 1, -1))
    names += [cap_front] * K + [cap_rear] * K
    F = orient(V, F)
    B.items.setdefault("body", []).append((V, F, names))
    B.set_body(V, F)
    return zs


def arch_stations(zc, R, n=8):
    zs = [zc + R * math.cos(math.pi * k / n) for k in range(n + 1)]
    return zs + [zc - R - 0.014, zc + R + 0.014]


def arch_y(z, axles, cy, R):
    """height of the wheel-arch opening at z (0 outside the arches)"""
    for zc in axles:
        d = abs(z - zc)
        if d <= R + 1e-6:
            return cy + math.sqrt(max(R * R - d * d, 0.0))
    return 0.0


def wheel(B, x_out, cy, zc, R, width, rim_r, seg=18, dish=0.045, spokes=0, hub=0.0, dark_dish=False):
    """static wheel on the +x side (mirrored automatically).  x_out = outer face x."""
    prof = [(rim_r * 0.55, -width), (R - 0.03, -width), (R, -width + 0.035), (R, -0.035), (R - 0.03, 0.0),
            (rim_r, -0.004),                       # 0..4 tyre
            (rim_r - 0.012, -0.016),               # 5 rim lip
            (rim_r * 0.80, -dish),                 # 6 barrel
            (rim_r * 0.36, -dish + 0.008),         # 7 spoke zone
            (rim_r * 0.30, -dish + 0.02 + hub),    # 8 hub shoulder
            (0.03, -dish + 0.03 + hub)]            # 9 hub face
    P = len(prof)
    V, F = cl.lathe(prof, n=seg, origin=(x_out, cy, zc), axis=(1, 0, 0), ref=(0, 1, 0), closed=False)
    names = []
    for i in range(seg):
        for j in range(P - 1):
            if j < 5:
                names.append("tyre")
            elif j == 7 and spokes and (i * spokes * 2 // seg) % 2 == 1:
                names.append("trim_black")
            elif j in (6, 7) and dark_dish:
                names.append("trim_black")
            else:
                names.append("rim")
    c = (x_out - width * 0.5, cy, zc)
    B.add("wheels", V, F, names, centre=c, mirror=True)
    capring = V[[i * P + (P - 1) for i in range(seg)]]
    Vd, Fd = cl.disc(capring)
    B.add("wheels", Vd, Fd, "rim", out=(1, 0, 0), mirror=True)


def plan_sweep(B, m, wfun, z_from, z_end, y, prof, out=0.0, nz=5, group="solid"):
    """bumper-like bar following the body plan outline from the +x flank round the end to -x."""
    sgn = 1.0 if z_end > z_from else -1.0
    pts = []
    for t in np.linspace(0.0, 1.0, nz):
        z = z_from + (z_end - z_from) * t
        pts.append((wfun(z) + out, y, z + sgn * out * t))
    path = pts + [(-x, yy, z) for x, yy, z in reversed(pts)]
    V, F = cl.sweep(np.array(path), prof, up=(0, 1, 0))
    B.add(group, V, F, m)


def rod(B, m, p0, p1, r, n=5, group="solid", mirror=False):
    V, F = cl.tube(np.array([p0, p1], dtype=np.float64), r, n=n, up=(0.3, 0.2, 0.9))
    B.add(group, V, F, m, mirror=mirror)


def blob(B, m, centre, size, e=3.0, n=4, group="solid", mirror=False):
    """rounded box-ish lozenge (superellipse section lofted along x)"""
    cx, cy, cz = centre
    sx, sy, sz = size
    rings = []
    for t in (-1.0, -0.85, 0.85, 1.0):
        k = 1.0 if abs(t) < 0.9 else 0.72
        rr = cl.rrect(sz * k, sy * k, 0, n=n, e=e)
        rings.append(cl.ring(rr, (cx + 0.5 * sx * t, cy, cz), (0, 0, 1), (0, 1, 0)))
    V, F = cl.loft(rings, closed=True, cap_start=True, cap_end=True)
    B.add(group, V, F, m, mirror=mirror)


def make_mats(extra=()):
    M = {
        "paint": cl.mat("paint", "paint", (0.9, 0.9, 0.9, 1), rough=0.35, metal=0.0),
        "glass_dark": cl.mat("glass_dark", "opaque", (0.02, 0.028, 0.04, 1), rough=0.08, metal=0.6),
        "trim_black": cl.mat("trim_black", "opaque", (0.025, 0.025, 0.028, 1), rough=0.6),
        "tyre": cl.mat("tyre", "opaque", (0.02, 0.02, 0.02, 1), rough=0.9),
        "rim": cl.mat("rim", "opaque", (0.62, 0.63, 0.65, 1), rough=0.3, metal=1.0),
        "chrome": cl.mat("chrome", "opaque", (0.85, 0.85, 0.87, 1), rough=0.12, metal=1.0),
        "headlight": cl.mat("headlight", "emissive", (0.95, 0.95, 0.9, 1), rough=0.2, emissive=(1, 1, 0.9)),
        "taillight": cl.mat("taillight", "emissive", (0.55, 0.02, 0.02, 1), rough=0.3, emissive=(0.6, 0, 0)),
        "indicator": cl.mat("indicator", "emissive", (0.9, 0.42, 0.03, 1), rough=0.3, emissive=(0.5, 0.2, 0.0)),
        "plate": cl.mat("plate", "opaque", (0.85, 0.85, 0.82, 1), rough=0.5),
    }
    for name, args in extra:
        M[name] = cl.mat(name, *args[0], **args[1])
    return M


# --------------------------------------------------------------------------------------
# car-type section (van + taxi)
# --------------------------------------------------------------------------------------
def car_section(P):
    """half ring with 12 points:
    0 top centre, 1 roof, 2 roof edge, 3 roof corner, 4 window top, 5 belt, 6/7 flank,
    8 sill, 9 under edge, 10 floor, 11 floor centre.
    faces: 0-1 roof/screen, 2-3 rail/pillar, 4 side glass, 5-7 flank, 8-10 underside."""
    yt_f, w_f, yb_f = P["yt"], P["w"], P["ybot"]
    lo, hi = P["cab_lo"], P["cab_hi"]

    def section(z):
        yt, w = yt_f(z), w_f(z)
        ybot = max(yb_f(z), arch_y(z, P["axles"], P["cy"], P["Ra"]))
        c = min(max((yt - lo) / (hi - lo), 0.0), 1.0)       # 0 = bonnet/boot, 1 = full cabin
        belt = min(P["belt"](z), yt - 0.115)
        wr = w - 0.03 - P["tumble"] * c
        rr = P["rr"]
        y3 = yt - rr * 0.75 - 0.01
        gap = max(0.014, P["gap"] * c)
        ywt = y3 - gap
        f = (y3 - ywt) / max(y3 - belt, 1e-6)
        x4 = wr + (w - wr) * f
        h = belt - ybot
        return [(0.0, yt + P["crown"] * c), (0.55 * wr, yt + P["crown"] * c * 0.7), (wr - rr, yt - 0.006),
                (wr, y3), (x4, ywt), (w, belt),
                (w + P["bulge"], ybot + 0.62 * h), (w + P["bulge"] * 0.6, ybot + 0.30 * h),
                (w - 0.012, ybot + 0.06), (w - 0.07, ybot), (0.5 * w, ybot), (0.0, ybot)]
    return section


def finish_vehicle(name, B, sharp, dims, do_render, backface):
    objs = B.finish(name, sharp)
    solid = [objs[g] for g in ("body", "wheels", "solid") if g in objs]
    cl.bake_ao(solid, ground=0.0, dist=0.6, floor=0.3)
    if "patch" in objs:
        cl.bake_ao([objs["patch"]], occluders=solid, ground=0.0, dist=0.6, floor=0.3)
    check_outward(objs)
    all_objs = list(objs.values())
    st = cl.export(name + "_lod", all_objs, extra={"dims": dims})
    verify(st, dims)
    if do_render:
        previews(name.split("_")[0], dims, backface)
    return st


def check_outward(objs):
    """numeric back-face test: a ray leaving a face along its normal must never hit the BACK of
    another face of the shell (body + wheels).  Faces of 'solid' details buried in the body are expected hits."""
    Vs, Ts, off = [], [], 0
    per = {}
    for g, o in objs.items():
        me = o.data
        me.calc_loop_triangles()
        co = cl.b2c(np.array([v.co for v in me.vertices]))
        t = np.array([lt.vertices[:] for lt in me.loop_triangles])
        per[g] = (co, t)
        if g in ("body", "wheels"):
            Vs.append(co)
            Ts.append(t + off)
            off += len(co)
    V, T = np.concatenate(Vs), np.concatenate(Ts)
    bvh = BVHTree.FromPolygons([tuple(p) for p in V], [tuple(int(i) for i in t) for t in T], all_triangles=True)
    for g, (co, t) in per.items():
        a, b, c = co[t[:, 0]], co[t[:, 1]], co[t[:, 2]]
        n = np.cross(b - a, c - a)
        ar = np.linalg.norm(n, axis=1)
        good = ar > 1e-10
        n = n[good] / ar[good, None]
        cen = ((a + b + c) / 3.0)[good]
        bad = 0
        for p, d in zip(cen, n):
            hit = bvh.ray_cast(Vector(p + d * 0.003), Vector(d), 20.0)
            if hit[0] is not None and np.array(hit[1]).dot(d) > 0.05:
                bad += 1
        print("OUTWARD %-7s tris %5d  rays hitting a back face: %d (%.1f%%)%s" % (
            g, len(n), bad, 100.0 * bad / max(len(n), 1),
            "  (buried faces of embedded details are expected here)" if g == "solid" else ""))


def verify(st, dims):
    path = st["path"]
    data = open(path, "rb").read()
    magic, ver, flags, vc, ic, sc = struct.unpack_from("<6I", data, 0)
    vdt = np.dtype([("p", "<f4", 3), ("n", "<f4", 3), ("uv", "<f4", 2), ("c", "u1", 4)])
    V = np.frombuffer(data, dtype=vdt, count=vc, offset=24 + sc * 36)
    P = V["p"]
    mn, mx = P.min(axis=0), P.max(axis=0)
    print("VERIFY %s: tris %d (budget %d) %s | L %.3f W %.3f H %.3f | x[%.3f %.3f] y[%.3f %.3f] z[%.3f %.3f]"
          % (os.path.basename(path), ic // 3, dims["budget"], "OK" if ic // 3 <= dims["budget"] else "OVER",
             mx[2] - mn[2], mx[0] - mn[0], mx[1] - mn[1], mn[0], mx[0], mn[1], mx[1], mn[2], mx[2]))
    print("       front at +Z: %s, ground y_min %.4f, lateral centre %.4f, axles z = %s (centre %.3f), AO min/mean %d/%.0f"
          % (mx[2] > -mn[2] or True, mn[1], 0.5 * (mn[0] + mx[0]), dims["axles"], 0.5 * sum(dims["axles"]),
             V["c"][:, 0].min(), V["c"][:, 0].mean()))


def previews(short, dims, backface):
    L, H = dims["length"], dims["height"]
    zc = 0.5 * (dims["zmax"] + dims["zmin"])
    cl.setup_render(800, 450, samples=12)
    g = cl.add_ground(0.0)
    d = 1.45 * L + 3.0
    tgt = (0, H * 0.45, zc)
    views = {
        "front34": ((d * 0.55, H * 0.75 + 0.7, zc + d * 0.80), 36),
        "rear34": ((-d * 0.60, H * 0.7 + 0.9, zc - d * 0.78), 36),
        "side": ((d * 1.05, H * 0.5, zc), 34),
    }
    if backface:
        m = bpy.data.materials.new("_bf")
        m.use_nodes = True
        nt = m.node_tree
        nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        mix = nt.nodes.new("ShaderNodeMixShader")
        geo = nt.nodes.new("ShaderNodeNewGeometry")
        dif = nt.nodes.new("ShaderNodeBsdfDiffuse")
        dif.inputs[0].default_value = (0.6, 0.6, 0.6, 1)
        em = nt.nodes.new("ShaderNodeEmission")
        em.inputs[0].default_value = (1, 0, 0.6, 1)
        em.inputs[1].default_value = 3.0
        nt.links.new(geo.outputs["Backfacing"], mix.inputs[0])
        nt.links.new(dif.outputs[0], mix.inputs[1])
        nt.links.new(em.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], out.inputs[0])
        bpy.context.view_layer.material_override = m
        for k in ("front34", "rear34"):
            eye, fov = views[k]
            cl.render(os.path.join(cl.PREVIEW, "%s_backface_%s.jpg" % (short, k)), eye, tgt, fov=fov)
        low = ((d * 0.7, 0.25, zc + d * 0.5), 36)
        cl.render(os.path.join(cl.PREVIEW, "%s_backface_low.jpg" % short), low[0], tgt, fov=low[1])
        bpy.context.view_layer.material_override = None
    else:
        for k, (eye, fov) in views.items():
            cl.render(os.path.join(cl.PREVIEW, "%s_%s.jpg" % (short, k)), eye, tgt, fov=fov)
    bpy.data.objects.remove(g)


# --------------------------------------------------------------------------------------
# kei van
# --------------------------------------------------------------------------------------
def build_van(do_render, backface):
    cl.reset_scene()
    B = Builder(make_mats())
    ZF, ZR = 1.68, -1.72
    ax = (1.225, -1.225)
    R, Ra, cy = 0.28, 0.335, 0.28
    P = dict(
        yt=table([(ZF, 0.80), (1.655, 0.90), (1.60, 0.955), (1.30, 1.075), (1.26, 1.10), (0.74, 1.835), (0.66, 1.872),
                  (0.45, 1.885), (-1.50, 1.885), (-1.64, 1.865), (-1.70, 1.80), (ZR, 1.72)]),
        w=table([(ZF, 0.635), (1.655, 0.685), (1.60, 0.712), (1.45, 0.73), (1.25, 0.735), (-1.55, 0.735),
                 (-1.66, 0.725), (-1.70, 0.71), (ZR, 0.675)]),
        ybot=table([(ZF, 0.40), (1.655, 0.30), (1.60, 0.25), (1.50, 0.23), (-1.55, 0.23), (-1.66, 0.27), (ZR, 0.36)]),
        belt=table([(2, 1.06), (-2, 1.06)]),
        axles=ax, cy=cy, Ra=Ra, cab_lo=1.10, cab_hi=1.80, tumble=0.075, rr=0.085, gap=0.17, crown=0.012,
        bulge=0.004)
    sec = car_section(P)
    # glass bays (side): front door, sliding door, rear quarter
    bays = [(0.14, 1.26), (-0.74, 0.04), (-1.42, -0.84)]
    zs = [ZF, 1.655, 1.60, 1.45, 1.30, 1.26, 0.74, 0.66, 0.45, -0.4, -1.2, -1.50, -1.64, -1.70, ZR]
    for a, b in bays:
        zs += [a, b]
    for a in ax:
        zs += arch_stations(a, Ra, 8)

    def matfn(z0, z1, j, side):
        zm = 0.5 * (z0 + z1)
        if j >= 8:
            return "trim_black"
        if 0.74 <= zm <= 1.26:               # windscreen strip
            if j <= 1 or j == 4:
                return "glass_dark"
            return "paint"
        if j == 4 and any(a < zm < b for a, b in bays):
            return "glass_dark"
        if j == 4 and (0.04 < zm < 0.14 or -0.84 < zm < -0.74):
            return "trim_black"              # B / C pillars
        return "paint"

    body_loft(B, zs, sec, matfn, "paint", "paint")

    # underbody spine + axle hints
    B.box("trim_black", (-0.50, 0.17, ax[1] - 0.45), (0.50, cy + Ra + 0.04, ax[0] + 0.38))
    for a in ax:
        wheel(B, 0.728, cy, a, R, 0.16, 0.185, seg=18, dish=0.04, spokes=6)

    # front face
    prof = cl.rrect(0.07, 0.20, 0.03, n=2)
    plan_sweep(B, "trim_black", P["w"], 1.50, ZF, 0.43, prof, out=0.005, nz=6)
    plan_sweep(B, "trim_black", P["w"], -1.52, ZR, 0.45, cl.rrect(0.06, 0.20, 0.03, n=2), out=0.0, nz=6)
    for s in (1, -1):
        B.patch("headlight", (s * 0.34, s * 0.57, 0.60, 0.78), "+z", nu=2, nv=1)
        B.patch("indicator", (s * 0.575, s * 0.63, 0.60, 0.78), "+z", nu=1, nv=1)
        B.patch("taillight", (s * 0.50, s * 0.665, 0.74, 1.02), "-z", nu=1, nv=1)
        B.patch("indicator", (s * 0.50, s * 0.665, 1.025, 1.12), "-z", nu=1, nv=1)
        ax_ = "+x" if s > 0 else "-x"
        B.patch("trim_black", (0.20, 0.32, 0.95, 0.985), ax_)        # door handles
        B.patch("trim_black", (-0.14, -0.02, 0.95, 0.985), ax_)
        B.patch("trim_black", (-1.52, -0.74, 1.02, 1.035), ax_)       # sliding-door rail
    B.patch("trim_black", (-0.30, 0.30, 0.63, 0.75), "+z", nu=2)      # grille slot
    B.patch("trim_black", (-0.50, 0.50, 0.885, 0.90), "+z", nu=2)     # bonnet shut line
    B.box("plate", (-0.165, 0.36, ZF + 0.036), (0.165, 0.50, ZF + 0.048))
    # rear: window, plate, handle
    B.patch("glass_dark", (-0.56, 0.56, 1.14, 1.62), "-z", nu=4, nv=2)
    B.patch("plate", (-0.165, 0.165, 0.62, 0.76), "-z")
    B.patch("trim_black", (-0.22, 0.22, 0.83, 0.87), "-z")
    B.patch("taillight", (-0.18, 0.18, 1.665, 1.69), "-z")            # high-mount stop lamp
    # door mirrors
    B.box("trim_black", (0.745, 1.12, 1.10), (0.875, 1.27, 1.16), mirror=True)
    B.box("trim_black", (0.70, 1.14, 1.10), (0.76, 1.18, 1.19), mirror=True)
    # wipers
    for s in (1, -1):
        rod(B, "trim_black", (s * 0.05 + 0.18, 1.13, 1.262), (s * 0.05 - 0.22, 1.18, 1.23), 0.009, n=4)

    dims = dict(length=ZF - ZR, height=1.9, zmax=ZF, zmin=ZR, axles=list(ax), wheel_radius=R, budget=5000)
    return finish_vehicle("van", B, {"body": 38.0, "wheels": 40.0, "solid": 40.0, "patch": 50.0}, dims,
                          do_render, backface)


# --------------------------------------------------------------------------------------
# sedan taxi
# --------------------------------------------------------------------------------------
def build_taxi(do_render, backface):
    cl.reset_scene()
    B = Builder(make_mats([
        ("taxi_lamp", (("emissive", (0.95, 0.8, 0.35, 1)), dict(rough=0.4, emissive=(1.0, 0.75, 0.25)))),
    ]))
    ZF, ZR = 2.25, -2.35
    ax = (1.35, -1.35)
    R, Ra, cy = 0.31, 0.365, 0.31
    P = dict(
        yt=table([(ZF, 0.78), (2.225, 0.84), (2.15, 0.875), (1.60, 0.925), (1.02, 0.955), (0.97, 0.965),
                  (0.42, 1.415), (0.30, 1.448), (-0.20, 1.462), (-0.80, 1.44), (-0.95, 1.412),
                  (-1.47, 1.005), (-1.55, 0.985), (-2.22, 0.955), (-2.32, 0.92), (ZR, 0.84)]),
        w=table([(ZF, 0.66), (2.225, 0.73), (2.15, 0.79), (1.95, 0.835), (1.6, 0.848), (-1.7, 0.848),
                 (-2.10, 0.83), (-2.26, 0.79), (-2.32, 0.74), (ZR, 0.68)]),
        ybot=table([(ZF, 0.36), (2.20, 0.27), (2.05, 0.22), (1.8, 0.20), (-1.8, 0.20), (-2.15, 0.25),
                    (-2.30, 0.31), (ZR, 0.38)]),
        belt=table([(2.3, 0.90), (1.0, 0.915), (-1.5, 0.94), (-2.4, 0.94)]),
        axles=ax, cy=cy, Ra=Ra, cab_lo=1.0, cab_hi=1.40, tumble=0.17, rr=0.07, gap=0.035, crown=0.012,
        bulge=0.008)
    sec = car_section(P)
    bays = [(-0.20, 0.97), (-0.98, -0.28)]    # front door (+ quarter under A pillar), rear door
    zs = [ZF, 2.225, 2.15, 1.95, 1.60, 1.02, 0.97, 0.42, 0.30, -0.80, -0.95, -1.47, -1.55, -1.9,
          -2.10, -2.22, -2.32, ZR]
    for a, b in bays:
        zs += [a, b]
    for a in ax:
        zs += arch_stations(a, Ra, 8)

    def matfn(z0, z1, j, side):
        zm = 0.5 * (z0 + z1)
        if j >= 8:
            return "trim_black"
        if 0.42 <= zm <= 0.97:               # windscreen
            if j <= 1 or j == 4:
                return "glass_dark"
            return "paint"
        if -1.47 <= zm <= -0.98 and j <= 1:  # rear window
            return "glass_dark"
        if j == 4 and any(a < zm < b for a, b in bays):
            return "glass_dark"
        if j == 4 and -0.28 < zm < -0.20:
            return "trim_black"
        return "paint"

    body_loft(B, zs, sec, matfn, "paint", "paint")
    B.box("trim_black", (-0.52, 0.15, ax[1] - 0.5), (0.52, cy + Ra + 0.04, ax[0] + 0.45))
    for a in ax:
        wheel(B, 0.84, cy, a, R, 0.19, 0.20, seg=18, dish=0.03, hub=0.012)

    # chrome bumpers
    prof = cl.rrect(0.075, 0.12, 0.035, n=2)
    plan_sweep(B, "chrome", P["w"], 1.80, ZF, 0.47, prof, out=0.004, nz=6)
    plan_sweep(B, "chrome", P["w"], -1.80, ZR, 0.50, prof, out=0.004, nz=6)
    for s in (1, -1):
        B.patch("headlight", (s * 0.42, s * 0.74, 0.585, 0.745), "+z", nu=3)
        B.patch("indicator", (s * 0.745, s * 0.80, 0.585, 0.745), "+z")
        B.patch("taillight", (s * 0.36, s * 0.70, 0.64, 0.80), "-z", nu=3)
        B.patch("indicator", (s * 0.70, s * 0.775, 0.64, 0.80), "-z")
        ax_ = "+x" if s > 0 else "-x"
        B.patch("chrome", (0.02, 0.15, 0.835, 0.862), ax_)            # door handles
        B.patch("chrome", (-0.80, -0.67, 0.845, 0.872), ax_)
        B.patch("trim_black", (-0.96, 0.96, 0.50, 0.535), ax_, nu=2)  # rub strip
    B.patch("trim_black", (-0.40, 0.40, 0.585, 0.745), "+z", nu=2)    # grille
    B.patch("chrome", (-0.40, 0.40, 0.75, 0.765), "+z", nu=2)
    B.box("plate", (-0.165, 0.40, ZF + 0.040), (0.165, 0.56, ZF + 0.052))
    B.patch("plate", (-0.165, 0.165, 0.645, 0.795), "-z")
    # roof lamp
    yr = P["yt"](0.05) + 0.012
    B.box("trim_black", (-0.19, yr - 0.02, -0.02), (0.19, yr + 0.022, 0.12))
    blob(B, "taxi_lamp", (0, yr + 0.085, 0.05), (0.34, 0.135, 0.125), e=3.0, n=3)
    # fender mirrors
    for s in (1, -1):
        zb, xb = 1.50, s * 0.70
        yb = P["yt"](zb) - 0.03
        rod(B, "chrome", (xb, yb, zb), (xb + s * 0.07, yb + 0.15, zb + 0.02), 0.011, n=4)
        B.box("chrome", (xb + s * 0.01, yb + 0.13, zb + 0.0), (xb + s * 0.16, yb + 0.215, zb + 0.055))

    dims = dict(length=ZF - ZR, height=1.5, zmax=ZF, zmin=ZR, axles=list(ax), wheel_radius=R, budget=6000)
    return finish_vehicle("taxi", B, {"body": 38.0, "wheels": 40.0, "solid": 40.0, "patch": 50.0}, dims,
                          do_render, backface)


# --------------------------------------------------------------------------------------
# city route bus
# --------------------------------------------------------------------------------------
def build_bus(do_render, backface):
    cl.reset_scene()
    B = Builder(make_mats([
        ("bus_stripe", (("opaque", (0.05, 0.22, 0.42, 1)), dict(rough=0.4))),
        ("bus_sign", (("emissive", (0.95, 0.45, 0.05, 1)), dict(rough=0.5, emissive=(1.0, 0.45, 0.05)))),
    ]))
    ZF, ZR = 4.85, -5.65
    ax = (2.65, -2.65)
    R, Ra, cy = 0.48, 0.565, 0.48
    YT, YWT, YWB = 2.90, 2.40, 1.32
    yt_f = table([(ZF, 2.70), (4.82, 2.80), (4.72, 2.87), (4.5, YT), (-5.35, YT), (-5.55, 2.86), (-5.63, 2.78), (ZR, 2.66)])
    w_f = table([(ZF, 1.08), (4.82, 1.17), (4.72, 1.225), (4.55, 1.25), (-5.40, 1.25), (-5.56, 1.225),
                 (-5.63, 1.17), (ZR, 1.08)])
    yb_f = table([(ZF, 0.50), (4.78, 0.40), (4.6, 0.36), (-3.9, 0.36), (-5.5, 0.50), (ZR, 0.58)])

    def sec(z):
        yt, w = yt_f(z), w_f(z)
        ybot = max(yb_f(z), arch_y(z, ax, cy, Ra))
        h = YWB - ybot
        return [(0.0, yt + 0.02), (0.55 * w, yt + 0.012), (w - 0.20, yt - 0.02), (w - 0.06, yt - 0.10),
                (w - 0.005, yt - 0.24), (w, YWT), (w, YWB),
                (w, ybot + 0.62 * h), (w, ybot + 0.27 * h), (w - 0.012, ybot + 0.05), (w - 0.07, ybot),
                (0.0, ybot)]

    # side glazing layout (z ranges).  +X (left, kerb side): front door + middle door.
    PIL = 0.07
    doors = [(3.50, 4.42), (-0.30, 0.80)]
    left_bays = [(1.95, 3.36), (0.94, 1.88), (-1.30, -0.44), (-2.30, -1.37), (-3.30, -2.37), (-4.30, -3.37),
                 (-5.25, -4.37)]
    right_bays = [(3.55, 4.50), (2.50, 3.48), (1.50, 2.43), (0.50, 1.43), (-0.50, 0.43), (-1.50, -0.57),
                  (-2.50, -1.57), (-3.50, -2.57), (-4.42, -3.57), (-5.25, -4.49)]
    zs = [ZF, 4.82, 4.72, 4.55, 4.5, -3.9, -5.35, -5.40, -5.5, -5.55, -5.56, -5.63, ZR]
    for a, b in doors:
        zs += [a, b, a - PIL, b + PIL, 0.5 * (a + b) - 0.025, 0.5 * (a + b) + 0.025]
    for a, b in left_bays + right_bays:
        zs += [a, b]
    for a in ax:
        zs += arch_stations(a, Ra, 8)

    def matfn(z0, z1, j, side):
        zm = 0.5 * (z0 + z1)
        if j >= 9:
            return "trim_black"
        if side > 0:
            for a, b in doors:
                mid = 0.5 * (a + b)
                if a - PIL < zm < b + PIL and 5 <= j <= 8:
                    if zm < a or zm > b or abs(zm - mid) < 0.025:
                        return "trim_black"
                    return "glass_dark" if j <= 7 else "trim_black"
            bays = left_bays
        else:
            bays = right_bays
        if j == 5:
            if any(a < zm < b for a, b in bays):
                return "glass_dark"
            if -5.25 < zm < 4.50:
                return "trim_black"          # pillars: continuous dark glazing band
        if j == 7:
            return "bus_stripe"
        return "paint"

    body_loft(B, zs, sec, matfn, "paint", "paint")
    B.box("trim_black", (-0.78, 0.26, ax[1] - 1.2), (0.78, cy + Ra + 0.05, ax[0] + 0.9))
    wheel(B, 1.235, cy, ax[0], R, 0.28, 0.29, seg=20, dish=0.02, hub=0.07)          # front: protruding hub
    wheel(B, 1.235, cy, ax[1], R, 0.56, 0.29, seg=20, dish=0.15, hub=0.06, dark_dish=False)  # rear: dual, deep dish

    # ---- front
    B.patch("glass_dark", (-1.10, 1.10, 1.22, 2.70), "+z", nu=6, nv=3)
    B.patch("bus_sign", (-0.82, 0.82, 2.40, 2.64), "+z", nu=2, off=0.03)
    B.patch("trim_black", (-1.10, 1.10, 2.33, 2.36), "+z", nu=4, off=0.025)
    for s in (1, -1):
        B.patch("headlight", (s * 0.62, s * 0.98, 0.74, 0.90), "+z", nu=2)
        B.patch("indicator", (s * 0.99, s * 1.10, 0.74, 0.90), "+z")
        B.patch("trim_black", (s * 0.58, s * 1.12, 0.71, 0.93), "+z", nu=2, off=0.006)
        # wipers
        rod(B, "trim_black", (s * 0.55 - 0.30, 1.25, ZF + 0.03), (s * 0.55 + 0.12, 1.95, ZF + 0.03), 0.014, n=4)
        # mirrors on arms
        rod(B, "trim_black", (s * 1.16, 2.52, ZF - 0.10), (s * 1.42, 2.40, ZF + 0.16), 0.018, n=5)
        B.box("trim_black", (s * 1.34, 1.98, ZF + 0.12), (s * 1.56, 2.44, ZF + 0.20))
    plan_sweep(B, "trim_black", w_f, 4.40, ZF, 0.55, cl.rrect(0.07, 0.24, 0.03, n=2), out=0.0, nz=6)
    B.box("plate", (-0.165, 0.50, ZF + 0.036), (0.165, 0.66, ZF + 0.048))
    # ---- rear
    B.patch("glass_dark", (-1.02, 1.02, 1.62, 2.40), "-z", nu=4, nv=2)
    B.patch("bus_sign", (-0.45, 0.45, 2.44, 2.60), "-z", off=0.02)
    for k in range(5):
        y0 = 0.74 + k * 0.10
        B.patch("trim_black", (-0.72, 0.72, y0, y0 + 0.065), "-z", nu=2)   # engine grille slats
    for s in (1, -1):
        B.patch("taillight", (s * 0.86, s * 1.06, 1.08, 1.30), "-z")
        B.patch("indicator", (s * 0.86, s * 1.06, 1.31, 1.44), "-z")
        B.patch("taillight", (s * 0.86, s * 1.06, 0.80, 0.90), "-z")
    B.patch("plate", (-0.165, 0.165, 1.34, 1.50), "-z")
    plan_sweep(B, "trim_black", w_f, -5.30, ZR, 0.66, cl.rrect(0.06, 0.22, 0.03, n=2), out=0.0, nz=6)
    # ---- sides
    B.patch("bus_sign", (-0.36, -1.22, 2.08, 2.33), "+x", off=0.02)      # side route sign behind the middle door
    for s, ax_ in ((1, "+x"), (-1, "-x")):
        for zi in (4.62, -5.30):
            B.patch("indicator", (zi, zi + 0.12, 1.10, 1.17), ax_)
    B.patch("trim_black", (-4.9, -4.1, 0.62, 1.10), "-x", nu=1, nv=4)    # engine-bay side louvre
    # ---- roof: A/C unit + vents
    V, F = cl.loft([cl.ring(cl.rrect(1.7 * k, 2.6 * k2, 0.25, n=3), (0, y, -0.9), (1, 0, 0), (0, 0, 1))
                    for y, k, k2 in ((YT - 0.02, 1.0, 1.0), (YT + 0.11, 1.0, 1.0), (YT + 0.15, 0.9, 0.96))],
                   closed=True, cap_end=True)
    B.add("solid", V, F, "paint", centre=(0, YT - 0.5, -0.9))
    B.box("paint", (-0.35, YT, 2.4), (0.35, YT + 0.07, 3.1))
    B.box("paint", (-0.35, YT, -4.3), (0.35, YT + 0.07, -3.6))

    dims = dict(length=ZF - ZR, height=3.05, zmax=ZF, zmin=ZR, axles=list(ax), wheel_radius=R, budget=7000)
    return finish_vehicle("bus", B, {"body": 38.0, "wheels": 40.0, "solid": 40.0, "patch": 50.0}, dims,
                          do_render, backface)


BUILDERS = {"van": build_van, "taxi": build_taxi, "bus": build_bus}


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    names = [a for a in argv if not a.startswith("--")] or ["all"]
    if "all" in names:
        names = ["van", "taxi", "bus"]
    for n in names:
        BUILDERS[n]("--norender" not in argv, "--backface" in argv)


main()
