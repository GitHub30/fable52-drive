"""Shared helpers for the Umeda map pipeline (coordinates, UMSH writer, caches)."""
import math, os, struct, json
import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = os.path.join(ROOT, "web", "assets", "map")
CACHE = os.environ.get("UMEDA_CACHE", "/tmp/umeda")
os.makedirs(CACHE, exist_ok=True)
os.makedirs(OUT, exist_ok=True)

LAT0, LON0 = 34.702485, 135.495951
KX = 111320.0 * math.cos(math.radians(LAT0))
KZ = 110940.0
# playable bbox (south, west, north, east): Shin-Osaka (N) .. Tennoji / Abeno (S), Fukushima / Nishi (W) .. Osaka Castle (E)
# (UMEDA_SMALL=1: the original 1.65 km Umeda box, handy for quick pipeline tests)
BBOX = (34.6950, 135.4870, 34.7100, 135.5050) if os.environ.get("UMEDA_SMALL") else (34.6420, 135.4800, 34.7380, 135.5360)
# streaming tiles (metres, a multiple of MeshBuilder's 200 m chunk): meshes are written per tile under OUT/tiles/
TILE = 800.0
M = 0.0020  # fetch margin (deg) so that geometry is complete at the edges
BBOX_FETCH = (BBOX[0] - M, BBOX[1] - M, BBOX[2] + M, BBOX[3] + M)

def ll2xz(lat, lon):
    return ((lon - LON0) * KX, -(lat - LAT0) * KZ)

def xz2ll(x, z):
    return (LAT0 - z / KZ, LON0 + x / KX)

MINX, MAXZ = ll2xz(BBOX[0], BBOX[1])
MAXX, MINZ = ll2xz(BBOX[2], BBOX[3])
BOUNDS = dict(minX=MINX, maxX=MAXX, minZ=MINZ, maxZ=MAXZ)


