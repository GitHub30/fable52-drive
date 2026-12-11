#!/usr/bin/env python3
"""city.umsh (+ colliders.bin): buildings from PLATEAU LOD2/LOD1 meshes, OSM extrusions where PLATEAU has none,
portals where drivable roads pass through buildings."""
import os, pickle, math, struct, zlib, collections, json
import numpy as np, shapely
from shapely.geometry import Polygon, box
from shapely.geometry.polygon import orient
from shapely.strtree import STRtree
from shapely.ops import unary_union
from common import CACHE, WORK, load_roads, in_core, in_core_xz, CORE, index_lock, OUT, BOUNDS, MeshBuilder, TILE as STILE
from osmlib import polys, fix
from build_ground import triangulate
import landmarks

TILE = 12.8
PORTAL_H = 4.8
EDGE = 12.0      # buildings whose centre is further outside the playable bbox are dropped (unless tall skyline)
FACADES = ["glass", "office", "retail", "brick", "apartment"]
PALETTE = {
    "glass": [(0.80, 0.90, 1.00), (0.85, 0.95, 0.95), (0.95, 0.97, 1.0), (0.75, 0.85, 0.92), (0.9, 0.9, 0.9), (0.82, 0.92, 0.88)],
    "office": [(1.0, 0.98, 0.94), (0.92, 0.90, 0.86), (0.85, 0.86, 0.88), (0.96, 0.92, 0.84), (0.78, 0.78, 0.80), (0.9, 0.85, 0.8)],
    "retail": [(1.0, 1.0, 1.0), (0.96, 0.93, 0.88), (0.88, 0.90, 0.94), (1.0, 0.94, 0.9), (0.9, 0.9, 0.9)],
    "brick": [(1.0, 0.95, 0.9), (0.9, 0.8, 0.72), (0.82, 0.72, 0.66), (0.95, 0.9, 0.8), (0.8, 0.8, 0.78), (0.72, 0.62, 0.56)],
    "apartment": [(1.0, 1.0, 0.98), (0.96, 0.93, 0.86), (0.9, 0.9, 0.92), (0.94, 0.88, 0.82), (0.86, 0.84, 0.8)],
}

def hash01(s, salt=0):
    return (zlib.crc32((str(s) + "#" + str(salt)).encode()) & 0xFFFFFF) / float(0x1000000)

def pick_facade(h, usage, tags, key, area):
    b = tags.get("building") or tags.get("building:part") or ""
    u = usage or ""
    r = hash01(key, 1)
    resid = b in ("apartments", "residential", "house", "detached", "dormitory") or u in ("共同住宅", "住宅", "店舗等併用共同住宅")
    retail = b in ("retail", "commercial", "department_store", "mall", "supermarket") or u in ("商業施設",) or "shop" in tags
    office = b in ("office", "government", "public", "civic") or u in ("業務施設", "官公庁施設")
    hotel = b == "hotel" or u == "宿泊施設"
    if resid:
        return "apartment" if h > 9 else ("brick" if r < 0.6 else "apartment")
    if h > 60:
        if hotel: return "office" if r < 0.5 else "glass"
        return "glass" if r < 0.8 else "office"
    if u == "店舗等併用住宅": return "brick" if h < 14 else "apartment"
    if retail and b != "commercial":
        return "retail" if (h > 12 or area > 300) else ("brick" if r < 0.5 else "retail")
    if office or b == "commercial":
        if h < 13: return "brick" if r < 0.5 else "office"
        return "office" if r < 0.75 else ("glass" if h > 35 else "retail")
    if hotel: return "office" if r < 0.6 else "apartment"
    if h < 11: return "brick" if r < 0.7 else "apartment"
    return "office" if r < 0.55 else ("retail" if r < 0.75 else ("apartment" if r < 0.92 else "glass"))

def tint(kind, key):
    pal = PALETTE[kind]; c = pal[int(hash01(key, 2) * len(pal)) % len(pal)]
    j = 0.92 + 0.08 * hash01(key, 3)
    return np.array([c[0] * j, c[1] * j, c[2] * j])

