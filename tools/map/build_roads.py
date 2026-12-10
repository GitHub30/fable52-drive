#!/usr/bin/env python3
"""OSM highways -> drivable road graph (roads.bin) + road surface polygons + elevated ways.

Cache output: /tmp/umeda/roads.pkl
"""
import os, pickle, struct, math, collections
import numpy as np, shapely
from shapely.geometry import LineString, Point, box
from shapely.strtree import STRtree
from shapely.ops import unary_union
from common import CACHE, OUT, BOUNDS
from osmlib import OSM, parse_len, polys

DRIVABLE = {"trunk", "primary", "secondary", "tertiary", "residential", "unclassified", "service",
            "trunk_link", "primary_link", "secondary_link", "tertiary_link", "living_street"}
KLASS = {"trunk": 0, "primary": 0, "trunk_link": 0, "primary_link": 0, "secondary": 1, "secondary_link": 1,
         "tertiary": 2, "tertiary_link": 2}
BB = (BOUNDS["minX"], BOUNDS["minZ"], BOUNDS["maxX"], BOUNDS["maxZ"])

def inside(p):
    return BB[0] <= p[0] <= BB[2] and BB[1] <= p[1] <= BB[3]

def cut(p, q):
    """point where segment p(inside)->q(outside) leaves the bbox"""
    t = 1.0
    for ax, lo, hi in ((0, BB[0], BB[2]), (1, BB[1], BB[3])):
        d = q[ax] - p[ax]
        if d > 0: t = min(t, (hi - p[ax]) / d)
        elif d < 0: t = min(t, (lo - p[ax]) / d)
    t = max(0.0, min(1.0, t))
    return (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)

def elevated(t):
    lay = parse_len(t.get("layer")) or 0
    return (t.get("bridge") not in (None, "no")) or lay >= 1

def way_attrs(t):
    hw = t["highway"]; one = t.get("oneway") in ("yes", "1", "true") or t.get("junction") == "roundabout"
    rev = t.get("oneway") == "-1"
    lanes = parse_len(t.get("lanes")); width = parse_len(t.get("width"))
    link = hw.endswith("_link"); base = hw.replace("_link", "")
    if lanes: lanes = int(lanes)
    if not lanes:
        if link: lanes = 1
        elif base in ("trunk", "primary"): lanes = 3 if one else 4
        elif base == "secondary": lanes = 2
        elif base == "tertiary": lanes = 1 if one else 2
        elif base in ("residential", "unclassified", "living_street"): lanes = 1 if one else 2
        else: lanes = 1
        tagged = False
    else:
        tagged = True
    if width is not None and (width < 2.7 or width > 40): width = None
    if width is None:
        if tagged or base in ("trunk", "primary", "secondary"):
            lw = 3.25 if base in ("trunk", "primary") else 3.0
            width = lanes * lw + (1.0 if lanes > 1 else 1.4)
        elif link: width = 4.5
        elif base == "tertiary": width = 5.0 if one else 7.0
        elif base in ("residential", "unclassified", "living_street"): width = 4.2 if one else 5.6
        else: width = 3.0 if t.get("service") == "alley" else 3.6
    width = min(width, 30.0)
    ms = parse_len((t.get("maxspeed") or "").split(";")[0]) if t.get("maxspeed") else None
    if not ms:
        ms = {"trunk": 50, "primary": 50, "secondary": 50, "tertiary": 40, "residential": 30, "unclassified": 30,
              "living_street": 20}.get(base, 20)
        if link: ms = 40
    return dict(hw=hw, oneway=1 if (one or rev) else 0, rev=rev, lanes=lanes, width=float(width), maxspeed=float(ms),
                name=t.get("name") or "", klass=KLASS.get(hw, 3), tagged=tagged)

