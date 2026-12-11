#!/usr/bin/env python3
"""infra.umsh: non-drivable elevated structures - Hanshin Expressway / Shin-Midosuji / Route 176 viaducts,
railway viaducts (JR, Hankyu, Hanshin where above ground), pedestrian bridges - as decks with piers."""
import os, pickle, math, collections
import numpy as np, shapely
from shapely.geometry import LineString, Point, box
from shapely.geometry.polygon import orient
from shapely.ops import unary_union
from common import CACHE, BOUNDS, MeshBuilder
from osmlib import OSM, parse_len, polys, fix
from build_ground import Poly, triangulate
from landmarks import box_between, add_plain

BBX = box(BOUNDS["minX"] - 45, BOUNDS["minZ"] - 45, BOUNDS["maxX"] + 45, BOUNDS["maxZ"] + 45)
H_ROAD = {0: 6.5, 1: 6.5, 2: 12.5, 3: 18.0, 4: 23.0, 5: 28.0}
H_RAIL = {1: 7.0, 2: 11.5, 3: 16.0}
H_FOOT = {0: 5.5, 1: 5.5, 2: 10.0, 3: 15.0}

def chunk_key(p):
    return (int(math.floor(p[0] / 200.0)), int(math.floor(p[-1] / 200.0)))

def deck_strip(mb, mats, pts, hs, width, thick, parapet, top_col=(1, 1, 1)):
    """deck following a polyline with per-vertex heights"""
    pl = Poly(pts)
    if pl.L < 0.5 or len(pl.p) != len(hs): return
    P, N = pl.p, pl.vn
    hw = width / 2
    L = np.stack([P[:, 0] + N[:, 0] * hw, hs, P[:, 1] + N[:, 1] * hw], 1)
    Rr = np.stack([P[:, 0] - N[:, 0] * hw, hs, P[:, 1] - N[:, 1] * hw], 1)
    dn = np.array([0, thick, 0]); upv = np.array([0, parapet, 0])
    top, bot, side, par = [], [], [], []
    for k in range(len(P) - 1):
        if max(hs[k], hs[k + 1]) < 0.8: continue
        l0, l1, r0, r1 = L[k], L[k + 1], Rr[k], Rr[k + 1]
        top += [[l0, r0, r1], [l0, r1, l1]]
        bot += [[l0 - dn, r1 - dn, r0 - dn], [l0 - dn, l1 - dn, r1 - dn]]
        for a0, a1, sgn in ((l0, l1, 1), (r0, r1, -1)):
            q = [a0 - dn, a1 - dn, a1 + upv, a0 + upv]
            side += [[q[0], q[1], q[2]], [q[0], q[2], q[3]]] if sgn > 0 else [[q[0], q[2], q[1]], [q[0], q[3], q[2]]]
            if False:      # inner parapet faces are never visible from street level -> omitted
                nrm = np.array([N[k][0], 0, N[k][1]]) * (-0.25 * sgn)
                q = [a0 + nrm, a1 + nrm, a1 + nrm + upv, a0 + nrm + upv]
                par += [[q[0], q[2], q[1]], [q[0], q[3], q[2]]] if sgn > 0 else [[q[0], q[1], q[2]], [q[0], q[2], q[3]]]
                par += [[a0 + upv, a1 + upv, a1 + nrm + upv], [a0 + upv, a1 + nrm + upv, a0 + nrm + upv]] if sgn < 0 else [[a0 + upv, a1 + nrm + upv, a1 + upv], [a0 + upv, a0 + nrm + upv, a1 + nrm + upv]]
    def fix_up(t, want_up):
        t = np.asarray(t, float)
        if len(t) == 0: return t
        n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0])
        f = (n[:, 1] > 0) != want_up
        t[f] = t[f][:, ::-1]; return t
    key = chunk_key(P.mean(0))
    if top: add_plain(mb, mats["top"], fix_up(top, True), col=top_col, key=key, uvscale=6.0)
    if bot: add_plain(mb, mats["conc"], fix_up(bot, False), col=(0.55, 0.55, 0.55), key=key, uvscale=8.0)
    if side:
        s = np.asarray(side, float)       # orient away from the centre line
        n = np.cross(s[:, 1] - s[:, 0], s[:, 2] - s[:, 0]); cen = s.mean(1)
        # nearest centre point approx: use polyline midpoint per quad (two tris per quad)
        add_plain(mb, mats["conc"], orient_out(s, pl), col=(0.8, 0.8, 0.8), key=key, uvscale=8.0)
    if par: add_plain(mb, mats["conc"], orient_out(np.asarray(par, float), pl, inward=True, skip_up=True), col=(0.75, 0.75, 0.75), key=key, uvscale=8.0)

