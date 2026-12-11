#!/usr/bin/env python3
"""ground.umsh: road surface, kerbs, sidewalks, filler, green, water, rail beds, lane markings, crosswalks."""
import os, pickle, math, collections
import numpy as np, shapely
import mapbox_earcut as earcut
from shapely.geometry import LineString, Polygon, box, MultiPolygon
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from common import CACHE, WORK, load_roads, in_core, in_core_xz, CORE, BOUNDS, MeshBuilder
from osmlib import OSM, polys, parse_len, fix

CH = 200.0
BB = (BOUNDS["minX"], BOUNDS["minZ"], BOUNDS["maxX"], BOUNDS["maxZ"])
WHITE = (255, 255, 255, 255)

def triangulate(poly):
    poly = orient(poly, 1.0)
    rings = [np.asarray(poly.exterior.coords)[:-1]] + [np.asarray(r.coords)[:-1] for r in poly.interiors]
    rings = [r for r in rings if len(r) >= 3]
    if not rings: return None, None
    v = np.concatenate(rings); ends = np.cumsum([len(r) for r in rings]).astype(np.uint32)
    idx = earcut.triangulate_float64(v, ends)
    return v, np.asarray(idx, np.uint32)

def add_flat(mb, mat, geom, y, uvscale, rgba=WHITE, chunk=True, up=True):
    """triangulate polygons at height y, split on the chunk grid"""
    if geom is None or geom.is_empty: return
    if chunk:
        x0 = math.floor(geom.bounds[0] / CH); x1 = math.floor(geom.bounds[2] / CH)
        z0 = math.floor(geom.bounds[1] / CH); z1 = math.floor(geom.bounds[3] / CH)
        cells = [(i, j) for i in range(x0, x1 + 1) for j in range(z0, z1 + 1)]
    else:
        cells = [None]
    for cell in cells:
        g = geom if cell is None else shapely.clip_by_rect(geom, cell[0] * CH, cell[1] * CH, (cell[0] + 1) * CH, (cell[1] + 1) * CH)
        for p in polys(g):
            if p.area < 0.02: continue
            v, idx = triangulate(p)
            if v is None or len(idx) == 0: continue
            # earcut output is CCW in (x,z) maths sense == clockwise seen from +Y (z is south) -> flip for up-facing
            tri = idx.reshape(-1, 3)
            a = v[tri]
            cr = (a[:, 1, 0] - a[:, 0, 0]) * (a[:, 2, 1] - a[:, 0, 1]) - (a[:, 2, 0] - a[:, 0, 0]) * (a[:, 1, 1] - a[:, 0, 1])
            tri = np.where((cr > 0)[:, None] == up, tri[:, ::-1], tri)
            pos = np.stack([v[:, 0], np.full(len(v), y), v[:, 1]], 1)
            mb.add(mat, pos, [[0, 1 if up else -1, 0]], v / uvscale, [rgba], tri.reshape(-1), key=cell if cell is not None else (0, 0))

