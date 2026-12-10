#!/usr/bin/env python3
"""props.json, pois.json, map.json, minimap.webp"""
import os, pickle, json, math, zlib, collections
import numpy as np, shapely
from shapely.geometry import Point, LineString, box
from shapely.strtree import STRtree
from PIL import Image, ImageDraw
from common import CACHE, OUT, BOUNDS, LAT0, LON0
from osmlib import OSM, polys
from build_ground import Poly
from names import localise
import landmarks

BB = (BOUNDS["minX"], BOUNDS["minZ"], BOUNDS["maxX"], BOUNDS["maxZ"])
def h01(*a): return (zlib.crc32(repr(a).encode()) & 0xFFFFFF) / float(0x1000000)
def heading(dx, dz): return (math.degrees(math.atan2(dx, -dz)) + 360.0) % 360.0     # 0 = north, clockwise
def r2(v): return round(float(v), 2)

POIS = [
 ("osaka_station", "station", (-20, 125), dict(ja="大阪駅（中央南口）", en="Osaka Station (Central South Gate)", zh="大阪站（中央南口）", ko="오사카역 (중앙남쪽 출구)", vi="Ga Osaka (Cổng Nam Trung tâm)")),
 ("osaka_station_north", "station", (-70, -120), dict(ja="大阪駅 うめきた広場", en="Osaka Station North (Umekita Plaza)", zh="大阪站 梅北广场", ko="오사카역 우메키타 광장", vi="Ga Osaka phía Bắc (Quảng trường Umekita)")),
 ("hep_five", "landmark", (400, -174), dict(ja="HEP FIVE（赤い観覧車）", en="HEP FIVE (Red Ferris Wheel)", zh="HEP FIVE（红色摩天轮）", ko="HEP FIVE (빨간 관람차)", vi="HEP FIVE (Vòng đu quay đỏ)")),
 ("umeda_sky", "landmark", (-532, -312), dict(ja="梅田スカイビル", en="Umeda Sky Building", zh="梅田蓝天大厦", ko="우메다 스카이 빌딩", vi="Tòa nhà Umeda Sky")),
 ("grand_front", "shopping", (-110, -200), dict(ja="グランフロント大阪", en="Grand Front Osaka", zh="Grand Front 大阪", ko="그랜드 프론트 오사카", vi="Grand Front Osaka")),
 ("hankyu_umeda_station", "station", (215, -300), dict(ja="阪急 大阪梅田駅", en="Hankyu Osaka-Umeda Station", zh="阪急大阪梅田站", ko="한큐 오사카우메다역", vi="Ga Hankyu Osaka-Umeda")),
 ("hankyu_dept", "shopping", (263, 14), dict(ja="阪急うめだ本店", en="Hankyu Umeda Main Store", zh="阪急梅田总店", ko="한큐 우메다 본점", vi="Bách hóa Hankyu Umeda")),
 ("hanshin_dept", "shopping", (22, 255), dict(ja="阪神梅田本店", en="Hanshin Department Store", zh="阪神梅田总店", ko="한신 백화점 우메다 본점", vi="Bách hóa Hanshin Umeda")),
 ("yodobashi_umeda", "shopping", (30, -180), dict(ja="ヨドバシ梅田", en="Yodobashi Umeda", zh="友都八喜梅田店", ko="요도바시 우메다", vi="Yodobashi Umeda")),
 ("ohatsu_tenjin", "shrine", (450, 370), dict(ja="お初天神（露天神社）", en="Ohatsu Tenjin (Tsuyu-no-Tenjinsha Shrine)", zh="阿初天神（露天神社）", ko="오하쓰텐진 (쓰유노텐 신사)", vi="Đền Ohatsu Tenjin (Tsuyu-no-Tenjinsha)")),
 ("ekimae_buildings", "landmark", (305, 407), dict(ja="大阪駅前ビル", en="Osaka Ekimae Buildings", zh="大阪站前大楼", ko="오사카 에키마에 빌딩", vi="Tòa nhà Osaka Ekimae")),
 ("herbis_plaza", "shopping", (-298, 448), dict(ja="ハービスPLAZA", en="Herbis Plaza", zh="HERBIS PLAZA", ko="하비스 플라자", vi="Herbis Plaza")),
 ("chayamachi_nu", "shopping", (287, -497), dict(ja="茶屋町・NU茶屋町", en="Chayamachi / NU Chayamachi", zh="茶屋町・NU茶屋町", ko="차야마치・NU 차야마치", vi="Chayamachi / NU Chayamachi")),
 ("umekita_park", "park", (-311, -124), dict(ja="うめきた公園（グラングリーン大阪）", en="Umekita Park (Grand Green Osaka)", zh="梅北公园（Grand Green 大阪）", ko="우메키타 공원 (그랜드 그린 오사카)", vi="Công viên Umekita (Grand Green Osaka)")),
 ("nishi_umeda", "station", (-28, 333), dict(ja="西梅田", en="Nishi-Umeda", zh="西梅田", ko="니시우메다", vi="Nishi-Umeda")),
 ("higashi_umeda", "station", (354, 210), dict(ja="東梅田", en="Higashi-Umeda", zh="东梅田", ko="히가시우메다", vi="Higashi-Umeda")),
 ("sonezaki_police", "police", None, dict(ja="曽根崎警察署", en="Sonezaki Police Station", zh="曾根崎警察署", ko="소네자키 경찰서", vi="Sở cảnh sát Sonezaki")),
 ("kitashinchi", "landmark", (120, 455), dict(ja="北新地", en="Kitashinchi", zh="北新地", ko="기타신치", vi="Kitashinchi")),
 ("marubiru", "landmark", (87, 300), dict(ja="大阪マルビル", en="Osaka Maru Building (Marubiru)", zh="大阪丸大楼", ko="오사카 마루비루", vi="Tòa nhà Osaka Marubiru")),
 ("hilton_osaka", "landmark", None, dict(ja="ヒルトン大阪", en="Hilton Osaka", zh="大阪希尔顿酒店", ko="힐튼 오사카", vi="Khách sạn Hilton Osaka")),
 ("nakazakicho", "landmark", (860, -500), dict(ja="中崎町", en="Nakazakicho", zh="中崎町", ko="나카자키초", vi="Nakazakicho")),
]

