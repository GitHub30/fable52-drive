#!/usr/bin/env python3
"""props.json, pois.json, map.json, minimap.webp"""
import math, os, pickle, json, math, zlib, collections
import numpy as np, shapely
from shapely.geometry import Point, LineString, box
from shapely.strtree import STRtree
from PIL import Image, ImageDraw
import sys
from common import CACHE, WORK, in_core_xz, CORE, OUT, BOUNDS, LAT0, LON0, ll2xz, TILE
from osmlib import OSM, polys
from build_ground import Poly
from names import localise, learn as learn_names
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
# the wider city (targets from lat / lon); only those inside the bbox are used
_LL = [
 ("shin_osaka_station", "station", (34.7334, 135.5002), dict(ja="新大阪駅", en="Shin-Osaka Station", zh="新大阪站", ko="신오사카역", vi="Ga Shin-Osaka")),
 ("nakanoshima", "landmark", (34.6938, 135.5021), dict(ja="中之島（大阪市役所）", en="Nakanoshima (Osaka City Hall)", zh="中之岛（大阪市政府）", ko="나카노시마 (오사카 시청)", vi="Nakanoshima (Tòa thị chính Osaka)")),
 ("yodoyabashi", "station", (34.6926, 135.5014), dict(ja="淀屋橋", en="Yodoyabashi", zh="淀屋桥", ko="요도야바시", vi="Yodoyabashi")),
 ("osaka_tenmangu", "shrine", (34.6957, 135.5124), dict(ja="大阪天満宮", en="Osaka Tenmangu Shrine", zh="大阪天满宫", ko="오사카 텐만구", vi="Đền Osaka Tenmangu")),
 ("honmachi", "station", (34.6824, 135.4999), dict(ja="本町", en="Honmachi", zh="本町", ko="혼마치", vi="Honmachi")),
 ("osaka_castle", "landmark", (34.6873, 135.5259), dict(ja="大阪城（天守閣）", en="Osaka Castle (Main Tower)", zh="大阪城（天守阁）", ko="오사카성 (천수각)", vi="Lâu đài Osaka (Tháp chính)")),
 ("osaka_business_park", "landmark", (34.6922, 135.5297), dict(ja="大阪ビジネスパーク", en="Osaka Business Park", zh="大阪商务园", ko="오사카 비즈니스 파크", vi="Osaka Business Park")),
 ("shinsaibashi", "shopping", (34.6748, 135.5009), dict(ja="心斎橋", en="Shinsaibashi", zh="心斋桥", ko="신사이바시", vi="Shinsaibashi")),
 ("dotonbori", "landmark", (34.6687, 135.5013), dict(ja="道頓堀", en="Dotonbori", zh="道顿堀", ko="도톤보리", vi="Dotonbori")),
 ("namba", "station", (34.6659, 135.5011), dict(ja="なんば", en="Namba", zh="难波", ko="난바", vi="Namba")),
 ("nipponbashi", "shopping", (34.6600, 135.5059), dict(ja="日本橋でんでんタウン", en="Nipponbashi Den Den Town", zh="日本桥电电城", ko="닛폰바시 덴덴타운", vi="Nipponbashi Den Den Town")),
 ("tsutenkaku", "landmark", (34.6525, 135.5063), dict(ja="通天閣（新世界）", en="Tsutenkaku (Shinsekai)", zh="通天阁（新世界）", ko="쓰텐카쿠 (신세카이)", vi="Tháp Tsutenkaku (Shinsekai)")),
 ("tennoji_park", "park", (34.6510, 135.5100), dict(ja="天王寺公園", en="Tennoji Park", zh="天王寺公园", ko="덴노지 공원", vi="Công viên Tennoji")),
 ("shitennoji", "shrine", (34.6536, 135.5164), dict(ja="四天王寺", en="Shitennoji Temple", zh="四天王寺", ko="시텐노지", vi="Chùa Shitennoji")),
 ("tennoji_station", "station", (34.6467, 135.5139), dict(ja="天王寺駅", en="Tennoji Station", zh="天王寺站", ko="덴노지역", vi="Ga Tennoji")),
 ("abeno_harukas", "landmark", (34.6457, 135.5136), dict(ja="あべのハルカス", en="Abeno Harukas", zh="阿倍野HARUKAS", ko="아베노 하루카스", vi="Abeno Harukas")),
]
for _id, _k, (_la, _lo), _n in _LL:
    _x, _z = ll2xz(_la, _lo)
    if BOUNDS["minX"] + 30 < _x < BOUNDS["maxX"] - 30 and BOUNDS["minZ"] + 30 < _z < BOUNDS["maxZ"] - 30:
        POIS.append((_id, _k, (round(_x, 1), round(_z, 1)), _n))