def add_kerbs(mb, mat, surf, y0, y1, rgba):
    """vertical faces along the road-surface boundary, facing the road"""
    for p in polys(surf):
        p = orient(p, 1.0)
        for ring in [p.exterior] + list(p.interiors):
            c = np.asarray(ring.coords)
            a, b = c[:-1], c[1:]
            # skip pieces lying on the bbox boundary
            eps = 0.05
            onb = ((np.abs(a[:, 0] - BB[0]) < eps) & (np.abs(b[:, 0] - BB[0]) < eps)) | ((np.abs(a[:, 0] - BB[2]) < eps) & (np.abs(b[:, 0] - BB[2]) < eps)) | \
                  ((np.abs(a[:, 1] - BB[1]) < eps) & (np.abs(b[:, 1] - BB[1]) < eps)) | ((np.abs(a[:, 1] - BB[3]) < eps) & (np.abs(b[:, 1] - BB[3]) < eps))
            a, b = a[~onb], b[~onb]
            if len(a) == 0: continue
            d = b - a; L = np.hypot(d[:, 0], d[:, 1]); ok = L > 1e-4
            a, b, d, L = a[ok], b[ok], d[ok], L[ok]
            # interior of the polygon is on the left of a->b in (x,z) maths orientation (CCW exterior, CW holes)
            n2 = np.stack([-d[:, 1] / L, d[:, 0] / L], 1)                 # left normal -> points into the road
            # smooth normals across shallow bends so vertices can be shared (welded) along curved kerbs
            m = len(a)
            ns = n2.copy(); ne = n2.copy()
            for k in range(m):
                j = (k + 1) % m
                if np.hypot(*(b[k] - a[j])) < 1e-6 and (n2[k] * n2[j]).sum() > 0.8:
                    avg = n2[k] + n2[j]; avg /= np.hypot(*avg); ne[k] = avg; ns[j] = avg
            cum = np.concatenate([[0], np.cumsum(L)])
            for k in range(m):
                pos = [[a[k, 0], y0, a[k, 1]], [b[k, 0], y0, b[k, 1]], [b[k, 0], y1, b[k, 1]], [a[k, 0], y1, a[k, 1]]]
                nr = [[ns[k, 0], 0, ns[k, 1]], [ne[k, 0], 0, ne[k, 1]], [ne[k, 0], 0, ne[k, 1]], [ns[k, 0], 0, ns[k, 1]]]
                e1 = np.subtract(pos[1], pos[0]); e2 = np.subtract(pos[2], pos[0]); gn = np.cross(e1, e2)
                idx = [0, 1, 2, 0, 2, 3] if np.dot(gn, [n2[k, 0], 0, n2[k, 1]]) > 0 else [0, 2, 1, 0, 3, 2]
                uv = [[cum[k] / 2, 1], [cum[k + 1] / 2, 1], [cum[k + 1] / 2, 0.9], [cum[k] / 2, 0.9]]
                mb.add(mat, pos, nr, uv, [rgba], idx)

class Poly:
    """polyline with arc-length parametrisation and left normals (left of travel a->b; Japan drives on the left)"""
    def __init__(self, pts):
        self.p = np.asarray(pts, np.float64)
        d = self.p[1:] - self.p[:-1]; self.sl = np.hypot(d[:, 0], d[:, 1])
        keep = np.concatenate([[True], self.sl > 1e-6])
        self.p = self.p[keep]; d = self.p[1:] - self.p[:-1]; self.sl = np.hypot(d[:, 0], d[:, 1])
        self.cum = np.concatenate([[0], np.cumsum(self.sl)]); self.L = float(self.cum[-1])
        t = d / self.sl[:, None]
        self.segn = np.stack([t[:, 1], -t[:, 0]], 1)      # left normal per segment
        vn = np.zeros_like(self.p); vn[:-1] += self.segn; vn[1:] += self.segn
        ln = np.hypot(vn[:, 0], vn[:, 1]); vn /= ln[:, None]
        # mitre scale
        sc = np.ones(len(self.p)); sc[1:-1] = 1.0 / np.clip((vn[1:-1] * self.segn[:-1]).sum(1), 0.5, 1.0)
        self.vn = vn * sc[:, None]; self.t = t
    def at(self, s):
        s = min(max(s, 0.0), self.L)
        k = int(np.clip(np.searchsorted(self.cum, s, side="right") - 1, 0, len(self.sl) - 1))
        f = (s - self.cum[k]) / self.sl[k]
        return self.p[k] + (self.p[k + 1] - self.p[k]) * f, self.segn[k], self.t[k]
    def strip_pts(self, s0, s1):
        """(points, normals) along [s0,s1] including interior vertices"""
        P = []; N = []
        p, n, _ = self.at(s0); P.append(p); N.append(n)
        for k in range(1, len(self.p) - 1):
            if s0 + 0.05 < self.cum[k] < s1 - 0.05: P.append(self.p[k]); N.append(self.vn[k])
        p, n, _ = self.at(s1); P.append(p); N.append(n)
        return np.asarray(P), np.asarray(N)

