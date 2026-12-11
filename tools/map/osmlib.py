"""Minimal OSM (Overpass JSON) loader + polygon assembly in local metres."""
import json, os
from shapely.geometry import Polygon, LineString, MultiPolygon
from shapely.ops import polygonize, unary_union
from shapely.validation import make_valid
from common import CACHE, ll2xz, BBOX_FETCH, BBOX_CITY, M

def part_files(bb=None):
    """osm_part_j_i.json pieces of the city download (fetch_osm.py grid) that overlap bb (s, w, n, e)"""
    s, w, n, e = BBOX_CITY[0] - M, BBOX_CITY[1] - M, BBOX_CITY[2] + M, BBOX_CITY[3] + M
    ny, nx = max(1, round((n - s) / 0.025)), max(1, round((e - w) / 0.03))
    out = []
    for j in range(ny):
        for i in range(nx):
            pb = (s + (n - s) * j / ny, w + (e - w) * i / nx, s + (n - s) * (j + 1) / ny, w + (e - w) * (i + 1) / nx)
            p = os.path.join(CACHE, "osm_part_%d_%d.json" % (j, i))
            if (bb is None or (pb[0] < bb[2] and pb[2] > bb[0] and pb[1] < bb[3] and pb[3] > bb[1])) and os.path.exists(p):
                out.append(p)
    return out

class OSM:
    def __init__(self, path=None, keep=None, bbox="region"):
        """osm.json if present, else the download pieces overlapping the bbox (all of them with bbox=None).
        keep(tags) -> bool: only tagged ways / relations / nodes passing it are kept (with the nodes they use)."""
        path = path or os.path.join(CACHE, "osm.json")
        if os.path.exists(path):
            els = json.load(open(path))["elements"]
        else:
            seen = {}; files = part_files(BBOX_FETCH if bbox == "region" else bbox); members = set()
            if keep is not None:      # the (often untagged) member ways of kept relations
                for p in files:
                    for el in json.load(open(p)):
                        if el["type"] == "relation" and keep(el.get("tags") or {}):
                            members.update(m["ref"] for m in el.get("members", []) if m["type"] == "way")
            for p in files:
                for el in json.load(open(p)):
                    if keep is not None and el["type"] != "node" and not keep(el.get("tags") or {}) and not (el["type"] == "way" and el["id"] in members): continue
                    k = (el["type"], el["id"])
                    if k not in seen or len(el) > len(seen[k]): seen[k] = el
            if keep is not None:
                used = set()
                for (t, _), el in seen.items():
                    if t == "way": used.update(el["nodes"])
                seen = {k: el for k, el in seen.items() if k[0] != "node" or k[1] in used or (el.get("tags") and keep(el["tags"]))}
            els = seen.values()
        self.nodes = {}; self.ntags = {}; self.ways = {}; self.rels = {}
        for e in els:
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