def main():
    osm = OSM()
    b = pickle.load(open(os.path.join(CACHE, "buildings.pkl"), "rb"))
    ground_polys = [p for bl in b["plateau"] for p in polys(bl["ground"])]
    gtree = STRtree(ground_polys)

    pieces = []      # dict(ids, pts, attrs)
    elev = []        # elevated / motorway ways for deck rendering
    synth = [-1]
    for w in osm.ways.values():
        t = w["tags"]; hw = t.get("highway")
        if not hw: continue
        c = osm.coords(w)
        if len(c) < 2: continue
        lay = parse_len(t.get("layer")) or 0
        if hw in ("motorway", "motorway_link") or (hw in DRIVABLE and elevated(t)):
            lanes = int(parse_len(t.get("lanes")) or (2 if hw == "motorway" else 1))
            elev.append(dict(id=w["id"], nodes=w["nodes"], pts=c, layer=lay, lanes=lanes, hw=hw, name=t.get("name"),
                             bridge=t.get("bridge") not in (None, "no"), width=lanes * 3.4 + 2.0, kind="road"))
            continue
        if hw in ("footway", "path", "pedestrian", "steps", "corridor") and t.get("bridge") not in (None, "no") and lay >= 1 and t.get("area") != "yes":
            elev.append(dict(id=w["id"], nodes=w["nodes"], pts=c, layer=lay, lanes=0, hw=hw, name=t.get("name"), bridge=True,
                             width=parse_len(t.get("width")) or 3.5, kind="foot"))
            continue
        if hw not in DRIVABLE: continue
        if t.get("tunnel") == "yes" or lay < 0: continue
        if t.get("access") in ("no", "private") or t.get("area") == "yes": continue
        if t.get("service") in ("parking_aisle", "driveway", "drive-through"): continue
        if t.get("indoor") == "yes" or t.get("location") == "underground": continue
        a = way_attrs(t)
        ids = list(w["nodes"]); pts = list(c)
        if a["rev"]: ids.reverse(); pts.reverse()
        a["passage"] = t.get("tunnel") == "building_passage" or t.get("covered") not in (None, "no")
        cur_i, cur_p = [], []
        for k in range(len(pts)):
            p = pts[k]; pin = inside(p)
            if k > 0:
                q = pts[k - 1]; qin = inside(q)
                if qin and not pin:
                    cur_i.append(synth[0]); synth[0] -= 1; cur_p.append(cut(q, p))
                    pieces.append(dict(ids=cur_i, pts=cur_p, **a)); cur_i, cur_p = [], []
                elif pin and not qin:
                    cur_i.append(synth[0]); synth[0] -= 1; cur_p.append(cut(p, q))
            if pin:
                cur_i.append(ids[k]); cur_p.append(p)
        if len(cur_p) >= 2: pieces.append(dict(ids=cur_i, pts=cur_p, **a))
    pieces = [p for p in pieces if len(p["pts"]) >= 2]
    print("pieces", len(pieces), "elevated ways", len(elev))

    # ---- split at shared nodes
    use = collections.Counter()
    for p in pieces:
        for k, i in enumerate(p["ids"]):
            use[i] += 2 if k in (0, len(p["ids"]) - 1) else 1
        for i, cnt in collections.Counter(p["ids"]).items():
            if cnt > 1: use[i] += 2
    edges = []
    for p in pieces:
        s = 0
        for k in range(1, len(p["ids"])):
            if use[p["ids"][k]] >= 2 or k == len(p["ids"]) - 1:
                e = {key: p[key] for key in ("hw", "oneway", "lanes", "width", "maxspeed", "name", "klass", "passage", "tagged")}
                e["ids"] = p["ids"][s:k + 1]; e["pts"] = p["pts"][s:k + 1]
                if e["ids"][0] != e["ids"][-1] or len(e["ids"]) > 3:
                    edges.append(e)
                s = k

    def elen(e):
        a = np.asarray(e["pts"]); return float(np.hypot(*(a[1:] - a[:-1]).T).sum())

    def components(edges):
        par = {}
        def find(x):
            while par.setdefault(x, x) != x:
                par[x] = par[par[x]]; x = par[x]
            return x
        for e in edges: par[find(e["ids"][0])] = find(e["ids"][-1])
        comp = collections.defaultdict(float)
        for e in edges: comp[find(e["ids"][0])] += elen(e)
        return find, comp
    find, comp = components(edges)
    big = max(comp, key=comp.get)
    print("components", len(comp), "largest length", round(comp[big]), "dropped length", round(sum(comp.values()) - comp[big]))
    edges = [e for e in edges if find(e["ids"][0]) == big]

    # ---- signals
    sig_nodes = {i for i, t in osm.ntags.items() if t.get("highway") == "traffic_signals"}
    cross_nodes = {i: t for i, t in osm.ntags.items() if t.get("highway") == "crossing" or t.get("crossing")}

    def degree(edges):
        d = collections.Counter()
        for e in edges: d[e["ids"][0]] += 1; d[e["ids"][-1]] += 1
        return d

    def merge_pass(edges, keep):
        """merge degree-2 nodes with compatible attributes; prune short dead-end stubs"""
        changed = True
        while changed:
            changed = False
            inc = collections.defaultdict(list)
            for k, e in enumerate(edges):
                inc[e["ids"][0]].append((k, 0)); inc[e["ids"][-1]].append((k, 1))
            dead = set()
            for n, lst in inc.items():
                if len(lst) != 2 or n in keep or n < 0: continue
                (k1, s1), (k2, s2) = lst
                if k1 == k2 or k1 in dead or k2 in dead: continue
                e1, e2 = edges[k1], edges[k2]
                if any(e1[a] != e2[a] for a in ("name", "klass", "lanes", "oneway", "passage")): continue
                if e1["oneway"] and s1 == s2: continue
                # orient: e1 ends at n, e2 starts at n
                if e1["oneway"]:
                    if s1 == 0: e1, e2, k1, k2 = e2, e1, k2, k1
                else:
                    if s1 == 0: e1["ids"].reverse(); e1["pts"].reverse()
                    if s2 == 1: e2["ids"].reverse(); e2["pts"].reverse()
                if e1["ids"][-1] != n or e2["ids"][0] != n: continue
                if e1["ids"][0] == e2["ids"][-1]: continue    # would create a loop edge
                l1, l2 = elen(e1), elen(e2)
                e1["width"] = (e1["width"] * l1 + e2["width"] * l2) / max(l1 + l2, 1e-6)
                e1["maxspeed"] = min(e1["maxspeed"], e2["maxspeed"]) if abs(l1 - l2) < 1 else (e1["maxspeed"] if l1 > l2 else e2["maxspeed"])
                e1["ids"] = e1["ids"] + e2["ids"][1:]; e1["pts"] = e1["pts"] + e2["pts"][1:]
                dead.add(k2); changed = True
            if dead:
                edges = [e for k, e in enumerate(edges) if k not in dead]
        return edges

    deg = degree(edges)
    # signal flags: tagged node that is a junction -> flag; otherwise snap to a junction within 35 m along the edge
    flagged = set(); keep = set()
    for e in edges:
        ids = e["ids"]; a = np.asarray(e["pts"]); cum = np.concatenate([[0], np.cumsum(np.hypot(*(a[1:] - a[:-1]).T))])
        for k, i in enumerate(ids):
            if i in sig_nodes:
                if k in (0, len(ids) - 1) and deg[i] >= 3: flagged.add(i); continue
                d0, d1 = cum[k], cum[-1] - cum[k]
                cands = [(d, n) for d, n in ((d0, ids[0]), (d1, ids[-1])) if deg[n] >= 3 and d < 35]
                if cands: flagged.add(min(cands)[1])
                else: flagged.add(i); keep.add(i)
    # split edges at kept mid-block signal nodes
    new = []
    for e in edges:
        s = 0
        for k in range(1, len(e["ids"])):
            if (e["ids"][k] in keep and 0 < k < len(e["ids"]) - 1) or k == len(e["ids"]) - 1:
                ne = dict(e); ne["ids"] = e["ids"][s:k + 1]; ne["pts"] = e["pts"][s:k + 1]; new.append(ne); s = k
    edges = new
    # prune short dead-end stubs (not at bbox boundary), twice
    for _ in range(3):
        deg = degree(edges)
        edges = [e for e in edges if not (e["klass"] == 3 and elen(e) < 22 and
                 ((deg[e["ids"][0]] == 1 and e["ids"][0] > 0) or (deg[e["ids"][-1]] == 1 and e["ids"][-1] > 0)))]
    edges = merge_pass(edges, flagged | keep)
    find, comp = components(edges); big = max(comp, key=comp.get)
    edges = [e for e in edges if find(e["ids"][0]) == big]
    # junction cluster flagging: junction nodes joined to a flagged node by a short edge (dual carriageway crossings)
    deg = degree(edges)
    for _ in range(2):
        for e in edges:
            a, bn = e["ids"][0], e["ids"][-1]
            if elen(e) < 28 and deg[a] >= 3 and deg[bn] >= 3 and ((a in flagged) != (bn in flagged)):
                flagged.add(a); flagged.add(bn)

    # ---- adaptive width from real building clearance (PLATEAU footprints)
    narrowed = 0
    for e in edges:
        ls = LineString(e["pts"]); L = ls.length
        if L < 14: continue
        ds = np.arange(7.0, L - 6.9, 4.0)
        pts = shapely.points([ls.interpolate(d).coords[0] for d in ds])
        idx, dist = gtree.query_nearest(pts, return_distance=True, all_matches=False)
        dd = np.full(len(pts), 99.0); dd[idx[0]] = dist
        dd = dd[dd > 0.9]
        if len(dd) < 3: continue
        c = float(np.percentile(dd, 15))
        maxw = 2 * c - 0.5
        minw = 2.7 if e["lanes"] <= 1 else e["lanes"] * 2.7
        if e["width"] > maxw:
            nw = max(maxw, minw)
            if nw < e["width"] - 0.05: narrowed += 1; e["width"] = nw
        if not e["tagged"] and e["lanes"] == 2 and e["width"] < 4.8: e["lanes"] = 1
    print("edges", len(edges), "narrowed by building clearance", narrowed)

    # ---- nodes / names
    nid = {}; nodes = []
    for e in edges:
        for i, p in ((e["ids"][0], e["pts"][0]), (e["ids"][-1], e["pts"][-1])):
            if i not in nid:
                nid[i] = len(nodes); nodes.append(dict(x=p[0], z=p[1], flags=1 if i in flagged else 0, osm=i))
    name_len = collections.Counter()
    for e in edges:
        if e["name"]: name_len[e["name"]] += elen(e)
    names = [""] + [n for n, _ in name_len.most_common()]
    nameid = {n: k for k, n in enumerate(names)}
    for e in edges:
        e["a"] = nid[e["ids"][0]]; e["b"] = nid[e["ids"][-1]]; e["nameId"] = nameid[e["name"]]; e["len"] = elen(e)

    # ---- road surface polygons
    bufs = [LineString(e["pts"]).buffer(e["width"] / 2, quad_segs=2) for e in edges]
    surf = unary_union(bufs)
    surf = surf.buffer(2.0, quad_segs=2).buffer(-2.0, quad_segs=2)      # round the inner corners of junctions
    surf = surf.intersection(box(*BB)).simplify(0.15)
    print("road surface area", round(surf.area), "m2; total edge length", round(sum(e["len"] for e in edges)), "m; nodes", len(nodes),
          "signal nodes", sum(n["flags"] for n in nodes))
    print("klass lengths", {k: round(sum(e["len"] for e in edges if e["klass"] == k)) for k in range(4)})

    # ---- write roads.bin
    pts_all = []; rec = []
    for e in edges:
        rec.append((e["a"], e["b"], len(pts_all), len(e["pts"]), e["width"], int(e["lanes"]), int(e["oneway"]), e["maxspeed"], e["nameId"], e["klass"]))
        pts_all.extend(e["pts"])
    with open(os.path.join(OUT, "roads.bin"), "wb") as f:
        f.write(struct.pack("<6I", 0x53445255, 1, len(nodes), len(edges), len(pts_all), 0))
        for n in nodes: f.write(struct.pack("<ffI", n["x"], n["z"], n["flags"]))
        for r in rec: f.write(struct.pack("<4IfIIfII", *r))
        f.write(np.asarray(pts_all, "<f4").tobytes())
    # make float32-exact copies so meshes match the graph
    for e in edges: e["pts"] = [(float(np.float32(x)), float(np.float32(z))) for x, z in e["pts"]]
    crossings = {i: (osm.nodes[i], t) for i, t in cross_nodes.items() if i in osm.nodes}
    pickle.dump(dict(nodes=nodes, edges=edges, names=names, surface=surf, elevated=elev, crossings=crossings,
                     sig_osm={i: osm.nodes[i] for i in sig_nodes if i in osm.nodes}),
                open(os.path.join(CACHE, "roads.pkl"), "wb"), protocol=4)
    print("names:", names)
if __name__ == "__main__":
    main()
