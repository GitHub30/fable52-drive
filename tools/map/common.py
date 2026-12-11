"""Shared helpers for the Umeda map pipeline (coordinates, UMSH writer, caches)."""
import math, os, struct, json
import numpy as np

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
OUT = os.environ.get("UMEDA_OUT") or os.path.join(ROOT, "web", "assets", "map")
CACHE = os.environ.get("UMEDA_CACHE", "/tmp/umeda")
os.makedirs(CACHE, exist_ok=True)
# intermediate pickles (buildings / city / ground / infra) of one region of a chunked build; raw downloads and the
# global roads.pkl stay in CACHE
WORK = os.environ.get("UMEDA_WORK", CACHE)
os.makedirs(WORK, exist_ok=True)
os.makedirs(OUT, exist_ok=True)

LAT0, LON0 = 34.702485, 135.495951
KX = 111320.0 * math.cos(math.radians(LAT0))
KZ = 110940.0
# playable bbox (south, west, north, east): the whole of Osaka-shi (Higashiyodogawa .. Hirano / Sumiyoshi, the bay
# islands .. Tsurumi). UMEDA_BBOX="s,w,n,e" overrides it (a region of a chunked build); UMEDA_SMALL=1 is the original
# 1.65 km Umeda box, handy for quick pipeline tests.
BBOX_CITY = (34.5780, 135.3950, 34.7580, 135.5920)
BBOX = (tuple(float(v) for v in os.environ["UMEDA_BBOX"].split(",")) if os.environ.get("UMEDA_BBOX")
        else (34.6950, 135.4870, 34.7100, 135.5050) if os.environ.get("UMEDA_SMALL") else BBOX_CITY)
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
# chunked build: UMEDA_CORE="tx0,tz0,tx1,tz1" (inclusive tile range) = the streaming tiles this region owns; geometry
# in the rest of its bbox (the margin) is only context and is not written
CORE = tuple(int(v) for v in os.environ["UMEDA_CORE"].split(",")) if os.environ.get("UMEDA_CORE") else None
def in_core(tx, tz):
    return CORE is None or (CORE[0] <= tx <= CORE[2] and CORE[1] <= tz <= CORE[3])
def in_core_xz(x, z):
    return in_core(math.floor(x / TILE), math.floor(z / TILE))

class index_lock:
    """exclusive lock on OUT/tiles/index.json (regions are built in parallel); yields the index, writes it back"""
    def __enter__(self):
        import fcntl
        tdir = os.path.join(OUT, "tiles"); os.makedirs(tdir, exist_ok=True)
        self.path = os.path.join(tdir, "index.json")
        self.lf = open(self.path + ".lock", "w"); fcntl.flock(self.lf, fcntl.LOCK_EX)
        self.index = json.load(open(self.path)) if os.path.exists(self.path) else {"size": TILE, "tiles": {}}
        return self.index
    def __exit__(self, *a):
        if a[0] is None:
            self.index["tiles"] = {k: v for k, v in self.index["tiles"].items() if v}
            tmp = self.path + ".tmp"; json.dump(self.index, open(tmp, "w"), separators=(",", ":")); os.replace(tmp, self.path)
        self.lf.close()


VT = np.dtype([("p", "<f4", 3), ("n", "<f4", 3), ("t", "<f4", 2), ("c", "u1", 4)])

def oct_enc(n):
    n = n / np.maximum(np.abs(n).sum(1, keepdims=True), 1e-9)
    x, y, z = n[:, 0].copy(), n[:, 1].copy(), n[:, 2]
    neg = z < 0
    ox = np.where(neg, (1 - np.abs(y)) * np.sign(x + (x == 0)), x)
    oy = np.where(neg, (1 - np.abs(x)) * np.sign(y + (y == 0)), y)
    return np.clip(np.round(np.stack([ox, oy], 1) * 127), -127, 127).astype(np.int8)
def shuffle(a):
    b = np.ascontiguousarray(a).view(np.uint8).reshape(-1, a.dtype.itemsize)
    return b.T.tobytes()
