#!/usr/bin/env python3
"""Validate every map output against docs/CONTRACT.md and render a top-down debug PNG of the final meshes + graph."""
import gzip, os, sys, json, struct, math, glob, collections
import numpy as np
from PIL import Image, ImageDraw
from common import OUT, ROOT, BOUNDS, dequantize

ERR = []; WARN = []
def err(m): ERR.append(m); print("  ERROR:", m)
def warn(m): WARN.append(m); print("  warn:", m)
VT = np.dtype([("p", "<f4", 3), ("n", "<f4", 3), ("t", "<f4", 2), ("c", "u1", 4)])
KINDS = {"opaque", "glass", "window", "emissive", "skin", "hair", "cutout", "paint"}

def load_umsh(name, path=None):
    path = path or os.path.join(OUT, name + ".umsh")
    d = gzip.open(path).read() if path.endswith(".gz") else open(path, "rb").read()
    if d[:4] == b"UMSQ": d = dequantize(d)
    magic, ver, flags, nv, ni, ns = struct.unpack("<6I", d[:24])
    if magic != 0x48534D55: err(f"{name}: bad magic")
    if ver != 1: err(f"{name}: version {ver}")
    exp = 24 + 36 * ns + 36 * nv + (8 * nv if flags & 1 else 0) + 4 * ni
    if exp != len(d): err(f"{name}: size {len(d)} != expected {exp}")
    subs = [struct.unpack("<3I6f", d[24 + 36 * k:60 + 36 * k]) for k in range(ns)]
    o = 24 + 36 * ns
    V = np.frombuffer(d, VT, nv, o); I = np.frombuffer(d, "<u4", ni, o + 36 * nv + (8 * nv if flags & 1 else 0))
    return V, I, subs, len(d)

def check_umsh(name, path=None, quiet=False):
    V, I, subs, size = load_umsh(name, path)
    side = json.load(open(os.path.join(OUT, name + ".json"))); mats = side["materials"]
    if not quiet: print(f"{name}.umsh: {len(V)} verts, {len(I)//3} tris, {len(subs)} submeshes, {size/1e6:.2f} MB, {len(mats)} materials")
    for k in ("p", "n", "t"):
        if not np.isfinite(V[k]).all(): err(f"{name}: non-finite {k}")
    if len(I) % 3: err(f"{name}: index count not multiple of 3")
    if len(I) and I.max() >= len(V): err(f"{name}: index out of range")
    nl = np.linalg.norm(V["n"], axis=1)
    if (np.abs(nl - 1) > 0.02).mean() > 0.001: err(f"{name}: {(np.abs(nl-1)>0.02).sum()} non-unit normals")
    cover = 0; loose = 0; maxtri = 0
    for (s, c, m, *bb) in subs:
        if m >= len(mats): err(f"{name}: material index {m} out of range")
        if s + c > len(I) or c % 3: err(f"{name}: submesh range invalid")
        P = V["p"][I[s:s + c]]
        mn, mx = P.min(0), P.max(0)
        if np.abs(mn - bb[:3]).max() > 1e-3 or np.abs(mx - bb[3:]).max() > 1e-3: loose += 1
        cover += c; maxtri = max(maxtri, c // 3)
    if cover != len(I): err(f"{name}: submeshes cover {cover} of {len(I)} indices")
    if loose: err(f"{name}: {loose} submeshes with non-tight AABB")
    # winding: geometric normal should agree with the vertex normals
    T = I.reshape(-1, 3); P = V["p"][T].astype(np.float64)
    g = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]); ar = np.linalg.norm(g, axis=1)
    agree = (g * V["n"][T[:, 0]]).sum(1) > 0
    # slivers (thinner than 5 cm: 2 * area / longest edge) can flip in the UMSQ position quantisation; invisible either way
    le = np.max([np.linalg.norm(P[:, k] - P[:, (k + 1) % 3], axis=1) for k in range(3)], axis=0)
    bad = (~agree & (ar > 1e-4) & (ar / np.maximum(le, 1e-9) > 0.05)).sum()
    if bad > 0.002 * len(T): err(f"{name}: {bad} triangles wound against their normals")
    elif bad: warn(f"{name}: {bad} triangles wound against their normals")
    if (ar < 1e-9).sum(): warn(f"{name}: {(ar < 1e-9).sum()} zero-area triangles")
    tex = set()
    for m in mats:
        if m["kind"] not in KINDS: err(f"{name}: material kind {m['kind']}")
        if len(m["color"]) != 4: err(f"{name}: colour must be rgba")
        if m.get("texture"):
            tex.add(m["texture"])
            if not os.path.exists(os.path.join(ROOT, "web", "assets", "tex", m["texture"] + ".webp")): warn(f"{name}: texture {m['texture']}.webp not (yet) in web/assets/tex")
    print(f"   largest submesh {maxtri} tris; textures {sorted(tex)}")
    return V, I, subs, mats, size, tex

