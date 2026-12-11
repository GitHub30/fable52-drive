"""Hand-authored landmark overrides / additions on top of the PLATEAU + OSM data.

 * HEP FIVE: PLATEAU LOD2 models the Ferris wheel as a stepped slab -> removed and replaced by a real wheel
   (separate ferris.umsh centred on its hub so the engine can spin it) + static A-frame supports.
 * Osaka Station: PLATEAU only has a 49 m LOD1 block for the platform hall -> replaced by the big sloped roof.
 * Osaka Maru Building (Marubiru): demolished for rebuilding in the PLATEAU 2025 data (12 m stub) -> the classic
   124 m cylinder is re-created by hand because it is the landmark players know.
"""
import math
import numpy as np
from shapely.geometry import Point, Polygon
from common import MeshBuilder

FERRIS = dict(x=380.5, y=68.5, z=-166.5, radius=37.5, axis=[0.0, 0.0, 1.0])
HEP_ROOF = 54.0
MARU = dict(x=87.0, z=300.0, r=20.5, h=123.9)
STATION_RECT = None

def override(b, key):
    """per PLATEAU building override: None | 'skip' | dict(facade=, tint=, filter=)"""
    global STATION_RECT
    name = b["osm"].get("name") or ""
    if name == "HEP FIVE" and b["h"] > 90:
        def flt(tri):
            return tri[tri[:, :, 1].max(1) <= HEP_ROOF + 2.0]
        return dict(facade="retail", tint=(0.86, 0.50, 0.44), filter=flt)
    if b["name"] == "大阪駅" and b["full"].area > 15000:
        STATION_RECT = b["full"].minimum_rotated_rectangle
        return "skip"
    if b["h"] < 20 and b["full"].contains(Point(MARU["x"], MARU["z"] + 3)):
        return "skip"
    if name == "梅田スカイビル": return dict(facade="glass", tint=(0.80, 0.88, 0.96))
    if name == "HEP NAVIO": return dict(facade="retail", tint=(0.95, 0.93, 0.9))
    return None

def osm_override(f, key):
    n = f["tags"].get("name") or ""
    if n == "阪急かっぱ横丁": return dict(h=14.0, facade="retail")      # Hankyu Osaka-Umeda station viaduct block
    return None

# ---------- primitive helpers (return triangle soups (n,3,3), CCW seen from outside)
def box_between(p0, p1, w, d=None, up=(0, 1, 0), caps=True):
    p0 = np.asarray(p0, float); p1 = np.asarray(p1, float); d = d or w
    ax = p1 - p0; L = np.linalg.norm(ax); ax /= L
    u = np.cross(ax, up)
    if np.linalg.norm(u) < 1e-6: u = np.cross(ax, (1, 0, 0))
    u /= np.linalg.norm(u); v = np.cross(ax, u)
    c = []
    for s in (p0, p1):
        for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            c.append(s + u * a * w / 2 + v * b * d / 2)
    c = np.asarray(c)
    quads = [(0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7), (3, 2, 1, 0), (4, 5, 6, 7)]
    tri = []
    for q in (quads if caps else quads[:4]):
        tri.append([c[q[0]], c[q[1]], c[q[2]]]); tri.append([c[q[0]], c[q[2]], c[q[3]]])
    tri = np.asarray(tri)
    cen = c.mean(0)
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    flip = np.einsum("ij,ij->i", n, tri.mean(1) - cen) < 0
    tri[flip] = tri[flip][:, ::-1]
    return tri