def region():
    """trees, lamps, signals and minimap tiles of the region's own tiles -> WORK/meta_region.json"""
    R = pickle.load(open(os.path.join(CACHE, "roads.pkl"), "rb")); B = pickle.load(open(os.path.join(WORK, "buildings.pkl"), "rb"))
    C = pickle.load(open(os.path.join(WORK, "city.pkl"), "rb")); G = pickle.load(open(os.path.join(WORK, "ground.pkl"), "rb"))
    I = pickle.load(open(os.path.join(WORK, "infra.pkl"), "rb"))
    osm = OSM()
    nodes, edges = R["nodes"], R["edges"]
    surf = shapely.clip_by_rect(R["surface"], BB[0] - 50, BB[1] - 50, BB[2] + 50, BB[3] + 50)
    surf_p = surf.buffer(0.3); shapely.prepare(surf_p)
    near = box(BB[0] - 30, BB[1] - 30, BB[2] + 30, BB[3] + 30); shapely.prepare(near)
    here = [near.intersects(LineString(e["pts"])) if len(e["pts"]) > 1 else False for e in edges]
    gpolys = [p for b in B["plateau"] for p in polys(b["ground"])]
    gtree = STRtree(gpolys)
    def in_building(x, z):
        pt = Point(x, z)
        return any(gpolys[i].contains(pt) for i in gtree.query(pt))
    def free(x, z):
        return BB[0] + 1 < x < BB[2] - 1 and BB[1] + 1 < z < BB[3] - 1 and not surf_p.contains(Point(x, z)) and not in_building(x, z)
    inc = collections.defaultdict(list)
    for k, e in enumerate(edges): inc[e["a"]].append(k); inc[e["b"]].append(k)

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
        if not in_core_xz(nodes[min(members)]["x"], nodes[min(members)]["z"]): continue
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
        if key in seen or not in_core_xz(x, z) or not free(x, z): return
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
        if not here[k]: continue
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
        if e["klass"] > 2 or e["len"] < 30 or not here[k]: continue
        pl = Poly(e["pts"]); s = 14.0 + 10.0 * h01(k); side = 1
        while s < pl.L - 12.0:
            p, n, t = pl.at(s)
            sides = (1,) if e["oneway"] and e["width"] < 9 else (side,)
            for sgn in sides:
                c = p + n * sgn * (e["width"] / 2 + 0.7)
                if in_core_xz(c[0], c[1]) and free(c[0], c[1]):
                    lamps.append(dict(x=r2(c[0]), z=r2(c[1]), headingDeg=r2(heading(-n[0] * sgn, -n[1] * sgn))))
            side = -side; s += 35.0 if (e["oneway"] and e["width"] < 9) else 17.5
    # ---------------- minimap
    # Draw ops are collected once (with world bounds), then rendered into one overview image and, for the HUD,
    # one ~1 m/px image per streaming tile (only the ops that touch it).
    BG = (38, 41, 47)
    ops = []      # (minx, minz, maxx, maxz, kind, data)
    def op(coords, kind, data):
        xs = [c[0] for c in coords]; zs = [c[1] for c in coords]
        ops.append((min(xs), min(zs), max(xs), max(zs), kind, data))
    def addfill(g, col, outline=None, bg=BG):
        for p in polys(g):
            op(p.exterior.coords, "poly", (list(p.exterior.coords), col, outline, [list(h.coords) for h in p.interiors], bg))
    addfill(G["green"], (44, 74, 56)); addfill(G["water"], (46, 84, 122))
    addfill(G["sidewalk"], (50, 54, 61))
    for major in (False, True):
        for k, e in enumerate(edges):
            if (e["klass"] <= 2) != major or not here[k]: continue
            col = (128, 134, 146) if e["klass"] == 0 else ((112, 118, 130) if major else (88, 93, 104))
            op(e["pts"], "road", (e["pts"], e["width"], 3 if major else 2, col))
    for geom, h, kind in sorted(C["footprints"] + C["extra"].get("footprints", []), key=lambda f: f[1]):
        v = int(min(26, h * 0.22))
        for p in polys(geom):
            if p.area < 6: continue
            op(p.exterior.coords, "poly", (list(p.exterior.coords), (62 + v, 66 + v, 75 + v), (84 + v, 88 + v, 98 + v), [], BG))
    for lay, g in I["rail"].items():
        for p in polys(g): op(p.exterior.coords, "poly", (list(p.exterior.coords), (96, 86, 76), None, [], BG))
    for w in osm.ways.values():
        t = w["tags"]
        if t.get("railway") in ("rail", "light_rail") and t.get("tunnel") != "yes" and (float(t.get("layer", 0) or 0) >= 0):
            c = osm.coords(w)
            if len(c) > 1: op(c, "line", (c, (176, 160, 138), 1))
    for dk in I["decks"]:
        if dk["kind"] == "road" and max(dk["hs"]) > 3:
            op(dk["pts"], "road", (dk["pts"], dk["width"], 3, (86, 104, 140), False))
            op(dk["pts"], "line", (dk["pts"], (120, 140, 180), 1))
        elif dk["kind"] == "foot":
            op(dk["pts"], "road", (dk["pts"], dk["width"] * 0.8, 1, (104, 108, 116), False))
    f = landmarks.FERRIS
    op([(f["x"] - f["radius"], f["z"]), (f["x"] + f["radius"], f["z"])], "line", ([(f["x"] - f["radius"], f["z"]), (f["x"] + f["radius"], f["z"])], (214, 60, 52), 4))

    def render(x0, z0, x1, z1, W, H, SS=2):
        N, M = W * SS, H * SS
        kx = N / (x1 - x0); kz = M / (z1 - z0)
        T = lambda c: [((x - x0) * kx, (z - z0) * kz) for x, z in c]
        im = Image.new("RGB", (N, M), BG); d = ImageDraw.Draw(im)
        pad = 30
        for mnx, mnz, mxx, mxz, kind, data in ops:
            if mxx < x0 - pad or mnx > x1 + pad or mxz < z0 - pad or mnz > z1 + pad: continue
            if kind == "poly":
                ext, col, outline, holes, bg = data
                d.polygon(T(ext), fill=col, outline=outline)
                for hh in holes: d.polygon(T(hh), fill=bg)
            elif kind == "line":
                pts, col, wpx = data
                d.line(T(pts), fill=col, width=SS * wpx)
            else:
                pts, width, minpx, col = data[:4]
                w = max(width * kx, minpx * SS)
                d.line(T(pts), fill=col, width=int(round(w)), joint="curve")
                if w > 6 and len(data) == 4:
                    r = w / 2
                    for (x, z) in T([pts[0], pts[-1]]): d.ellipse([x - r, z - r, x + r, z + r], fill=col)
        return im.resize((W, H), Image.LANCZOS)

    in_core = lambda tx, tz: in_core_xz(tx * TILE + 1, tz * TILE + 1)
    MMPX = 640           # pixels per tile edge (800 m tiles -> 1.25 m/px)
    os.makedirs(os.path.join(OUT, "tiles"), exist_ok=True)
    mm_tiles, tot = [], 0
    for tx in range(math.floor(BB[0] / TILE), math.floor(BB[2] / TILE) + 1):
        for tz in range(math.floor(BB[1] / TILE), math.floor(BB[3] / TILE) + 1):
            x0, z0 = tx * TILE, tz * TILE
            if not in_core(tx, tz) or not any(o[2] >= x0 and o[0] <= x0 + TILE and o[3] >= z0 and o[1] <= z0 + TILE for o in ops if o[4] == "road"): continue
            tim = render(x0, z0, x0 + TILE, z0 + TILE, MMPX, MMPX)
            fn = os.path.join(OUT, "tiles", f"mm_{tx}_{tz}.webp")
            tim.save(fn, "WEBP", quality=80, method=6); tot += os.path.getsize(fn)
            mm_tiles.append(f"{tx},{tz}")
    print("minimap tiles", len(mm_tiles), tot, "bytes")

    def find_bldg(sub):
        for b in B["plateau"]:
            nm = (b["osm"].get("name") or "") + "|" + (b["name"] or "")
            if sub in nm and in_core_xz(b["full"].centroid.x, b["full"].centroid.y): return (b["full"].centroid.x, b["full"].centroid.y)
        return None
    found = {pid: find_bldg(sub) for pid, sub in (("sonezaki_police", "曽根崎警察署"), ("hilton_osaka", "ヒルトン"))}
    json.dump(dict(signals=signals, trees=trees, lamps=lamps, mm=mm_tiles, found={k: v for k, v in found.items() if v}),
              open(os.path.join(WORK, "meta_region.json"), "w"), separators=(",", ":"))
    print("region props: signals", len(signals), "trees", len(trees), "(OSM", n_osm_trees, ") lamps", len(lamps), "minimap tiles", len(mm_tiles))

