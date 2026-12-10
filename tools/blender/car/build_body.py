"""Player car BODY -> web/assets/models/car_body.umsh + car_body.json

    /opt/blender/blender -b -P tools/blender/car/build_body.py -- [--norender] [--views 34f,side,...]

Original compact 5-door hatchback (no brand, no badge).  Contract space: metres, +Y up,
+Z forward, +X = car's LEFT, origin on the ground at the wheelbase centre.  Japan RHD.

Technique: the outer skin is ONE smooth bicubic B-spline surface (body_surface.py), mirrored,
then trimmed / labelled in spline-parameter space (body_geom.py): glass, lamps, grille, black
trim, panel gaps and the wheel arches are exact cuts of that one surface.  Glass is pushed in
6 mm with a black reveal wall; each wheel arch gets a liner extruded from the exact cut edge.
Small parts (mirrors, wipers, handles, plates, fin, exhaust) are separate numpy builders.
Lamp materials follow the engine's switchable names (headlight, taillight, brakelight,
indicator_fl/fr/rl/rr, reverse).  Ambient occlusion is ray-cast into the vertex colours.
Wheels (car_wheel) and the steering wheel (car_steering) are separate models.
"""
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import numpy as np  # noqa: E402

import body_geom as bg  # noqa: E402
import carlib as cl  # noqa: E402
import wslib as ws  # noqa: E402

ARGS = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
DO_RENDER = "--norender" not in ARGS
VIEWS = ARGS[ARGS.index("--views") + 1].split(",") if "--views" in ARGS else ["34f", "side", "34r", "front", "rear"]

cl.reset_scene()

# --------------------------------------------------------------------------------------
# materials
# --------------------------------------------------------------------------------------
LAMP_RED = cl.srgb(130, 10, 12)
M = {
    "paint": cl.mat("paint", "paint", cl.srgb(232, 232, 226), rough=0.28),
    "trim_black": cl.mat("trim_black", color=cl.srgb(20, 20, 21), rough=0.5),
    "gap": cl.mat("gap", color=(0.004, 0.004, 0.004, 1), rough=0.9),
    "grille": cl.mat("grille", color=cl.srgb(14, 14, 16), rough=0.35),
    "glass": cl.mat("glass", "glass", (0.05, 0.065, 0.07, 0.30), rough=0.04),
    "headlight": cl.mat("headlight", "emissive", (0.36, 0.38, 0.41, 1), rough=0.1, metal=0.85, emissive=(1.0, 0.96, 0.88)),
    "taillight": cl.mat("taillight", "emissive", LAMP_RED, rough=0.15, emissive=(1.0, 0.035, 0.02)),
    "brakelight": cl.mat("brakelight", "emissive", LAMP_RED, rough=0.15, emissive=(1.0, 0.03, 0.02)),
    "indicator_fl": cl.mat("indicator_fl", "emissive", cl.srgb(190, 105, 25), rough=0.15, emissive=(1.0, 0.42, 0.02)),
    "indicator_fr": cl.mat("indicator_fr", "emissive", cl.srgb(190, 105, 25), rough=0.15, emissive=(1.0, 0.42, 0.02)),
    "indicator_rl": cl.mat("indicator_rl", "emissive", cl.srgb(190, 105, 25), rough=0.15, emissive=(1.0, 0.42, 0.02)),
    "indicator_rr": cl.mat("indicator_rr", "emissive", cl.srgb(190, 105, 25), rough=0.15, emissive=(1.0, 0.42, 0.02)),
    "reverse": cl.mat("reverse", "emissive", (0.75, 0.76, 0.78, 1), rough=0.15, emissive=(1.0, 1.0, 1.0)),
    "mirror": cl.mat("mirror", color=(0.62, 0.64, 0.66, 1), rough=0.03, metal=1.0),
    "chrome": cl.mat("chrome", color=(0.75, 0.75, 0.76, 1), rough=0.18, metal=1.0),
    "plate": cl.mat("plate", color=cl.srgb(236, 236, 230), rough=0.45),
    "liner": cl.mat("liner", color=cl.srgb(11, 11, 12), rough=0.92),
}
# shell label -> material name
LABEL_MAT = {
    "headlight_l": "headlight", "headlight_r": "headlight", "taillight_l": "taillight", "taillight_r": "taillight",
    "brakelight_l": "brakelight", "brakelight_r": "brakelight", "brakelight_hm": "brakelight",
    "reverse_l": "reverse", "reverse_r": "reverse",
}
objs = []