def check_roads():
    d = open(os.path.join(OUT, "roads.bin"), "rb").read()
    magic, ver, nn, ne, npnt, _ = struct.unpack("<6I", d[:24])
    if magic != 0x53445255 or ver != 1: err("roads.bin: bad magic/version")
    if len(d) != 24 + 12 * nn + 40 * ne + 8 * npnt: err("roads.bin: size mismatch")
    N = np.frombuffer(d, [("x", "<f4"), ("z", "<f4"), ("f", "<u4")], nn, 24)
    E = np.frombuffer(d, [("a", "<u4"), ("b", "<u4"), ("ps", "<u4"), ("pc", "<u4"), ("w", "<f4"), ("lanes", "<u4"), ("oneway", "<u4"), ("ms", "<f4"), ("name", "<u4"), ("klass", "<u4")], ne, 24 + 12 * nn)
    P = np.frombuffer(d, "<f4", npnt * 2, 24 + 12 * nn + 40 * ne).reshape(-1, 2)
    if not (np.isfinite(P).all() and np.isfinite(N["x"]).all()): err("roads.bin: NaN")
    if E["a"].max() >= nn or E["b"].max() >= nn: err("roads.bin: node index out of range")
    if (E["ps"] + E["pc"]).max() > npnt or E["pc"].min() < 2: err("roads.bin: point range invalid")
    bad = 0
    for e in E:
        p = P[e["ps"]:e["ps"] + e["pc"]]
        if p[0, 0] != N["x"][e["a"]] or p[0, 1] != N["z"][e["a"]] or p[-1, 0] != N["x"][e["b"]] or p[-1, 1] != N["z"][e["b"]]: bad += 1
    if bad: err(f"roads.bin: {bad} edges whose end points differ from their nodes")
    par = list(range(nn))
    def find(x):
        while par[x] != x: par[x] = par[par[x]]; x = par[x]
        return x
    for e in E: par[find(int(e["a"]))] = find(int(e["b"]))
    comps = len({find(i) for i in range(nn)})
    if comps != 1: err(f"roads.bin: {comps} connected components")
    # directed reachability (one-ways): strongly connected share
    adj = collections.defaultdict(list); radj = collections.defaultdict(list)
    for e in E:
        a, b = int(e["a"]), int(e["b"]); adj[a].append(b); radj[b].append(a)
        if not e["oneway"]: adj[b].append(a); radj[a].append(b)
    def reach(g, s):
        seen = {s}; st = [s]
        while st:
            x = st.pop()
            for y in g[x]:
                if y not in seen: seen.add(y); st.append(y)
        return seen
    deg = collections.Counter(list(E["a"]) + list(E["b"]))
    hub = max(deg, key=deg.get); scc = reach(adj, hub) & reach(radj, hub)
    m = BOUNDS
    if P[:, 0].min() < m["minX"] - 0.5 or P[:, 0].max() > m["maxX"] + 0.5 or P[:, 1].min() < m["minZ"] - 0.5 or P[:, 1].max() > m["maxZ"] + 0.5: err("roads.bin: points outside bounds")
    if E["w"].min() < 2.0 or E["lanes"].min() < 1 or E["klass"].max() > 3: err("roads.bin: bad width/lanes/klass")
    L = sum(float(np.hypot(*(P[e["ps"] + 1:e["ps"] + e["pc"]] - P[e["ps"]:e["ps"] + e["pc"] - 1]).T).sum()) for e in E)
    print(f"roads.bin: {nn} nodes ({int((N['f'] & 1).sum())} signalised), {ne} edges, {npnt} points, {L/1000:.1f} km, components {comps}, "
          f"strongly-connected core {len(scc)}/{nn} nodes, oneway edges {int(E['oneway'].sum())}, width {E['w'].min():.1f}..{E['w'].max():.1f} m")
    return N, E, P, scc

