#!/usr/bin/env python3
"""Software preview of UMSH files (orthographic oblique view, painter's algorithm) for visual sanity checks.
usage: preview.py out.png cx cz radius azimuthDeg elevationDeg mesh [mesh...]"""
import sys, os, json, struct, math
import numpy as np
from PIL import Image, ImageDraw
from common import OUT

def load(name):
    d = open(os.path.join(OUT, name + ".umsh"), "rb").read()
    magic, ver, flags, nv, ni, ns = struct.unpack("<6I", d[:24])
    subs = [struct.unpack("<3I6f", d[24 + 36 * k:60 + 36 * k]) for k in range(ns)]
    o = 24 + 36 * ns
    V = np.frombuffer(d, dtype=[("p", "<f4", 3), ("n", "<f4", 3), ("t", "<f4", 2), ("c", "u1", 4)], count=nv, offset=o)
    I = np.frombuffer(d, "<u4", ni, o + 36 * nv)
    mats = json.load(open(os.path.join(OUT, name + ".json")))["materials"]
    return V, I, subs, mats

TEXCOL = {"map_asphalt": (0.22, 0.22, 0.24), "map_sidewalk": (0.6, 0.58, 0.55), "map_concrete": (0.55, 0.55, 0.55), "map_grass": (0.3, 0.5, 0.2),
          "map_water": (0.2, 0.4, 0.6), "map_roof": (0.5, 0.5, 0.52), "map_facade_glass": (0.45, 0.6, 0.75), "map_facade_office": (0.7, 0.68, 0.62),
          "map_facade_retail": (0.85, 0.82, 0.78), "map_facade_brick": (0.65, 0.45, 0.35), "map_facade_apartment": (0.8, 0.78, 0.7)}

def main():
    out, cx, cz, rad, az, el = sys.argv[1], *map(float, sys.argv[2:7])
    S = 1800
    az, el = math.radians(az), math.radians(el)
    # camera looks from direction (sin az, ., cos az)... build basis
    fwd = np.array([-math.sin(az) * math.cos(el), -math.sin(el), -math.cos(az) * math.cos(el)])    # view direction
    right = np.cross(fwd, [0, 1, 0]); right /= np.linalg.norm(right); up = np.cross(right, fwd)
    light = np.array([0.4, 0.8, 0.45]); light /= np.linalg.norm(light)
    polys = []
    for name in sys.argv[7:]:
        V, I, subs, mats = load(name)
        for (s, cnt, mi, *bb) in subs:
            if name != 'ferris' and (bb[3] < cx - rad * 1.5 or bb[0] > cx + rad * 1.5 or bb[5] < cz - rad * 1.5 or bb[2] > cz + rad * 1.5): continue
            m = mats[mi]; base = np.array(m["color"][:3]) * np.array(TEXCOL.get(m["texture"], (1, 1, 1)))
            tri = I[s:s + cnt].reshape(-1, 3)
            P = V["p"][tri].astype(np.float64)
            if name == "ferris":
                import landmarks; P = P + np.array([landmarks.FERRIS["x"], landmarks.FERRIS["y"], landmarks.FERRIS["z"]])
            C = V["c"][tri][:, :, :3].mean(1) / 255.0
            n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0]); ln = np.linalg.norm(n, axis=1); n /= np.maximum(ln, 1e-9)[:, None]
            facing = (n @ fwd) < 0
            cen = P.mean(1)
            keep = facing & (np.abs(cen[:, 0] - cx) < rad * 1.3) & (np.abs(cen[:, 2] - cz) < rad * 1.3)
            P, C, n, cen = P[keep], C[keep], n[keep], cen[keep]
            sh = 0.35 + 0.65 * np.clip(n @ light, 0, 1)
            col = np.clip(base[None] * C * sh[:, None], 0, 1) ** (1 / 2.2)
            rel = P - np.array([cx, 0, cz])
            sx = rel @ right; sy = rel @ up; depth = (cen - np.array([cx, 0, cz])) @ fwd + (1e6 if name == 'ground' else 0)
            polys.append((sx, sy, depth, col))
    sx = np.concatenate([p[0] for p in polys]); sy = np.concatenate([p[1] for p in polys])
    dp = np.concatenate([p[2] for p in polys]); col = np.concatenate([p[3] for p in polys])
    k = S / (2 * rad)
    X = (sx * k + S / 2); Y = (S / 2 - sy * k)
    im = Image.new("RGB", (S, S), (150, 180, 210)); d = ImageDraw.Draw(im)
    for i in np.argsort(-dp):
        d.polygon([(X[i, 0], Y[i, 0]), (X[i, 1], Y[i, 1]), (X[i, 2], Y[i, 2])], fill=tuple(int(v * 255) for v in col[i]))
    im.save(out); print(out, len(dp), "tris")
if __name__ == "__main__":
    main()