def global_():
    """merge the regions (UMEDA_REGIONS="dir:dir:..", default WORK): props.json, pois.json, minimap.webp, map.json"""
    R = pickle.load(open(os.path.join(CACHE, "roads.pkl"), "rb"))
    osm = OSM(bbox=None, keep=lambda t: bool(t.get("highway")))
    learn_names(osm.ways.values()); del osm
    nodes, edges = R["nodes"], R["edges"]
    inc = collections.defaultdict(list)
    for k, e in enumerate(edges): inc[e["a"]].append(k); inc[e["b"]].append(k)
    signals, trees, lamps, mm_tiles, found = [], [], [], [], {}
    for wd in (os.environ.get("UMEDA_REGIONS") or WORK).split(":"):
        m = json.load(open(os.path.join(wd, "meta_region.json")))
        signals += m["signals"]; trees += m["trees"]; lamps += m["lamps"]; mm_tiles += m["mm"]; found.update(m["found"])
    props = dict(signals=signals, trees=trees, lamps=lamps,
                 notes="signals: headingDeg = compass direction the lamp face points (towards the approaching driver), node = roads.bin node index, "
                       "edge = approach edge index. lamps: headingDeg = direction of the arm (towards the carriageway). trees: h = height in metres.")
    json.dump(props, open(os.path.join(OUT, "props.json"), "w"), ensure_ascii=False, separators=(",", ":"))
    print("props: signals", len(signals), "trees", len(trees), "lamps", len(lamps))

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

    # ---------------- POIs (snapped beside the nearest drivable edge)
    lines = [LineString(e["pts"]) for e in edges]
    ltree = STRtree(lines)
    pois = []
    for pid, kind, target, name in POIS:
        if target is None:
            target = found.get(pid) or {"sonezaki_police": (560, 150), "hilton_osaka": (-40, 290)}[pid]
        tp = Point(target)
        # prefer real streets (not tiny alleys) within reach
        for rad in (260, 600, 1200):
            cands = sorted(((lines[i].distance(tp) + (25 if edges[i]["width"] < 4.5 else 0) + (15 if edges[i].get("passage") else 0), i) for i in ltree.query(tp.buffer(rad)) if in_core[i]))
            if cands: break
        if not cands: print("  poi", pid, "no road nearby: skipped"); continue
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

    # ---------------- overview minimap, stitched from the per-tile images
    f = landmarks.FERRIS
    S = 2048
    ow = BB[2] - BB[0]; oh = BB[3] - BB[1]
    OW, OH = (S, int(round(S * oh / ow))) if ow >= oh else (int(round(S * ow / oh)), S)
    BG = (38, 41, 47)
    im = Image.new("RGB", (OW, OH), BG); kx = OW / ow; kz = OH / oh
    for key in mm_tiles:
        tx, tz = map(int, key.split(","))
        x0, z0 = int(round((tx * TILE - BB[0]) * kx)), int(round((tz * TILE - BB[1]) * kz))
        x1, z1 = int(round(((tx + 1) * TILE - BB[0]) * kx)), int(round(((tz + 1) * TILE - BB[1]) * kz))
        t = Image.open(os.path.join(OUT, "tiles", f"mm_{tx}_{tz}.webp")).convert("RGB").resize((x1 - x0, z1 - z0), Image.LANCZOS)
        im.paste(t, (x0, z0))
    im.save(os.path.join(OUT, "minimap.webp"), "WEBP", quality=86, method=6)
    print("minimap", im.size, os.path.getsize(os.path.join(OUT, "minimap.webp")), "bytes")
    mm_tiles.sort(key=lambda k: tuple(map(int, k.split(","))))
    tdir = os.path.join(OUT, "tiles")
    for fn in os.listdir(tdir):       # stale tiles (an earlier, larger build)
        if fn.startswith("mm_") and fn.endswith(".webp") and fn[3:-5].replace("_", ",") not in mm_tiles: os.remove(os.path.join(tdir, fn))

    # ---------------- map.json
    meta = dict(
        origin=dict(lat=LAT0, lon=LON0),
        bounds={k: r2(v) for k, v in BOUNDS.items()},
        streetNames=[localise(n) for n in R["names"]],
        minimap=dict(file="minimap.webp", minX=r2(BB[0]), maxX=r2(BB[2]), minZ=r2(BB[1]), maxZ=r2(BB[3]),
                     tiles=dict(size=TILE, pattern="tiles/mm_{x}_{z}.webp", keys=mm_tiles)),
        meshes=[],
        tiles=dict(index="tiles/index.json", size=TILE, meshes=["ground", "city", "infra"]),
        spawn=spawn,
        ferris=dict(mesh="ferris", x=f["x"], y=f["y"], z=f["z"], radius=f["radius"], axis=f["axis"]),
        props="props.json",
        attribution="© OpenStreetMap contributors (ODbL) / 国土交通省 PLATEAU / 国土地理院",
    )
    json.dump(meta, open(os.path.join(OUT, "map.json"), "w"), ensure_ascii=False, indent=1)
    missing = [n for n in R["names"] if n and localise(n)["en"] == n]
    print("street names", len(R["names"]) - 1, "untranslated:", missing)
def main():
    if "--global" not in sys.argv: region()
    if CORE is None or "--global" in sys.argv: global_()
if __name__ == "__main__":
    main()