def ao(y, h):
    """cheap ambient occlusion: darker towards the street"""
    t = np.clip(y / 9.0, 0, 1); t = t * t * (3 - 2 * t)
    return 0.60 + 0.40 * t

def rgba_of(col, f):
    c = np.clip(np.outer(f, col) * 255.0, 0, 255).astype(np.uint8)
    return np.concatenate([c, np.full((len(c), 1), 255, np.uint8)], 1)

def clip_above(tri, c):
    """clip triangles (n,3,3) to y >= c; returns list of triangles (m,3,3)"""
    y = tri[:, :, 1]
    inside = y >= c
    cnt = inside.sum(1)
    out = [tri[cnt == 3]]
    for k in np.nonzero((cnt > 0) & (cnt < 3))[0]:
        t = tri[k]; poly = []
        for i in range(3):
            a, b = t[i], t[(i + 1) % 3]
            ia, ib = a[1] >= c, b[1] >= c
            if ia: poly.append(a)
            if ia != ib:
                f = (c - a[1]) / (b[1] - a[1]); poly.append(a + (b - a) * f)
        for i in range(1, len(poly) - 1):
            out.append(np.asarray([[poly[0], poly[i], poly[i + 1]]]))
    return np.concatenate(out) if out else np.zeros((0, 3, 3))

