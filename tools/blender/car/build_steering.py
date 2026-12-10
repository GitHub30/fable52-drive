"""car_steering.umsh : steering wheel alone (RHD modern compact, original design).

    ~/blender/blender -b -P build_steering.py             (export only)
    PREVIEW=1 [RW=800] [VIEWS=driver,34,...] ...          (also render /tmp/car_preview/steering_*.jpg)
    PREVIEW=bf ...                                        (backface debug, red = wrong winding)

Local frame of the exported mesh (carlib "car space" coordinates are used AS the local frame):
  rotation axis = +Z through the origin, +Z points TOWARD THE DRIVER, rim in the XY plane
  (rim centre circle at z = 0), top of the wheel = +Y, +X = driver's right.  Hub goes to -Z.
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
M_LEATHER = cl.mat("leather", color=cl.srgb(26, 26, 27), rough=0.6, texture="car_dash_grain")
M_PAD = cl.mat("airbag_pad", color=cl.srgb(44, 45, 47), rough=0.55)
M_BTN = cl.mat("button", color=cl.srgb(14, 14, 15), rough=0.35)
M_SATIN = cl.mat("trim_satin", color=cl.srgb(190, 192, 196), rough=0.3, metal=1.0)
M_EMB = cl.mat("emblem", color=cl.srgb(232, 232, 236), rough=0.15, metal=1.0)
M_STITCH = cl.mat("stitch", color=cl.srgb(150, 150, 146), rough=0.8)

objs = []
Z = np.array([0.0, 0.0, 1.0])


def sstep(t):
    t = min(1.0, max(0.0, t))
    return t * t * (3 - 2 * t)


def adiff(a, b):
    return (a - b + math.pi) % (2 * math.pi) - math.pi


# ======================================================================================
# rim (leather): oval section, thumb grips at 10 & 2, slightly flattened bottom
# ======================================================================================
R0, RA, RB = 0.170, 0.0150, 0.0170        # centre-circle radius, radial / axial half thickness
NPH, NPS = 96, 14
GRIPS = (math.radians(33), math.radians(147))


def rim_centre_r(ph):
    return R0 * (1.0 - 0.05 * math.exp(-(adiff(ph, 1.5 * math.pi) / 0.50) ** 2))


def rim_point(ph, ps, off=0.0):
    """point on the rim surface (ps: 0 = outward, 90deg = toward the driver) + its normal"""
    g = sum(math.exp(-(adiff(ph, c) / 0.20) ** 2) for c in GRIPS)
    k = 1.0 + 0.30 * g * max(0.0, math.cos(ps - math.radians(140))) ** 2
    # slightly egg shaped: a little fuller on the driver side
    k *= 1.0 + 0.05 * max(0.0, math.sin(ps))
    a, b = RA * k, RB * k
    er = np.array([math.cos(ph), math.sin(ph), 0.0])
    n = er * (math.cos(ps) / a) + Z * (math.sin(ps) / b)
    n /= np.linalg.norm(n)
    p = er * (rim_centre_r(ph) + a * math.cos(ps)) + Z * (b * math.sin(ps))
    return p + n * off, n


rings = [[rim_point(2 * math.pi * i / NPH, 2 * math.pi * j / NPS)[0] for j in range(NPS)] for i in range(NPH)]
Vr, Fr = ws.outward(*cl.loft(rings, loop=True))
objs.append(cl.add_obj("rim", Vr, Fr, M_LEATHER, uvbox=10.0))

# stitching on the inner circumference (driver side), skipped where the spokes join
Vs, Fs = [], []
NST = 216
PS_ST = math.radians(152)
for i in range(NST):
    ph = 2 * math.pi * (i + 0.5) / NST
    if abs(adiff(ph, 0)) < 0.25 or abs(adiff(ph, math.pi)) < 0.25 or abs(adiff(ph, 1.5 * math.pi)) < 0.20:
        continue
    c, n = rim_point(ph, PS_ST, 0.0005)
    t1 = np.array([-math.sin(ph), math.cos(ph), 0.0])
    t2 = np.cross(n, t1)
    d = t1 * math.cos(math.radians(38)) + t2 * math.sin(math.radians(38))
    e = np.cross(n, d)
    L, w = 0.0017, 0.0005
    o = len(Vs)
    Vs += [c - L * d - w * e, c + L * d - w * e, c + L * d + w * e, c - L * d + w * e]
    Fs.append((o, o + 1, o + 2, o + 3))
objs.append(cl.add_obj("stitch", np.array(Vs), Fs, M_STITCH, smooth=False))

# ======================================================================================
# spoke / hub shell: subdivided grid cage (T shape: 9 & 3 o'clock spokes, pad, 6 o'clock stem)
# ======================================================================================
XS = [-0.170, -0.152, -0.115, -0.080, -0.068, -0.024, 0.024, 0.068, 0.080, 0.115, 0.152, 0.170]
YS = [-0.172, -0.152, -0.115, -0.082, -0.070, -0.036, -0.004, 0.028, 0.050, 0.060]
PADX, PADY0, PADYC, PADYH = 0.080, -0.082, -0.011, 0.071


def filled(i, j):
    if i < 0 or j < 0 or i >= len(XS) - 1 or j >= len(YS) - 1:
        return False
    if 3 <= i <= 7 and j >= 3:
        return True                      # pad
    if j in (5, 6):
        return True                      # 9 / 3 o'clock spokes
    return i == 5 and j <= 2             # 6 o'clock stem


def shell_pos(x, y, layer):
    """layer 0 = front, 1 = support loop just behind the front, 2 = back"""
    d = max((abs(x) - PADX) / 0.090, (PADY0 - y) / 0.090)
    sm = sstep(d)
    zf = -0.0245 + 0.0185 * sm
    if d <= 0:
        zf += 0.0035 * (1 - (x / PADX) ** 2) * (1 - ((y - PADYC) / PADYH) ** 2)
    zb = -0.052 + 0.024 * sm
    z = (zf, zf - 0.0065, zb)[layer]
    # warps
    ax = abs(x)
    if ax > PADX + 1e-6:                 # horizontal spokes: waist + slight droop toward the rim
        s = float(np.interp(ax, [0.080, 0.115, 0.152, 0.170], [1.0, 0.84, 0.90, 1.06]))
        y = -0.004 + (y + 0.004) * s - 0.004 * sstep((ax - PADX) / 0.09)
    elif y < PADY0 - 1e-6:               # stem: waist
        x *= float(np.interp(y, [-0.172, -0.152, -0.115, -0.082], [1.12, 0.92, 0.86, 1.0]))
    else:                                # pad: soft shield, arched top, rounded lower corners
        x *= 1.0 + 0.05 * (y - PADYC) / PADYH
        if y > 0.028:
            t = (y - 0.028) / 0.032
            y -= 0.016 * t * (x / PADX) ** 2
            x *= 1.0 - 0.20 * t * t
        elif y < -0.036:
            t = (-0.036 - y) / 0.046
            y += 0.010 * t * (x / PADX) ** 2
            x *= 1.0 - 0.12 * t * t
    return (x, y, z)


nid = {}
Vg, Fg = [], []


def node(i, j, layer):
    key = (i, j, layer)
    if key not in nid:
        nid[key] = len(Vg)
        Vg.append(shell_pos(XS[i], YS[j], layer))
    return nid[key]


for i in range(len(XS) - 1):
    for j in range(len(YS) - 1):
        if not filled(i, j):
            continue
        c = [(i, j), (i + 1, j), (i + 1, j + 1), (i, j + 1)]            # CCW seen from +z
        Fg.append(tuple(node(a, b, 0) for a, b in c))
        Fg.append(tuple(node(a, b, 2) for a, b in reversed(c)))
        for e, (di, dj) in enumerate(((0, -1), (1, 0), (0, 1), (-1, 0))):
            if filled(i + di, j + dj):
                continue
            a, b = c[e], c[(e + 1) % 4]
            for l0, l1 in ((0, 1), (1, 2)):
                Fg.append((node(*a, l0), node(*a, l1), node(*b, l1), node(*b, l0)))
Vg, Fg = ws.outward(np.array(Vg), Fg)
shell = cl.add_obj("shell", Vg, Fg, M_PAD, subsurf=2)
objs.append(shell)
bvh = ws.bvh_of([shell])


def surf(x, y):
    """shell front surface point + normal under (x, y)"""
    p, n = ws.ray_car(bvh, (x, y, 0.2), (0, 0, -1), 1.0)
    if p is None:
        raise RuntimeError("no shell under %.3f %.3f" % (x, y))
    return p, n


class Frame:
    """local tangent frame on the shell: a = right, b = up, h = out of the surface"""

    def __init__(self, x, y, flat=False):
        self.o, n = surf(x, y)
        if flat:
            n = Z
        self.n = n / np.linalg.norm(n)
        ex = np.array([1.0, 0, 0]) - self.n * self.n[0]
        self.ex = ex / np.linalg.norm(ex)
        self.ey = np.cross(self.n, self.ex)

    def p(self, a, b, h):
        return self.o + a * self.ex + b * self.ey + h * self.n


def puck(fr, outline, h0, h1, bevel, centre=(0.0, 0.0), dome=0.0):
    """closed raised solid from a CCW 2D outline (K,2) in frame coords"""
    o = np.asarray(outline, dtype=np.float64)
    cen = o.mean(axis=0)
    half = 0.5 * min(np.ptp(o[:, 0]), np.ptp(o[:, 1]))
    rings = []
    for s, h in ((1.0, h0), (1.0, h1 - bevel), (1.0 - 0.35 * bevel / half, h1 - 0.35 * bevel),
                 (1.0 - bevel / half, h1), (0.55, h1 + dome * 0.7)):
        q = cen + (o - cen) * s
        rings.append([fr.p(centre[0] + a, centre[1] + b, h) for a, b in q])
    V, F = cl.loft(rings, cap_start=True, cap_end=True)
    V[-1] = V[-1] + fr.n * dome * 0.3
    return ws.outward(V, F)


def fbox(fr, a0, a1, b0, b1, h0, h1):
    V, F = cl.box((0, 0, 0), (1, 1, 1))
    V = np.array([fr.p(a0 + (a1 - a0) * (v[0] + 0.5), b0 + (b1 - b0) * (v[1] + 0.5), h0 + (h1 - h0) * (v[2] + 0.5))
                  for v in V])
    return ws.outward(V, F)


# ======================================================================================
# airbag cover + emblem
# ======================================================================================
ID = Frame(0.0, PADYC, flat=True)
ID.o = np.array([0.0, 0.0, 0.0])
cov = cl.rrect(0.126, 0.106, 0.0, n=10, e=3.2)
cov = np.array([(x * (1.0 + 0.10 * y / PADYH), y - 0.012) for x, y in cov])
z_top = max(surf(0.0, -0.012)[0][2], surf(0.045, 0.02)[0][2]) + 0.0022
rings = []
for s, z in ((1.0, z_top - 0.016), (1.0, z_top - 0.0022), (0.988, z_top - 0.0008), (0.962, z_top),
             (0.75, z_top + 0.0008), (0.40, z_top + 0.0014)):
    c0 = np.array([0.0, -0.012])
    rings.append([(c0[0] + (x - c0[0]) * s, c0[1] + (y - c0[1]) * s, z) for x, y in cov])
Vc, Fc = ws.outward(*cl.loft(rings, cap_start=True, cap_end=True))
objs.append(cl.add_obj("airbag_cover", Vc, Fc, M_PAD, sharp=50))

EC = np.array([0.0, -0.010, z_top + 0.0016])       # emblem: chrome ring + rounded diamond (generic)
ringp = [EC + np.array([0.0135 * math.cos(t), 0.0135 * math.sin(t), 0.0]) for t in np.linspace(0, 2 * math.pi, 28, endpoint=False)]
Ve, Fe = ws.outward(*cl.sweep(ringp, cl.rrect(0.0040, 0.0034, 0, n=2, e=2.4), up=(0, 0, 1), closed_path=True))
objs.append(cl.add_obj("emblem_ring", Ve, Fe, M_EMB))
ID.o = EC - Z * 0.0016
dia = cl.rrect(0.0165, 0.0165, 0, n=4, e=1.25)
objs.append(cl.add_obj("emblem_diamond", *puck(ID, dia, -0.002, 0.0026, 0.0018, dome=0.0006), M_EMB, sharp=30))

# ======================================================================================
# button clusters on the 9 / 3 o'clock spokes
# ======================================================================================
PW, PH_ = 0.050, 0.035
for side in (-1.0, 1.0):
    fr = Frame(side * 0.1165, -0.0075)
    tag = "L" if side < 0 else "R"
    panel = cl.rrect(PW, PH_, 0.0085, n=4)
    objs.append(cl.add_obj("panel" + tag, *puck(fr, panel, -0.006, 0.0012, 0.0007), M_BTN, sharp=40))
    bz = cl.rrect(PW + 0.0026, PH_ + 0.0026, 0.0098, n=4)
    path = [fr.p(a, b, 0.0006) for a, b in bz]
    Vb, Fb = ws.outward(*cl.sweep(path, cl.rrect(0.0024, 0.0030, 0.0008, n=1), up=tuple(fr.n), closed_path=True))
    objs.append(cl.add_obj("bezel" + tag, Vb, Fb, M_SATIN, sharp=40))
    glyph = []
    if side < 0:
        # driver's left: round 4-way pad + centre key + two pills
        c = (-0.0095, 0.0)
        objs.append(cl.add_obj("dpad", *puck(fr, cl.circle(0.0128, 20), 0.0, 0.0030, 0.0010, centre=c), M_BTN, sharp=40))
        objs.append(cl.add_obj("dpad_ok", *puck(fr, cl.circle(0.0052, 14), 0.002, 0.0040, 0.0008, centre=c, dome=0.0004),
                               M_SATIN, sharp=40))
        for k in range(4):
            a, b = c[0] + 0.0090 * math.cos(k * math.pi / 2), c[1] + 0.0090 * math.sin(k * math.pi / 2)
            glyph.append((a - 0.0009, a + 0.0009, b - 0.0009, b + 0.0009, 0.0030))
        for b in (0.0078, -0.0078):
            objs.append(cl.add_obj("pill", *puck(fr, cl.rrect(0.0150, 0.0105, 0.0042, n=3), 0.0, 0.0029, 0.0009,
                                                 centre=(0.0140, b)), M_BTN, sharp=40))
            glyph.append((0.0105, 0.0175, b - 0.0005, b + 0.0005, 0.0029))
    else:
        # driver's right: satin rocker + three pills
        c = (0.0125, 0.0)
        objs.append(cl.add_obj("rocker", *puck(fr, cl.rrect(0.0125, 0.0270, 0.0050, n=3), 0.0, 0.0036, 0.0012,
                                               centre=c), M_SATIN, sharp=40))
        objs.append(cl.add_obj("rocker_rib", *fbox(fr, c[0] - 0.0050, c[0] + 0.0050, -0.0007, 0.0007, 0.003, 0.0043),
                               M_BTN, smooth=False))
        glyph.append((c[0] - 0.0022, c[0] + 0.0022, 0.0078, 0.0086, 0.0036))
        glyph.append((c[0] - 0.0004, c[0] + 0.0004, 0.0060, 0.0104, 0.0036))
        glyph.append((c[0] - 0.0022, c[0] + 0.0022, -0.0086, -0.0078, 0.0036))
        for b in (0.0102, 0.0, -0.0102):
            objs.append(cl.add_obj("pill", *puck(fr, cl.rrect(0.0200, 0.0078, 0.0034, n=3), 0.0, 0.0029, 0.0009,
                                                 centre=(-0.0105, b)), M_BTN, sharp=40))
            glyph.append((-0.0140, -0.0070, b - 0.0005, b + 0.0005, 0.0029))
    parts = [fbox(fr, a0, a1, b0, b1, h - 0.0004, h + 0.00035) for a0, a1, b0, b1, h in glyph]
    objs.append(cl.add_obj("glyph" + tag, *cl.merge(*parts), M_STITCH, smooth=False))

# ======================================================================================
# satin U accent on the lower spoke
# ======================================================================================
upath = [(-0.0122, -0.089), (-0.0110, -0.101), (-0.0100, -0.112)]
upath += [(0.0100 * -math.cos(t), -0.120 - 0.0100 * math.sin(t)) for t in np.linspace(0.15, math.pi - 0.15, 9)]
upath += [(0.0100, -0.112), (0.0110, -0.101), (0.0122, -0.089)]
P3 = []
for x, y in upath:
    p, n = surf(x, y)
    P3.append(p + n * 0.0002)
Vu, Fu = ws.outward(*cl.sweep(P3, cl.rrect(0.0046, 0.0034, 0.0010, n=2), up=(0, 0, 1)))
objs.append(cl.add_obj("trim_u", Vu, Fu, M_SATIN, sharp=40))

# ======================================================================================
# rear boss / column shroud (toward -Z)
# ======================================================================================
boss = [(0.0, -0.040), (0.052, -0.040), (0.050, -0.060), (0.044, -0.078), (0.039, -0.093), (0.036, -0.098),
        (0.0, -0.098)]
Vh, Fh = ws.outward(*ws.lathe_z(boss, 32))
objs.append(cl.add_obj("boss", Vh, Fh, M_PAD, sharp=40))

# ======================================================================================
# AO, export, previews
# ======================================================================================
cl.bake_ao(objs, dist=0.08, samples=32, floor=0.25)
cl.smooth_ao(shell, 1)
st = cl.export("car_steering", objs, extra={"dims": {"diameter": 2 * (R0 + RA), "axis": "z", "driverSide": "+z"}})
print("TRIS", st["triangles"], "per object:", {o.name: cl.tri_count([o]) for o in objs})

if PREVIEW:
    if PREVIEW == "bf":
        ws.backface_debug(objs)
    RW = int(os.environ.get("RW", "960"))
    cl.setup_render(RW, RW * 9 // 16, 24 if RW >= 960 else 14, sun_dir=(0.35, 0.8, 0.9), sky=1.3)
    cl.add_ground(y=-0.26, color=(0.32, 0.32, 0.34, 1))
    tag = "steering_bf" if PREVIEW == "bf" else "steering"
    views = {"driver": ((0.0, 0.03, 0.66), (0, -0.005, 0)), "34": ((0.36, 0.16, 0.46), (0, -0.01, -0.02)),
             "close": ((0.17, 0.03, 0.20), (0.085, -0.012, -0.01)), "low": ((-0.10, -0.20, 0.30), (0, -0.07, -0.02)),
             "back": ((0.40, 0.14, -0.42), (0, -0.01, -0.03))}
    for name in os.environ.get("VIEWS", "driver,34,close,back").split(","):
        cl.render("%s/%s_%s.jpg" % (cl.PREVIEW, tag, name), views[name][0], views[name][1], fov=36)
