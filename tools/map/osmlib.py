"""Minimal OSM (Overpass JSON) loader + polygon assembly in local metres."""
import json, os
from shapely.geometry import Polygon, LineString, MultiPolygon
from shapely.ops import polygonize, unary_union
from shapely.validation import make_valid
from common import CACHE, ll2xz

class OSM:
    def __init__(self, path=None):
        j = json.load(open(path or os.path.join(CACHE, "osm.json")))
        self.nodes = {}; self.ntags = {}; self.ways = {}; self.rels = {}
        for e in j["elements"]:
            t = e["type"]
            if t == "node":
                self.nodes[e["id"]] = ll2xz(e["lat"], e["lon"])
                if e.get("tags"): self.ntags[e["id"]] = e["tags"]
            elif t == "way":
                self.ways[e["id"]] = e
            elif t == "relation":
                self.rels[e["id"]] = e
        for w in self.ways.values(): w.setdefault("tags", {})
        for r in self.rels.values(): r.setdefault("tags", {})

    def coords(self, w):
        return [self.nodes[n] for n in w["nodes"] if n in self.nodes]

    def way_polygon(self, w):
        c = self.coords(w)
        if len(c) < 4 or w["nodes"][0] != w["nodes"][-1]: return None
        return fix(Polygon(c))

    def rel_polygon(self, r):
        outers, inners = [], []
        for m in r.get("members", []):
            if m["type"] != "way" or m["ref"] not in self.ways: continue
            c = self.coords(self.ways[m["ref"]])
            if len(c) < 2: continue
            (inners if m.get("role") == "inner" else outers).append(LineString(c))
        if not outers: return None
        po = list(polygonize(unary_union(outers)))
        if not po: return None
        g = unary_union(po)
        if inners:
            pi = list(polygonize(unary_union(inners)))
            if pi: g = g.difference(unary_union(pi))
        return fix(g)

    def areas(self, pred):
        """yield (kind, id, tags, geometry) for closed ways / multipolygon relations whose tags satisfy pred"""
        for w in self.ways.values():
            if pred(w["tags"]):
                g = self.way_polygon(w)
                if g is not None and not g.is_empty: yield ("way", w["id"], w["tags"], g)
        for r in self.rels.values():
            if pred(r["tags"]):
                g = self.rel_polygon(r)
                if g is not None and not g.is_empty: yield ("relation", r["id"], r["tags"], g)

def fix(g):
    if g is None: return None
    if not g.is_valid:
        g = make_valid(g)
    if g.geom_type in ("GeometryCollection", "MultiLineString", "LineString", "Point", "MultiPoint"):
        ps = [p for p in getattr(g, "geoms", []) if p.geom_type in ("Polygon", "MultiPolygon")]
        g = unary_union(ps) if ps else Polygon()
    return g

def polys(g):
    """iterate simple Polygons of any geometry"""
    if g is None or g.is_empty: return
    if g.geom_type == "Polygon":
        yield g
    elif hasattr(g, "geoms"):
        for p in g.geoms:
            yield from polys(p)

def parse_len(v):
    if v is None: return None
    try:
        return float(str(v).lower().replace("m", "").replace(",", ".").strip())
    except ValueError:
        return None