def add_strip(mb, mat, pl, s0, s1, o0, o1, y=0.015, rgba=WHITE):
    if s1 - s0 < 0.05: return
    P, N = pl.strip_pts(s0, s1)
    lft = P + N * max(o0, o1); rgt = P + N * min(o0, o1)
    n = len(P)
    pos = np.zeros((2 * n, 3)); pos[0::2, 0] = lft[:, 0]; pos[0::2, 2] = lft[:, 1]; pos[1::2, 0] = rgt[:, 0]; pos[1::2, 2] = rgt[:, 1]; pos[:, 1] = y
    idx = []
    for k in range(n - 1):
        a, b, c, d = 2 * k, 2 * k + 1, 2 * k + 2, 2 * k + 3
        idx += [a, b, c, c, b, d]
    # ensure up-facing (per triangle)
    tri = np.asarray(idx).reshape(-1, 3); a = pos[tri]
    ny = np.cross(a[:, 1] - a[:, 0], a[:, 2] - a[:, 0])[:, 1]
    tri = np.where((ny < 0)[:, None], tri[:, ::-1], tri); idx = tri.reshape(-1)
    mb.add(mat, pos, [[0, 1, 0]], np.zeros((2 * n, 2)), [rgba], idx)

def subtract_intervals(a, b, blocked):
    out = [(a, b)]
    for (x, y) in blocked:
        nxt = []
        for (p, q) in out:
            if y <= p or x >= q: nxt.append((p, q)); continue
            if x > p: nxt.append((p, x))
            if y < q: nxt.append((y, q))
        out = nxt
    return [(p, q) for p, q in out if q - p > 0.5]

def markings(mb, mw, my, R):
    nodes, edges = R["nodes"], R["edges"]
    inc = collections.defaultdict(list)
    for k, e in enumerate(edges): inc[e["a"]].append(k); inc[e["b"]].append(k)
    cross = R["crossings"]
    stats = collections.Counter()
    stops = []
    for k, e in enumerate(edges):
        if not R["near"][k]: continue
        pl = Poly(e["pts"]); L = pl.L; w = e["width"]
        if L < 1.0: continue
        def trim(nd):
            others = [edges[j]["width"] for j in inc[nd] if j != k]
            if len(others) == 0: return 0.0
            if len(others) == 1 and not nodes[nd]["flags"]: return 0.0
            return min(max(others) / 2 + 1.5, L * 0.45)
        ta, tb = trim(e["a"]), trim(e["b"])
        blocked = [(0, ta), (L - tb, L)]
        # crossings on this edge
        cs = []
        for i, oid in enumerate(e["ids"][1:-1], 1):
            if oid in cross:
                tg = cross[oid][1]
                if tg.get("crossing") in ("unmarked", "no", "informal"): continue
                s = float(np.hypot(*(np.asarray(e["pts"][1:i + 1]) - np.asarray(e["pts"][:i])).T).sum())
                if s < ta + 1.0 or s > L - tb - 1.0:
                    if L - ta - tb < 8: continue
                    s = min(max(s, ta + 2.0), L - tb - 2.0)
                cs.append((s, tg))
        marked = e["klass"] <= 2 or (e["lanes"] >= 2 and w >= 5.4)
        half = w / 2
        for s, tg in cs:
            blocked.append((s - 2.6, s + 2.6))
            # zebra: stripes parallel to the travel direction
            o = -half + 0.45
            while o + 0.45 <= half - 0.3:
                add_strip(mb, mw, pl, s - 2.0, s + 2.0, o, o + 0.45); o += 0.9; stats["zebra_stripes"] += 1
            stats["crosswalks"] += 1
        # stop lines
        fa, fb = nodes[e["a"]]["flags"] & 1, nodes[e["b"]]["flags"] & 1
        internal = fa and fb and L < 26
        deg_a, deg_b = len(inc[e["a"]]), len(inc[e["b"]])
        if w >= 3.4 and not internal:
            # forward traffic (a->b) approaching b
            def stop_fwd(s): 
                lo, hi = (0.15, half - 0.3) if not e["oneway"] else (-half + 0.3, half - 0.3)
                add_strip(mb, mw, pl, s - 0.45, s, lo, hi); blocked.append((s, s + 0.01)); stats["stop_lines"] += 1
                p, n, t = pl.at(s - 0.2); stops.append((p[0] + n[0] * (lo + hi) / 2, p[1] + n[1] * (lo + hi) / 2))
            def stop_bwd(s):
                add_strip(mb, mw, pl, s, s + 0.45, -half + 0.3, -0.15); stats["stop_lines"] += 1
            if fb:
                s = L - tb
                near = [c for c, _ in cs if c > L - 30]
                if near: s = min(s, min(near) - 3.2)
                if s > 3: stop_fwd(s); blocked.append((s, L))
            if fa and not e["oneway"]:
                s = ta
                near = [c for c, _ in cs if c < 30]
                if near: s = max(s, max(near) + 3.2)
                if s < L - 3: stop_bwd(s); blocked.append((0, s))
            for c, tg in cs:   # mid-block crossings
                if c > 25 and not (fb and c > L - 30): stop_fwd(c - 3.2)
                if not e["oneway"] and c < L - 25 and not (fa and c < 30): stop_bwd(c + 3.2)
        if not marked: continue
        runs = subtract_intervals(0, L, blocked)
        lanes = max(1, int(e["lanes"]))
        lines = []       # (offset, style, material)   style: solid|dash
        if e["klass"] <= 2 and w >= 6.0:
            lines += [(half - 0.35, "solid", mw), (-half + 0.35, "solid", mw)]
        inner = w - 1.0 if e["klass"] <= 2 and w >= 6.0 else w - 0.4
        if e["oneway"]:
            lw = inner / lanes
            for i in range(1, lanes): lines.append((-inner / 2 + i * lw, "dash", mw))
        else:
            if lanes >= 2:
                lines.append((0.0, "solid" if lanes >= 4 or e["klass"] <= 2 else "dash", my if (lanes == 2 and e["klass"] <= 2) else mw))
                per = lanes // 2; lw = (inner / 2) / max(per, 1)
                for i in range(1, per): lines += [(i * lw, "dash", mw), (-i * lw, "dash", mw)]
                if lanes % 2 == 1 and per >= 1:   # odd lane count: extra lane on the forward side is ignored
                    pass
        for off, style, mat in lines:
            for (p, q) in runs:
                if style == "solid":
                    add_strip(mb, mat, pl, p, q, off - 0.075, off + 0.075); stats["solid_m"] += q - p
                else:
                    s = p + 1.0
                    while s + 5.0 <= q:
                        add_strip(mb, mat, pl, s, s + 5.0, off - 0.075, off + 0.075); s += 10.0; stats["dashes"] += 1
    print("markings", dict(stats))
    return stops

