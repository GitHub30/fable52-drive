#!/usr/bin/env python3
"""Decode the downloaded PLATEAU b3dm tiles (Draco glTF, ECEF + CESIUM_RTC) into per-building meshes in
local game coordinates.  Output: /tmp/umeda/plateau_bldgs.pkl  (list of dicts)."""
import json, os, pickle, struct, sys, glob
import numpy as np
import DracoPy
from common import CACHE, WORK, in_core, in_core_xz, CORE, LAT0, LON0, KX, KZ, BOUNDS

MARGIN = 45.0

def ecef2llh(X):
    a = 6378137.0; f = 1 / 298.257222101; e2 = f * (2 - f)
    x, y, z = X[:, 0], X[:, 1], X[:, 2]
    lon = np.arctan2(y, x); p = np.hypot(x, y); lat = np.arctan2(z, p * (1 - e2))
    for _ in range(6):
        N = a / np.sqrt(1 - e2 * np.sin(lat) ** 2); h = p / np.cos(lat) - N
        lat = np.arctan2(z, p * (1 - e2 * N / (N + h)))
    return np.degrees(lat), np.degrees(lon), h

def bt_get(bt, btbin, key, n):
    v = bt.get(key)
    if v is None: return [None] * n
    if isinstance(v, dict):
        dt = {"BYTE": "i1", "UNSIGNED_BYTE": "u1", "SHORT": "<i2", "UNSIGNED_SHORT": "<u2", "INT": "<i4",
              "UNSIGNED_INT": "<u4", "FLOAT": "<f4", "DOUBLE": "<f8"}[v["componentType"]]
        return np.frombuffer(btbin, dt, n, v["byteOffset"]).tolist()
    return v

def parse_tile(path, out, seen):
    f = open(path, "rb").read()
    magic, ver, blen, ftj, ftb, btj, btb = struct.unpack("<4s6I", f[:28])
    assert magic == b"b3dm"
    o = 28
    ft = json.loads(f[o:o + ftj]); o += ftj + ftb
    n = ft["BATCH_LENGTH"]
    bt = json.loads(f[o:o + btj]) if btj else {}
    btbin = f[o + btj:o + btj + btb]; o += btj + btb
    glb = f[o:]
    clen, _ = struct.unpack("<II", glb[12:20])
    g = json.loads(glb[20:20 + clen])
    bo = 20 + clen
    blen2, _ = struct.unpack("<II", glb[bo:bo + 8]); binc = glb[bo + 8:bo + 8 + blen2]
    center = np.array(g.get("extensions", {}).get("CESIUM_RTC", {}).get("center", ft.get("RTC_CENTER", [0, 0, 0])), np.float64)
    ids = bt_get(bt, btbin, "gml_id", n); names = bt_get(bt, btbin, "gml:name", n)
    mh = bt_get(bt, btbin, "bldg:measuredHeight", n); lod = bt_get(bt, btbin, "_lod", n)
    cls = bt_get(bt, btbin, "bldg:class", n); usage = bt_get(bt, btbin, "bldg:usage", n)
    storeys = bt_get(bt, btbin, "bldg:storeysAboveGround", n)
    zmin = bt_get(bt, btbin, "_zmin", n)
    cnt = 0
    for mesh in g["meshes"]:
        for prim in mesh["primitives"]:
            ext = prim["extensions"]["KHR_draco_mesh_compression"]
            bv = g["bufferViews"][ext["bufferView"]]
            d = binc[bv.get("byteOffset", 0):bv.get("byteOffset", 0) + bv["byteLength"]]
            m = DracoPy.decode(d)
            P = np.asarray(m.points, np.float64).reshape(-1, 3)
            F = np.asarray(m.faces, np.int64).reshape(-1, 3)
            bid = None
            for a in m.attributes:
                if a["unique_id"] == ext["attributes"]["_BATCHID"]:
                    bid = np.asarray(a["data"]).reshape(-1).astype(np.int64)
            assert bid is not None
            # glTF is y-up; 3D Tiles rotates to z-up: (x, y, z) -> (x, -z, y)
            E = np.stack([P[:, 0], -P[:, 2], P[:, 1]], 1) + center
            lat, lon, h = ecef2llh(E)
            x = (lon - LON0) * KX; z = -(lat - LAT0) * KZ
            L = np.stack([x, h, z], 1)
            fb = bid[F[:, 0]]
            order = np.argsort(fb, kind="stable"); F = F[order]; fb = fb[order]
            starts = np.searchsorted(fb, np.arange(n + 1))
            for b in range(n):
                Fb = F[starts[b]:starts[b + 1]]
                if len(Fb) == 0: continue
                used, inv = np.unique(Fb, return_inverse=True)
                Pb = L[used]
                c = Pb.mean(0)
                if not (BOUNDS["minX"] - MARGIN < c[0] < BOUNDS["maxX"] + MARGIN and BOUNDS["minZ"] - MARGIN < c[2] < BOUNDS["maxZ"] + MARGIN):
                    continue
                if ids[b] in seen: continue
                seen.add(ids[b])
                hmin = Pb[:, 1].min()
                out.append(dict(id=ids[b], name=names[b], mh=mh[b], lod=lod[b], cls=cls[b], usage=usage[b],
                                storeys=storeys[b], zmin=zmin[b], geoid=hmin - (zmin[b] if zmin[b] is not None else 0),
                                P=Pb.astype(np.float32), F=inv.reshape(-1, 3).astype(np.int32)))
                cnt += 1
    return cnt

