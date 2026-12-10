"""Player car INTERIOR -> web/assets/models/car_interior.umsh + car_interior.json

    /opt/blender/blender -b -P tools/blender/car/build_interior.py -- [--norender] [--views pass,pass_left,...]

Run tools/blender/car/tex_interior.py first (textures) and build_body.py (the previews load
car_body.umsh).  Contract space: metres, +Y up, +Z forward, +X = car's LEFT; RHD, driver at x<0,
the player camera sits at passenger_eye.  Every dimension comes from anchors_plan.json.

Cabin shell = the outer B-spline body (body_geom) offset inward (doors 0.13 m, roof 0.08 m) with
the window openings cut by the SAME parameter-space regions as the glass, plus reveal walls back
to the glass, so trim, headliner and pillars match the body exactly.  Dashboard = loft of blended
(z, y) sections across x, trimmed with exact implicit cuts (accent band, glovebox, airbag seam).
Seats are lofts of profiled sections (bolsters + seam grooves).  Open surfaces are oriented toward
the cabin, solids by signed volume.  AO is ray-cast into vertex colours (body skin included).
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import bpy  # noqa: E402
import numpy as np  # noqa: E402

import body_geom as bg  # noqa: E402
import body_surface as bs  # noqa: E402
import carlib as cl  # noqa: E402
import wslib as ws  # noqa: E402

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
DO_RENDER = "--norender" not in ARGS
VIEWS = ARGS[ARGS.index("--views") + 1].split(",") if "--views" in ARGS else ["pass", "pass_left", "pass_right", "pass_back", "driver"]

A = bg.anchors_plan()
EYE = np.array(A["passenger_eye"])
FLOOR_Y = A["seat"]["floor_y"]
cl.reset_scene()

# --------------------------------------------------------------------------------------
# materials
# --------------------------------------------------------------------------------------
G = "car_dash_grain"
FAB = "car_seat_fabric"
M = {
    "dash_top": cl.mat("dash_top", color=cl.srgb(54, 54, 57), rough=0.72, texture=G),
    "dash_accent": cl.mat("dash_accent", color=cl.srgb(178, 168, 152), rough=0.62, texture=G),
    "trim_dark": cl.mat("trim_dark", color=cl.srgb(64, 64, 67), rough=0.66, texture=G),
    "trim_light": cl.mat("trim_light", color=cl.srgb(170, 168, 162), rough=0.7, texture=G),
    "headliner": cl.mat("headliner", color=cl.srgb(196, 193, 186), rough=0.95, texture=FAB),
    "door_fabric": cl.mat("door_fabric", color=cl.srgb(120, 118, 114), rough=0.95, texture=FAB),
    "seat": cl.mat("seat", color=cl.srgb(58, 58, 61), rough=0.95, texture=FAB),
    "seat_insert": cl.mat("seat_insert", color=cl.srgb(128, 125, 120), rough=0.95, texture=FAB),
    "carpet": cl.mat("carpet", color=cl.srgb(40, 40, 42), rough=1.0, texture="car_carpet"),
    "satin": cl.mat("satin", color=cl.srgb(168, 170, 174), rough=0.32, metal=0.85),
    "chrome": cl.mat("chrome_in", color=(0.78, 0.78, 0.8, 1), rough=0.15, metal=1.0),
    "gloss_black": cl.mat("gloss_black", color=cl.srgb(10, 10, 12), rough=0.12),
    "rubber": cl.mat("rubber", color=cl.srgb(24, 24, 25), rough=0.9),
    "belt": cl.mat("belt", color=cl.srgb(38, 38, 40), rough=0.8, texture=FAB),
    "vent": cl.mat("vent", color=cl.srgb(14, 14, 15), rough=0.6),
    "gap": cl.mat("gap_in", color=(0.006, 0.006, 0.006, 1), rough=0.9),
    "leather": cl.mat("leather", color=cl.srgb(26, 26, 27), rough=0.6, texture=G),
    "mirror": cl.mat("mirror_in", color=(0.62, 0.64, 0.66, 1), rough=0.03, metal=1.0),
    "cluster": cl.mat("cluster", "emissive", (1, 1, 1, 1), rough=0.45, emissive=(0.05, 0.055, 0.06), texture="car_displays"),
    "screen": cl.mat("screen", "emissive", (1, 1, 1, 1), rough=0.2, emissive=(0.05, 0.055, 0.065), texture="car_displays"),
    "lamp": cl.mat("roof_lamp", color=cl.srgb(225, 222, 210), rough=0.4),
}
UVS = {"dash_top": 6.0, "dash_accent": 6.0, "trim_dark": 6.0, "trim_light": 6.0, "headliner": 3.0, "door_fabric": 4.0,
       "seat": 4.0, "seat_insert": 4.0, "carpet": 2.5, "belt": 12.0, "leather": 8.0}
objs = []


def add(name, V, F, mat, smooth=True, sharp=35, uv=None, weld=None):
    o = cl.add_obj(name, V, F, M[mat], smooth=smooth, sharp=sharp, uv=uv, weld=weld,
                   uvbox=UVS.get(mat) if uv is None else None)
    objs.append(o)
    return o


def add_labeled(name, P, T, lab, names, sharp=35, weld=1e-5):
    """triangle mesh with per-triangle label -> material (name -> M key)"""
    o = cl.tmesh_obj(name, P, T, lab, names, {n: M[n] for n in names}, weld=weld, sharp=sharp)
    if any(UVS.get(n) for n in names):
        cl.uv_box(o, 5.0)
    objs.append(o)
    return o


def solid(V, F):
    return ws.outward(V, F)


def facing(V, F, target=EYE):
    """orient every face of an open surface toward a point (default: the passenger eye)"""
    t = np.asarray(target, dtype=np.float64)
    return ws.orient_by(V, F, lambda c: t - c)


def facing_dir(V, F, d):
    d = np.asarray(d, dtype=np.float64)
    return ws.orient_by(V, F, lambda c: d)


def rbox(center, size, r, n=3, axis="x", R=None):
    """rounded box (rounded-rect section normal to `axis`), optional rotation R about center"""
    sx, sy, sz = size
    if axis == "x":
        prof = cl.rrect(sz, sy, r, n)
        rings = [np.stack([np.full(len(prof), t), prof[:, 1], prof[:, 0]], 1) for t in (-sx / 2, sx / 2)]
    elif axis == "z":
        prof = cl.rrect(sx, sy, r, n)
        rings = [np.stack([prof[:, 0], prof[:, 1], np.full(len(prof), t)], 1) for t in (-sz / 2, sz / 2)]
    else:
        prof = cl.rrect(sx, sz, r, n)
        rings = [np.stack([prof[:, 0], np.full(len(prof), t), prof[:, 1]], 1) for t in (-sy / 2, sy / 2)]
    V, F = cl.loft(rings, cap_start=True, cap_end=True)
    if R is not None:
        V = V @ np.asarray(R).T
    return solid(V + np.asarray(center), F)


def frame(n, up_hint=(0, 1, 0)):
    """orthonormal (right, up) for a plane with normal n; 'right' = up x n"""
    n = np.asarray(n, dtype=np.float64)
    n = n / np.linalg.norm(n)
    up = np.asarray(up_hint, dtype=np.float64)
    up = up - n * up.dot(n)
    if np.linalg.norm(up) < 1e-6:
        up = np.array([0.0, 0.0, 1.0]) - n * n[2]
    up /= np.linalg.norm(up)
    rt = np.cross(up, n)
    return rt, up


def plate(center, n, w, h, r, depth, up_hint=(0, 1, 0), nseg=3, taper=0.0):
    """rounded plate extruded from the surface along n (back face 'depth' behind center)"""
    rt, up = frame(n, up_hint)
    pr = cl.rrect(w, h, r, nseg)
    pr2 = cl.rrect(max(w - 2 * taper, 1e-3), max(h - 2 * taper, 1e-3), max(r - taper, 1e-4), nseg)
    c = np.asarray(center, dtype=np.float64)
    nn = np.asarray(n, dtype=np.float64) / np.linalg.norm(n)
    back = c - nn * depth
    rings = [back + pr[:, :1] * rt + pr[:, 1:2] * up, c + pr2[:, :1] * rt + pr2[:, 1:2] * up]
    return solid(*cl.loft(rings, cap_start=True, cap_end=True))


def quad_uv(center, n, w, h, rect, up_hint=(0, 1, 0), flip_u=False):
    """flat quad facing n with UVs from an image rect (u0, v0_top, u1, v1_bottom)"""
    rt, up = frame(n, up_hint)
    if flip_u:
        rt = -rt
    c = np.asarray(center, dtype=np.float64)
    V = np.array([c - rt * w / 2 - up * h / 2, c + rt * w / 2 - up * h / 2, c + rt * w / 2 + up * h / 2,
                  c - rt * w / 2 + up * h / 2])
    u0, v0, u1, v1 = rect
    uv = np.array([(u0, 1 - v1), (u1, 1 - v1), (u1, 1 - v0), (u0, 1 - v0)])
    F = [(0, 1, 2, 3)]
    nf = np.cross(V[1] - V[0], V[2] - V[0])
    if np.dot(nf, n) < 0:
        F = [(0, 3, 2, 1)]
    return V, F, uv


class LMesh(bs.TMesh):
    """plain triangle mesh with exact implicit cuts (body_surface.TMesh with dummy params)"""

    def __init__(self, P, T):
        P = np.asarray(P, dtype=np.float64)
        z = np.zeros(len(P))
        super().__init__(P, np.tile([0.0, 1.0, 0.0], (len(P), 1)), z, z.copy(), z + 1, z + 1, T)


def tris(F):
    out = []
    for f in F:
        for k in range(1, len(f) - 1):
            out.append((f[0], f[k], f[k + 1]))
    return np.array(out, dtype=np.int64)


def sstep(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0.0, 1.0)
    return t * t * (3 - 2 * t)


def rrect_sdf(px, py, cx, cy, w, h, r):
    qx = np.abs(px - cx) - (w / 2 - r)
    qy = np.abs(py - cy) - (h / 2 - r)
    return np.hypot(np.maximum(qx, 0), np.maximum(qy, 0)) + np.minimum(np.maximum(qx, qy), 0) - r


# ======================================================================================
# 1. cabin shell (offset of the outer body) + window reveals + sill strips
# ======================================================================================
def glass_sdf(q):
    return bg.union(bg.R_windscreen(q), bg.R_backlight(q), bg.R_side_glass(q))


sh = bg.mirrored(bg.half_mesh(9, 8))
ins = sh.cut(glass_sdf)
sh.keep(~ins)
SV_BOT, SU_FRONT = 4.6, 6.45
ins = sh.cut(lambda q: np.maximum(bg.su_ge(q, SU_FRONT), bg.sv_ge(q, SV_BOT)))
sh.keep(ins)
# labels (parameter space; doors: front 6.72..9.98, rear 10.02..11.62)
sh.names = ["trim_dark"]
sh.paint(lambda q: bg.sv_ge(q, 10.95), "headliner")
sh.paint(lambda q: np.maximum(bg.sv_ge(q, 8.55), bg.sv_le(q, 10.95)), "trim_light")
door_su = lambda q: bg.union(bg.rect(q, 6.85, 9.85, 0, 100), bg.rect(q, 10.2, 11.5, 0, 100))  # noqa: E731
sh.paint(lambda q: np.maximum(door_su(q), np.maximum(bg.sv_ge(q, 6.05), bg.sv_le(q, 7.45))), "door_fabric")
for s0 in (6.74, 10.0, 11.62):
    sh.paint(lambda q, s0=s0: np.maximum(np.abs((q.SU - s0) * q.ku) - 0.003, bg.sv_le(q, 8.55)), "gap")
# offset inward: doors 0.13, roof 0.07..0.08
ny = np.clip(sh.N[:, 1], 0.0, 1.0)
D = 0.13 - 0.058 * ny ** 2
# slimmer pillars / roof rail above the belt (a thick door below it)
up_ = sstep(8.45, 8.95, sh.SV)
D = D * (1 - up_) + np.minimum(D, 0.072) * up_
Pin = sh.P - sh.N * D[:, None]
used, Tsh, lab = sh.compact()
shell_obj = add_labeled("cabin_shell", Pin[used], Tsh[:, ::-1], lab, sh.names, sharp=50)

# reveals: glass edge (6 mm in from the skin) -> shell edge, facing into the opening
be = sh.boundary_edges(np.ones(len(sh.T), dtype=bool))
gv = glass_sdf(sh)
bsel = (np.abs(gv[be[:, 0]]) < 2e-3) & (np.abs(gv[be[:, 1]]) < 2e-3)
ge = be[bsel]
a, b = ge[:, 0], ge[:, 1]
pa_o, pb_o = sh.P[a] - sh.N[a] * 0.006, sh.P[b] - sh.N[b] * 0.006
pa_i, pb_i = Pin[a], Pin[b]
k = len(a)
Vr = np.concatenate([pa_o, pb_o, pb_i, pa_i])
Fr = []
for i in range(k):
    e = sh.P[b[i]] - sh.P[a[i]]
    hole = np.cross(e, sh.N[a[i]])           # outward-CCW boundary: the opening lies to the right
    f = (i, k + i, 2 * k + i, 3 * k + i)
    nrm = np.cross(Vr[f[1]] - Vr[f[0]], Vr[f[2]] - Vr[f[0]])
    Fr.append(f if np.dot(nrm, hole) >= 0 else f[::-1])
add("reveal", Vr, Fr, "trim_dark", sharp=60)

# sill strips: shell bottom edge -> floor, facing the cabin
bsel = (np.abs((sh.SV[be[:, 0]] - SV_BOT)) < 1e-3) & (np.abs((sh.SV[be[:, 1]] - SV_BOT)) < 1e-3)
se = be[bsel]


def floor_y_at(z):
    return np.where(z < -1.02, 0.45, FLOOR_Y)


p0, p1 = Pin[se[:, 0]], Pin[se[:, 1]]
q0, q1 = p0.copy(), p1.copy()
q0[:, 1] = floor_y_at(p0[:, 2]) - 0.01
q1[:, 1] = floor_y_at(p1[:, 2]) - 0.01
q0[:, 0] -= np.sign(q0[:, 0]) * 0.01
q1[:, 0] -= np.sign(q1[:, 0]) * 0.01
k = len(se)
Vs = np.concatenate([p0, p1, q1, q0])
Fs = [(i, k + i, 2 * k + i, 3 * k + i) for i in range(k)]
Vs, Fs = ws.orient_by(Vs, Fs, lambda c: np.array([-np.sign(c[0]), 0.3, 0.0]))
sill_obj = add("sill", Vs, Fs, "trim_dark", sharp=50)
shell_bvh = ws.bvh_of([shell_obj, sill_obj])


def shell_hit(origin, direction):
    p, n = ws.ray_car(shell_bvh, origin, direction, 3.0)
    if p is None:
        raise RuntimeError("shell ray missed %r" % (origin,))
    n = n / np.linalg.norm(n)
    if np.dot(n, direction) > 0:
        n = -n
    return p, n


# ======================================================================================
# 2. floor (carpet), firewall, kick panels, rear wheelhouses, cargo floor, parcel shelf
# ======================================================================================
xs = np.concatenate([np.linspace(-0.735, -0.2, 14), np.linspace(-0.18, 0.18, 19), np.linspace(0.2, 0.735, 14)])
zs = np.concatenate([np.linspace(0.97, -0.98, 70), np.linspace(-1.0, -1.06, 4), np.linspace(-1.08, -1.82, 16)])


def floor_h(x, z):
    y = np.full(np.broadcast(x, z).shape, FLOOR_Y)
    toe = np.clip(z - 0.76, 0, None) * 0.91
    y = y + np.minimum(toe, 0.22)
    tun_h = 0.095 * sstep(-1.0, -0.6, z) * (1 - 0.2 * sstep(0.6, 0.95, z))
    y = y + tun_h * (1 - sstep(0.07, 0.15, np.abs(x)))
    y = np.where(z < -1.02, 0.45 + 0.0 * x, y)
    y = np.where((z < -0.99) & (z >= -1.02), FLOOR_Y + (0.45 - FLOOR_Y) * sstep(-0.99, -1.02, z), y)
    return y


X, Z = np.meshgrid(xs, zs, indexing="ij")
Y = floor_h(X, Z)
Vf = np.stack([X, Y, Z], -1).reshape(-1, 3)
Ff = cl.grid_faces(len(xs), len(zs))
Vf, Ff = facing_dir(Vf, Ff, (0, 1, 0))
add("floor", Vf, Ff, "carpet", sharp=60)
# firewall / under-dash closure
Vw = np.array([[-0.735, 0.44, 0.965], [0.735, 0.44, 0.965], [0.735, 0.66, 0.965], [-0.735, 0.66, 0.965]])
add("firewall", *facing_dir(Vw, [(0, 1, 2, 3)], (0, 0, -1)), "carpet", smooth=False)
# kick panels (between dash end and sill, ahead of the doors)
for sx in (1, -1):
    V = np.array([[sx * 0.722, FLOOR_Y - 0.01, 0.60], [sx * 0.722, FLOOR_Y - 0.01, 0.97],
                  [sx * 0.722, 0.62, 0.97], [sx * 0.722, 0.62, 0.60]])
    add("kick", *facing_dir(V, [(0, 1, 2, 3)], (-sx, 0, 0)), "trim_dark", smooth=False)
    # rear wheelhouse hump in the cargo area
    add("wheelhouse", *rbox((sx * 0.64, 0.55, -1.33), (0.18, 0.22, 0.70), 0.06, n=4, axis="z"), "trim_dark", sharp=50)
# parcel shelf
add("parcel_shelf", *rbox((0, 0.975, -1.42), (1.42, 0.02, 0.64), 0.008, axis="y"), "trim_dark", sharp=50)

# ======================================================================================
# 3. dashboard
# ======================================================================================
P_PASS = [(1.10, .975), (0.92, .993), (0.74, 1.004), (0.625, 0.996), (0.582, 0.968), (0.564, 0.905), (0.566, 0.83),
          (0.585, 0.74), (0.63, 0.645), (0.70, 0.57), (0.95, 0.525)]
P_DRV = [(1.10, .975), (0.92, .993), (0.80, 1.0), (0.757, 0.992), (0.737, 0.955), (0.717, 0.895), (0.69, 0.83),
         (0.676, 0.75), (0.70, 0.65), (0.76, 0.575), (0.95, 0.525)]
P_CTR = [(1.10, .975), (0.92, .993), (0.74, 1.004), (0.625, 0.996), (0.584, 0.968), (0.562, 0.905), (0.556, 0.80),
         (0.565, 0.68), (0.585, 0.56), (0.615, 0.44), (0.95, 0.40)]


def dash_section(x):
    wd = 1.0 - sstep(-0.175, -0.13, x)
    wc = 1.0 - sstep(0.085, 0.135, abs(x))
    wc = wc * (1 - wd)
    wp = 1.0 - wd - wc
    P = np.array(P_PASS) * wp + np.array(P_DRV) * wd + np.array(P_CTR) * wc
    # ends roll off slightly toward the doors
    e = sstep(0.62, 0.735, abs(x))
    P[3:6, 0] += 0.03 * e
    return cl.catmull(P, 5)


DX = np.concatenate([np.linspace(-0.735, -0.62, 4), np.linspace(-0.60, 0.60, 61), np.linspace(0.62, 0.735, 4)])
rings = []
for x in DX:
    s = dash_section(x)
    rings.append(np.stack([np.full(len(s), x), s[:, 1], s[:, 0]], 1))
R = np.array(rings)
nk = R.shape[1]
Vd = R.reshape(-1, 3)
Fd = cl.grid_faces(len(DX), nk)
# end caps (flat, toward the doors) - fan from the section centroid
for i, sx in ((0, -1), (len(DX) - 1, 1)):
    c = len(Vd)
    Vd = np.concatenate([Vd, R[i].mean(axis=0, keepdims=True)])
    Fd += [(c, i * nk + j, i * nk + j + 1) for j in range(nk - 1)]
# the loft is consistently wound: one global flip so the face side looks into the cabin
ng = len(cl.grid_faces(len(DX), nk))
dots = [np.dot(ws.face_normal(Vd[list(f)]), (0.0, 0.6, -1.0)) for f in Fd[:ng]]
if np.sum(dots) < 0:
    Fd = cl.flip(Fd[:ng]) + Fd[ng:]
Fd = Fd[:ng] + ws.orient_by(Vd, Fd[ng:], lambda c: np.array([np.sign(c[0]), 0.0, 0.0]))[1]
dm = LMesh(Vd, tris(Fd))
dm.names = ["trim_dark"]
dm.paint(lambda q: (0.962 - q.P[:, 1]), "dash_top")
# accent band across passenger + centre face, with a satin line under it
band = lambda q: np.maximum(np.abs(q.P[:, 1] - 0.872) - 0.034, np.maximum(-0.125 - q.P[:, 0], q.P[:, 2] - 0.66))  # noqa
dm.paint(band, "dash_accent", only=["trim_dark"])
dm.paint(lambda q: np.maximum(np.abs(q.P[:, 1] - 0.835) - 0.0035, np.maximum(-0.125 - q.P[:, 0], q.P[:, 2] - 0.66)),
         "satin")
# glovebox outline + airbag seam (thin gaps)
glove = lambda q: np.maximum(np.abs(rrect_sdf(q.P[:, 0], q.P[:, 1], 0.40, 0.712, 0.44, 0.15, 0.025)) - 0.0016,  # noqa
                             q.P[:, 2] - 0.68)
dm.paint(glove, "gap")
seam = lambda q: np.maximum(np.abs(rrect_sdf(q.P[:, 0], q.P[:, 2], 0.37, 0.78, 0.36, 0.17, 0.03)) - 0.0012,  # noqa
                            0.975 - q.P[:, 1])
dm.paint(seam, "gap")
# windscreen defroster slots along the front of the dash top
defrost = lambda q: np.maximum.reduce([np.abs(q.P[:, 2] - 0.985) - 0.011, np.abs(q.P[:, 0]) - 0.52,  # noqa: E731
                                       np.abs(np.mod(q.P[:, 0] / 0.022, 1.0) - 0.5) * 0.022 - 0.0065, 0.95 - q.P[:, 1]])
dm.paint(defrost, "vent")
used, Td, labd = dm.compact()
dash_obj = add_labeled("dash", dm.P[used], Td, labd, dm.names, sharp=40)
dash_bvh = ws.bvh_of([dash_obj])


def dash_hit(x, y, z0=0.3):
    p, n = ws.ray_car(dash_bvh, (x, y, z0), (0.0, 0.0, 1.0), 2.0)
    if p is None:
        raise RuntimeError("dash ray missed %r" % ((x, y),))
    n = n / np.linalg.norm(n)
    if n[2] > 0:
        n = -n
    return p, n


# glovebox handle (satin pull) + lock
p, n = dash_hit(0.40, 0.765)
add("glove_handle", *plate(p + n * 0.006, n, 0.11, 0.022, 0.008, 0.008), "satin", sharp=40)
add("glove_recess", *plate(p + n * 0.0012, n, 0.125, 0.034, 0.012, 0.004), "gap", sharp=40)


# ---------------- air vents (bezel + dark back + slats) ----------------
def vent(x, y, w, h, r=0.012, slats=4):
    p, n = dash_hit(x, y)
    rt, up = frame(n)
    ring_o = cl.rrect(w + 0.016, h + 0.016, r + 0.008, 4)
    ring_i = cl.rrect(w, h, r, 4)
    c0 = p + n * 0.004
    rings = [p - n * 0.004 + ring_o[:, :1] * rt + ring_o[:, 1:2] * up, c0 + ring_o[:, :1] * rt + ring_o[:, 1:2] * up,
             c0 + ring_i[:, :1] * rt + ring_i[:, 1:2] * up, p - n * 0.025 + ring_i[:, :1] * rt + ring_i[:, 1:2] * up]
    # per ring band: outer wall faces out, front face faces n, inner tunnel faces inward
    V, F = cl.loft(rings, closed=True)
    Fo = []
    nr = len(ring_o)
    for f in F:
        ri = min(f) // nr          # 0: outer side wall, 1: front face, 2: inner tunnel
        P4 = V[list(f)]
        nf = ws.face_normal(P4)
        cen = P4.mean(axis=0)
        if ri == 0:
            want = (cen - p) - n * np.dot(cen - p, n)
        elif ri == 1:
            want = n
        else:
            want = -((cen - p) - n * np.dot(cen - p, n))
        Fo.append(tuple(f) if np.dot(nf, want) >= 0 else tuple(reversed(f)))
    add("vent_bezel", V, Fo, "satin", sharp=40)
    back = p - n * 0.024
    Vb = np.array([back - rt * w / 2 - up * h / 2, back + rt * w / 2 - up * h / 2, back + rt * w / 2 + up * h / 2,
                   back - rt * w / 2 + up * h / 2])
    add("vent_back", *facing_dir(Vb, [(0, 1, 2, 3)], n), "vent", smooth=False)
    for k in range(slats):
        t = (k + 0.5) / slats - 0.5
        c = p - n * 0.012 + up * (t * h * 0.9)
        Rm = np.stack([rt, np.cos(0.25) * up + np.sin(0.25) * n, np.cos(0.25) * n - np.sin(0.25) * up], 1)
        add("vent_slat", *rbox(c, (w - 0.004, 0.003, 0.02), 0.0012, n=1, axis="x", R=Rm @ np.eye(3)), "vent", sharp=40)


vent(0.080, 0.872, 0.085, 0.052)
vent(-0.080, 0.872, 0.085, 0.052)
vent(0.630, 0.905, 0.095, 0.05, r=0.02)
vent(-0.640, 0.905, 0.095, 0.05, r=0.02)

# ---------------- climate panel (gloss black) with three knobs + hazard ----------------
p, n = dash_hit(0.0, 0.765)
add("climate_panel", *plate(p + n * 0.004, n, 0.235, 0.075, 0.015, 0.01), "gloss_black", sharp=40)
rt, up = frame(n)
for dx in (-0.075, 0.0, 0.075):
    c = p + n * 0.004 + rt * dx
    Vk, Fk = ws.lathe_x([(0.0, 0.0), (0.0, 0.021), (0.016, 0.021), (0.019, 0.018), (0.019, 0.0)], 20)
    Vk = solid(Vk, Fk)[0]
    Rk = np.stack([n, rt, up], 1)
    Vk = Vk @ Rk.T + c
    add("knob", Vk, solid(Vk, Fk)[1], "satin" if dx else "gloss_black", sharp=40)
c = p + n * 0.006 + up * 0.055
add("hazard", *plate(c, n, 0.04, 0.018, 0.005, 0.006), "rubber", sharp=40)

# ---------------- instrument cluster binnacle + face ----------------
CC = np.array(A["cluster_center"], dtype=np.float64)
DEYE = np.array(A["driver_eye"], dtype=np.float64)
cn = (DEYE - CC) / np.linalg.norm(DEYE - CC)
rt, up = frame(cn)
o_ = cl.rrect(0.40, 0.19, 0.06, 6)
i_ = cl.rrect(0.315, 0.152, 0.045, 6)


def ringp(c, pr):
    return c + pr[:, :1] * rt + pr[:, 1:2] * up


rings = [ringp(CC - cn * 0.07, o_), ringp(CC + cn * 0.085, o_ * [1.0, 0.96]), ringp(CC + cn * 0.095, i_ * [1.04, 1.04]),
         ringp(CC + cn * 0.004, i_)]
V, F = cl.loft(rings, closed=True)
nr = len(o_)
Fo = []
for f in F:
    ri = min(f) // nr
    P4 = V[list(f)]
    nf = ws.face_normal(P4)
    cen = P4.mean(axis=0)
    radial = (cen - CC) - cn * np.dot(cen - CC, cn)
    want = radial if ri == 0 else (cn if ri == 1 else -radial)
    Fo.append(tuple(f) if np.dot(nf, want) >= 0 else tuple(reversed(f)))
add("binnacle", V, Fo, "dash_top", sharp=50)
Vb, Fb = cl.disc(ringp(CC + cn * 0.003, i_))
add("cluster_back", *facing_dir(Vb, Fb, cn), "gloss_black", smooth=False)
Vq, Fq, uvq = quad_uv(CC + cn * 0.005, cn, 0.29, 0.142, (0.0, 0.0, 1.0, 0.5))
add("cluster", Vq, Fq, "cluster", smooth=False, uv=uvq)

# ---------------- centre screen (floating tablet) ----------------
SC = np.array([0.0, 1.072, 0.632])
sn = np.array([0.0, math.sin(math.radians(14)), -math.cos(math.radians(14))])
srt, sup = frame(sn)
Rs = np.stack([srt, sup, sn], 1)
add("screen_body", *rbox(SC - sn * 0.012, (0.245, 0.148, 0.022), 0.012, n=3, axis="z", R=Rs), "gloss_black", sharp=40)
Vq, Fq, uvq = quad_uv(SC + sn * 0.0005, sn, 0.226, 0.122, (0.0, 0.5, 1.0, 1.0))
add("screen", Vq, Fq, "screen", smooth=False, uv=uvq)
add("screen_stand", *rbox((0.0, 1.0, 0.66), (0.09, 0.05, 0.05), 0.01, axis="x"), "gloss_black", sharp=40)

# ---------------- steering column shroud + stalks ----------------
SP = np.array(A["steering_pivot"], dtype=np.float64)
SA = np.array(A["steering_axis"], dtype=np.float64)
SA /= np.linalg.norm(SA)
fwd = -SA
art, aup = frame(SA)
rings = []
for t, w, h in ((0.105, 0.100, 0.090), (0.13, 0.115, 0.105), (0.22, 0.13, 0.125), (0.34, 0.14, 0.14)):
    pr = cl.rrect(w, h, 0.035, 4)
    rings.append(SP + fwd * t + pr[:, :1] * art + pr[:, 1:2] * aup)
add("column", *solid(*cl.loft(rings, cap_start=True, cap_end=True)), "trim_dark", sharp=40)
for sx in (1, -1):
    base = SP + fwd * 0.14 + art * (-sx * 0.055)      # art points to car -x
    tip = base + np.array([sx * 0.13, 0.01, -0.035])
    add("stalk", *solid(*cl.tube(np.array([base, (base + tip) / 2, tip]), [0.007, 0.006, 0.0075], n=8)), "trim_dark",
        sharp=50)

# ---------------- rear-view mirror, sun visors, roof console, grab handles, dome lamp ----------------
mc = np.array([0.0, 1.335, 0.37])
mn = (EYE * 0.5 + DEYE * 0.5) - mc
mn[0] = (DEYE - mc)[0] * 0.6
mn /= np.linalg.norm(mn)
mrt, mup = frame(mn)
Rm = np.stack([mrt, mup, mn], 1)
add("rv_mirror", *rbox(mc, (0.245, 0.068, 0.032), 0.022, n=4, axis="z", R=Rm), "trim_dark", sharp=40)
Vq, Fq, _ = quad_uv(mc + mn * 0.0165, mn, 0.225, 0.052, (0, 0, 1, 1))
add("rv_mirror_glass", Vq, Fq, "mirror", smooth=False)
add("rv_stem", *solid(*cl.tube(np.array([mc + [0, 0.02, 0.01], [0.0, 1.395, 0.42]]), 0.009, n=8)), "trim_dark", sharp=50)
add("rv_mount", *rbox((0.0, 1.405, 0.425), (0.05, 0.02, 0.045), 0.008), "trim_dark", sharp=50)
# sun visors folded up against the headliner
for sx in (1, -1):
    p, n = shell_hit((sx * 0.36, 1.2, 0.24), (0.0, 1.0, 0.0))
    c = p - np.array([0, 0.016, 0])
    add("visor", *rbox(c + [0, 0, 0.01], (0.36, 0.022, 0.165), 0.02, n=4, axis="y"), "headliner", sharp=50)
    add("visor_clip", *rbox((sx * 0.13, c[1] + 0.004, c[2] + 0.07), (0.03, 0.02, 0.02), 0.005), "trim_light", sharp=50)
    add("visor_hinge", *rbox((sx * 0.56, c[1] - 0.002, c[2] + 0.07), (0.04, 0.022, 0.03), 0.006), "trim_light", sharp=50)
p, n = shell_hit((0.0, 1.2, 0.20), (0.0, 1.0, 0.0))
add("roof_console", *rbox(p - [0, 0.012, 0], (0.16, 0.03, 0.10), 0.012, n=3, axis="y"), "trim_light", sharp=50)
for sx in (1, -1):
    add("map_lamp", *rbox(p - [0, 0.028, 0] + [sx * 0.04, 0, 0], (0.05, 0.006, 0.04), 0.008, n=2, axis="y"), "lamp", sharp=50)
p, n = shell_hit((0.0, 1.2, -0.45), (0.0, 1.0, 0.0))
add("dome_lamp", *rbox(p - [0, 0.008, 0], (0.12, 0.016, 0.07), 0.01, n=3, axis="y"), "lamp", sharp=50)
for sx, zc in ((1, 0.05), (1, -0.85), (-1, -0.85)):
    p, n = shell_hit((sx * 0.4, 1.2, zc), (sx * 0.6, 0.8, 0.0))
    path = np.array([p + [0, 0, -0.11], p + n * 0.035 + [0, 0, -0.09], p + n * 0.045 + [0, 0, 0.0],
                     p + n * 0.035 + [0, 0, 0.09], p + [0, 0, 0.11]])
    add("grab_handle", *solid(*cl.sweep(cl.catmull(path, 4), cl.rrect(0.022, 0.012, 0.005, 2), up=n)), "trim_light",
        sharp=50)

# ======================================================================================
# 4. door furniture (ray-cast onto the shell)
# ======================================================================================
def door_pt(sx, y, z):
    return shell_hit((sx * 0.2, y, z), (sx * 1.0, 0.0, 0.0))


for sx in (1, -1):
    front = [(0.50, -0.30, 0.640), (-0.42, -0.96, 0.625)]
    for di, (z0, z1, ya) in enumerate(front):
        # armrest: sweep following the door
        path = []
        for z in np.linspace(z0, z1, 9):
            p, n = door_pt(sx, ya, z)
            path.append(p + n * 0.04)
        path = np.array(path)
        add("armrest", *solid(*cl.sweep(path, cl.rrect(0.085, 0.05, 0.02, 3), up=(0, 1, 0))), "door_fabric", sharp=50)
        # armrest under-tray (pull pocket)
        add("armrest_base", *solid(*cl.sweep(path - [0, 0.04, 0] - np.array([sx * 0.0, 0, 0]),
                                             cl.rrect(0.07, 0.04, 0.012, 2), up=(0, 1, 0))), "trim_dark", sharp=50)
        # inner door handle + recess
        zh = 0.56 if di == 0 else -0.46
        p, n = door_pt(sx, 0.845, zh)
        add("handle_recess", *plate(p + n * 0.003, n, 0.15, 0.05, 0.02, 0.006, up_hint=(0, 1, 0)), "gloss_black", sharp=40)
        rt_, up_ = frame(n)
        path = np.array([p + n * 0.006 + rt_ * 0.05, p + n * 0.016 + rt_ * 0.0, p + n * 0.016 - rt_ * 0.05])
        add("handle_in", *solid(*cl.sweep(cl.catmull(path, 3), cl.rrect(0.014, 0.018, 0.006, 2), up=n)), "chrome",
            sharp=50)
        # door pocket
        zp0, zp1 = (0.45, -0.12) if di == 0 else (-0.48, -0.85)
        pts = [door_pt(sx, 0.40, z) for z in np.linspace(zp0, zp1, 6)]
        path = np.array([p_ + n_ * 0.03 for p_, n_ in pts])
        add("pocket", *solid(*cl.sweep(path, cl.rrect(0.05, 0.12, 0.015, 3), up=(0, 1, 0))), "trim_dark", sharp=50)
        if di == 0:
            # speaker grille + window switch panel
            p, n = door_pt(sx, 0.52, 0.66)
            Vs_, Fs_ = cl.disc(cl.ring(cl.circle(0.068, 24), p + n * 0.004, *frame(n)))
            add("speaker", *facing_dir(Vs_, Fs_, n), "vent", smooth=False)
            Vs_, Fs_ = cl.loft([cl.ring(cl.circle(0.078, 24), p - n * 0.004, *frame(n)),
                                cl.ring(cl.circle(0.068, 24), p + n * 0.006, *frame(n))])
            add("speaker_ring", *facing_dir(Vs_, Fs_, n), "satin", sharp=60)
            p, n = door_pt(sx, ya, 0.37)
            top = p + n * 0.045 + np.array([0, 0.028, 0])
            add("switch_panel", *rbox(top, (0.06, 0.016, 0.13), 0.01, axis="y"), "gloss_black", sharp=40)
            nsw = 4 if sx < 0 else 1
            for k in range(nsw):
                cz = top[2] + 0.04 - k * 0.026
                add("switch", *rbox((top[0] - sx * 0.005, top[1] + 0.011, cz), (0.022, 0.012, 0.016), 0.004, n=2),
                    "rubber", sharp=40)
            # A-pillar tweeter / mirror triangle
            p, n = door_pt(sx, 0.97, 0.80)
            add("sail", *plate(p + n * 0.006, n, 0.20, 0.13, 0.04, 0.03, up_hint=(0, 1, 0)), "trim_dark", sharp=40)
            add("tweeter", *plate(p + n * 0.010, n, 0.06, 0.06, 0.028, 0.006, up_hint=(0, 1, 0)), "vent", sharp=40)

# ======================================================================================
# 5. seats
# ======================================================================================
def seat_ring_xy(w, ytop, ybot, groove=(), bolster=0.035, bx=0.16, n=33):
    """closed cross-section (x, y): bolstered top surface, rounded sides, flat bottom"""
    xs_ = np.linspace(w * 0.5 - 0.012, -w * 0.5 + 0.012, n)
    ax = np.abs(xs_)
    top = ytop + bolster * sstep(bx, bx + 0.07, ax) - 0.015 * sstep(w * 0.5 - 0.05, w * 0.5, ax)
    for g in groove:
        top = top - 0.007 * np.exp(-((ax - g) / 0.006) ** 2)
    pts = [(w * 0.5, ybot + 0.02), (w * 0.5, ytop - 0.02 + bolster * 0.5)]
    pts += list(zip(xs_, top))
    pts += [(-w * 0.5, ytop - 0.02 + bolster * 0.5), (-w * 0.5, ybot + 0.02), (-w * 0.5 + 0.02, ybot), (w * 0.5 - 0.02, ybot)]
    return np.array(pts)


def labeled_loft(name, rings, insert_fn, sharp=45):
    V, F = cl.loft(rings, cap_start=True, cap_end=True)
    V, F = solid(V, F)
    lab = []
    for f in F:
        c = V[list(f)].mean(axis=0)
        lab.append(1 if insert_fn(c, ws.face_normal(V[list(f)])) else 0)
    T, L = [], []
    for f, l in zip(F, lab):
        for k_ in range(1, len(f) - 1):
            T.append((f[0], f[k_], f[k_ + 1]))
            L.append(l)
    add_labeled(name, V, np.array(T), np.array(L), ["seat", "seat_insert"], sharp=sharp)


def front_seat(hip):
    hx, hy, hz = hip
    tilt = math.tan(math.radians(A["seat"]["cushion_tilt_deg"]))
    yt0 = A["seat"]["cushion_top_y_at_hip"]
    # ---- cushion: sections along z (rear crease -> front edge)
    zst = np.array([-0.13, -0.08, 0.0, 0.08, 0.16, 0.24, 0.30, 0.345, 0.37, 0.38])
    rings = []
    for k_, dz in enumerate(zst):
        yt = yt0 + dz * tilt
        fr = sstep(0.30, 0.38, dz)                       # front roll-off
        w = 0.50 - 0.03 * fr
        ytop = yt - 0.035 * fr ** 1.5
        sec = seat_ring_xy(w, ytop, 0.355 + 0.0 * dz, groove=(0.15,), bolster=0.032 * (1 - 0.6 * fr), bx=0.155)
        if k_ == len(zst) - 1:
            sec = sec * [0.94, 1.0]
            sec[:, 1] = np.maximum(sec[:, 1] - 0.03, 0.36)
        rings.append(np.stack([hx + sec[:, 0], sec[:, 1], np.full(len(sec), hz + dz)], 1))
    labeled_loft("cushion", rings, lambda c, nf: abs(c[0] - hx) < 0.15 and nf[1] > 0.3 * np.linalg.norm(nf)
                 and c[2] < hz + 0.33)
    # cross seam
    # ---- backrest: sections along its own up axis
    ang = math.radians(A["seat"]["back_angle_deg_from_vertical"])
    upv = np.array([0.0, math.cos(ang), -math.sin(ang)])
    fwd_ = np.array([0.0, math.sin(ang), math.cos(ang)])
    base = np.array([hx, hy, hz]) - np.array([0, 0, 0.11]) - upv * ((hy - 0.43) / math.cos(ang))
    L = (1.05 - base[1]) / upv[1]
    rings = []
    ts = np.array([0.0, 0.05, 0.15, 0.27, 0.40, 0.52, 0.64, 0.76, 0.86, 0.93, 0.975, 1.0])
    for t in ts:
        lum = 0.02 * math.exp(-((t - 0.3) / 0.15) ** 2)
        topr = sstep(0.86, 1.0, t)
        w = 0.52 - 0.05 * sstep(0.6, 1.0, t) - 0.05 * topr
        bol = 0.05 * (1 - 0.7 * topr) * (1 - 0.4 * sstep(0.7, 0.95, t))
        thick = 0.11 + 0.02 * (1 - t)
        sec = seat_ring_xy(w, lum - 0.012 * topr, -thick, groove=(0.14,), bolster=bol, bx=0.15)
        if t == 1.0:
            sec = sec * [0.9, 0.6]
        o = base + upv * (t * L)
        rings.append(o + sec[:, :1] * np.array([1.0, 0, 0]) + sec[:, 1:2] * fwd_)
    labeled_loft("backrest", rings, lambda c, nf: abs(c[0] - hx) < 0.14 and np.dot(nf, fwd_) > 0.4 * np.linalg.norm(nf)
                 and c[1] < 0.98)
    # ---- headrest + stems
    hc = np.array([hx, 1.20, hz - 0.33])
    Rh = np.stack([np.array([1.0, 0, 0]), upv, fwd_], 1)
    add("headrest", *rbox(hc, (0.26, 0.17, 0.10), 0.045, n=5, axis="z", R=Rh), "seat", sharp=60)
    for dx in (-0.075, 0.075):
        s0 = hc + np.array([dx, 0, 0]) - upv * 0.07
        add("hr_stem", *solid(*cl.tube(np.array([s0, s0 - upv * 0.08]), 0.0055, n=8)), "chrome", sharp=60)
    # ---- seat base shell, rails, recliner lever
    add("seat_base", *rbox((hx, 0.31, hz + 0.12), (0.46, 0.10, 0.46), 0.03, axis="x"), "trim_dark", sharp=40)
    for dx in (-0.17, 0.17):
        add("rail", *rbox((hx + dx, FLOOR_Y + 0.015, hz + 0.12), (0.035, 0.03, 0.62), 0.006, axis="z"), "rubber", sharp=40)
    so = 1.0 if hx > 0 else -1.0                     # outboard side
    add("recliner", *rbox((hx + so * 0.255, 0.40, hz - 0.10), (0.02, 0.07, 0.16), 0.012, axis="x"), "trim_dark", sharp=40)
    add("recliner_lever", *rbox((hx + so * 0.268, 0.41, hz + 0.02), (0.015, 0.022, 0.12), 0.007, axis="z"), "trim_dark",
        sharp=40)
    # ---- buckle on the inboard side
    bi = hx - so * 0.27
    add("buckle_stalk", *solid(*cl.tube(np.array([(bi, 0.34, hz - 0.08), (bi, 0.47, hz - 0.02)]), 0.012, n=8)), "belt",
        sharp=50)
    add("buckle", *rbox((bi, 0.50, hz - 0.005), (0.03, 0.065, 0.025), 0.008, n=2, axis="y",
                        R=cl.rot("x", -25)), "rubber", sharp=40)
    return so


SEATS = []
for key in ("driver_hip", "passenger_hip"):
    SEATS.append(front_seat(A[key]))

# ---- rear bench
RH = np.array([0.0, 0.53, -0.84])
zst = np.array([-0.12, -0.05, 0.05, 0.15, 0.25, 0.32, 0.36, 0.375])
rings = []
for dz in zst:
    fr = sstep(0.28, 0.375, dz)
    yt = 0.455 + dz * 0.12 - 0.035 * fr ** 1.5
    sec = seat_ring_xy(1.30 - 0.04 * fr, yt, 0.30, groove=(0.17, 0.47), bolster=0.0)
    rings.append(np.stack([sec[:, 0], sec[:, 1], np.full(len(sec), RH[2] + dz)], 1))
labeled_loft("rear_cushion", rings, lambda c, nf: (abs(abs(c[0]) - 0.32) < 0.15) and nf[1] > 0.3 * np.linalg.norm(nf)
             and c[2] < RH[2] + 0.33)
ang = math.radians(25)
upv = np.array([0.0, math.cos(ang), -math.sin(ang)])
fwd_ = np.array([0.0, math.sin(ang), math.cos(ang)])
base = np.array([0.0, 0.44, RH[2] - 0.13])
L = (0.97 - base[1]) / upv[1]
rings = []
for t in (0.0, 0.08, 0.25, 0.45, 0.65, 0.82, 0.93, 0.98, 1.0):
    topr = sstep(0.85, 1.0, t)
    sec = seat_ring_xy(1.30 - 0.03 * topr, 0.01 * math.exp(-((t - 0.3) / 0.2) ** 2) - 0.012 * topr, -0.10,
                       groove=(0.17, 0.47), bolster=0.0)
    if t == 1.0:
        sec = sec * [0.98, 0.6]
    o = base + upv * (t * L)
    rings.append(o + sec[:, :1] * np.array([1.0, 0, 0]) + sec[:, 1:2] * fwd_)
labeled_loft("rear_back", rings, lambda c, nf: (abs(abs(c[0]) - 0.32) < 0.15) and np.dot(nf, fwd_) > 0.4 * np.linalg.norm(nf)
             and c[1] < 0.92)
Rh = np.stack([np.array([1.0, 0, 0]), upv, fwd_], 1)
top_c = base + upv * L
for dx in (-0.36, 0.36):
    hc = top_c + np.array([dx, 0.07, 0.0]) - fwd_ * 0.0
    add("rear_headrest", *rbox(hc, (0.25, 0.12, 0.09), 0.04, n=5, axis="z", R=Rh), "seat", sharp=60)
    for ddx in (-0.07, 0.07):
        s0 = hc + np.array([ddx, 0, 0]) - upv * 0.05
        add("hr_stem", *solid(*cl.tube(np.array([s0, s0 - upv * 0.05]), 0.005, n=8)), "chrome", sharp=60)
add("rear_seat_base", *rbox((0.0, 0.29, RH[2] + 0.12), (1.32, 0.09, 0.44), 0.02, axis="x"), "trim_dark", sharp=40)

# ======================================================================================
# 6. centre console, gear lever, handbrake, cupholders
# ======================================================================================
cz = np.array([0.62, 0.55, 0.45, 0.30, 0.10, -0.10, -0.25, -0.33])
cy = np.array([0.43, 0.45, 0.445, 0.44, 0.435, 0.43, 0.43, 0.40])
cw = np.array([0.22, 0.22, 0.215, 0.21, 0.20, 0.20, 0.20, 0.19])
rings = []
for z, y, w in zip(cz, cy, cw):
    pr = cl.rrect(w, y - FLOOR_Y + 0.05, 0.03, 4)
    rings.append(np.stack([pr[:, 0], (y + FLOOR_Y - 0.05) / 2 + pr[:, 1], np.full(len(pr), z)], 1))
add("console", *solid(*cl.loft(rings, cap_start=True, cap_end=True)), "trim_dark", sharp=40)
# armrest box at the back
add("console_box", *rbox((0.0, 0.55, -0.36), (0.19, 0.12, 0.25), 0.035, n=4, axis="x"), "door_fabric", sharp=40)
add("console_box_base", *rbox((0.0, 0.47, -0.36), (0.18, 0.06, 0.24), 0.02, n=3, axis="x"), "trim_dark", sharp=40)
# shifter: gloss gate plate, boot, shaft, knob
GL = np.array(A["gear_lever"], dtype=np.float64)
add("gate_plate", *rbox((0.0, 0.446, 0.31), (0.15, 0.012, 0.22), 0.025, n=4, axis="y"), "gloss_black", sharp=40)
add("gate_slot", *rbox((0.0, 0.452, 0.31), (0.018, 0.004, 0.14), 0.008, n=2, axis="y"), "gap", sharp=40)
add("shift_boot", *rbox((GL[0], 0.462, GL[2] + 0.005), (0.04, 0.02, 0.04), 0.015, axis="y"), "rubber", sharp=40)
add("shift_shaft", *solid(*cl.tube(np.array([(GL[0], 0.45, GL[2] + 0.01), (GL[0], GL[1] - 0.03, GL[2] + 0.003)]), 0.007,
                                  n=10)), "satin", sharp=60)
Vk, Fk = ws.lathe_z([(0.0, -0.045), (0.016, -0.043), (0.024, -0.03), (0.027, -0.01), (0.026, 0.012), (0.02, 0.03),
                     (0.01, 0.038), (0.0, 0.04)], 20)
Vk, Fk = solid(Vk, Fk)
Vk = Vk[:, [0, 2, 1]] * [1, 1, -1]                   # lathe axis z -> y
Vk, Fk = solid(Vk * [1.0, 1.0, 1.15], Fk)
add("shift_knob", Vk + GL + [0, 0.0, 0], Fk, "leather", sharp=60)
add("knob_cap", *rbox(GL + [0, 0.036, 0.0], (0.03, 0.006, 0.036), 0.008, n=2, axis="y"), "satin", sharp=40)
# cup holders (two dark wells with satin rims) ahead of the handbrake
for zc in (0.16, 0.07):
    c = np.array([-0.045, 0.437, zc])
    Vc, Fc = ws.lathe_z([(0.0, -0.05), (0.036, -0.05), (0.036, 0.0), (0.042, 0.004), (0.046, 0.0)], 20)
    Vc = Vc[:, [0, 2, 1]] * [1, 1, -1] + c
    add("cup", *ws.orient_by(Vc, Fc, lambda q, c=c: np.array([c[0] - q[0], 0.4, c[2] - q[2]])), "vent", sharp=60)
# handbrake: pivot ahead, grip at the anchor
HB = np.array(A["handbrake"], dtype=np.float64)
piv = np.array([HB[0], 0.44, 0.12])
grip_end = HB + np.array([0.0, 0.012, -0.075])
add("hb_slot", *rbox((HB[0], 0.437, 0.02), (0.05, 0.008, 0.24), 0.02, n=3, axis="y"), "gap", sharp=40)
add("hb_lever", *solid(*cl.sweep(np.array([piv, (piv + HB) / 2 + [0, 0.005, 0], HB, grip_end]),
                                 cl.rrect(0.03, 0.026, 0.011, 3), up=(1, 0, 0), scale=[0.9, 1.0, 1.15, 1.1])), "trim_dark",
    sharp=40)
add("hb_grip", *solid(*cl.sweep(np.array([HB + [0, 0.002, 0.04], HB, grip_end]), cl.rrect(0.036, 0.032, 0.014, 3), up=(1, 0, 0))),
    "leather", sharp=50)
add("hb_button", *solid(*cl.tube(np.array([grip_end - [0, 0, 0.0], grip_end - [0, -0.002, 0.012]]), 0.009, n=10)), "satin",
    sharp=60)

# ======================================================================================
# 7. pedals
# ======================================================================================
PA = np.array(A["pedal_accel"])
PB = np.array(A["pedal_brake"])
PD = np.array(A["dead_pedal"])
ta = math.radians(55)                 # organ accelerator pad: plane rising toward the front
na = np.array([0.0, math.cos(ta), -math.sin(ta)])
add("pedal_accel", *plate(PA + na * 0.008, na, 0.075, 0.20, 0.015, 0.016, up_hint=(0, 0, 1)), "rubber", sharp=40)
add("accel_hinge", *rbox(PA - na * 0.02 + [0, -0.07, -0.05], (0.06, 0.03, 0.04), 0.01), "trim_dark", sharp=40)
tb = math.radians(30)
nb = np.array([0.0, math.sin(tb), -math.cos(tb)])
add("pedal_brake", *plate(PB + nb * 0.006, nb, 0.085, 0.07, 0.015, 0.018), "rubber", sharp=40)
arm = np.array([PB - nb * 0.012, PB - nb * 0.03 + [0, 0.10, 0.03], PB + [0, 0.22, 0.12]])
add("brake_arm", *solid(*cl.sweep(cl.catmull(arm, 3), cl.rrect(0.02, 0.012, 0.004, 2), up=(1, 0, 0))), "trim_dark", sharp=40)
td = math.radians(52)
nd = np.array([0.0, math.cos(td), -math.sin(td)])
add("dead_pedal", *plate(PD + nd * 0.004, nd, 0.08, 0.17, 0.02, 0.03, up_hint=(0, 0, 1)), "rubber", sharp=40)

# ======================================================================================
# 8. seat belts (stowed along the B-pillars, rear on the C-pillars)
# ======================================================================================
for sx in (1, -1):
    pts = []
    for y in np.linspace(1.24, 0.40, 9):
        p, n = shell_hit((sx * 0.3, y, -0.40), (sx * 1.0, 0.0, 0.0))
        pts.append(p + n * 0.014)
    pts = np.array(pts)
    add("belt", *solid(*cl.sweep(pts, cl.rrect(0.003, 0.048, 0.001, 1), up=(0, 0, 1))), "belt", sharp=60)
    top = pts[0]
    add("d_ring", *rbox(top + [-sx * 0.006, 0.02, 0], (0.016, 0.07, 0.06), 0.012), "trim_dark", sharp=40)
    add("belt_tongue", *rbox(pts[4] + [-sx * 0.012, 0, 0], (0.012, 0.07, 0.035), 0.006), "satin", sharp=40)
    add("belt_anchor", *rbox(pts[-1] + [-sx * 0.006, -0.03, 0], (0.018, 0.06, 0.05), 0.01), "trim_dark", sharp=40)
    # rear outer belt over the parcel shelf corner down the bench side
    p0 = np.array([sx * 0.60, 0.99, -1.12])
    p1 = np.array([sx * 0.63, 0.52, -0.97])
    add("rear_belt", *solid(*cl.sweep(np.array([p0, (p0 + p1) / 2 + [sx * 0.01, 0, 0.02], p1]),
                                      cl.rrect(0.048, 0.003, 0.001, 1), up=(1, 0, 0))), "belt", sharp=60)

# ======================================================================================
# AO, export
# ======================================================================================
body_path = os.path.join(cl.MODELS, "car_body.umsh")
occ = list(objs)
body_obj = None
if os.path.exists(body_path):
    body_obj = cl.load_umsh(body_path, "body_occluder")
    occ.append(body_obj)
print("baking AO on", sum(len(o.data.vertices) for o in objs), "verts ...", flush=True)
if int(os.environ.get("AO_SAMPLES", "20")) > 0:
    cl.bake_ao(objs, occluders=occ, dist=0.45, samples=int(os.environ.get("AO_SAMPLES", "20")), floor=0.28, strength=0.85)
for o in objs:
    if len(o.data.vertices) > 2000:
        cl.smooth_ao(o, 1)
if body_obj is not None:
    bpy.data.objects.remove(body_obj)

st = cl.export("car_interior", objs, anchors=bg.all_anchors(),
               material_order=["dash_top", "dash_accent", "trim_dark", "cluster", "screen"])
print("TRIS", st["triangles"], "materials", st["materials"])

# ======================================================================================
# previews (assembled: body + interior + steering + wheels)
# ======================================================================================
if DO_RENDER:
    for o in list(bpy.context.scene.objects):
        bpy.data.objects.remove(o)
    BF = os.environ.get("BF") == "1"        # back-face debug: red = back face visible (engine culls it)
    io = cl.load_umsh(os.path.join(cl.MODELS, "car_interior.umsh"), "interior")
    if BF:
        ws.backface_debug([io])
    elif os.path.exists(body_path):
        cl.load_umsh(body_path, "body")
    stp = os.path.join(cl.MODELS, "car_steering.umsh")
    if os.path.exists(stp):
        s = cl.load_umsh(stp, "steering")
        ax = SA
        sy = np.array([0, 1.0, 0]) - ax * ax[1]
        sy /= np.linalg.norm(sy)
        sxv = np.cross(sy, ax)
        cl.place(s, SP, np.stack([sxv, sy, ax], 1))
    W = os.path.join(cl.MODELS, "car_wheel.umsh")
    if os.path.exists(W):
        for k_, (x, z) in enumerate([(0.74, 1.275), (-0.74, 1.275), (0.74, -1.275), (-0.74, -1.275)]):
            w = cl.load_umsh(W, "w%d" % k_)
            cl.place(w, (x, 0.31, z), cl.rot("y", 0 if x > 0 else 180))
    RW = int(os.environ.get("RW", "960"))
    cl.setup_render(RW, RW * 9 // 16, int(os.environ.get("SAMPLES", "24")), sun_dir=(0.5, 1.0, 0.8), interior=True, sky=1.6, sun=4.0)
    cl.add_ground(0.0)
    E = list(A["passenger_eye"])
    Vw = {"pass": (E, (0.15, 1.02, 1.2), 80), "pass_left": (E, (-0.5, 0.95, 0.8), 80),
          "pass_right": (E, (1.0, 0.9, 0.6), 80), "pass_back": (E, (0.1, 0.9, -1.2), 90),
          "pass_down": (E, (0.0, 0.55, 0.5), 80), "pass_up": (E, (0.2, 2.0, 0.3), 90),
          "pass_rear_l": (E, (0.7, 0.8, -1.3), 90), "pass_rear_r": (E, (-0.8, 0.8, -1.0), 90),
          "driver": (A["driver_eye"], (-0.36, 0.95, 1.0), 75), "door": ((0.0, 1.0, 0.2), (0.75, 0.8, 0.2), 80),
          "out": ((2.8, 1.4, 1.6), (0.0, 0.8, 0.0), 45)}
    os.makedirs(cl.PREVIEW, exist_ok=True)
    for v in VIEWS:
        e, t, fov = Vw[v]
        cl.render(os.path.join(cl.PREVIEW, "interior_%s%s.jpg" % ("bf_" if BF else "", v)), e, t, fov=fov)