class MeshBuilder:
    """Accumulates triangles in buckets keyed by (material, chunk) and writes UMSH + sidecar."""
    def __init__(self, chunk=200.0):
        self.chunk = chunk
        self.buckets = {}   # key -> dict(v=[arrays], i=[arrays], n=count)
        self.materials = []
        self.matindex = {}

    def material(self, name, kind="opaque", color=(1, 1, 1, 1), texture=None, roughness=0.8, metallic=0.0,
                 emissive=(0, 0, 0)):
        if name in self.matindex:
            return self.matindex[name]
        self.matindex[name] = len(self.materials)
        self.materials.append(dict(name=name, kind=kind, color=list(color), texture=texture,
                                   roughness=roughness, metallic=metallic, emissive=list(emissive)))
        return self.matindex[name]

    def add(self, mat, pos, nrm, uv, rgba, idx, key=None):
        """pos (n,3) nrm (n,3) uv (n,2) rgba (n,4 uint8) idx (m,) ; key = chunk key or None => from centroid"""
        pos = np.asarray(pos, np.float32).reshape(-1, 3)
        n = len(pos)
        if n == 0 or len(idx) == 0:
            return
        nrm = np.asarray(nrm, np.float32).reshape(-1, 3)
        if len(nrm) == 1 and n > 1:
            nrm = np.repeat(nrm, n, 0)
        uv = np.asarray(uv, np.float32).reshape(-1, 2)
        rgba = np.asarray(rgba, np.uint8).reshape(-1, 4)
        if len(rgba) == 1 and n > 1:
            rgba = np.repeat(rgba, n, 0)
        idx = np.asarray(idx, np.uint32).reshape(-1)
        if key is None:
            c = pos.mean(0)
            key = (int(math.floor(c[0] / self.chunk)), int(math.floor(c[2] / self.chunk)))
        b = self.buckets.setdefault((mat, key), dict(p=[], n=[], t=[], c=[], i=[], count=0))
        b["p"].append(pos); b["n"].append(nrm); b["t"].append(uv); b["c"].append(rgba)
        b["i"].append(idx + b["count"]); b["count"] += n

    def tri_count(self):
        return sum(sum(len(i) for i in b["i"]) for b in self.buckets.values()) // 3

    def write(self, name, anchors=None, weld=True, extra=None, tiled=False):
        """One UMSH (+ sidecar) per mesh; tiled=True: one gzip UMSH per TILE x TILE m streaming tile under OUT/tiles/
        (all tiles of a mesh share the sidecar <name>.json, materials keep their global index), recorded in
        OUT/tiles/index.json as {"size": TILE, "tiles": {"tx,tz": {name: bytes}}}."""
        if not tiled:
            return self._write(name, list(self.buckets.keys()), os.path.join(OUT, name + ".umsh"), anchors, weld, extra)
        import gzip
        tdir = os.path.join(OUT, "tiles"); os.makedirs(tdir, exist_ok=True)
        for f in os.listdir(tdir):
            if f.startswith(name + "_") and f.endswith(".umsh.gz"):
                os.remove(os.path.join(tdir, f))
        k = int(round(TILE / self.chunk))
        groups = {}
        for (mat, key) in self.buckets:
            groups.setdefault((key[0] // k, key[1] // k), []).append((mat, key))
        ipath = os.path.join(tdir, "index.json")
        index = json.load(open(ipath)) if os.path.exists(ipath) else {"size": TILE, "tiles": {}}
        for t in index["tiles"].values():
            t.pop(name, None)
        tris = 0
        for (tx, tz), keys in sorted(groups.items()):
            path = os.path.join(tdir, f"{name}_{tx}_{tz}.umsh")
            n = self._write(name, keys, path, anchors, weld, extra, quiet=True)
            if n == 0:
                os.remove(path); continue
            raw = open(path, "rb").read(); os.remove(path)
            with gzip.open(path + ".gz", "wb", compresslevel=9) as f:
                f.write(raw)
            index["tiles"].setdefault(f"{tx},{tz}", {})[name] = os.path.getsize(path + ".gz")
            tris += n
        index["tiles"] = {k_: v for k_, v in index["tiles"].items() if v}
        json.dump(index, open(ipath, "w"), separators=(",", ":"))
        tot = sum(t.get(name, 0) for t in index["tiles"].values())
        print(f"wrote {name}: {len(groups)} tiles, {tris} tris, {tot/1e6:.2f} MB gzip")
        return tris

    def _write(self, name, keys, path, anchors=None, weld=True, extra=None, quiet=False):
        vparts, iparts, subs = [], [], []
        vbase = 0; ibase = 0
        for (mat, key) in sorted(keys, key=lambda k: (k[0], str(k[1]))):
            b = self.buckets[(mat, key)]
            p = np.concatenate(b["p"]); n = np.concatenate(b["n"]); t = np.concatenate(b["t"])
            c = np.concatenate(b["c"]); i = np.concatenate(b["i"])
            v = np.zeros(len(p), dtype=[("p", "<f4", 3), ("n", "<f4", 3), ("t", "<f4", 2), ("c", "u1", 4)])
            v["p"] = p; v["n"] = n; v["t"] = t; v["c"] = c
            if weld:
                # weld bit-identical (after rounding) vertices
                q = v.copy()
                q["p"] = np.round(q["p"], 3); q["n"] = np.round(q["n"], 2); q["t"] = np.round(q["t"], 4)
                raw = np.ascontiguousarray(q).view(np.dtype((np.void, q.dtype.itemsize)))
                _, first, inv = np.unique(raw, return_index=True, return_inverse=True)
                v = v[first]; i = inv.reshape(-1)[i].astype(np.uint32)
                # drop degenerate tris
                tri = i.reshape(-1, 3)
                ok = (tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 0] != tri[:, 2])
                i = tri[ok].reshape(-1)
                if len(i) == 0:
                    continue
            used = v["p"][np.unique(i)]
            subs.append((ibase, len(i), mat, used.min(0), used.max(0)))
            vparts.append(v); iparts.append(i + vbase)
            vbase += len(v); ibase += len(i)
        V = np.concatenate(vparts) if vparts else np.zeros(0, dtype=[("p", "<f4", 3), ("n", "<f4", 3), ("t", "<f4", 2), ("c", "u1", 4)])
        I = np.concatenate(iparts).astype("<u4") if iparts else np.zeros(0, "<u4")
        with open(path, "wb") as f:
            f.write(struct.pack("<6I", 0x48534D55, 1, 0, len(V), len(I), len(subs)))
            for (s, cnt, mat, mn, mx) in subs:
                f.write(struct.pack("<3I6f", s, cnt, mat, *[float(x) for x in mn], *[float(x) for x in mx]))
            f.write(V.tobytes()); f.write(I.tobytes())
        side = dict(materials=self.materials, joints=[], anchors=anchors or {})
        if extra:
            side.update(extra)
        json.dump(side, open(os.path.join(OUT, name + ".json"), "w"), ensure_ascii=False, indent=1)
        if not quiet: print(f"wrote {name}.umsh: {len(V)} verts, {len(I)//3} tris, {len(subs)} submeshes, {os.path.getsize(path)/1e6:.2f} MB")
        return len(I) // 3