def leaf_regions(ddir):
    """b3dm file name -> tileset bounding region (w, s, e, n radians)"""
    out = {}
    tp = os.path.join(ddir, "tileset.json")
    if not os.path.exists(tp): return out
    def walk(t):
        ch = t.get("children") or []
        if not ch and t.get("content"):
            c = t["content"]; out[os.path.basename(c.get("uri") or c.get("url"))] = (c.get("boundingVolume") or t["boundingVolume"])["region"]
        for c in ch: walk(c)
    walk(json.load(open(tp))["root"])
    return out

def main():
    import math
    from common import BBOX_FETCH
    S, W, N, E = [math.radians(v) for v in BBOX_FETCH]
    sample = "--geoid" in sys.argv      # chunked build: one geoid offset for the whole city, from every 6th tile
    out = []; seen = set(); k = 0
    for did in sorted(os.listdir(os.path.join(CACHE, "plateau"))):
        ddir = os.path.join(CACHE, "plateau", did)
        if not os.path.isdir(ddir): continue
        reg = leaf_regions(ddir)
        for p in sorted(glob.glob(os.path.join(ddir, "*.b3dm"))):
            r = reg.get(os.path.basename(p))
            if r is not None and not sample and not (r[0] < E and r[2] > W and r[1] < N and r[3] > S): continue
            k += 1
            if sample and k % 6: continue
            c = parse_tile(p, out, seen)
            print(did, os.path.basename(p), c, flush=True)
    gp = os.path.join(CACHE, "geoid.json")
    g = np.median([b["geoid"] for b in out]) if out else 0.0
    if sample:
        json.dump(float(g), open(gp, "w")); print("geoid offset", g); return
    if os.path.exists(gp): g = json.load(open(gp))
    print("buildings", len(out), "tris", sum(len(b["F"]) for b in out), "geoid offset", g)
    for b in out:
        b["P"][:, 1] -= np.float32(g)        # now orthometric elevation (T.P.)
    import collections
    print(collections.Counter(b["lod"] for b in out))
    print("tris by lod", {l: sum(len(b["F"]) for b in out if b["lod"] == l) for l in (1, 2, 3)})
    if out: print("ground elev percentiles", np.percentile([b["P"][:, 1].min() for b in out], [1, 25, 50, 75, 99]))
    print("named:", [(b["name"], round(float(b["P"][:,1].max()-b["P"][:,1].min()), 1)) for b in out if b["name"]][:60])
    pickle.dump(out, open(os.path.join(WORK, "plateau_bldgs.pkl"), "wb"), protocol=4)
if __name__ == "__main__":
    main()