def quantize(raw, shuf=True):
    """UMSH bytes -> UMSQ: the streaming-tile form of a mesh (decoded back to UMSH by the engine).
    header 6 u32 ('UMSQ', 1, flags, nv, ni, ns) + 10 f64 (origin, step for x, y, z, u, v: value = origin + q * step;
    the position grid is global -- 1/64 m in x/z, 1/128 m in y, doubled while a range needs it -- so that shared
    edges of neighbouring tiles stay bit-identical) + ns submeshes (36 bytes, boxes of the decoded positions), then
    byte-planed (all low bytes, then all high bytes) u16 arrays x, y, z, u, v; oct-encoded normals (2 x i8); colours
    (4 x u8); zigzag deltas of the indices as byte-planed u32."""
    magic, ver, flags, nv, ni, ns = struct.unpack("<6I", raw[:24])
    subs = [struct.unpack("<3I6f", raw[24 + 36 * k:60 + 36 * k]) for k in range(ns)]
    o = 24 + 36 * ns
    V = np.frombuffer(raw, VT, nv, o); I = np.frombuffer(raw, "<u4", ni, o + 36 * nv)
    P = V["p"].astype(np.float64)
    def grid(a, base_step):
        lo, hi = a.min(), a.max(); s = base_step
        while (hi - lo) / s > 65000: s *= 2
        O = math.floor(lo / s) * s
        return O, s, np.round((a - O) / s).astype(np.uint16)
    hdr = []; arrs = []
    for ax, bs in ((0, 1 / 64), (1, 1 / 128), (2, 1 / 64)):
        O, s, q = grid(P[:, ax], bs); hdr += [O, s]; arrs.append(q)
    T = V["t"].astype(np.float64)
    for ax in (0, 1):
        O, s, q = grid(T[:, ax], 1 / 1024); hdr += [O, s]; arrs.append(q)
    N = oct_enc(V["n"].astype(np.float64))
    d = np.diff(I.astype(np.int64), prepend=0)
    zz = ((d << 1) ^ (d >> 63)).astype(np.uint32)
    # decoded positions -> tight submesh boxes
    Pd = np.stack([hdr[0] + arrs[0] * hdr[1], hdr[2] + arrs[1] * hdr[3], hdr[4] + arrs[2] * hdr[5]], 1)
    out = [struct.pack("<6I", 0x51534D55, 1, flags, nv, ni, ns), struct.pack("<10d", *hdr)]
    for (s0, c, m, *bb) in subs:
        u = Pd[I[s0:s0 + c]]
        out.append(struct.pack("<3I6f", s0, c, m, *u.min(0), *u.max(0)))
    body = arrs
    for a in body: out.append(shuffle(a) if shuf else a.tobytes())
    out.append(N.tobytes()); out.append(V["c"].tobytes())
    out.append(shuffle(zz) if shuf else zz.tobytes())
    return b"".join(out)


def unshuffle(b, n, dtype):
    size = np.dtype(dtype).itemsize
    return np.frombuffer(b, np.uint8, n * size).reshape(size, n).T.copy().view(dtype).reshape(-1)