class City:
    def __init__(self):
        self.mb = MeshBuilder(200.0)
        m = self.mb.material
        self.mat = {k: m("facade_" + k, kind="window", texture="map_facade_" + k, color=(1, 1, 1, 1),
                         roughness=0.35 if k == "glass" else 0.7, metallic=0.3 if k == "glass" else 0.0) for k in FACADES}
        self.m_roof = m("roof", texture="map_roof", color=(1, 1, 1, 1), roughness=0.9)
        self.m_struct = m("structure", texture="map_concrete", color=(0.85, 0.85, 0.85, 1), roughness=0.85)
        self.m_red = m("steel_red", color=(0.72, 0.03, 0.03, 1), roughness=0.45, metallic=0.4)
        self.m_white = m("steel_white", color=(0.9, 0.9, 0.9, 1), roughness=0.4, metallic=0.5)
        self.m_dark = m("dark_metal", color=(0.12, 0.13, 0.15, 1), roughness=0.4, metallic=0.6)
        self.colliders = []

    # --- generic triangle soup with wall/roof classification
    def add_soup(self, tri, H, kind, key, col, wall_mat=None, roof_mat=None, drop_bottom=True, roof_col=None):
        if len(tri) == 0: return
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        ln = np.linalg.norm(n, axis=1); ok = ln > 1e-7
        tri, n = tri[ok], n[ok] / ln[ok, None]
        ck = (int(math.floor(key[0] / 200.0)), int(math.floor(key[1] / 200.0)))
        wall = np.abs(n[:, 1]) < 0.35
        roof = n[:, 1] >= 0.35
        bottom = n[:, 1] <= -0.35
        if drop_bottom:
            bottom &= tri[:, :, 1].max(1) > 2.5
        wm = self.mat[kind] if wall_mat is None else wall_mat
        if wall.any():
            t = tri[wall]; nn = n[wall]
            ang = np.round(np.degrees(np.arctan2(nn[:, 2], nn[:, 0])))          # quantised so coplanar faces share UVs
            hx, hz = np.cos(np.radians(ang)), np.sin(np.radians(ang))
            tx, tz = -hz, hx                                   # horizontal tangent
            pos = t.reshape(-1, 3)
            u = ((t[:, :, 0] - key[0]) * tx[:, None] + (t[:, :, 2] - key[1]) * tz[:, None]) / TILE
            v = (H - t[:, :, 1]) / TILE
            uv = np.stack([u, v], 2).reshape(-1, 2)
            self.mb.add(wm, pos, np.repeat(nn, 3, 0), uv, rgba_of(col, ao(pos[:, 1], H)), np.arange(len(pos)), key=ck)
        rc = roof_col if roof_col is not None else np.array([0.78, 0.78, 0.78]) * (0.85 + 0.3 * hash01(key, 5))
        rm = self.m_roof if roof_mat is None else roof_mat
        if roof.any():
            t = tri[roof]; pos = t.reshape(-1, 3)
            self.mb.add(rm, pos, np.repeat(n[roof], 3, 0), pos[:, [0, 2]] / 10.0, rgba_of(rc, np.ones(len(pos))), np.arange(len(pos)), key=ck)
        if bottom.any():
            t = tri[bottom]; pos = t.reshape(-1, 3)
            self.mb.add(self.m_struct, pos, np.repeat(n[bottom], 3, 0), pos[:, [0, 2]] / 8.0, rgba_of(np.array([0.5, 0.5, 0.5]), np.ones(len(pos))), np.arange(len(pos)), key=ck)

    def extrude(self, geom, y0, y1, H, kind, key, col, wall_mat=None, roof=True, bottom=False, roof_col=None):
        """extrude polygons between y0..y1 as triangle soup (walls CCW from outside)"""
        tris = []
        for p in polys(geom):
            if p.area < 0.5: continue
            p = orient(p, 1.0)
            for ring in [p.exterior] + list(p.interiors):
                c = np.asarray(ring.coords)
                a, b = c[:-1], c[1:]
                # CCW in (x,z) maths coords: outside is on the right of a->b.
                A0 = np.stack([a[:, 0], np.full(len(a), y0), a[:, 1]], 1); B0 = np.stack([b[:, 0], np.full(len(a), y0), b[:, 1]], 1)
                A1 = A0.copy(); A1[:, 1] = y1; B1 = B0.copy(); B1[:, 1] = y1
                tris.append(np.stack([A0, B1, B0], 1)); tris.append(np.stack([A0, A1, B1], 1))
            if roof or bottom:
                v, idx = triangulate(p)
                if v is not None and len(idx):
                    t = v[idx.reshape(-1, 3)]
                    cr = (t[:, 1, 0] - t[:, 0, 0]) * (t[:, 2, 1] - t[:, 0, 1]) - (t[:, 2, 0] - t[:, 0, 0]) * (t[:, 1, 1] - t[:, 0, 1])
                    t = np.where((cr > 0)[:, None, None], t[:, ::-1], t)          # now up-facing in world (y up, z south)
                    if roof:
                        tris.append(np.stack([t[:, :, 0], np.full(t.shape[:2], y1), t[:, :, 1]], 2))
                    if bottom:
                        tb = t[:, ::-1]
                        tris.append(np.stack([tb[:, :, 0], np.full(tb.shape[:2], y0), tb[:, :, 1]], 2))
        if not tris: return
        tri = np.concatenate(tris)
        # verify wall orientation once per call using signed volume
        vol = np.einsum("ij,ij->i", tri[:, 0], np.cross(tri[:, 1], tri[:, 2])).sum()
        self.add_soup(tri, H, kind, key, col, wall_mat=wall_mat, drop_bottom=False, roof_col=roof_col)

    def collide(self, geom, h):
        for p in polys(geom):
            if p.area < 3.0: continue
            ring = p.exterior; tol = 0.3
            while True:
                s = ring.simplify(tol)
                if len(s.coords) - 1 <= 24 or tol > 30: break
                tol *= 1.6
            c = np.asarray(s.coords)[:-1]
            if len(c) < 3: continue
            if len(c) > 24: c = np.asarray(p.convex_hull.exterior.simplify(2.0).coords)[:-1][:24]
            self.colliders.append((c, float(h)))