def add_plain(mb, mat, tri, col=(1, 1, 1), key=None, uvscale=4.0, shade=None):
    """flat-shaded untextured-ish triangles"""
    tri = np.asarray(tri, float)
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0]); ln = np.linalg.norm(n, axis=1); ok = ln > 1e-9
    tri = tri[ok]; n = n[ok] / ln[ok, None]
    pos = tri.reshape(-1, 3); nn = np.repeat(n, 3, 0)
    # tri-planar-ish uv
    ay = np.abs(nn[:, 1]) > 0.6
    uv = np.where(ay[:, None], pos[:, [0, 2]], np.stack([pos[:, 0] + pos[:, 2], -pos[:, 1]], 1)) / uvscale
    c = np.clip(np.asarray(col) * 255, 0, 255)
    f = np.ones(len(pos)) if shade is None else shade(pos, nn)
    rgba = np.concatenate([np.clip(np.outer(f, c), 0, 255), np.full((len(pos), 1), 255)], 1).astype(np.uint8)
    mb.add(mat, pos, nn, uv, rgba, np.arange(len(pos)), key=key)

def build_ferris():
    """wheel centred on the origin, rotation axis = +Z (the wheel plane runs east-west, as surveyed by PLATEAU)"""
    mb = MeshBuilder(1e9)
    m_red = mb.material("ferris_red", color=(0.80, 0.04, 0.04, 1), roughness=0.45, metallic=0.3)
    m_gon = mb.material("ferris_gondola", color=(0.86, 0.08, 0.06, 1), roughness=0.3, metallic=0.2)
    m_hub = mb.material("ferris_hub", color=(0.9, 0.9, 0.9, 1), roughness=0.4, metallic=0.5)
    m_glass = mb.material("ferris_window", color=(0.08, 0.1, 0.14, 1), roughness=0.1, metallic=0.6)
    R = FERRIS["radius"] - 1.8; seg = 52; key = (0, 0)
    def P(a, r, z): return np.array([math.cos(a) * r, math.sin(a) * r, z])
    for zs in (-1.3, 1.3):
        for r in (R, R - 3.0):
            for k in range(seg):
                a0, a1 = 2 * math.pi * k / seg, 2 * math.pi * (k + 1) / seg
                add_plain(mb, m_red, box_between(P(a0, r, zs), P(a1, r, zs), 0.45, up=(0, 0, 1), caps=False), key=key)
        for k in range(seg):          # zig-zag lattice between inner and outer rim
            a0, a1 = 2 * math.pi * k / seg, 2 * math.pi * (k + 0.5) / seg
            add_plain(mb, m_red, box_between(P(a0, R, zs), P(a1, R - 3.0, zs), 0.22, up=(0, 0, 1), caps=False), key=key)
            add_plain(mb, m_red, box_between(P(a1, R - 3.0, zs), P(2 * math.pi * (k + 1) / seg, R, zs), 0.22, up=(0, 0, 1), caps=False), key=key)
    for k in range(26):               # spokes, converging on the hub
        a = 2 * math.pi * k / 26
        for zs, zh in ((-1.3, -3.2), (1.3, 3.2)):
            add_plain(mb, m_red, box_between(P(a, 2.0, zh), P(a, R - 3.0, zs), 0.3, up=(0, 0, 1), caps=False), key=key)
    for k in range(seg):              # cross ties + gondolas
        a = 2 * math.pi * k / seg
        add_plain(mb, m_red, box_between(P(a, R, -1.3), P(a, R, 1.3), 0.3, up=(0, 1, 0) if abs(math.cos(a)) > 0.5 else (1, 0, 0), caps=False), key=key)
        c = P(a, R + 1.7, 0.0)
        g = box_between(c - np.array([0, 1.25, 0]), c + np.array([0, 1.25, 0]), 2.0, 2.6, up=(0, 0, 1))
        add_plain(mb, m_gon, g, key=key)
        w = box_between(c - np.array([0, 0.1, 0]), c + np.array([0, 0.75, 0]), 2.06, 2.2, up=(0, 0, 1), caps=False)
        add_plain(mb, m_glass, w, key=key)
    add_plain(mb, m_hub, cylinder_z(0, 0, 2.6, -3.6, 3.6, 16), key=key)
    return mb