def main():
    R = pickle.load(open(os.path.join(CACHE, "roads.pkl"), "rb")); B = pickle.load(open(os.path.join(CACHE, "buildings.pkl"), "rb"))
    C = pickle.load(open(os.path.join(CACHE, "city.pkl"), "rb")); G = pickle.load(open(os.path.join(CACHE, "ground.pkl"), "rb"))
    I = pickle.load(open(os.path.join(CACHE, "infra.pkl"), "rb"))
    osm = OSM()
    nodes, edges, surf = R["nodes"], R["edges"], R["surface"]
    surf_p = surf.buffer(0.3); shapely.prepare(surf_p)
    gpolys = [p for b in B["plateau"] for p in polys(b["ground"])]
    gtree = STRtree(gpolys)
    def in_building(x, z):
        pt = Point(x, z)
        return any(gpolys[i].contains(pt) for i in gtree.query(pt))
    def free(x, z):
        return BB[0] + 1 < x < BB[2] - 1 and BB[1] + 1 < z < BB[3] - 1 and not surf_p.contains(Point(x, z)) and not in_building(x, z)
    inc = collections.defaultdict(list)
    for k, e in enumerate(edges): inc[e["a"]].append(k); inc[e["b"]].append(k)

    # strongly connected core (respecting one-ways): POIs / spawn must be reachable and leavable
    adj = collections.defaultdict(list); radj = collections.defaultdict(list)
    for e in edges:
        adj[e["a"]].append(e["b"]); radj[e["b"]].append(e["a"])
        if not e["oneway"]: adj[e["b"]].append(e["a"]); radj[e["a"]].append(e["b"])
    def reach(g, s):
        seen = {s}; st = [s]
        while st:
            x = st.pop()
            for y in g[x]:
                if y not in seen: seen.add(y); st.append(y)
        return seen
    hub = max(range(len(nodes)), key=lambda i: len(inc[i])); scc = reach(adj, hub) & reach(radj, hub)
    in_core = [e["a"] in scc and e["b"] in scc for e in edges]
    out_len = sum(e["len"] for e, c in zip(edges, in_core) if not c)
    edge_d = lambda e: min(min(abs(x - BB[0]), abs(x - BB[2]), abs(z - BB[1]), abs(z - BB[3])) for x, z in (e["pts"][0], e["pts"][-1]))
    print("strongly-connected core: %d/%d nodes; %.0f m of edges outside it (%.0f m of that not touching the bbox border within 150 m)" % (
        len(scc), len(nodes), out_len, sum(e["len"] for e, c in zip(edges, in_core) if not c and edge_d(e) > 150)))

    # ---------------- signals
    # clusters of flagged nodes joined by short edges (dual-carriageway junctions)
    par = list(range(len(nodes)))
    def find(x):
        while par[x] != x: par[x] = par[par[x]]; x = par[x]
        return x
    for e in edges:
        if nodes[e["a"]]["flags"] and nodes[e["b"]]["flags"] and e["len"] < 26: par[find(e["a"])] = find(e["b"])
    cl = collections.defaultdict(list)
    for i, n in enumerate(nodes):
        if n["flags"]: cl[find(i)].append(i)
    signals = []
    for root, members in cl.items():
        mp = np.array([[nodes[i]["x"], nodes[i]["z"]] for i in members])
        for i in members:
            p = np.array([nodes[i]["x"], nodes[i]["z"]])
            for k in inc[i]:
                e = edges[k]
                other = e["b"] if e["a"] == i else e["a"]
                if other in members and e["len"] < 26: continue        # internal link
                into = (e["b"] == i) or not e["oneway"]
                if not into: continue
                pts = np.asarray(e["pts"]); pts = pts if e["b"] == i else pts[::-1]
                # approach direction from ~8 m before the node
                pl = Poly(pts); q, _, t = pl.at(max(pl.L - 6.0, 0.0)); d = t
                left = np.array([d[1], -d[0]])
                crossw = max([edges[j]["width"] for m in members for j in inc[m] if j != k] + [6.0])
                far = max(float(((mp - p) @ d).max()), 0.0) + crossw / 2 + 1.5
                lat_c = float(((mp - p) @ left).max())
                base = p + d * far
                pos = None
                for off in np.arange(max(e["width"] / 2 if e["oneway"] else e["width"] / 2, lat_c) + 0.8, 26.0, 0.8):
                    c = base + left * off
                    if free(c[0], c[1]): pos = c; break
                if pos is None:      # near-side left fallback
                    for off in np.arange(e["width"] / 2 + 0.8, 16.0, 0.8):
                        c = p - d * (crossw / 2 + 2.0) + left * off
                        if free(c[0], c[1]): pos = c; break
                if pos is None: continue
                signals.append(dict(x=r2(pos[0]), z=r2(pos[1]), headingDeg=r2(heading(-d[0], -d[1])), node=i, edge=k))
    # ---------------- trees
    trees = []; seen = set()
    def add_tree(x, z, h, kind=None):
        key = (round(x / 3), round(z / 3))
        if key in seen or not free(x, z): return
        seen.add(key); t = dict(x=r2(x), z=r2(z), h=round(h, 1))
        if kind: t["kind"] = kind
        trees.append(t)
    for i, t in osm.ntags.items():
        if t.get("natural") == "tree":
            x, z = osm.nodes[i]
            try: h = float(str(t.get("height", "")).replace("m", ""))
            except ValueError: h = 5.5 + 4.5 * h01(i)
            add_tree(x, z, min(max(h, 3.0), 18.0), "ginkgo" if "ginkgo" in (t.get("species", "") + t.get("genus", "")).lower() else None)
    for w in osm.ways.values():
        if w["tags"].get("natural") == "tree_row":
            ls = LineString(osm.coords(w)); s = 2.0
            while s < ls.length:
                q = ls.interpolate(s); add_tree(q.x, q.y, 6.0 + 3.0 * h01(w["id"], round(s))); s += 8.0
    n_osm_trees = len(trees)
    for k, e in enumerate(edges):        # ginkgo rows along Midosuji; regular street trees along other boulevards
        mid = "御堂筋" in e["name"]
        if not (mid or (e["klass"] == 0 and e["width"] >= 9)): continue
        pl = Poly(e["pts"]); step = 11.0 if mid else 16.0
        s = 9.0
        while s < pl.L - 9.0:
            p, n, t = pl.at(s)
            for sgn in (1, -1):
                c = p + n * sgn * (e["width"] / 2 + 1.3)
                add_tree(c[0], c[1], (11.0 if mid else 7.5) + 3.0 * h01(k, round(s), sgn), "ginkgo" if mid else None)
            s += step
    # ---------------- lamps
    lamps = []
    for k, e in enumerate(edges):
        if e["klass"] > 2 or e["len"] < 30: continue
        pl = Poly(e["pts"]); s = 14.0 + 10.0 * h01(k); side = 1
        while s < pl.L - 12.0:
            p, n, t = pl.at(s)
            sides = (1,) if e["oneway"] and e["width"] < 9 else (side,)
            for sgn in sides:
                c = p + n * sgn * (e["width"] / 2 + 0.7)
                if free(c[0], c[1]):
                    lamps.append(dict(x=r2(c[0]), z=r2(c[1]), headingDeg=r2(heading(-n[0] * sgn, -n[1] * sgn))))
            side = -side; s += 35.0 if (e["oneway"] and e["width"] < 9) else 17.5
    props = dict(signals=signals, trees=trees, lamps=lamps,
                 notes="signals: headingDeg = compass direction the lamp face points (towards the approaching driver), node = roads.bin node index, "
                       "edge = approach edge index. lamps: headingDeg = direction of the arm (towards the carriageway). trees: h = height in metres.")
    json.dump(props, open(os.path.join(OUT, "props.json"), "w"), ensure_ascii=False, separators=(",", ":"))
    print("props: signals", len(signals), "trees", len(trees), "(OSM", n_osm_trees, ") lamps", len(lamps))

    # ---------------- POIs (snapped beside the nearest drivable edge)
    lines = [LineString(e["pts"]) for e in edges]
    ltree = STRtree(lines)
    def find_bldg(sub):
        for b in B["plateau"]:
            nm = (b["osm"].get("name") or "") + "|" + (b["name"] or "")
            if sub in nm: return (b["full"].centroid.x, b["full"].centroid.y)
        return None
    pois = []
    for pid, kind, target, name in POIS:
        if target is None:
            target = find_bldg({"sonezaki_police": "曽根崎警察署", "hilton_osaka": "ヒルトン"}[pid]) or {"sonezaki_police": (560, 150), "hilton_osaka": (-40, 290)}[pid]
        tp = Point(target)
        # prefer real streets (not tiny alleys) within reach
        cands = sorted(((lines[i].distance(tp) + (25 if edges[i]["width"] < 4.5 else 0) + (15 if edges[i].get("passage") else 0), i) for i in ltree.query(tp.buffer(260)) if in_core[i]))
        d, i = cands[0]; ls = lines[i]; e = edges[i]
        s = ls.project(tp); q = ls.interpolate(s)
        v = np.array([tp.x - q.x, tp.y - q.y]); dist = np.hypot(*v)
        off = min(max(e["width"] / 2 - 1.6, 0.0), dist)
        c = np.array([q.x, q.y]) + (v / dist * off if dist > 1e-6 else 0)
        pois.append(dict(id=pid, kind=kind, x=r2(c[0]), z=r2(c[1]), name=name, target=dict(x=r2(target[0]), z=r2(target[1])), edge=int(i)))
        print("  poi %-22s road-dist %5.1f m  edge klass %d  %s" % (pid, dist, e["klass"], e["name"]))
    json.dump(pois, open(os.path.join(OUT, "pois.json"), "w"), ensure_ascii=False, indent=1)

    # ---------------- spawn
    best = None
    for k, e in enumerate(edges):
        if e["klass"] > 2 or e["lanes"] < 2 or e["len"] < 90 or e.get("passage") or not in_core[k]: continue
        pl = Poly(e["pts"]); p, n, t = pl.at(pl.L * 0.3)
        d = math.hypot(p[0] + 20, p[1] - 150)
        if nodes[e["a"]]["flags"] and pl.L * 0.3 < 25: continue
        sc = d - e["width"] * 4
        if best is None or sc < best[0]: best = (sc, k, p, n, t)
    _, k, p, n, t = best; e = edges[k]
    lane_w = (e["width"] - 1.0) / e["lanes"]
    off = (e["width"] / 2 - 0.5 - lane_w / 2) if e["oneway"] else (e["width"] / 2 - 0.5 - lane_w / 2)
    sp = p + n * off
    spawn = dict(x=r2(sp[0]), z=r2(sp[1]), headingDeg=r2(heading(t[0], t[1])), edge=int(k))
    print("spawn", spawn, e["name"], "lanes", e["lanes"], "width", round(e["width"], 1), "oneway", e["oneway"])

    # ---------------- minimap
    S = 2048; SS = 2; N = S * SS
    kx = N / (BB[2] - BB[0]); kz = N / (BB[3] - BB[1])
    T = lambda c: [((x - BB[0]) * kx, (z - BB[1]) * kz) for x, z in c]
    im = Image.new("RGB", (N, N), (38, 41, 47)); d = ImageDraw.Draw(im)
    def fill(g, col, outline=None, bg=(38, 41, 47)):
        for p in polys(g):
            d.polygon(T(p.exterior.coords), fill=col, outline=outline)
            for hh in p.interiors: d.polygon(T(hh.coords), fill=bg)
    fill(G["green"], (44, 74, 56)); fill(G["water"], (46, 84, 122))
    fill(G["sidewalk"], (50, 54, 61))
    # roads: minor first, casing then fill
    for major in (False, True):
        for e in edges:
            if (e["klass"] <= 2) != major: continue
            w = max(e["width"] * kx, 3 * SS if major else 2 * SS)
            d.line(T(e["pts"]), fill=(128, 134, 146) if e["klass"] == 0 else ((112, 118, 130) if major else (88, 93, 104)), width=int(round(w)), joint="curve")
            if w > 6:
                r = w / 2
                for (x, z) in (T([e["pts"][0], e["pts"][-1]])): d.ellipse([x - r, z - r, x + r, z + r], fill=(128, 134, 146) if e["klass"] == 0 else ((112, 118, 130) if major else (88, 93, 104)))
    for geom, h, kind in sorted(C["footprints"] + C["extra"].get("footprints", []), key=lambda f: f[1]):
        v = int(min(26, h * 0.22))
        col = (62 + v, 66 + v, 75 + v)
        for p in polys(geom):
            if p.area < 6: continue
            d.polygon(T(p.exterior.coords), fill=col, outline=(84 + v, 88 + v, 98 + v))
    for lay, g in I["rail"].items():
        for p in polys(g): d.polygon(T(p.exterior.coords), fill=(96, 86, 76))
    for w in osm.ways.values():
        t = w["tags"]
        if t.get("railway") in ("rail", "light_rail") and t.get("tunnel") != "yes" and (float(t.get("layer", 0) or 0) >= 0):
            d.line(T(osm.coords(w)), fill=(176, 160, 138), width=SS * 1)
    for dk in I["decks"]:
        if dk["kind"] == "road" and max(dk["hs"]) > 3:
            d.line(T(dk["pts"]), fill=(86, 104, 140), width=int(max(dk["width"] * kx, 3 * SS)), joint="curve")
            d.line(T(dk["pts"]), fill=(120, 140, 180), width=SS)
        elif dk["kind"] == "foot":
            d.line(T(dk["pts"]), fill=(104, 108, 116), width=int(max(dk["width"] * kx * 0.8, SS)))
    f = landmarks.FERRIS; cx, cz = T([(f["x"], f["z"])])[0]; rr = f["radius"] * kx
    d.line([cx - rr, cz, cx + rr, cz], fill=(214, 60, 52), width=4 * SS)
    im = im.resize((S, S), Image.LANCZOS)
    im.save(os.path.join(OUT, "minimap.webp"), "WEBP", quality=86, method=6)
    print("minimap", os.path.getsize(os.path.join(OUT, "minimap.webp")), "bytes")

    # ---------------- map.json
    meta = dict(
        origin=dict(lat=LAT0, lon=LON0),
        bounds={k: r2(v) for k, v in BOUNDS.items()},
        streetNames=[localise(n) for n in R["names"]],
        minimap=dict(file="minimap.webp", minX=r2(BB[0]), maxX=r2(BB[2]), minZ=r2(BB[1]), maxZ=r2(BB[3])),
        meshes=["ground", "city", "infra"],
        spawn=spawn,
        ferris=dict(mesh="ferris", x=f["x"], y=f["y"], z=f["z"], radius=f["radius"], axis=f["axis"]),
        props="props.json",
        attribution="© OpenStreetMap contributors (ODbL) / 国土交通省 PLATEAU / 国土地理院",
    )
    json.dump(meta, open(os.path.join(OUT, "map.json"), "w"), ensure_ascii=False, indent=1)
    missing = [n for n in R["names"] if n and localise(n)["en"] == n]
    print("street names", len(R["names"]) - 1, "untranslated:", missing)
if __name__ == "__main__":
    main()
