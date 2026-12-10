#!/usr/bin/env python3
"""Check terrain flatness with GSI (国土地理院) elevation PNG tiles (dem5a_png, fallback dem_png), zoom 15."""
import io, math, os, urllib.request, json
import numpy as np
from PIL import Image
from common import CACHE, BBOX

def tile(lat, lon, z):
    n = 2 ** z
    return int((lon + 180) / 360 * n), int((1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * n)

def main():
    z = 15; vals = []; used = {}
    x0, y1 = tile(BBOX[0], BBOX[1], z); x1, y0 = tile(BBOX[2], BBOX[3], z)
    for x in range(x0, x1 + 1):
        for y in range(y0, y1 + 1):
            for layer in ("dem5a_png", "dem5b_png", "dem_png"):
                zz, xx, yy = (z, x, y) if layer != "dem_png" else (14, x // 2, y // 2)
                p = os.path.join(CACHE, f"{layer}_{zz}_{xx}_{yy}.png")
                try:
                    if not os.path.exists(p):
                        url = f"https://cyberjapandata.gsi.go.jp/xyz/{layer}/{zz}/{xx}/{yy}.png"
                        req = urllib.request.Request(url, headers={"User-Agent": "umeda-map-pipeline/1.0"})
                        open(p, "wb").write(urllib.request.urlopen(req, timeout=30).read())
                    a = np.asarray(Image.open(p).convert("RGB"), np.int64)
                except Exception as ex:
                    continue
                v = a[..., 0] * 65536 + a[..., 1] * 256 + a[..., 2]
                h = np.where(v < 2 ** 23, v, v - 2 ** 24) * 0.01
                h = h[v != 2 ** 23]
                if len(h):
                    vals.append(h.ravel()); used[layer] = used.get(layer, 0) + 1; break
    h = np.concatenate(vals)
    res = dict(tiles=used, min=float(h.min()), max=float(h.max()), mean=float(h.mean()),
               p1=float(np.percentile(h, 1)), p50=float(np.percentile(h, 50)), p99=float(np.percentile(h, 99)))
    print(res); json.dump(res, open(os.path.join(CACHE, "dem_stats.json"), "w"))
if __name__ == "__main__":
    main()