# --------------------------------------------------------------------------------------
# outer skin
# --------------------------------------------------------------------------------------
shell = bg.build(per_u=9, per_v=8)
lab_name = np.array([LABEL_MAT.get(n, n) for n in shell.names])
tri_mat = lab_name[shell.label]
is_glass = tri_mat == "glass"

# arch holes: boundary edges of the whole skin away from the centre seam
bnd = shell.boundary_edges(np.ones(len(shell.T), dtype=bool))
bnd = bnd[(np.abs(shell.P[bnd[:, 0], 0]) > 0.3) & (np.abs(shell.P[bnd[:, 1], 0]) > 0.3)]

# glass: separate, pushed in along the normal, black reveal wall back to the cut edge
GLASS_IN = 0.006
gb = shell.boundary_edges(is_glass)
gb = gb[(np.abs(shell.P[gb[:, 0], 0]) > 1e-6) | (np.abs(shell.P[gb[:, 1], 0]) > 1e-6)]   # not the seam
used, Tg, _ = shell.compact(is_glass)
Pg = shell.P[used] - shell.N[used] * GLASS_IN
objs.append(cl.add_obj("glass", Pg, [tuple(t) for t in Tg], M["glass"], weld=1e-5, sharp=40))
a, b = gb[:, 0], gb[:, 1]
pa, pb = shell.P[a], shell.P[b]
pa2, pb2 = pa - shell.N[a] * GLASS_IN, pb - shell.N[b] * GLASS_IN
Vr = np.concatenate([pa, pb, pb2, pa2])
n = len(a)
Fr = [(i, n + i, 2 * n + i, 3 * n + i) for i in range(n)]
objs.append(cl.add_obj("glass_reveal", Vr, Fr, M["trim_black"], weld=1e-5, smooth=False))

keep = ~is_glass
used, Ts, labs = shell.compact(keep)
names = list(lab_name)
skin = cl.tmesh_obj("skin", shell.P[used], Ts, labs, names, {names[i]: M[names[i]] for i in range(len(names))},
                    weld=1e-5, sharp=55)
objs.append(skin)

# --------------------------------------------------------------------------------------
# wheel-arch liners (extruded from the exact cut edge to x = +-0.45) + inner plates
# --------------------------------------------------------------------------------------
XIN = 0.45
for zc in (bg.WHEEL_Z, -bg.WHEEL_Z):
    for sx in (1.0, -1.0):
        sel = (np.sign(shell.P[bnd[:, 0], 0]) == sx) & (np.abs(shell.P[bnd[:, 0], 2] - zc) < 0.6)
        e = bnd[sel]
        if len(e) == 0:
            continue
        p0, p1 = shell.P[e[:, 0]], shell.P[e[:, 1]]
        q0, q1 = p0.copy(), p1.copy()
        q0[:, 0] = sx * XIN
        q1[:, 0] = sx * XIN
        V = np.concatenate([p0, p1, q1, q0])
        k = len(e)
        F = [(i, k + i, 2 * k + i, 3 * k + i) for i in range(k)
             if abs(p0[i, 0]) - XIN > 0.004 or abs(p1[i, 0]) - XIN > 0.004]
        axle = np.array([0.0, bg.WHEEL_Y, zc])
        V, F = ws.orient_by(V, F, lambda c, axle=axle: np.array([0.0, axle[1] - c[1], axle[2] - c[2]]))
        objs.append(cl.add_obj("liner", V, F, M["liner"], weld=1e-5, sharp=60))
        # inner plate (circle segment above the floor line)
        R = bg.ARCH_R
        a0 = math.asin((0.19 - bg.WHEEL_Y) / R)
        ts = np.linspace(a0, math.pi - a0, 28)
        ring = np.stack([np.full_like(ts, sx * XIN), bg.WHEEL_Y + R * np.sin(ts), zc + R * np.cos(ts)], 1)
        Vd, Fd = cl.disc(ring)
        Vd, Fd = ws.orient_by(Vd, Fd, lambda c, sx=sx: np.array([sx, 0.0, 0.0]))
        objs.append(cl.add_obj("liner_plate", Vd, Fd, M["liner"], smooth=False))

# --------------------------------------------------------------------------------------
# helpers for small parts
# --------------------------------------------------------------------------------------
skin_bvh = ws.bvh_of([skin])


def hit(origin, direction):
    p, nrm = ws.ray_car(skin_bvh, origin, direction, 10.0)
    if p is None:
        raise RuntimeError("ray missed the body: %r" % (origin,))
    nrm = nrm / np.linalg.norm(nrm)
    if np.dot(nrm, direction) > 0:
        nrm = -nrm
    return p, nrm


