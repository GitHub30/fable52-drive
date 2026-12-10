"""car_wheel.umsh : one road wheel (195/55R16-ish tyre + original 5 Y-spoke alloy + brake).

    ~/blender/blender -b -P build_wheel.py            (export only)
    PREVIEW=1 ~/blender/blender -b -P build_wheel.py  (also render /tmp/car_preview/wheel_*.jpg)
    PREVIEW=bf ...                                    (backface-debug renders, red = wrong winding)

Local frame: axle = X through the origin, LEFT-side wheel: the styled outer face points to +X.
Angles t around the axle: p = (x, r cos t, r sin t)  (t = 0 is "up").
The tyre texture is made by tex_tyre.py (plain python3) -- TW / GROOVES / GW must match it.
"""
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import carlib as cl  # noqa: E402
import wslib as ws  # noqa: E402

PREVIEW = os.environ.get("PREVIEW", "")

cl.reset_scene()
M_TYRE = cl.mat("tyre", color=cl.srgb(74, 74, 76), rough=0.9, texture="car_tyre")
M_RIM = cl.mat("rim", color=cl.srgb(205, 208, 212), rough=0.25, metal=1.0)
M_DARK = cl.mat("rim_dark", color=cl.srgb(40, 41, 44), rough=0.45, metal=0.85)
M_DISC = cl.mat("brake_disc", color=cl.srgb(150, 150, 154), rough=0.4, metal=1.0)
M_CAL = cl.mat("caliper", color=cl.srgb(176, 22, 20), rough=0.45, metal=0.0)
M_LUG = cl.mat("lug", color=cl.srgb(228, 228, 232), rough=0.12, metal=1.0)

objs = []

# ======================================================================================
# tyre
# ======================================================================================
NT = 72                     # segments around
NREP = 6                    # texture repeats around the circumference
R_T = 0.310
TW = 0.084                  # half tread width (texture top half spans -TW..TW)
CROWN = 0.0052
GROOVES = (-0.053, -0.020, 0.020, 0.053)
GW, GB, GD = 0.0045, 0.0030, 0.0070     # groove half width top / bottom, depth


def crown(x):
    return R_T - CROWN * (x / TW) ** 2


tread = [(-TW, crown(-TW))]
prev = -TW
for g in GROOVES:
    a = g - GW
    if a - prev > 0.02:
        m = 0.5 * (a + prev)
        tread.append((m, crown(m)))
    tread += [(a, crown(a)), (g - GB, crown(g) - GD), (g + GB, crown(g) - GD), (g + GW, crown(g + GW))]
    prev = g + GW
m = 0.5 * (prev + TW)
tread += [(m, crown(m)), (TW, crown(TW))]

SW_OUT = [(0.0878, 0.3028), (0.0906, 0.2985), (0.0945, 0.288), (0.0968, 0.275), (0.0975, 0.262),
          (0.0968, 0.249), (0.0957, 0.2405), (0.0972, 0.2350), (0.0985, 0.2298), (0.0964, 0.2245),
          (0.0915, 0.2212), (0.0860, 0.2170)]            # shoulder -> bulge -> rim protector -> bead
SW_IN = [(0.0878, 0.3028), (0.0906, 0.2985), (0.0945, 0.288), (0.0968, 0.275), (0.0975, 0.262),
         (0.0968, 0.249), (0.0950, 0.238), (0.0922, 0.229), (0.0888, 0.2218), (0.0860, 0.2170)]

prof = [(-x, r) for x, r in reversed(SW_IN)] + tread + SW_OUT
prof = np.array(prof)
K = len(prof)
n_in, n_tr = len(SW_IN), len(tread)
seg_part = np.array([0] * n_in + [1] * (n_tr - 1) + [2] * len(SW_OUT))      # per profile segment
# image-space v per profile point for each part
seglen = np.linalg.norm(np.diff(prof, axis=0), axis=1)
arc = np.concatenate([[0], np.cumsum(seglen)])
j0, j1 = n_in, n_in + n_tr - 1                         # shoulder points (tread ends)
v_tread = 0.004 + 0.492 * np.clip((prof[:, 0] + TW) / (2 * TW), 0, 1)
v_in = 0.504 + 0.492 * np.clip((arc[j0] - arc) / (arc[j0] - arc[0]), 0, 1)
v_out = 0.504 + 0.492 * np.clip((arc - arc[j1]) / (arc[-1] - arc[j1]), 0, 1)
VIMG = (v_in, v_tread, v_out)
USIGN = (1.0, -1.0, -1.0)        # text reads left-to-right on the outer (+X) sidewall