def dequantize(q):
    """UMSQ -> UMSH bytes (the engine's decoder does the same in JS)."""
    magic, ver, flags, nv, ni, ns = struct.unpack("<6I", q[:24])
    assert magic == 0x51534D55, "not UMSQ"
    h = struct.unpack("<10d", q[24:104]); o = 104
    subs = q[o:o + 36 * ns]; o += 36 * ns
    cols = []
    for k in range(5):
        a = unshuffle(q[o:o + 2 * nv], nv, "<u2").astype(np.float64); o += 2 * nv
        cols.append(h[2 * k] + a * h[2 * k + 1])
    N = np.frombuffer(q, np.int8, 2 * nv, o).reshape(-1, 2).astype(np.float64) / 127.0; o += 2 * nv
    C = np.frombuffer(q, np.uint8, 4 * nv, o).reshape(-1, 4); o += 4 * nv
    zz = unshuffle(q[o:o + 4 * ni], ni, "<u4").astype(np.int64)
    I = np.cumsum((zz >> 1) ^ -(zz & 1)).astype("<u4")
    x, y = N[:, 0], N[:, 1]; z = 1 - np.abs(x) - np.abs(y); t = np.clip(-z, 0, None)
    x = x - np.where(x >= 0, t, -t); y = y - np.where(y >= 0, t, -t)
    n = np.stack([x, y, z], 1); n /= np.linalg.norm(n, axis=1, keepdims=True)
    V = np.zeros(nv, dtype=[("p", "<f4", 3), ("n", "<f4", 3), ("t", "<f4", 2), ("c", "u1", 4)])
    V["p"] = np.stack(cols[:3], 1); V["n"] = n; V["t"] = np.stack(cols[3:], 1); V["c"] = C
    return struct.pack("<6I", 0x48534D55, 1, flags, nv, ni, ns) + subs + V.tobytes() + I.tobytes()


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
        k = int(round(TILE / self.chunk))
        groups = {}
        for (mat, key) in self.buckets:
            t = (key[0] // k, key[1] // k)
            if in_core(*t): groups.setdefault(t, []).append((mat, key))
        if CORE is None:
            for f in os.listdir(tdir):
                if f.startswith(name + "_") and (f.endswith(".umsh.gz") or f.endswith(".umsq.gz")):
                    os.remove(os.path.join(tdir, f))
        tris = 0; sizes = {}
        for (tx, tz), keys in sorted(groups.items()):
            path = os.path.join(tdir, f"{name}_{tx}_{tz}.{os.getpid()}.umsh")
            n = self._write(name, keys, path, anchors, weld, extra, quiet=True)
            raw = open(path, "rb").read(); os.remove(path)
            if n == 0: continue
            qpath = os.path.join(tdir, f"{name}_{tx}_{tz}.umsq.gz")
            with gzip.open(qpath + ".tmp", "wb", compresslevel=9) as f:
                f.write(quantize(raw))
            os.replace(qpath + ".tmp", qpath)
            sizes[f"{tx},{tz}"] = os.path.getsize(qpath)
            tris += n
        with index_lock() as index:
            index["format"] = "umsq"
            for key, t in index["tiles"].items():
                tx, tz = map(int, key.split(","))
                if in_core(tx, tz): t.pop(name, None)
            for key, sz in sizes.items(): index["tiles"].setdefault(key, {})[name] = sz
        if CORE is not None:     # stale tiles of this region (the mesh no longer has anything there)
            for f in os.listdir(tdir):
                if f.startswith(name + "_") and f.endswith(".umsq.gz"):
                    p = f[len(name) + 1:-8].split("_")
                    if len(p) == 2 and in_core(int(p[0]), int(p[1])) and f"{p[0]},{p[1]}" not in sizes:
                        os.remove(os.path.join(tdir, f))
        print(f"wrote {name}: {len(sizes)} tiles, {tris} tris, {sum(sizes.values())/1e6:.2f} MB gzip")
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
        sp = os.path.join(OUT, name + ".json"); tmp = sp + ".%d.tmp" % os.getpid()
        json.dump(side, open(tmp, "w"), ensure_ascii=False, indent=1); os.replace(tmp, sp)
        if not quiet: print(f"wrote {name}.umsh: {len(V)} verts, {len(I)//3} tris, {len(subs)} submeshes, {os.path.getsize(path)/1e6:.2f} MB")
        return len(I) // 3


def load_roads(pad=120.0):
    """roads.pkl (always the whole network); in a region of a chunked build the surface / elevated unions are clipped
    to the region (+pad) and R["near"][k] says whether edge k comes near it"""
    import pickle
    R = pickle.load(open(os.path.join(CACHE, "roads.pkl"), "rb"))
    x0, z0, x1, z1 = MINX - pad, MINZ - pad, MAXX + pad, MAXZ + pad
    if os.environ.get("UMEDA_BBOX"):
        import shapely
        R["surface"] = shapely.clip_by_rect(R["surface"], x0, z0, x1, z1)
        R["elevated"] = [w for w in R["elevated"] if any(x0 < x < x1 and z0 < z < z1 for x, z in w["pts"])]
    R["near"] = []
    for e in R["edges"]:
        xs = [p[0] for p in e["pts"]]; zs = [p[1] for p in e["pts"]]
        R["near"].append(bool(xs) and max(xs) > x0 and min(xs) < x1 and max(zs) > z0 and min(zs) < z1)
    return R
