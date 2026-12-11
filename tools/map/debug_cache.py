#!/usr/bin/env python3
"""Quick top-down debug render of cached intermediate data (roads + footprints)."""
import os, pickle, sys
from PIL import Image, ImageDraw
from common import CACHE, WORK, in_core, in_core_xz, CORE, BOUNDS
from osmlib import polys
S = 2400
def main(out="/tmp/umeda/debug_cache.png", crop=None):
    b = pickle.load(open(os.path.join(WORK, "buildings.pkl"), "rb")); r = pickle.load(open(os.path.join(CACHE, "roads.pkl"), "rb"))
    x0, z0, x1, z1 = crop or (BOUNDS["minX"], BOUNDS["minZ"], BOUNDS["maxX"], BOUNDS["maxZ"])
    k = S / max(x1 - x0, z1 - z0)
    T = lambda p: ((p[0] - x0) * k, (p[1] - z0) * k)
    im = Image.new("RGB", (S, S), (235, 235, 230)); d = ImageDraw.Draw(im)
    for p in polys(r["surface"]):
        d.polygon([T(c) for c in p.exterior.coords], fill=(120, 120, 125))
        for h in p.interiors: d.polygon([T(c) for c in h.coords], fill=(235, 235, 230))
    for bl in b["plateau"]:
        h = bl["h"]; col = (min(255, int(60 + h * 1.1)), max(40, int(170 - h * 0.8)), 90 if bl["lod"] == 2 else 200)
        for p in polys(bl["full"]): d.polygon([T(c) for c in p.exterior.coords], fill=col, outline=(30, 30, 30))
    for f in b["osmfill"]:
        for p in polys(f["geom"]): d.polygon([T(c) for c in p.exterior.coords], fill=(250, 220, 60), outline=(30, 30, 30))
    for e in r["edges"]:
        col = [(255, 0, 0), (255, 128, 0), (255, 220, 0), (255, 255, 255)][e["klass"]]
        d.line([T(p) for p in e["pts"]], fill=col, width=3 if e["klass"] < 3 else 1)
    for n in r["nodes"]:
        x, y = T((n["x"], n["z"])); c = (0, 255, 0) if n["flags"] else (0, 0, 0)
        d.ellipse([x - 3, y - 3, x + 3, y + 3], fill=c)
    for e in r["elevated"]:
        d.line([T(p) for p in e["pts"]], fill=(0, 120, 255) if e["kind"] == "road" else (0, 200, 200), width=2)
    im.save(out); print(out)
if __name__ == "__main__":
    a = sys.argv[1:]
    main(*( [a[0], tuple(float(v) for v in a[1:5])] if len(a) >= 5 else a))