def orient_out(t, pl, inward=False, skip_up=False):
    n = np.cross(t[:, 1] - t[:, 0], t[:, 2] - t[:, 0]); cen = t.mean(1)
    for i in range(len(t)):
        if skip_up and abs(n[i, 1]) > 0.7 * np.linalg.norm(n[i]):
            if n[i, 1] < 0: t[i] = t[i][::-1]
            continue
        s = pl_project(pl, cen[i, [0, 2]])
        p, _, _ = pl.at(s)
        d = cen[i, [0, 2]] - p
        out = n[i, 0] * d[0] + n[i, 2] * d[1] > 0
        if out == inward: t[i] = t[i][::-1]
    return t

def pl_project(pl, q):
    a = pl.p[:-1]; b = pl.p[1:]; ab = b - a
    t = np.clip(((q - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-9), 0, 1)
    c = a + ab * t[:, None]; d = np.hypot(*(c - q).T); k = int(np.argmin(d))
    return pl.cum[k] + t[k] * pl.sl[k]

def main():
    R = pickle.load(open(os.path.join(CACHE, "roads.pkl"), "rb"))
    osm = OSM()
    surf = R["surface"]; surf_b = surf.buffer(1.6); shapely.prepare(surf_b)
    mb = MeshBuilder(200.0)
    m_asph = mb.material("deck_asphalt", texture="map_asphalt", color=(0.9, 0.9, 0.9, 1), roughness=0.9)
    m_conc = mb.material("deck_concrete", texture="map_concrete", color=(0.82, 0.82, 0.8, 1), roughness=0.85)
    m_ball = mb.material("deck_ballast", texture="map_concrete", color=(0.5, 0.45, 0.4, 1), roughness=1.0)
    m_side = mb.material("deck_paving", texture="map_sidewalk", color=(0.9, 0.9, 0.9, 1), roughness=0.85)
    stats = collections.Counter()
    # ground nodes
    ground_nodes = set()
    for w in osm.ways.values():
        t = w["tags"]
        if "highway" in t and t.get("bridge") in (None, "no") and (parse_len(t.get("layer")) or 0) == 0 and t["highway"] not in ("motorway", "motorway_link") and t.get("tunnel") in (None, "no"):
            ground_nodes.update(w["nodes"])
    elev = R["elevated"]
    # target heights per node
    h = {}
    cnt = collections.Counter()
    for e in elev:
        tab = H_ROAD if e["kind"] == "road" else H_FOOT
        tgt = tab.get(int(e["layer"]), 6.5)
        for n in e["nodes"]:
            h[n] = h.get(n, 0.0) + tgt; cnt[n] += 1
    for n in h: h[n] /= cnt[n]
    for n in list(h):
        if n in ground_nodes: h[n] = 0.0
    for _ in range(60):      # slope-limit relaxation
        ch = False
        for e in elev:
            sl = 0.07 if e["kind"] == "road" else (0.6 if e["hw"] == "steps" else 0.12)
            ns = [n for n in e["nodes"] if n in osm.nodes]
            for seq in (range(1, len(ns)), range(len(ns) - 2, -1, -1)):
                for i in seq:
                    j = i - 1 if seq.start == 1 else i + 1
                    d = math.dist(osm.nodes[ns[i]], osm.nodes[ns[j]])
                    lim = h[ns[j]] + sl * d
                    if h[ns[i]] > lim + 1e-6: h[ns[i]] = lim; ch = True
        if not ch: break
    piers = []
    for e in elev:
        ns = [n for n in e["nodes"] if n in osm.nodes]
        pts = [osm.nodes[n] for n in ns]; hs = np.array([h[n] for n in ns])
        if len(pts) < 2 or hs.max() < 0.8: continue
        ls = LineString(pts)
        if not ls.intersects(BBX): continue
        road = e["kind"] == "road"
        mats = dict(top=m_asph if road else m_side, conc=m_conc)
        deck_strip(mb, mats, pts, hs, e["width"], 1.6 if road else 0.5, 0.95 if road else 1.1, top_col=(0.8, 0.8, 0.8) if road else (1, 1, 1))
        stats["deck_" + e["kind"]] += 1; stats["deck_m_" + e["kind"]] += ls.length
        # piers
        pl = Poly(pts); step = 30.0 if road else 18.0
        s = step / 2
        while s < pl.L:
            p, n, t = pl.at(s)
            k = int(np.clip(np.searchsorted(pl.cum, s, side="right") - 1, 0, len(pl.sl) - 1)); f = (s - pl.cum[k]) / pl.sl[k]
            if k + 1 < len(hs):
                hh = hs[k] + (hs[k + 1] - hs[k]) * f
                thick = 1.6 if road else 0.5
                if hh - thick > 2.0 and BBX.contains(Point(p)) and e["hw"] != "steps":
                    piers.append((p, t, hh - thick, e["width"], road))
            s += step
    for p, t, top, width, road in piers:
        if surf_b.contains(Point(p)):
            # try shifting sideways off the carriageway (portal pier legs)
            placed = False
            n = np.array([t[1], -t[0]])
            for off in (width / 2 - 0.6, -(width / 2 - 0.6)):
                q = p + n * off
                if not surf_b.contains(Point(q)):
                    add_plain(mb, m_conc, box_between((q[0], 0, q[1]), (q[0], top, q[1]), 1.4 if road else 0.5, caps=False), col=(0.78, 0.78, 0.78), key=chunk_key(q), uvscale=8.0, shade=lambda P_, N_: 0.65 + 0.35 * np.clip(P_[:, 1] / 6, 0, 1))
                    placed = True; stats["piers"] += 1
            if not placed: stats["piers_skipped"] += 1
            continue
        w = 2.0 if road else 0.6
        add_plain(mb, m_conc, box_between((p[0], 0, p[1]), (p[0], top - (1.4 if road else 0), p[1]), w, caps=False), col=(0.78, 0.78, 0.78), key=chunk_key(p), uvscale=8.0, shade=lambda P_, N_: 0.65 + 0.35 * np.clip(P_[:, 1] / 6, 0, 1))
        if road:
            n = np.array([t[1], -t[0]]); a = p + n * (width * 0.42); b = p - n * (width * 0.42)
            add_plain(mb, m_conc, box_between((a[0], top - 0.7, a[1]), (b[0], top - 0.7, b[1]), 1.4, 2.0), col=(0.74, 0.74, 0.74), key=chunk_key(p), uvscale=8.0)
        stats["piers"] += 1

    # ---- railway viaducts (constant height per layer -> polygon union)
    by_layer = collections.defaultdict(list); tracks = collections.defaultdict(list)
    for w in osm.ways.values():
        t = w["tags"]
        if t.get("railway") not in ("rail", "light_rail", "subway", "narrow_gauge"): continue
        lay = int(parse_len(t.get("layer")) or 0)
        if t.get("tunnel") == "yes" or lay < 0: continue
        if lay == 0 and t.get("bridge") in (None, "no"): continue
        lay = max(lay, 1)
        c = osm.coords(w)
        if len(c) < 2: continue
        ls = LineString(c).intersection(BBX)
        if ls.is_empty: continue
        by_layer[lay].append(ls.buffer(2.3, quad_segs=2, cap_style="flat")); tracks[lay].append(ls)
    footprint = {}
    for lay, bufs in by_layer.items():
        H = H_RAIL.get(lay, 7.0); T = 1.3
        g = fix(unary_union(bufs).buffer(1.2, quad_segs=2).buffer(-1.2, quad_segs=2).simplify(0.25))
        footprint[lay] = g
        for i in range(int(math.floor(g.bounds[0] / 200)), int(math.floor(g.bounds[2] / 200)) + 1):
            for j in range(int(math.floor(g.bounds[1] / 200)), int(math.floor(g.bounds[3] / 200)) + 1):
                cell = shapely.clip_by_rect(g, i * 200, j * 200, (i + 1) * 200, (j + 1) * 200)
                for p in polys(cell):
                    if p.area < 1: continue
                    v, idx = triangulate(p)
                    if v is None or len(idx) == 0: continue
                    t3 = v[idx.reshape(-1, 3)]
                    cr = (t3[:, 1, 0] - t3[:, 0, 0]) * (t3[:, 2, 1] - t3[:, 0, 1]) - (t3[:, 2, 0] - t3[:, 0, 0]) * (t3[:, 1, 1] - t3[:, 0, 1])
                    t3 = np.where((cr > 0)[:, None, None], t3[:, ::-1], t3)
                    top = np.stack([t3[:, :, 0], np.full(t3.shape[:2], H), t3[:, :, 1]], 2)
                    add_plain(mb, m_ball, top, key=(i, j), uvscale=5.0)
                    bot = top[:, ::-1].copy(); bot[:, :, 1] = H - T
                    add_plain(mb, m_conc, bot, col=(0.5, 0.5, 0.5), key=(i, j), uvscale=8.0)
        for p in polys(g):
            p = orient(p, 1.0)
            for ring in [p.exterior] + list(p.interiors):
                c = np.asarray(ring.coords); a, b = c[:-1], c[1:]
                A0 = np.stack([a[:, 0], np.full(len(a), H - T), a[:, 1]], 1); B0 = np.stack([b[:, 0], np.full(len(a), H - T), b[:, 1]], 1)
                A1 = A0.copy(); A1[:, 1] = H + 1.0; B1 = B0.copy(); B1[:, 1] = H + 1.0
                tri = np.concatenate([np.stack([A0, B1, B0], 1), np.stack([A0, A1, B1], 1)])
                for k0 in range(0, len(tri), 1):
                    pass
                keys = collections.defaultdict(list)
                for trow in tri: keys[chunk_key(trow.mean(0)[[0, 2]])].append(trow)
                for k_, rows in keys.items():
                    add_plain(mb, m_conc, np.asarray(rows), col=(0.8, 0.8, 0.78), key=k_, uvscale=8.0)
        stats["rail_deck_m2_layer%d" % lay] = round(g.area)
        # piers under every track
        for ls in tracks[lay]:
            for seg in ([ls] if ls.geom_type == "LineString" else [x for x in ls.geoms if x.geom_type == "LineString"]):
                s = 12.0
                while s < seg.length:
                    q = seg.interpolate(s); s += 30.0
                    if surf_b.contains(q): stats["rail_piers_skipped"] += 1; continue
                    add_plain(mb, m_conc, box_between((q.x, 0, q.y), (q.x, H - T, q.y), 1.6, 1.6, caps=False), col=(0.72, 0.72, 0.7), key=chunk_key((q.x, q.y)), uvscale=8.0,
                              shade=lambda P_, N_: 0.6 + 0.4 * np.clip(P_[:, 1] / 6, 0, 1))
                    stats["rail_piers"] += 1
    print(dict(stats))
    mb.write("infra", tiled=True)
    pickle.dump(dict(rail=footprint, decks=[dict(pts=[osm.nodes[n] for n in e["nodes"] if n in osm.nodes], hs=[h[n] for n in e["nodes"] if n in osm.nodes], width=e["width"], kind=e["kind"], hw=e["hw"]) for e in elev]),
                open(os.path.join(CACHE, "infra.pkl"), "wb"), protocol=4)
if __name__ == "__main__":
    main()
