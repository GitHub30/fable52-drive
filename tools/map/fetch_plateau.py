#!/usr/bin/env python3
"""Download the PLATEAU (Osaka-shi 27100, 2025 edition) building 3D Tiles leaf tiles that intersect the bbox.

Uses the PLATEAU VIEW data-catalog API to locate the tilesets, then walks tileset.json and downloads only
the leaf .b3dm tiles overlapping the playable bbox (~90 MB for Kita-ku LOD2 no-texture).  Cached in
/tmp/umeda/plateau/<dataset id>/.
"""
import json, math, os, sys, urllib.request
from common import CACHE, BBOX_FETCH

CATALOG = "https://api.plateauview.mlit.go.jp/datacatalog/plateau-datasets"
# the 24 wards of Osaka-shi (27102 .. 27128): untextured LOD2 (with LOD1 fallback inside) where PLATEAU has it, else LOD1
WARDS = [102, 103, 104, 106, 107, 108, 109, 111, 113, 114, 115, 116, 117, 118, 119, 120, 121, 122, 123, 124, 125, 126, 127, 128]
UA = {"User-Agent": "umeda-map-pipeline/1.0"}

def get(url, path, timeout=300):
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read()
    open(path + ".part", "wb").write(data); os.replace(path + ".part", path)

def main():
    pdir = os.path.join(CACHE, "plateau"); os.makedirs(pdir, exist_ok=True)
    cat = os.path.join(pdir, "cat.json")
    get(CATALOG, cat)
    ds = json.load(open(cat))
    ds = ds["datasets"] if isinstance(ds, dict) else ds
    byid = {d["id"]: d for d in ds}
    S, W, N, E = [math.radians(v) for v in BBOX_FETCH]
    datasets = [f"27{w}_bldg_lod2_no_texture" if f"27{w}_bldg_lod2_no_texture" in byid else f"27{w}_bldg_lod1" for w in WARDS]
    for did in datasets:
        d = byid[did]; base = d["url"].rsplit("/", 1)[0]
        ddir = os.path.join(pdir, did); os.makedirs(ddir, exist_ok=True)
        get(d["url"], os.path.join(ddir, "tileset.json"))
        ts = json.load(open(os.path.join(ddir, "tileset.json")))
        leaves = []
        def walk(t):
            ch = t.get("children") or []
            if not ch and t.get("content"):
                c = t["content"]; r = (c.get("boundingVolume") or t["boundingVolume"])["region"]
                if r[0] < E and r[2] > W and r[1] < N and r[3] > S:
                    leaves.append(c.get("uri") or c.get("url"))
            for c in ch: walk(c)
        walk(ts["root"])
        tot = 0
        for u in leaves:
            p = os.path.join(ddir, os.path.basename(u))
            get(base + "/" + u, p); tot += os.path.getsize(p)
        json.dump(leaves, open(os.path.join(ddir, "leaves.json"), "w"))
        print(did, len(leaves), "leaf tiles", round(tot / 1e6, 1), "MB")
if __name__ == "__main__":
    main()
