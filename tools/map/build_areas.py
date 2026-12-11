#!/usr/bin/env python3
"""Whole-city area geometry that a region of a chunked build cannot assemble from its own OSM pieces -> CACHE/areas.pkl

* multipolygon relations (rivers such as the Yodo, the bay's docks, large parks): their member ways run through many
  pieces, so a region would only see part of the ring;
* the sea (Osaka Bay): faces of the coastline (natural=coastline, land on the left) cut by the city box.

build_ground.py adds these (clipped to its region) to the water / green it collects itself from closed ways.
"""
import os, pickle
import numpy as np, shapely
from shapely.geometry import LineString, box
from shapely.ops import unary_union, polygonize
from shapely.strtree import STRtree
from common import CACHE, MINX, MINZ, MAXX, MAXZ
from osmlib import OSM, fix

WATER = lambda t: t.get("natural") == "water" or t.get("waterway") in ("riverbank", "dock") or t.get("landuse") in ("reservoir", "basin")
GREEN = lambda t: (t.get("leisure") in ("park", "garden", "playground", "pitch") or t.get("landuse") in ("grass", "forest", "village_green", "recreation_ground", "cemetery", "meadow")
                   or t.get("natural") in ("wood", "scrub", "grassland", "shrubbery"))

def sea(osm, B):
    lines = []
    for w in osm.ways.values():
        if w["tags"].get("natural") == "coastline":
            c = osm.coords(w)
            if len(c) >= 2: lines.append(LineString(c))
    if not lines: return shapely.Polygon()
    segs = []      # (a, b) of every coastline segment, for the side test
    for l in lines:
        c = np.asarray(l.coords); segs += list(zip(c[:-1], c[1:]))
    sl = [LineString([a, b]) for a, b in segs]; tree = STRtree(sl)
    faces = list(polygonize(unary_union([l.intersection(B) for l in lines] + [B.exterior])))
    out = []
    for f in faces:
        p = f.representative_point()
        k = tree.nearest(p); a, b = segs[k]
        q = np.asarray(sl[k].interpolate(sl[k].project(p)).coords[0])
        d = b - a; v = np.array([p.x, p.y]) - q
        # land is on the left of the way in (east, north); with z pointing south that is cross(d, v) < 0 here
        if d[0] * v[1] - d[1] * v[0] > 0: out.append(f)
    return fix(unary_union(out)) if out else shapely.Polygon()

def main():
    B = box(MINX - 300, MINZ - 300, MAXX + 300, MAXZ + 300)
    osm = OSM(bbox=None, keep=lambda t: t.get("natural") is not None or t.get("waterway") is not None or t.get("landuse") is not None
              or t.get("leisure") is not None or t.get("type") == "multipolygon" and bool(t.get("water")))
    print("ways", len(osm.ways), "relations", len(osm.rels), flush=True)
    def rels(pred):
        gs = []
        for r in osm.rels.values():
            if pred(r["tags"]):
                g = osm.rel_polygon(r)
                if g is not None and not g.is_empty: gs.append(g)
        return fix(unary_union(gs).intersection(B)) if gs else shapely.Polygon()
    water = rels(WATER); green = rels(GREEN)
    s = sea(osm, B)
    print("relation water %.1f km2, relation green %.1f km2, sea %.1f km2" % (water.area / 1e6, green.area / 1e6, s.area / 1e6))
    pickle.dump(dict(water=fix(unary_union([water, s])), green=green, sea=s), open(os.path.join(CACHE, "areas.pkl"), "wb"), protocol=4)

if __name__ == "__main__":
    main()
