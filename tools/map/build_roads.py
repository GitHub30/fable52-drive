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
    if lanes: lanes = int(lanes) if 1 <= lanes <= 12 else None     # bad tags ("-1", "1-2" misparsed)
    if width is not None and not (1.5 <= width <= 60): width = None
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
    # whole-network step of a chunked build: only what the road graph needs, from every download piece
    osm = OSM(bbox=None, keep=lambda t: bool(t.get("highway") or t.get("railway") or t.get("crossing") or t.get("natural") == "water"
                                              or t.get("waterway") or t.get("water")))
    # building footprints: buildings.pkl, or every region's (UMEDA_BLDG_PKLS="a:b:..", chunked build)
    ground_polys = []
    for bp in (os.environ.get("UMEDA_BLDG_PKLS") or os.path.join(CACHE, "buildings.pkl")).split(":"):
        b = pickle.load(open(bp, "rb"))
        ground_polys += [p for bl in b["plateau"] for p in polys(bl["ground"])]
        del b
    gtree = STRtree(ground_polys)

    # Low bridges: an ordinary (layer <= 1, not motorway) bridge that does not pass over a road or a railway is a
    # river bridge or its approach, and stays a ground-level road -- otherwise the rivers (Yodo, Dojima, Tosabori,
    # Okawa, Dotonbori...) would cut the network apart. Bridges over roads and railways stay non-drivable decks.
    under = []
    for w in osm.ways.values():
        t = w["tags"]
        if t.get("bridge") not in (None, "no") or t.get("tunnel") not in (None, "no") or (parse_len(t.get("layer")) or 0) != 0: continue
        if t.get("highway") in DRIVABLE or t.get("railway") in ("rail", "light_rail", "tram", "narrow_gauge"):
            c = osm.coords(w)
            if len(c) >= 2: under.append((LineString(c), t.get("highway") in ("service", "unclassified", "track")))
    utree = STRtree([u[0] for u in under])
    water = unary_union([a[3] for a in osm.areas(lambda t: t.get("natural") == "water" or t.get("waterway") in ("riverbank", "dock") or t.get("water") in ("river", "canal"))])
    shapely.prepare(water)
    low = lambda t: (t.get("highway") in DRIVABLE and t.get("bridge") not in (None, "no") and (parse_len(t.get("layer")) or 0) <= 1)
    # chains of low bridge ways (joined end to end, same name): a chain that crosses a river is the river bridge with
    # its approach spans, and is kept at ground level whole (the approaches may pass over the riverside roads)
    par = {}
    def find(x):
        while par.setdefault(x, x) != x: par[x] = par[par[x]]; x = par[x]
        return x
    by_node = collections.defaultdict(list)
    lw = [w for w in osm.ways.values() if low(w["tags"])]
    for w in lw:
        for n in (w["nodes"][0], w["nodes"][-1]): by_node[n].append(w)
    for n, ws in by_node.items():
        for i, a in enumerate(ws):
            for b in ws[:i]:
                if (a["tags"].get("name") or "") == (b["tags"].get("name") or ""): par[find(a["id"])] = find(b["id"])
    wet_chain = set()
    for w in lw:
        c = osm.coords(w)
        if len(c) >= 2 and water.intersects(LineString(c)): wet_chain.add(find(w["id"]))
    def river_bridge(t, c, wid=None):
        if not low(t) or t.get("highway") in ("motorway", "motorway_link"): return False
        if wid is not None and find(wid) in wet_chain: return True
        L = LineString(c)
        wet = water.intersects(L)     # over a river: the minor roads of the riverside parks underneath do not count
        return not any(under[i][0].crosses(L) and not (wet and under[i][1]) for i in utree.query(L))
    def ground_ok(t):
        """the non-elevation filters of a drivable way"""
        lay = parse_len(t.get("layer")) or 0
        return not (t.get("tunnel") == "yes" or lay < 0 or t.get("access") in ("no", "private") or t.get("area") == "yes"
                    or t.get("service") in ("parking_aisle", "driveway", "drive-through") or t.get("indoor") == "yes"
                    or t.get("location") == "underground")
    # Overpasses that are needed to connect a large part of the network (north of the Yodo, say, is only reached over
    # the railway overpasses) are kept at ground level too: way-level connectivity inside the bbox, then chains of low
    # decks that touch two components of 15+ km are switched to ground, until none is left.
    def is_deck(w, c):
        t = w["tags"]
        return t.get("highway") in DRIVABLE and elevated(t) and not river_bridge(t, c, w["id"])
    force = set()
    for it in range(6):
        cpar = {}
        def cf(x):
            while cpar.setdefault(x, x) != x: cpar[x] = cpar[cpar[x]]; x = cpar[x]
            return x
        clen = collections.defaultdict(float)
        gws, decks = [], []
        for w in osm.ways.values():
            t = w["tags"]
            if t.get("highway") not in DRIVABLE or not ground_ok(t): continue
            c = osm.coords(w)
            if len(c) < 2 or len(c) != len(w["nodes"]): continue
            if w["id"] not in force and is_deck(w, c):
                if (parse_len(t.get("layer")) or 0) <= 1 and t.get("highway") not in ("service",): decks.append(w)
                continue
            gws.append((w, c))
            for k in range(1, len(c)):
                if inside(c[k - 1]) and inside(c[k]): cpar[cf(w["nodes"][k - 1])] = cf(w["nodes"][k])
        for w, c in gws:
            for k in range(1, len(c)):
                if inside(c[k - 1]) and inside(c[k]): clen[cf(w["nodes"][k])] += math.dist(c[k - 1], c[k])
        bigc = {r for r, l in clen.items() if l > 15000}
        # deck chains (shared nodes)
        dpar = {}
        def df(x):
            while dpar.setdefault(x, x) != x: dpar[x] = dpar[dpar[x]]; x = dpar[x]
            return x
        for w in decks:
            for n in w["nodes"][1:]: dpar[df(n)] = df(w["nodes"][0])
        touch = collections.defaultdict(set); members = collections.defaultdict(list)
        for w in decks:
            r = df(w["nodes"][0]); members[r].append(w)
            for n in w["nodes"]:
                if n in cpar and cf(n) in bigc: touch[r].add(cf(n))
        add = set()
        if len(bigc) > 1:
            main_c = max(bigc, key=lambda r: clen[r])
            for r, comps in touch.items():
                if len(comps) > 1 and (main_c in comps or it > 0): add |= {w["id"] for w in members[r]}
        print("connectivity pass", it, "big components", sorted(round(clen[r]) for r in bigc), "decks kept at ground", len(add))
        if not add: break
        force |= add
    pieces = []      # dict(ids, pts, attrs)
    elev = []        # elevated / motorway ways for deck rendering
    synth = [-1]
    for w in osm.ways.values():
        t = w["tags"]; hw = t.get("highway")
        if not hw: continue
        c = osm.coords(w)
        if len(c) < 2: continue
        lay = parse_len(t.get("layer")) or 0
        if hw in ("motorway", "motorway_link") or (hw in DRIVABLE and w["id"] not in force and elevated(t) and not river_bridge(t, c, w["id"])):
            lanes = int(parse_len(t.get("lanes")) or (2 if hw == "motorway" else 1))
            elev.append(dict(id=w["id"], nodes=[n for n in w["nodes"] if n in osm.nodes], pts=c, layer=lay, lanes=lanes, hw=hw, name=t.get("name"),
                             bridge=t.get("bridge") not in (None, "no"), width=lanes * 3.4 + 2.0, kind="road"))
            continue
        if hw in ("footway", "path", "pedestrian", "steps", "corridor") and t.get("bridge") not in (None, "no") and lay >= 1 and t.get("area") != "yes":
            elev.append(dict(id=w["id"], nodes=[n for n in w["nodes"] if n in osm.nodes], pts=c, layer=lay, lanes=0, hw=hw, name=t.get("name"), bridge=True,
                             width=parse_len(t.get("width")) or 3.5, kind="foot"))
            continue
        if hw not in DRIVABLE: continue
        if t.get("tunnel") == "yes" or lay < 0: continue
        if t.get("access") in ("no", "private") or t.get("area") == "yes": continue
        if t.get("service") in ("parking_aisle", "driveway", "drive-through"): continue
        if t.get("indoor") == "yes" or t.get("location") == "underground": continue
        a = way_attrs(t)
        ids = [n for n in w["nodes"] if n in osm.nodes]; pts = list(c)     # (coords() skips nodes without a position)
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
    if os.environ.get("DBG_NODES"):
        for nid in map(int, os.environ["DBG_NODES"].split(",")):
            print("   dbg piece", nid, [(p["name"], p["ids"][0], p["ids"][-1]) for p in pieces if nid in p["ids"]], [e["id"] for e in elev if nid in e["nodes"]])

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
    if os.environ.get("DBG_NODES"):
        for nid in map(int, os.environ["DBG_NODES"].split(",")):
            print("   dbg node", nid, [(find(e["ids"][0]), e["name"], e["hw"]) for e in edges if nid in e["ids"]], "root big", big)
    where = {}
    for e in edges: where.setdefault(find(e["ids"][0]), e["pts"][0])
    for r, l in sorted(comp.items(), key=lambda kv: -kv[1])[1:6]: print("   dropped component", round(l), "m at", [round(v) for v in where[r]])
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
        for r in rec:
            if min(r[0], r[1], r[5], r[6], r[8], r[9]) < 0: print("bad edge rec", r)
            f.write(struct.pack("<4IfIIfII", *r))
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