def side_pair(name, V, F, mat_l, mat_r=None, smooth=True, sharp=35):
    """add a left part and its mirrored right copy"""
    objs.append(cl.add_obj(name + "_l", V, F, M[mat_l], smooth=smooth, sharp=sharp))
    Vm, Fm = cl.mirror_x(V, F)
    objs.append(cl.add_obj(name + "_r", Vm, Fm, M[mat_r or mat_l], smooth=smooth, sharp=sharp))


def closed(V, F):
    return ws.outward(V, F)


def rbox(center, size, r, n=3, axis_len="x", nseg=None):
    """rounded box: rounded-rect section in the plane normal to `axis_len`, extruded along it"""
    cx, cy, cz = center
    sx, sy, sz = size
    if axis_len == "x":
        prof = cl.rrect(sz, sy, r, n)                 # (z, y)
        rings = [np.stack([np.full(len(prof), cx + t), cy + prof[:, 1], cz + prof[:, 0]], 1) for t in (-sx / 2, sx / 2)]
    elif axis_len == "z":
        prof = cl.rrect(sx, sy, r, n)                 # (x, y)
        rings = [np.stack([cx + prof[:, 0], cy + prof[:, 1], np.full(len(prof), cz + t)], 1) for t in (-sz / 2, sz / 2)]
    else:
        prof = cl.rrect(sx, sz, r, n)                 # (x, z)
        rings = [np.stack([cx + prof[:, 0], np.full(len(prof), cy + t), cz + prof[:, 1]], 1) for t in (-sy / 2, sy / 2)]
    return closed(*cl.loft(rings, cap_start=True, cap_end=True))


# --------------------------------------------------------------------------------------
# door mirrors (left; mirrored for the right)
# --------------------------------------------------------------------------------------
p0, n0 = hit((2.0, 1.02, 0.80), (-1.0, 0.0, 0.0))
x0 = p0[0]
# stalk
Vs, Fs = rbox((x0 + 0.025, 1.015, 0.80), (0.07, 0.035, 0.07), 0.012, axis_len="x")
side_pair("mirror_stalk", Vs, Fs, "trim_black")
# housing: rounded section lofted outward, bulging toward the front
sec = cl.rrect(0.095, 0.118, 0.042, 5)          # (z, y)
xs = np.array([0.04, 0.06, 0.10, 0.15, 0.19, 0.212])
sc = np.array([0.78, 0.92, 1.0, 1.0, 0.94, 0.70])
rings = []
for x, s in zip(xs, sc):
    zz = 0.795 + sec[:, 0] * s + 0.012 * (sec[:, 0] > 0) * s
    yy = 1.075 + sec[:, 1] * s
    rings.append(np.stack([np.full(len(sec), x0 + x), yy, zz], 1))
Vh, Fh = closed(*cl.loft(rings, cap_start=True, cap_end=True))
side_pair("mirror_housing", Vh, Fh, "paint", sharp=50)
# mirror glass (on the rear face, facing -z)
zr = 0.795 - 0.0475 - 0.003
g = cl.rrect(0.140, 0.100, 0.03, 4)
ring = np.stack([x0 + 0.125 + g[:, 0], 1.075 + g[:, 1], np.full(len(g), zr)], 1)
Vg, Fg = ws.orient_by(*cl.disc(ring), lambda c: np.array([0, 0, -1.0]))
side_pair("mirror_glass", Vg, Fg, "mirror", smooth=False)
# side repeater on the housing bottom-front
Vi, Fi = rbox((x0 + 0.17, 1.03, 0.835), (0.06, 0.012, 0.022), 0.005, axis_len="x")
objs.append(cl.add_obj("repeater_l", Vi, Fi, M["indicator_fl"], sharp=40))
Vm, Fm = cl.mirror_x(Vi, Fi)
objs.append(cl.add_obj("repeater_r", Vm, Fm, M["indicator_fr"], sharp=40))

# --------------------------------------------------------------------------------------
# door handles (pull bars in black pockets)
# --------------------------------------------------------------------------------------
for zc in (-0.20, -0.84):
    pts, nrs = [], []
    for z in np.linspace(zc - 0.065, zc + 0.065, 7):
        p, nn = hit((2.0, 0.905, z), (-1.0, 0.0, 0.0))
        pts.append(p)
        nrs.append(nn)
    pts, nrs = np.array(pts), np.array(nrs)
    # pocket: thin dark oval on the skin
    ov = cl.rrect(0.15, 0.045, 0.02, 4)
    pc, pn = pts[3], nrs[3]
    ring = np.stack([pc[0] + 0.0015 + 0 * ov[:, 0], 0.905 + ov[:, 1], pc[2] + ov[:, 0]], 1)
    # follow the skin x(z) a little
    ring[:, 0] = np.interp(ring[:, 2], pts[:, 2], pts[:, 0]) + 0.0015
    Vp, Fp = ws.orient_by(*cl.disc(ring), lambda c: np.array([1.0, 0, 0]))
    side_pair("handle_pocket", Vp, Fp, "trim_black", smooth=False)
    # bar
    path = pts + nrs * 0.014
    path[0] -= nrs[0] * 0.009
    path[-1] -= nrs[-1] * 0.009
    Vb, Fb = cl.sweep(path, cl.rrect(0.022, 0.016, 0.007, 3), up=(1, 0, 0))
    Vb, Fb = closed(Vb, Fb)
    side_pair("handle", Vb, Fb, "paint", sharp=60)