def check_colliders():
    p = os.path.join(OUT, "colliders.bin")
    if os.path.exists(p):
        return check_colliders_blob(open(p, "rb").read(), "colliders.bin", 1)
    Cs, Ps, base = [], [], 0
    for f in sorted(os.listdir(os.path.join(OUT, "tiles"))):
        if f.startswith("col_") and f.endswith(".bin.gz"):
            C, P = check_colliders_blob(gzip.open(os.path.join(OUT, "tiles", f)).read(), f, 2, quiet=True)
            C = C.copy(); C["ps"] += base; base += len(P); Cs.append(C); Ps.append(P)
    if not Cs: err("no colliders"); return None, None
    C = np.concatenate(Cs); P = np.concatenate(Ps)
    print(f"collider tiles: {len(Cs)}, {len(C)} polygons, {len(P)} points, heights {C['h'].min():.1f}..{C['h'].max():.1f} m, max pts {C['pc'].max()}")
    return C, P

def check_colliders_blob(d, label, version, quiet=False):
    magic, ver, npoly, npnt = struct.unpack("<4I", d[:16])
    if magic != 0x4C4F4355 or ver != version: err(f"{label}: bad magic/version")
    if len(d) != 16 + 28 * npoly + 8 * npnt: err(f"{label}: size mismatch")
    C = np.frombuffer(d, [("ps", "<u4"), ("pc", "<u4"), ("h", "<f4"), ("bb", "<f4", 4)], npoly, 16)
    P = np.frombuffer(d, "<f4", npnt * 2, 16 + 28 * npoly).reshape(-1, 2)
    if not np.isfinite(P).all(): err(f"{label}: NaN")
    if (C["ps"] + C["pc"]).max() > npnt: err(f"{label}: range")
    if C["pc"].max() > 24 or C["pc"].min() < 3: err(f"{label}: point counts {C['pc'].min()}..{C['pc'].max()}")
    bad = 0
    for c in C:
        p = P[c["ps"]:c["ps"] + c["pc"]]
        if abs(p[:, 0].min() - c["bb"][0]) > 1e-3 or abs(p[:, 1].min() - c["bb"][1]) > 1e-3 or abs(p[:, 0].max() - c["bb"][2]) > 1e-3 or abs(p[:, 1].max() - c["bb"][3]) > 1e-3: bad += 1
    if bad: err(f"{label}: {bad} wrong AABBs")
    if not quiet: print(f"{label}: {npoly} polygons, {npnt} points, heights {C['h'].min():.1f}..{C['h'].max():.1f} m, max pts {C['pc'].max()}")
    return C, P

def seg_dist(P, q):
    a, b = P[:-1], P[1:]; ab = b - a
    t = np.clip(((q - a) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-9), 0, 1)
    return float(np.hypot(*((a + ab * t[:, None]) - q).T).min())