def main():
    B = pickle.load(open(os.path.join(WORK, "buildings.pkl"), "rb"))
    R = load_roads()
    surf = R["surface"]; surf_b = surf.buffer(0.4, quad_segs=2); surf_core = surf.buffer(-1.0)
    shapely.prepare(surf_b); shapely.prepare(surf_core)
    city = City()
    stats = collections.Counter(); fstats = collections.Counter()
    footprints = []     # for minimap: (geom, h, kind)
    for b in B["plateau"]:
        H = b["h"]
        if H < 2.0 or b["full"].area < 4: stats["skipped_small"] += 1; continue
        key = (b["full"].centroid.x, b["full"].centroid.y)
        if not (BOUNDS["minX"] - EDGE < key[0] < BOUNDS["maxX"] + EDGE and BOUNDS["minZ"] - EDGE < key[1] < BOUNDS["maxZ"] + EDGE) and H < 60:
            stats["outside"] += 1; continue
        if H < 3.2 and b["full"].area < 14: stats["skipped_small"] += 1; continue
        ov = landmarks.override(b, key)
        if ov == "skip": stats["skipped_landmark"] += 1; continue
        P = b["P"].astype(np.float64).copy(); P[:, 1] -= b["base"]
        tri = P[b["F"]]
        vol = np.einsum("ij,ij->i", tri[:, 0] - P.mean(0), np.cross(tri[:, 1] - P.mean(0), tri[:, 2] - P.mean(0))).sum()
        if vol < 0: tri = tri[:, ::-1]; stats["flipped"] += 1
        canopy = (b["cls"] or "").endswith("無壁舎")
        kind = (ov or {}).get("facade") or pick_facade(H, b["usage"], b["osm"], b["id"], b["full"].area)
        col = np.array((ov or {}).get("tint")) if (ov or {}).get("tint") else tint(kind, b["id"])
        wall_mat = city.m_struct if canopy else None
        if canopy: col = np.array([0.8, 0.8, 0.8])
        if ov and ov.get("filter") is not None:
            tri = ov["filter"](tri)
        ground = b["ground"]
        inter = ground.intersection(surf_core).area if surf_core.intersects(ground) else 0.0
        if inter <= 1.0 and surf_b.intersects(ground):
            ground = fix(ground.difference(surf_b))        # collider never intrudes onto the carriageway
        if inter > 1.0:
            stats["portal"] += 1
            tri = clip_above(tri, PORTAL_H)
            g = fix(ground.difference(surf_b))
            g = fix(g.buffer(-0.25).buffer(0.25)) if g.area > 1 else g
            if H > PORTAL_H:
                city.extrude(g, 0.0, PORTAL_H, H, kind, key, col, wall_mat=wall_mat, roof=False)
                cap = fix(ground.intersection(surf_b))
                city.extrude(cap, PORTAL_H, PORTAL_H + 0.01, H, kind, key, col, wall_mat=city.m_struct, roof=False, bottom=True)
            else:
                g = Polygon()
            ground = g
        city.add_soup(tri, H, kind, key, col, wall_mat=wall_mat)
        if not canopy or H > 6:
            city.collide(ground, H)
        fstats[kind] += 1; stats["plateau_lod%d" % b["lod"]] += 1
        footprints.append((b["full"], H, kind))
    # OSM fill
    DEF = {"train_station": 14.0, "roof": 5.0, "retail": 12.0, "commercial": 16.0, "apartments": 24.0, "hotel": 30.0, "office": 24.0,
           "house": 6.5, "detached": 6.5, "garage": 3.0, "shed": 3.0, "kiosk": 3.2, "toilets": 3.2, "construction": 12.0}
    for f in B["osmfill"]:
        t = f["tags"]; g = f["geom"]; bt = t.get("building") or t.get("building:part")
        key = (g.centroid.x, g.centroid.y)
        if not (BOUNDS["minX"] - EDGE < key[0] < BOUNDS["maxX"] + EDGE and BOUNDS["minZ"] - EDGE < key[1] < BOUNDS["maxZ"] + EDGE): continue
        ov = landmarks.osm_override(f, key)
        if ov == "skip": continue
        H = (ov or {}).get("h") or f["h"] or DEF.get(bt) or (7.0 + 10.0 * hash01(f["oid"], 7))
        minh = f["minh"]
        if H - minh < 1.0: continue
        kind = (ov or {}).get("facade") or pick_facade(H, None, t, f["oid"], g.area)
        col = tint(kind, f["oid"])
        g = fix(g.simplify(0.1))
        is_roof = bt == "roof" or t.get("building:part") == "roof"
        gr = g
        if is_roof:
            city.extrude(g, max(H - 0.5, 0.5), H, H, kind, key, np.array([0.8, 0.8, 0.8]), wall_mat=city.m_struct, bottom=True)
        else:
            if surf_core.intersects(g) and g.intersection(surf_core).area > 1.0 and minh < PORTAL_H:
                gr = fix(g.difference(surf_b)); stats["portal_osm"] += 1
                if H > PORTAL_H:
                    city.extrude(gr, minh, PORTAL_H, H, kind, key, col, roof=False)
                    city.extrude(g, PORTAL_H, H, H, kind, key, col, bottom=True)
            else:
                city.extrude(g, minh, H, H, kind, key, col, bottom=minh > 0.5)
            if minh < 1.0: city.collide(gr, H)
        fstats[kind] += 1; stats["osm_fill"] += 1
        footprints.append((g, H, kind))
    extra = landmarks.build(city, B, R)
    print(dict(stats)); print("facades", dict(fstats))
    city.mb.write("city", tiled=True)
    # colliders: per streaming tile (by centroid), version 2 = already cleared of the polygons that a drivable lane
    # runs through (arcades, station passages -- the sim used to work that out on load), gzip, in tiles/index.json
    import gzip
    from shapely.geometry import LineString as _LS
    lanes = [_LS(e["pts"]).buffer(max(e["width"] * 0.5 - 0.3, 0.5), quad_segs=2) for k, e in enumerate(R["edges"]) if len(e["pts"]) > 1 and R["near"][k]]
    ltree = STRtree(lanes)
    tiles_c = collections.defaultdict(list); dropped = 0
    for c, h in city.colliders:
        poly = Polygon(c)
        if not poly.is_valid: poly = poly.buffer(0)
        if any(lanes[i].intersects(poly) for i in ltree.query(poly)): dropped += 1; continue
        cx, cz = float(c[:, 0].mean()), float(c[:, 1].mean())
        tiles_c[(math.floor(cx / STILE), math.floor(cz / STILE))].append((c, h))
    tdir = os.path.join(OUT, "tiles"); os.makedirs(tdir, exist_ok=True)
    tiles_c = {t: v for t, v in tiles_c.items() if in_core(*t)}
    for f in os.listdir(tdir):
        if f.startswith("col_") and f.endswith(".bin.gz"):
            p = f[4:-7].split("_")
            if in_core(int(p[0]), int(p[1])): os.remove(os.path.join(tdir, f))
    npts = 0; sizes = {}
    for (tx, tz), cols in sorted(tiles_c.items()):
        buf = [struct.pack("<4I", 0x4C4F4355, 2, len(cols), sum(len(c) for c, _ in cols))]
        s_ = 0
        for c, h in cols:
            c32 = c.astype(np.float32)
            buf.append(struct.pack("<IIfffff", s_, len(c), h, float(c32[:, 0].min()), float(c32[:, 1].min()), float(c32[:, 0].max()), float(c32[:, 1].max()))); s_ += len(c)
        for c, h in cols: buf.append(c.astype("<f4").tobytes())
        npts += s_
        path = os.path.join(tdir, f"col_{tx}_{tz}.bin.gz")
        with gzip.open(path + ".tmp", "wb", compresslevel=9) as fo: fo.write(b"".join(buf))
        os.replace(path + ".tmp", path)
        sizes[f"{tx},{tz}"] = os.path.getsize(path)
    with index_lock() as index:
        for key, t in index["tiles"].items():
            if in_core(*map(int, key.split(","))): t.pop("col", None)
        for key, sz in sizes.items(): index["tiles"].setdefault(key, {})["col"] = sz
    if os.path.exists(os.path.join(OUT, "colliders.bin")): os.remove(os.path.join(OUT, "colliders.bin"))
    print("collider polygons dropped (lanes through them)", dropped)
    print("colliders", len(city.colliders) - dropped, "points", npts, "tiles", len(tiles_c))
    pickle.dump(dict(footprints=footprints, extra=extra), open(os.path.join(WORK, "city.pkl"), "wb"), protocol=4)
if __name__ == "__main__":
    main()