V, F = ws.lathe_x(prof, NT)      # profile runs -x -> +x over the top: outward normals
tyre = cl.add_obj("tyre", V, F, M_TYRE, sharp=38)
me = tyre.data
uvl = me.uv_layers.new(name="UVMap")
for p in me.polygons:
    vi = [me.loops[li].vertex_index for li in p.loop_indices]
    ii = [v // K for v in vi]
    jj = [v % K for v in vi]
    wrap = max(ii) == NT - 1 and min(ii) == 0
    part = int(seg_part[min(jj)])
    for li, i, j in zip(p.loop_indices, ii, jj):
        if wrap and i == 0:
            i = NT
        uvl.data[li].uv = (USIGN[part] * i / NT * NREP, 1.0 - float(VIMG[part][j]))
objs.append(tyre)

# ======================================================================================
# alloy rim: polar "spoke grid" (face / back / window walls), 5 Y-shaped twin spokes
# ======================================================================================
NS = 5
SEC = 2 * math.pi / NS
HALF = SEC / 2
RB0, RB1 = 0.074, 0.1905       # big window radial range
RS0, RS1 = 0.098, 0.1875       # slot (between the twin spokes) radial range
R_IN, R_OUT = 0.030, 0.198

_fc = cl.catmull(np.array([(0.030, 0.0505), (0.062, 0.0505), (0.075, 0.0500), (0.100, 0.0522),
                           (0.130, 0.0582), (0.160, 0.0668), (0.185, 0.0764), (0.198, 0.0815)]), 8)


def x_face(r):
    return float(np.interp(r, _fc[:, 0], _fc[:, 1]))


def x_back(r):
    return x_face(r) - float(np.interp(r, [0.03, 0.07, 0.10, 0.198], [0.012, 0.012, 0.019, 0.016]))


def cap(t, a, b, p=2.2):
    if t <= 0.0 or t >= 1.0:
        return 0.0
    c = 1.0
    if t < a:
        c = min(c, (1.0 - (1.0 - t / a) ** p) ** (1.0 / p))
    if 1.0 - t < b:
        c = min(c, (1.0 - (1.0 - (1.0 - t) / b) ** p) ** (1.0 / p))
    return c


def e_o(r):       # half width (m) of a twin-spoke pair (outer edges)
    return float(np.interp(r, [0.074, 0.190], [0.030, 0.053]))


def w_s(r):       # single spoke width (m)
    return float(np.interp(r, [0.10, 0.19], [0.0225, 0.0185]))


def hb(r):        # big window half width (m)
    return max(0.0, HALF * r - e_o(r)) * cap((r - RB0) / (RB1 - RB0), 0.20, 0.13)


def hs(r):        # slot half width (m)
    return max(0.0, e_o(r) - w_s(r)) * cap((r - RS0) / (RS1 - RS0), 0.24, 0.16)


def stations(r0, r1, a, b):
    ts = [0, 0.12 * a, 0.4 * a, a, 0.5 * (a + 0.5), 0.5, 0.5 * (1.5 - b), 1 - b, 1 - 0.4 * b, 1 - 0.12 * b, 1]
    return [r0 + (r1 - r0) * t for t in ts]


rows = [R_IN, 0.046, 0.062] + stations(RB0, RB1, 0.20, 0.13) + stations(RS0, RS1, 0.24, 0.16) + [0.194, R_OUT]
rows = sorted(rows)
rr = [rows[0]]
for r in rows[1:]:
    if r - rr[-1] > 0.0022 or r in (RB0, RB1, RS0, RS1):
        rr.append(r)
rows = rr
NR = len(rows)
FR = [0.0, 0.13, 0.5, 0.87, 1.0]       # across-spoke fractions (slot edge -> big-window edge)
NC = len(FR)
CH = 0.0022                            # chamfer drop at window edges

HS = [hs(r) for r in rows]
HB = [hb(r) for r in rows]


def pol(x, r, t):
    return (x, r * math.cos(t), r * math.sin(t))


Vf, Vb = [], []                         # index = ((k*2 + s)*NR + j)*NC + c


def vid(k, s, j, c):
    return ((k * 2 + s) * NR + j) * NC + c


for k in range(NS):
    for s, sg in ((0, -1.0), (1, 1.0)):
        for j, r in enumerate(rows):
            ti, to = HS[j] / r, HALF - HB[j] / r
            for c, f in enumerate(FR):
                t = k * SEC + sg * (ti + f * (to - ti))
                drop = 0.0
                if c == 0:
                    drop = CH * min(1.0, HS[j] / 0.004)
                elif c == NC - 1:
                    drop = CH * min(1.0, HB[j] / 0.004)
                Vf.append(pol(x_face(r) - drop, r, t))
                Vb.append(pol(x_back(r), r, t))
Vf, Vb = np.array(Vf), np.array(Vb)
Ff = []
for k in range(NS):
    for s in range(2):
        for j in range(NR - 1):
            for c in range(NC - 1):
                Ff.append((vid(k, s, j, c), vid(k, s, j + 1, c), vid(k, s, j + 1, c + 1), vid(k, s, j, c + 1)))
X = np.array([1.0, 0, 0])
_, F_face = ws.orient_by(Vf, Ff, lambda c: X)
_, F_back = ws.orient_by(Vb, Ff, lambda c: -X)
objs.append(cl.add_obj("spoke_face", Vf, F_face, M_RIM, weld=2e-5, sharp=50))
objs.append(cl.add_obj("spoke_back", Vb, F_back, M_DARK, weld=2e-5))

# window walls
Vw = np.concatenate([Vf, Vb])
NVF = len(Vf)
Fw_all = []
for k in range(NS):
    for s, sg in ((0, -1.0), (1, 1.0)):
        for (c, H, tc) in ((0, HS, k * SEC), (NC - 1, HB, k * SEC + sg * HALF)):
            Fw = []
            for j in range(NR - 1):
                if H[j] > 0 or H[j + 1] > 0:
                    Fw.append((vid(k, s, j, c), vid(k, s, j + 1, c), NVF + vid(k, s, j + 1, c), NVF + vid(k, s, j, c)))

            def tow(cen, tc=tc):
                r = math.hypot(cen[1], cen[2])
                return np.array(pol(cen[0], r, tc)) - cen
            Fw_all += ws.orient_by(Vw, Fw, tow)[1]
objs.append(cl.add_obj("spoke_walls", Vw, Fw_all, M_DARK, weld=2e-5, sharp=60))

# outer lip (silver) and barrel + inner flange (dark)
# (starts under the spoke face: the face's outer edge is a coarse polygon)
lip = [(x_face(0.192) - 0.0012, 0.192), (x_face(R_OUT) - 0.0002, R_OUT), (0.0833, 0.2030), (0.0868, 0.2090), (0.0892, 0.2135), (0.0899, 0.2165),
       (0.0889, 0.2195), (0.0866, 0.2212), (0.0830, 0.2216)]
objs.append(cl.add_obj("rim_lip", *ws.lathe_x(lip, NT, flip=True), M_RIM))
barrel = [(x_back(0.189) - 0.0012, 0.189), (x_back(R_OUT) - 0.0004, R_OUT + 0.0005), (0.045, 0.1935), (-0.020, 0.1930), (-0.066, 0.1930),
          (-0.080, 0.1960), (-0.0862, 0.2030), (-0.0886, 0.2120), (-0.0888, 0.2180), (-0.0866, 0.2208),
          (-0.0825, 0.2212)]
objs.append(cl.add_obj("rim_barrel", *ws.lathe_x(barrel, 56), M_DARK, sharp=45))

# centre cap: silver ring + plain dark disc
objs.append(cl.add_obj("cap_ring", *ws.lathe_x([(0.0500, 0.0335), (0.0534, 0.0312), (0.0548, 0.0278),
                                                (0.0548, 0.0246)], 32), M_RIM, sharp=40))
objs.append(cl.add_obj("cap_disc", *ws.lathe_x([(0.0548, 0.0246), (0.0538, 0.0236), (0.0554, 0.0212),
                                                (0.0566, 0.0120), (0.0570, 0.0)], 32), M_DARK, sharp=40))

# lug nuts (chrome hex) in dark counterbores, on the big-window centre lines
R_LUG = 0.0475
nut_p = [(0.0500, 0.0096), (0.0588, 0.0096), (0.0624, 0.0068), (0.0624, 0.0)]
bore_p = [(0.0513, 0.0138), (0.0513, 0.0)]
for k in range(NS):
    t = k * SEC + HALF
    off = np.array([0.0, R_LUG * math.cos(t), R_LUG * math.sin(t)])
    Vn, Fn = ws.lathe_x(nut_p, 6, phase=t)
    objs.append(cl.add_obj("lug%d" % k, Vn + off, Fn, M_LUG, smooth=False))
    Vn, Fn = ws.lathe_x(bore_p, 14)
    objs.append(cl.add_obj("bore%d" % k, Vn + off, Fn, M_DARK, smooth=False))

# ======================================================================================
# brake: vented disc + hat, caliper, hub stub (car-inside)
# ======================================================================================
disc_p = [(0.0380, 0.0), (0.0380, 0.070), (0.0160, 0.074), (0.0160, 0.086), (0.0160, 0.112), (0.0160, 0.140),
          (0.0105, 0.140), (0.0105, 0.1335), (0.0005, 0.1335), (0.0005, 0.140), (-0.0060, 0.140),
          (-0.0060, 0.100), (-0.0060, 0.052)]
Vd, Fd = ws.outward(*ws.lathe_x(disc_p + [(-0.0060, 0.0)], 40))
objs.append(cl.add_obj("disc", Vd, Fd, M_DISC, sharp=35))
stub_p = [(-0.0060, 0.052), (-0.070, 0.052), (-0.070, 0.032), (-0.089, 0.032), (-0.089, 0.0)]
objs.append(cl.add_obj("stub", *ws.lathe_x(stub_p, 20, flip=True), M_DARK, sharp=35))

TC = math.radians(-78.0)               # caliper centre angle (upper rear of a left wheel)
sect = cl.rrect(0.064, 0.064, 0.012, n=3)       # (x, r) section
rings = []
for a in np.linspace(-0.50, 0.50, 11):
    sc = 1.0 - 0.10 * abs(a / 0.5) ** 3
    rings.append([pol(0.002 + p[0] * sc, 0.127 + p[1] * (1.0 if p[1] > 0 else sc), TC + a) for p in sect])
Vc, Fc = ws.outward(*cl.loft(rings, cap_start=True, cap_end=True))
objs.append(cl.add_obj("caliper", Vc, Fc, M_CAL, sharp=40))

# ======================================================================================
# AO, export, previews
# ======================================================================================
cl.bake_ao(objs, dist=0.15, samples=32, floor=0.22)
for o in objs:
    if o.name.startswith(("spoke", "rim_", "tyre", "disc")):
        cl.smooth_ao(o, 2 if o.name == "spoke_face" else 1)
st = cl.export("car_wheel", objs, extra={"dims": {"radius": R_T, "width": 0.195, "rimRadius": 0.2165,
                                                  "axis": "x", "outerSide": "+x"}})
print("TRIS", st["triangles"], "per object:", {o.name: cl.tri_count([o]) for o in objs})

if PREVIEW:
    if PREVIEW == "bf":
        ws.backface_debug(objs)
    RW = int(os.environ.get("RW", "960"))
    cl.setup_render(RW, RW * 9 // 16, 24 if RW >= 960 else 14, sun_dir=(0.8, 1.0, 0.35))
    cl.add_ground(y=-R_T)
    tag = "wheel_bf" if PREVIEW == "bf" else "wheel"
    P = cl.PREVIEW
    views = {"front": ((1.25, 0.05, 0.0), (0, -0.01, 0)), "34": ((0.95, 0.22, 0.80), (0.02, -0.03, 0)),
             "close": ((0.62, 0.10, 0.20), (0.05, 0.0, 0.0)), "tread": ((0.30, 0.28, 0.95), (0.0, -0.04, 0)),
             "inside": ((-0.95, 0.25, -0.55), (0, -0.02, 0))}
    for name in os.environ.get("VIEWS", "front,34,close,tread,inside").split(","):
        cl.render("%s/%s_%s.jpg" % (P, tag, name), views[name][0], views[name][1], fov=36)