def main():
    files = {}
    meta = json.load(open(os.path.join(OUT, "map.json")))
    for k in ("origin", "bounds", "streetNames", "minimap", "meshes", "spawn", "attribution"):
        if k not in meta: err(f"map.json: missing {k}")
    meshes = {}; tex = set(); tris = 0
    for name in meta["meshes"] + ([meta["ferris"]["mesh"]] if "ferris" in meta else []):
        meshes[name] = check_umsh(name); tris += len(meshes[name][1]) // 3; tex |= meshes[name][5]
    # streamed tiles: every tile is checked on its own; the debug render draws them all
    tiled = {}
    if meta.get("tiles"):
        idx = json.load(open(os.path.join(OUT, meta["tiles"]["index"])))
        if idx["size"] != meta["tiles"]["size"]: err("tile size mismatch")
        biggest = 0
        # the debug render draws every tile triangle: only for a small map (or UMEDA_DEBUG_FULL=1)
        keep_tiles = len(idx["tiles"]) <= 120 or bool(os.environ.get("UMEDA_DEBUG_FULL"))
        for key, ms in sorted(idx["tiles"].items()):
            for name, nbytes in ms.items():
                if name == "col": continue        # collider tiles: check_colliders
                path = os.path.join(OUT, "tiles", f"{name}_{key.replace(',', '_')}.{idx.get('format', 'umsh')}.gz")
                if not os.path.exists(path): err(f"missing tile {path}"); continue
                r = check_umsh(name, path, quiet=True); tris += len(r[1]) // 3; tex |= r[5]
                if keep_tiles: tiled.setdefault(name, []).append(r)
                biggest = max(biggest, os.path.getsize(path))
        print(f"tiles: {len(idx['tiles'])} cells, {sum(len(v) for v in tiled.values())} meshes, largest {biggest/1e6:.2f} MB gzip")
        if biggest > 6e6: err(f"a tile is {biggest/1e6:.1f} MB (gzip) > 6 MB")
    print(f"total triangles {tris}; map textures referenced ({len(tex)}): {sorted(tex)}")
    if len(tex) > 14: err("more than 14 map textures")
    N, E, P, scc = check_roads()
    C, CP = check_colliders()
    if E["name"].max() >= len(meta["streetNames"]): err("nameId out of range")
    if meta["streetNames"][0] != "": err("streetNames[0] must be ''")
    for s in meta["streetNames"][1:]:
        for l in ("ja", "en", "zh", "ko", "vi"):
            if not s.get(l): err(f"street name missing {l}: {s}")
    def road_dist(q):
        best = 1e9
        for e in E:
            p = P[e["ps"]:e["ps"] + e["pc"]]
            if abs(p[:, 0] - q[0]).min() > best + 200 and abs(p[:, 1] - q[1]).min() > best + 200: continue
            best = min(best, max(seg_dist(p, np.asarray(q)) - e["w"] / 2, 0.0) if False else seg_dist(p, np.asarray(q)))
        return best
    pois = json.load(open(os.path.join(OUT, "pois.json")))
    if len(pois) < 14: err("fewer than 14 POIs")
    ids = set()
    for p in pois:
        d = road_dist((p["x"], p["z"]))
        if d > 25: err(f"POI {p['id']} is {d:.1f} m from the nearest road edge")
        for l in ("ja", "en", "zh", "ko", "vi"):
            if not p["name"].get(l): err(f"POI {p['id']} missing name {l}")
        if p["id"] in ids: err("duplicate POI id")
        ids.add(p["id"])
    print(f"pois.json: {len(pois)} POIs, max distance to a road edge {max([road_dist((p['x'], p['z'])) for p in pois] or [0]):.1f} m")
    for p in pois + [dict(id="spawn", edge=meta["spawn"]["edge"])]:
        e = E[p["edge"]]
        if int(e["a"]) not in scc or int(e["b"]) not in scc: err(f"{p['id']} is on an edge outside the strongly-connected core (cannot be reached/left)")
    sd = road_dist((meta["spawn"]["x"], meta["spawn"]["z"]))
    if sd > 8: err(f"spawn {sd:.1f} m from road centre line")
    props = json.load(open(os.path.join(OUT, "props.json")))
    for k in ("signals", "trees", "lamps"):
        for q in props[k]:
            if not (BOUNDS["minX"] <= q["x"] <= BOUNDS["maxX"] and BOUNDS["minZ"] <= q["z"] <= BOUNDS["maxZ"]): err(f"prop {k} outside bounds"); break
    if any(s["node"] >= len(N) or not (N["f"][s["node"]] & 1) for s in props["signals"]): err("signal prop references a non-signal node")
    print(f"props.json: {len(props['signals'])} signals, {len(props['trees'])} trees, {len(props['lamps'])} lamps")
    mm = Image.open(os.path.join(OUT, meta["minimap"]["file"]))
    if max(mm.size) != 2048: err(f"minimap size {mm.size}")
    total = 0
    print("files:")
    for f in sorted(os.listdir(OUT)):
        if os.path.isdir(os.path.join(OUT, f)):
            s = sum(os.path.getsize(os.path.join(OUT, f, g)) for g in os.listdir(os.path.join(OUT, f)))
        else:
            s = os.path.getsize(os.path.join(OUT, f))
        total += s; print(f"   {f:18s} {s/1e6:8.3f} MB")
    print(f"   TOTAL {total/1e6:.2f} MB")
    budget = 800e6 if meta.get("tiles") else 26e6     # streamed: only the tiles around the car are downloaded
    if total > budget: err(f"map assets total {total/1e6:.1f} MB > {budget/1e6:.0f} MB budget")

    # ---------- debug render from the final files
    S = 2600; b = BOUNDS; k = S / (b["maxX"] - b["minX"])
    im = Image.new("RGB", (S, S), (20, 20, 20)); d = ImageDraw.Draw(im)
    def tx(x, z): return ((x - b["minX"]) * k, (z - b["minZ"]) * k)
    GCOL = {"asphalt": (70, 70, 75), "sidewalk": (170, 165, 155), "concrete": (140, 140, 140), "grass": (90, 150, 80), "water": (70, 120, 190), "kerb": None,
            "rail_bed": (120, 100, 85), "marking_white": (255, 255, 255), "marking_yellow": (255, 200, 0), "rail_steel": (60, 60, 60)}
    allm = lambda name: ([meshes[name]] if name in meshes else []) + tiled.get(name, [])
    for V, I, subs, mats, *_ in allm("ground"):
      for (s, c, m, *bb) in sorted(subs, key=lambda q: (mats[q[2]]["name"].startswith("marking"), q[2])):
        col = GCOL.get(mats[m]["name"]);
        if col is None: continue
        T = V["p"][I[s:s + c]].reshape(-1, 3, 3)
        for t in T: d.polygon([tx(t[0, 0], t[0, 2]), tx(t[1, 0], t[1, 2]), tx(t[2, 0], t[2, 2])], fill=col)
    for name, colf in (("infra", lambda h: (150, 130, 110)), ("city", None)):
      for V, I, subs, mats, *_ in allm(name):
        T = I.reshape(-1, 3); Pp = V["p"][T]; n = V["n"][T[:, 0]]
        up = n[:, 1] > 0.5; Pp = Pp[up]
        order = np.argsort(Pp[:, :, 1].max(1))
        for t in Pp[order]:
            h = float(t[:, 1].max())
            col = (150, 130, 110) if name == "infra" else (int(min(255, 70 + h * 1.0)), int(max(50, 190 - h * 0.9)), int(min(255, 110 + h * 0.4)))
            d.polygon([tx(t[0, 0], t[0, 2]), tx(t[1, 0], t[1, 2]), tx(t[2, 0], t[2, 2])], fill=col)
    for e in E:
        p = P[e["ps"]:e["ps"] + e["pc"]]
        d.line([tx(x, z) for x, z in p], fill=[(255, 60, 60), (255, 140, 0), (255, 230, 0), (255, 255, 255)][e["klass"]], width=2 if e["klass"] < 3 else 1)
    for n_ in N:
        x, z = tx(n_["x"], n_["z"]); r = 4 if n_["f"] & 1 else 2
        d.ellipse([x - r, z - r, x + r, z + r], fill=(0, 255, 0) if n_["f"] & 1 else (0, 0, 0))
    for q in props["trees"]:
        x, z = tx(q["x"], q["z"]); d.ellipse([x - 2, z - 2, x + 2, z + 2], fill=(20, 110, 30))
    for q in props["lamps"]:
        x, z = tx(q["x"], q["z"]); d.point([x, z], fill=(255, 255, 160))
    for q in props["signals"]:
        x, z = tx(q["x"], q["z"]); d.rectangle([x - 2, z - 2, x + 2, z + 2], fill=(255, 0, 255))
    for p in pois:
        x, z = tx(p["x"], p["z"]); d.ellipse([x - 9, z - 9, x + 9, z + 9], outline=(0, 255, 255), width=3); d.text((x + 11, z - 6), p["id"], fill=(0, 255, 255))
    sp = meta["spawn"]; x, z = tx(sp["x"], sp["z"]); a = math.radians(sp["headingDeg"])
    d.line([x, z, x + math.sin(a) * 40, z - math.cos(a) * 40], fill=(255, 0, 255), width=5); d.ellipse([x - 7, z - 7, x + 7, z + 7], fill=(255, 0, 255))
    out = os.environ.get("UMEDA_DEBUG_PNG", "/tmp/umeda/debug_final.png"); im.save(out); print("debug render:", out)
    print(f"\n{len(ERR)} errors, {len(WARN)} warnings")
    sys.exit(1 if ERR else 0)
if __name__ == "__main__":
    main()