def cylinder_z(cx, cy, r, z0, z1, n):
    tri = []
    for k in range(n):
        a0, a1 = 2 * math.pi * k / n, 2 * math.pi * (k + 1) / n
        p0 = (cx + math.cos(a0) * r, cy + math.sin(a0) * r); p1 = (cx + math.cos(a1) * r, cy + math.sin(a1) * r)
        A0, B0, A1, B1 = (*p0, z0), (*p1, z0), (*p0, z1), (*p1, z1)
        tri += [[A0, B0, B1], [A0, B1, A1], [(cx, cy, z1), A1, B1], [(cx, cy, z0), B0, A0]]
    tri = np.asarray(tri, float)
    n_ = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    out = tri.mean(1) - np.array([cx, cy, (z0 + z1) / 2])
    flip = np.einsum("ij,ij->i", n_, out) < 0
    tri[flip] = tri[flip][:, ::-1]
    return tri

def build(city, B, R):
    """extra hand-made geometry in the city mesh; returns info for map.json / minimap"""
    surf = R["surface"]
    extra = {"ferris": dict(FERRIS), "footprints": []}
    # ---- HEP FIVE: roof patch where the slab stood, A-frame supports, the wheel itself is ferris.umsh
    fx, fy, fz = FERRIS["x"], FERRIS["y"], FERRIS["z"]
    key = (fx, fz)
    patch = np.array([[[344, HEP_ROOF, -177], [344, HEP_ROOF, -156], [417, HEP_ROOF, -156]], [[344, HEP_ROOF, -177], [417, HEP_ROOF, -156], [417, HEP_ROOF, -177]]], float)
    add_plain(city.mb, city.m_roof, patch, col=(0.6, 0.6, 0.6), key=(1, -1), uvscale=10.0)
    for zs in (-5.0, 5.0):
        for xs in (-15.0, 15.0):
            add_plain(city.mb, city.m_white, box_between((fx + xs, HEP_ROOF - 1, fz + zs * 1.6), (fx, fy, fz + zs * 0.8), 1.3), key=(1, -1))
        add_plain(city.mb, city.m_white, box_between((fx - 8, HEP_ROOF + 7, fz + zs * 1.2), (fx + 8, HEP_ROOF + 7, fz + zs * 1.2), 0.7), key=(1, -1))
    add_plain(city.mb, city.m_white, box_between((fx, fy, fz - 4.6), (fx, fy, fz + 4.6), 1.6), key=(1, -1))
    from common import in_core_xz
    if in_core_xz(fx, fz):     # chunked build: only the region that owns HEP FIVE writes the wheel
        ferris = build_ferris(); ferris.write("ferris", anchors={"hub": [0, 0, 0]}, extra={"axis": FERRIS["axis"]})
    # ---- Osaka Station great roof (sloping down from the North Gate Building towards the south)
    if STATION_RECT is not None:
        c = np.asarray(STATION_RECT.exterior.coords)[:4]
        # order corners: find the long edges, north one first
        e = [np.linalg.norm(c[(i + 1) % 4] - c[i]) for i in range(4)]
        i0 = int(np.argmax(e)); a, b_, c2, d = c[i0], c[(i0 + 1) % 4], c[(i0 + 2) % 4], c[(i0 + 3) % 4]
        if (a[1] + b_[1]) > (c2[1] + d[1]): a, b_, c2, d = c2, d, a, b_       # (a,b) = northern long edge
        HN, HS, T = 47.0, 30.0, 1.4
        nx, ns = 12, 5
        def pt(u, v, lift=0.0):
            n_ = a + (b_ - a) * u; s_ = d + (c2 - d) * u
            p = n_ + (s_ - n_) * v
            return np.array([p[0], HN + (HS - HN) * v + lift, p[1]])
        tris = []
        for i in range(nx):
            for j in range(ns):
                u0, u1, v0, v1 = i / nx, (i + 1) / nx, j / ns, (j + 1) / ns
                q = [pt(u0, v0), pt(u1, v0), pt(u1, v1), pt(u0, v1)]
                tris += [[q[0], q[1], q[2]], [q[0], q[2], q[3]]]
                ql = [pt(u0, v0, -T), pt(u1, v0, -T), pt(u1, v1, -T), pt(u0, v1, -T)]
                tris += [[ql[0], ql[2], ql[1]], [ql[0], ql[3], ql[2]]]
        tris = np.asarray(tris)
        n_ = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
        up = n_[:, 1] > 0; top = tris[:, :, 1].mean(1) > (HN + (HS - HN) * 0.5 - T / 2)   # crude; fix winding by intent below
        is_top = np.arange(len(tris)) % 4 < 2
        flip = (is_top & ~up) | (~is_top & up)
        tris[flip] = tris[flip][:, ::-1]
        add_plain(city.mb, city.m_white, tris[is_top], col=(0.86, 0.88, 0.9), key=(0, 0), uvscale=10.0)
        add_plain(city.mb, city.m_white, tris[~is_top], col=(0.55, 0.57, 0.6), key=(0, 0), uvscale=10.0)
        # fascia
        for (u0, v0, u1, v1) in ((0, 0, 1, 0), (1, 0, 1, 1), (1, 1, 0, 1), (0, 1, 0, 0)):
            p0, p1 = pt(u0, v0), pt(u1, v1); q0, q1 = pt(u0, v0, -T), pt(u1, v1, -T)
            cen = pt(0.5, 0.5)
            t2 = np.asarray([[q0, q1, p1], [q0, p1, p0]])
            nn = np.cross(t2[0, 1] - t2[0, 0], t2[0, 2] - t2[0, 0])
            if np.dot(nn, t2[0].mean(0) - cen) < 0: t2 = t2[:, ::-1]
            add_plain(city.mb, city.m_white, t2, col=(0.8, 0.82, 0.84), key=(0, 0))
        # columns along both long edges (skipping carriageways)
        for v in (0.02, 0.98):
            for i in range(nx + 1):
                p = pt(i / nx, v)
                if surf.buffer(1.5).contains(Point(p[0], p[2])): continue
                add_plain(city.mb, city.m_white, box_between((p[0], 0, p[2]), (p[0], p[1] - T, p[2]), 1.4), col=(0.8, 0.82, 0.84), key=(0, 0))
        extra["footprints"].append((STATION_RECT, 40.0, "roof"))
    # ---- Marubiru
    m = MARU; n = 36
    ring = [(m["x"] + math.cos(2 * math.pi * k / n) * m["r"], m["z"] + math.sin(2 * math.pi * k / n) * m["r"]) for k in range(n)]
    poly = Polygon(ring)
    city.extrude(poly, 0.0, m["h"], m["h"], "office", (m["x"], m["z"]), np.array([0.62, 0.52, 0.45]))
    crown = Polygon([(m["x"] + math.cos(2 * math.pi * k / n) * (m["r"] + 0.6), m["z"] + math.sin(2 * math.pi * k / n) * (m["r"] + 0.6)) for k in range(n)])
    city.extrude(crown, m["h"] - 7.0, m["h"] + 0.5, m["h"], "office", (m["x"], m["z"]), np.array([0.2, 0.2, 0.22]), wall_mat=city.m_dark, bottom=True)
    podium = Polygon([(m["x"] - 24, m["z"] - 26), (m["x"] + 24, m["z"] - 26), (m["x"] + 24, m["z"] + 24), (m["x"] - 24, m["z"] + 24)]).difference(surf.buffer(3.0))
    city.extrude(podium, 0.0, 9.0, 9.0, "retail", (m["x"], m["z"]), np.array([0.9, 0.88, 0.85]))
    city.collide(podium.union(poly), 9.0); city.collide(poly, m["h"])
    extra["footprints"].append((podium.union(poly), m["h"], "office"))
    return extra
