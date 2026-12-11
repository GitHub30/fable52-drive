#!/usr/bin/env python3
"""Fallback for fetch_osm.py when the Overpass mirrors are too slow: cut the missing osm_part_j_i.json pieces out of a
Geofabrik-style .osm.pbf extract (e.g. https://download.openstreetmap.fr/extracts/asia/japan/kansai-latest.osm.pbf),
in the same element format and with the same tag filters as fetch_osm.Q (ways / relations touching the piece, tagged
nodes inside it, plus every node and member way they use). Needs pyosmium.

usage: pbf_parts.py <extract.osm.pbf> [--all]
"""
import json, os, sys
import osmium
from common import CACHE, BBOX_CITY, M

WAY_KEYS = ("highway", "building", "building:part", "railway", "natural", "waterway", "leisure", "landuse", "man_made",
            "amenity", "bridge", "area", "public_transport")
REL_KEYS = ("building", "building:part", "natural", "waterway", "leisure", "landuse")
PAD = 0.02           # node coordinates are kept this far (deg) around the city, for ways that leave a piece

def node_ok(t):
    return ("railway" in t or t.get("natural") == "tree" or "highway" in t or "crossing" in t or t.get("amenity") == "police"
            or "tourism" in t or "station" in t or "public_transport" in t)

def pieces():
    s, w, n, e = BBOX_CITY[0] - M, BBOX_CITY[1] - M, BBOX_CITY[2] + M, BBOX_CITY[3] + M
    ny, nx = max(1, round((n - s) / 0.025)), max(1, round((e - w) / 0.03))
    for j in range(ny):
        for i in range(nx):
            yield j, i, (s + (n - s) * j / ny, w + (e - w) * i / nx, s + (n - s) * (j + 1) / ny, w + (e - w) * (i + 1) / nx)

def main():
    src = sys.argv[1]
    todo = [(j, i, bb) for j, i, bb in pieces() if "--all" in sys.argv or not os.path.exists(os.path.join(CACHE, "osm_part_%d_%d.json" % (j, i)))]
    print(len(todo), "pieces to cut", flush=True)
    if not todo: return
    S, W, N, E = BBOX_CITY[0] - PAD, BBOX_CITY[1] - PAD, BBOX_CITY[2] + PAD, BBOX_CITY[3] + PAD
    # pass 1: relations (with their member ways)
    rels = {}; members = set()
    for o in osmium.FileProcessor(src, osmium.osm.RELATION):
        t = dict(o.tags)
        if any(k in t for k in REL_KEYS) or t.get("type") == "building":
            rels[o.id] = dict(type="relation", id=o.id, members=[dict(type={"n": "node", "w": "way", "r": "relation"}[m.type], ref=m.ref, role=m.role) for m in o.members], tags=t)
            members.update(m.ref for m in o.members if m.type == "w")
    print("relations", len(rels), flush=True)
    # pass 2: nodes near the city, wanted ways
    coords = {}; tnodes = {}; ways = {}
    for o in osmium.FileProcessor(src, osmium.osm.NODE | osmium.osm.WAY):
        if o.is_node():
            if not o.location.valid(): continue
            la, lo = o.location.lat, o.location.lon
            if S < la < N and W < lo < E:
                coords[o.id] = (la, lo)
                if len(o.tags):
                    t = dict(o.tags)
                    if node_ok(t): tnodes[o.id] = t
        else:
            t = dict(o.tags) if len(o.tags) else {}
            if (t and any(k in t for k in WAY_KEYS)) or o.id in members:
                nds = [n.ref for n in o.nodes]
                if any(n in coords for n in nds):
                    ways[o.id] = dict(type="way", id=o.id, nodes=nds, tags=t, wanted=bool(t and any(k in t for k in WAY_KEYS)))
    print("nodes", len(coords), "tagged", len(tnodes), "ways", len(ways), flush=True)
    for j, i, (s, w, n, e) in todo:
        inb = lambda nid: nid in coords and s <= coords[nid][0] <= n and w <= coords[nid][1] <= e
        ws = {k: v for k, v in ways.items() if v["wanted"] and any(inb(x) for x in v["nodes"])}
        rs = {}
        for k, r in rels.items():
            mw = [m["ref"] for m in r["members"] if m["type"] == "way"]
            if any(m in ws or (m in ways and any(inb(x) for x in ways[m]["nodes"])) for m in mw):
                rs[k] = r
                for m in mw:
                    if m in ways: ws.setdefault(m, ways[m])
        nids = {x for v in ws.values() for x in v["nodes"]} | {k for k in tnodes if inb(k)}
        out = []
        for nid in nids:
            if nid not in coords: continue
            el = dict(type="node", id=nid, lat=coords[nid][0], lon=coords[nid][1])
            if nid in tnodes: el["tags"] = tnodes[nid]
            out.append(el)
        for v in ws.values():
            el = dict(type="way", id=v["id"], nodes=v["nodes"])
            if v["tags"]: el["tags"] = v["tags"]
            out.append(el)
        out += rs.values()
        p = os.path.join(CACHE, "osm_part_%d_%d.json" % (j, i))
        json.dump(out, open(p + ".tmp", "w")); os.replace(p + ".tmp", p)
        print("part", j, i, len(out), "elements", flush=True)

if __name__ == "__main__":
    main()