def main():
    R = load_roads()
    osm = OSM()
    bbox = box(*BB)
    surf = R["surface"]
    mb = MeshBuilder(CH)
    m_asph = mb.material("asphalt", texture="map_asphalt", color=(1, 1, 1, 1), roughness=0.9)
    m_side = mb.material("sidewalk", texture="map_sidewalk", color=(1, 1, 1, 1), roughness=0.85)
    m_conc = mb.material("concrete", texture="map_concrete", color=(0.9, 0.9, 0.9, 1), roughness=0.9)
    m_grass = mb.material("grass", texture="map_grass", color=(1, 1, 1, 1), roughness=1.0)
    m_water = mb.material("water", texture="map_water", color=(0.8, 0.9, 1.0, 1), roughness=0.08, metallic=0.0)
    m_kerb = mb.material("kerb", texture="map_concrete", color=(1.0, 1.0, 1.0, 1), roughness=0.9)
    m_rail = mb.material("rail_bed", texture="map_concrete", color=(0.55, 0.48, 0.42, 1), roughness=1.0)
    m_white = mb.material("marking_white", color=(0.92, 0.92, 0.9, 1), roughness=0.6)
    m_yellow = mb.material("marking_yellow", color=(0.95, 0.72, 0.08, 1), roughness=0.6)
    m_steel = mb.material("rail_steel", color=(0.35, 0.34, 0.33, 1), roughness=0.35, metallic=0.9)

    # ---- land-use polygons
    def collect(pred):
        gs = [g for _, _, t, g in osm.areas(pred)]
        return unary_union(gs).intersection(bbox) if gs else Polygon()
    water = collect(lambda t: t.get("natural") == "water" or t.get("waterway") in ("riverbank", "dock") or t.get("landuse") in ("reservoir", "basin")
                    or t.get("leisure") == "swimming_pool" and False)
    green = collect(lambda t: t.get("leisure") in ("park", "garden", "playground", "pitch") or t.get("landuse") in ("grass", "forest", "village_green", "recreation_ground", "cemetery", "meadow")
                    or t.get("natural") in ("wood", "scrub", "grassland", "shrubbery"))
    ap = os.path.join(CACHE, "areas.pkl")       # whole-city relations + the sea (build_areas.py, chunked build)
    if os.path.exists(ap):
        A = pickle.load(open(ap, "rb"))
        water = unary_union([water, shapely.clip_by_rect(A["water"], *bbox.bounds)])
        green = unary_union([green, shapely.clip_by_rect(A["green"], *bbox.bounds)])
    # parks contain paved plazas: only keep park interiors as grass where not covered by pedestrian areas / footways
    ped_area = collect(lambda t: t.get("highway") in ("pedestrian", "footway") and t.get("area") == "yes")
    foot = []
    rails = []
    for w in osm.ways.values():
        t = w["tags"]; c = osm.coords(w)
        if len(c) < 2: continue
        lay = parse_len(t.get("layer")) or 0
        if t.get("highway") in ("footway", "pedestrian", "path", "cycleway", "steps") and lay == 0 and t.get("bridge") in (None, "no") and t.get("tunnel") in (None, "no") and w["nodes"][0] != w["nodes"][-1]:
            foot.append(LineString(c).buffer((parse_len(t.get("width")) or 2.5) / 2, quad_segs=1, cap_style="flat"))
        if t.get("railway") in ("rail", "light_rail", "tram") and lay == 0 and t.get("bridge") in (None, "no") and t.get("tunnel") in (None, "no"):
            rails.append(LineString(c))
    foot = unary_union(foot).intersection(bbox) if foot else Polygon()
    railbed = unary_union([r.buffer(2.3, quad_segs=1, cap_style="flat") for r in rails]).intersection(bbox) if rails else Polygon()
    water = fix(water.difference(surf.buffer(0.3)))
    green = fix(green.difference(unary_union([surf.buffer(0.2), water, ped_area, foot, railbed])).buffer(-0.3).buffer(0.3).simplify(0.15))
    railbed = fix(railbed.difference(unary_union([surf.buffer(0.2), water])))
    land = fix(bbox.difference(unary_union([surf, water, green, railbed])))
    side_zone = unary_union([surf.buffer(3.4, quad_segs=1), ped_area, foot]).simplify(0.3)
    sidewalk = fix(land.intersection(side_zone)).simplify(0.05)
    filler = fix(land.difference(side_zone)).simplify(0.05)
    print("areas m2: road", round(surf.area), "sidewalk", round(sidewalk.area), "filler", round(filler.area), "green", round(green.area),
          "water", round(water.area), "railbed", round(railbed.area))
    Y = 0.12
    add_flat(mb, m_asph, surf, 0.0, 6.0)
    add_flat(mb, m_side, sidewalk, Y, 4.0)
    add_flat(mb, m_conc, filler, Y, 8.0, rgba=(225, 225, 225, 255))
    add_flat(mb, m_grass, green, Y, 6.0)
    add_flat(mb, m_water, water, 0.02, 12.0)
    add_flat(mb, m_rail, railbed, Y, 5.0)
    add_kerbs(mb, m_kerb, surf, 0.0, Y, (235, 235, 235, 255))
    # outer apron so the world does not end in a void
    A = 600.0
    apron = box(BB[0] - A, BB[1] - A, BB[2] + A, BB[3] + A).difference(bbox)
    add_flat(mb, m_conc, apron, Y - 0.02, 8.0, rgba=(150, 150, 150, 255))
    # rails on ground-level beds
    for r in rails:
        r = r.intersection(bbox)
        for ls in ([r] if r.geom_type == "LineString" else getattr(r, "geoms", [])):
            if ls.geom_type != "LineString" or ls.length < 2: continue
            pl = Poly(list(ls.coords))
            for o in (-0.5335, 0.5335):
                add_strip(mb, m_steel, pl, 0, pl.L, o - 0.04, o + 0.04, y=Y + 0.03)
    stops = markings(mb, m_white, m_yellow, R)
    mb.write("ground", tiled=True)
    pickle.dump(dict(water=water, green=green, railbed=railbed, sidewalk=sidewalk, foot=foot, ped=ped_area, stops=stops),
                open(os.path.join(WORK, "ground.pkl"), "wb"), protocol=4)
if __name__ == "__main__":
    main()
