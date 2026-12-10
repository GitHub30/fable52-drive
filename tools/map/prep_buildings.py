#!/usr/bin/env python3
"""Join PLATEAU building meshes with OSM building tags and derive footprints.

Output /tmp/umeda/buildings.pkl:
  plateau: list of dict(id,name,osm(tags),h,base,P,F,full(Polygon),ground(geometry),lod)
  osmfill: list of dict(osm id,tags,geom,h,minh)  -- OSM buildings/parts not covered by PLATEAU
"""
import os, pickle, math
import numpy as np, shapely
from shapely.geometry import Polygon, box
from shapely.strtree import STRtree
from shapely.ops import unary_union
from common import CACHE, BOUNDS
from osmlib import OSM, fix, polys, parse_len

def tri_union(P2):
    if len(P2) == 0: return Polygon()
    a = (P2[:, 1, 0] - P2[:, 0, 0]) * (P2[:, 2, 1] - P2[:, 0, 1]) - (P2[:, 2, 0] - P2[:, 0, 0]) * (P2[:, 1, 1] - P2[:, 0, 1])
    P2 = P2[np.abs(a) > 1e-3]
    if len(P2) == 0: return Polygon()
    ring = np.concatenate([P2, P2[:, :1]], 1).astype(np.float64)
    g = shapely.union_all(shapely.buffer(shapely.polygons(ring), 0.02, join_style="mitre"))
    return fix(g)

def osm_height(t):
    h = parse_len(t.get("height")) or parse_len(t.get("building:height"))
    if h is None:
        lv = parse_len(t.get("building:levels"))
        if lv: h = lv * 3.6 + 1.0
    return h

def main():
    pl = pickle.load(open(os.path.join(CACHE, "plateau_bldgs.pkl"), "rb"))
    osm = OSM()
    out = []
    for b in pl:
        P = b["P"].astype(np.float64); F = b["F"]
        base = P[:, 1].min(); top = P[:, 1].max()
        tri = P[F]
        n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        ln = np.linalg.norm(n, axis=1); ok = ln > 1e-9
        ny = np.where(ok, n[:, 1] / np.maximum(ln, 1e-12), 0)
        up = ok & (np.abs(ny) > 0.2)
        full = tri_union(tri[up][:, :, [0, 2]])
        low = ok & (ny < -0.7) & (tri[:, :, 1].max(1) < base + 2.5)
        ground = tri_union(tri[low][:, :, [0, 2]])
        if full.is_empty:
            continue
        if ground.is_empty or ground.area < 4.0:
            ground = full if (top - base) < 12 or ground.is_empty else ground
        out.append(dict(id=b["id"], name=b["name"], lod=b["lod"], h=float(top - base), base=float(base), mh=b["mh"],
                        usage=b["usage"], cls=b["cls"], P=b["P"], F=b["F"], full=full, ground=ground, osm={}))
    print("plateau buildings", len(out))
    tree = STRtree([b["full"] for b in out])
    # OSM buildings
    obs = list(osm.areas(lambda t: "building" in t and t.get("building") != "no"))
    parts = list(osm.areas(lambda t: "building:part" in t and t.get("building:part") != "no"))
    print("osm buildings", len(obs), "parts", len(parts))
    # tag join: each PLATEAU building gets tags of the OSM building with max overlap
    best = {}
    for kind, oid, tags, g in obs:
        for i in tree.query(g):
            a = out[i]["full"].intersection(g).area
            if a > 0.3 * min(out[i]["full"].area, g.area) and a > best.get(i, (0,))[0]:
                best[i] = (a, tags, oid)
    for i, (a, tags, oid) in best.items():
        out[i]["osm"] = tags; out[i]["osm_id"] = oid
    print("tag-joined", len(best))
    # OSM fill: buildings not covered by PLATEAU
    bb = box(BOUNDS["minX"] - 45, BOUNDS["minZ"] - 45, BOUNDS["maxX"] + 45, BOUNDS["maxZ"] + 45)
    fill = []
    part_tree = STRtree([p[3] for p in parts]) if parts else None
    for kind, oid, tags, g in obs + parts:
        if g.area < 20 or not bb.contains(g.centroid): continue
        if tags.get("location") == "underground" or (parse_len(tags.get("layer")) or 0) < 0: continue
        near = tree.query(g)
        cov = unary_union([out[i]["full"] for i in near]).intersection(g).area / g.area if len(near) else 0.0
        if cov > 0.35: continue
        is_part = "building:part" in tags
        if not is_part and part_tree is not None:
            pa = sum(parts[i][3].intersection(g).area for i in part_tree.query(g))
            if pa > 0.6 * g.area: continue        # represented by its parts
        h = osm_height(tags)
        minh = parse_len(tags.get("min_height")) or ((parse_len(tags.get("building:min_level")) or 0) * 3.6)
        fill.append(dict(oid=oid, tags=tags, geom=g, h=h, minh=minh or 0.0, cov=cov))
    print("osm fill", len(fill), "with height", sum(1 for f in fill if f["h"]))
    for f in sorted(fill, key=lambda f: -(f["h"] or 0))[:40]:
        c = f["geom"].centroid
        print("  fill", f["oid"], f["tags"].get("name"), f["tags"].get("building") or f["tags"].get("building:part"), f["h"], round(f["geom"].area), round(c.x), round(c.y), round(f["cov"], 2))
    pickle.dump(dict(plateau=out, osmfill=fill), open(os.path.join(CACHE, "buildings.pkl"), "wb"), protocol=4)
    # report: tallest PLATEAU buildings with names
    for b in sorted(out, key=lambda b: -b["h"])[:45]:
        c = b["full"].centroid
        print("  tall", round(b["h"], 1), b["lod"], b["name"], b["osm"].get("name"), b["osm"].get("building"), round(c.x), round(c.y), len(b["F"]))
    import collections
    print(collections.Counter(b["usage"] for b in out).most_common(12))
    print(collections.Counter(b["osm"].get("building") for b in out).most_common(20))
if __name__ == "__main__":
    main()