# --------------------------------------------------------------------------------------
# wipers (front pair, rear single) lying on the glass
# --------------------------------------------------------------------------------------
def on_glass(su, sv_list, x_sign=1.0, lift=0.012):
    P, N = bg.surf_eval(np.full(len(sv_list), su), np.array(sv_list))
    P = P + N * lift
    P[:, 0] *= x_sign
    return P


def blade(path, w=0.014, h=0.010):
    V, F = cl.sweep(path, cl.rrect(w, h, 0.003, 2), up=(0, 1, 0))
    return closed(V, F)


# driver blade sweeps from the right A-pillar base to the centre; passenger blade sits above it
for sx, su, sv0, sv1 in ((-1.0, 6.78, 11.45, 14.0), (1.0, 6.92, 11.6, 13.6)):
    svs = list(np.linspace(sv0, sv1, 9))
    path = on_glass(su, svs, sx)
    if sx > 0:
        # passenger blade continues over the seam onto the driver side a little
        extra = on_glass(su, list(np.linspace(13.6, 14.0, 3))[1:], 1.0)
        path = np.concatenate([path, extra, on_glass(su, [13.6], -1.0)])
    Vb, Fb = blade(path)
    objs.append(cl.add_obj("wiper", Vb, Fb, M["trim_black"], sharp=40))
    piv = on_glass(6.45, [11.9 if sx < 0 else 13.0], sx, 0.01)[0]
    Va, Fa = cl.tube(np.array([path[len(path) // 2] + [0, 0.006, 0], piv]), 0.0065, n=6)
    objs.append(cl.add_obj("wiper_arm", *closed(Va, Fa), M["trim_black"], sharp=40))
path = np.array([on_glass(s, [10.05], 1.0, 0.012)[0] for s in np.linspace(14.35, 16.0, 6)])
objs.append(cl.add_obj("rear_wiper", *blade(path, 0.012, 0.009), M["trim_black"], sharp=40))
pv = on_glass(16.0, [9.55], 1.0, 0.01)[0]
objs.append(cl.add_obj("rear_wiper_pivot", *rbox(pv, (0.035, 0.03, 0.03), 0.01, axis_len="z"), M["trim_black"], sharp=40))

# --------------------------------------------------------------------------------------
# licence plates (blank, no characters)
# --------------------------------------------------------------------------------------
for zdir, y in ((1.0, 0.43), (-1.0, 0.63)):
    p, nn = hit((0.0, y, 5.0 * zdir), (0.0, 0.0, -zdir))
    up = np.array([0.0, 1.0, 0.0])
    up = up - nn * up.dot(nn)
    up /= np.linalg.norm(up)
    rt = np.cross(up, nn)
    c = p + nn * 0.010
    for (w, h, d, m_) in ((0.345, 0.178, 0.010, "trim_black"), (0.330, 0.165, 0.004, "plate")):
        rr = cl.rrect(w, h, 0.012, 3)
        back = c - nn * d
        front = c + nn * (0.004 if m_ == "plate" else 0.0)
        rings = [back + rr[:, :1] * rt + rr[:, 1:2] * up, front + rr[:, :1] * rt + rr[:, 1:2] * up]
        objs.append(cl.add_obj("plate", *closed(*cl.loft(rings, cap_start=True, cap_end=True)), M[m_], sharp=40))
    # two small bolt heads
    for bx in (-0.11, 0.11):
        bc = c + nn * 0.0045 + rt * bx + up * 0.055
        Vb, Fb = ws.outward(*ws.lathe_x([(0.0, 0.0), (0.0, 0.009), (0.003, 0.009), (0.0035, 0.0)], 8))
        Vb = Vb[:, :1] * nn + Vb[:, 1:2] * rt + Vb[:, 2:3] * up + bc
        objs.append(cl.add_obj("bolt", Vb, Fb, M["chrome"], smooth=False))

# --------------------------------------------------------------------------------------
# roof fin antenna, exhaust tip
# --------------------------------------------------------------------------------------
pr, nr = bg.surf_eval([12.4], [14.0])
pr, nr = pr[0], nr[0]
prof = []
for t in np.linspace(0, 1, 9):
    L = 0.17
    z = pr[2] + 0.06 - t * L
    hgt = 0.065 * math.sin(min(t * 1.25, 1.0) * math.pi * 0.5) * (1 - max(t - 0.8, 0) * 3)
    wid = 0.035 * (0.5 + 0.5 * math.sin(math.pi * min(t * 1.1, 1.0)))
    prof.append([(wid * 0.5, pr[1] - 0.004, z), (wid * 0.35, pr[1] + hgt * 0.7, z), (0.0, pr[1] + hgt, z),
                 (-wid * 0.35, pr[1] + hgt * 0.7, z), (-wid * 0.5, pr[1] - 0.004, z)])
Vf, Ff = cl.loft(np.array(prof), closed=True, cap_start=True, cap_end=True)
objs.append(cl.add_obj("antenna", *closed(Vf, Ff), M["trim_black"], sharp=50))

Ve, Fe = ws.lathe_x([(-0.16, 0.0), (-0.16, 0.026), (0.0, 0.029), (0.004, 0.026), (0.004, 0.021), (-0.03, 0.021), (-0.03, 0.0)], 18)
Ve = Ve[:, [1, 2, 0]] * np.array([1, 1, -1.0])         # lathe axis x -> -z (opening faces rearward)
Ve, Fe = ws.outward(Ve, Fe)
Ve = Ve + np.array([-0.42, 0.235, -1.855])
objs.append(cl.add_obj("exhaust", Ve, Fe, M["chrome"], sharp=50))

# --------------------------------------------------------------------------------------
# AO, export
# --------------------------------------------------------------------------------------
print("baking AO ...", flush=True)
cl.bake_ao(objs, dist=0.6, samples=int(os.environ.get("AO_SAMPLES", "20")), floor=0.3, ground=0.0, strength=0.9)
for o in objs:
    if o.name.startswith("skin"):
        cl.smooth_ao(o, 2)

ANCH = bg.all_anchors()
A = bg.anchors_plan()
ANCH["mirror_l"] = [round(x0 + 0.125, 4), 1.075, 0.75]
ANCH["mirror_r"] = [round(-(x0 + 0.125), 4), 1.075, 0.75]
st = cl.export("car_body", objs, anchors=ANCH,
               material_order=["paint", "glass"],
               extra={"dims": A["dims"], "steering_diameter": A["steering_diameter"], "seat": A["seat"],
                      "roof_inner_y": A["roof_inner_y"], "door_inner_x": A["door_inner_x"]})
print("TRIS", st["triangles"], "materials", st["materials"])

# --------------------------------------------------------------------------------------
# previews (assembled with wheels / steering / interior when present)
# --------------------------------------------------------------------------------------
if DO_RENDER:
    W = os.path.join(cl.MODELS, "car_wheel.umsh")
    if os.path.exists(W):
        for k, (x, z) in enumerate([(0.74, 1.275), (-0.74, 1.275), (0.74, -1.275), (-0.74, -1.275)]):
            w = cl.load_umsh(W, "w%d" % k)
            cl.place(w, (x, 0.31, z), cl.rot("y", 0 if x > 0 else 180))
    I = os.path.join(cl.MODELS, "car_interior.umsh")
    if os.path.exists(I):
        cl.load_umsh(I, "interior")
    RW = int(os.environ.get("RW", "960"))
    cl.setup_render(RW, RW * 9 // 16, int(os.environ.get("SAMPLES", "16")), sun_dir=(0.6, 1.0, 0.7))
    cl.add_ground(0.0)
    Vw = {"34f": ((3.6, 1.5, 4.4), (0, 0.6, 0.25)), "side": ((6.5, 0.85, 0.0), (0, 0.62, 0)),
          "34r": ((-3.6, 1.7, -4.2), (0, 0.6, -0.1)), "front": ((0.0, 0.95, 6.0), (0, 0.6, 0)),
          "rear": ((0.0, 1.15, -6.0), (0, 0.6, 0)), "top": ((2.5, 5.5, 1.0), (0, 0.5, 0)),
          "chase": ((0.0, 2.0, -5.5), (0, 1.0, 2.0))}
    os.makedirs(cl.PREVIEW, exist_ok=True)
    for v in VIEWS:
        cl.render(os.path.join(cl.PREVIEW, "body_%s.jpg" % v), Vw[v][0], Vw[v][1], fov=40)
