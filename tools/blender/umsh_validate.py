#!/usr/bin/env python3
"""Standalone UMSH validator (plain Python + numpy, no Blender).

    python3 umsh_validate.py file.umsh [more.umsh ...]

Checks: header/magic/version, exact file size, submesh ranges, index bounds, NaN/Inf, unit
normals, per-submesh AABB tightness, winding sanity (stored vertex normal vs geometric face
normal agreement), skin weights summing to 255, sidecar JSON consistency.  Prints stats.
Exit code 1 when any file has errors.
"""
import json
import os
import struct
import sys

import numpy as np

MAGIC = 0x48534D55


def validate(path, quiet=False):
    errs, warns = [], []
    data = open(path, "rb").read()
    if len(data) < 24:
        return ["file too small"], [], {}
    magic, version, flags, vc, ic, sc = struct.unpack_from("<6I", data, 0)
    if magic != MAGIC:
        errs.append("bad magic 0x%08x" % magic)
        return errs, warns, {}
    if version != 1:
        errs.append("bad version %d" % version)
    skinned = bool(flags & 1)
    expect = 24 + sc * 36 + vc * 36 + (vc * 8 if skinned else 0) + ic * 4
    if expect != len(data):
        errs.append("size mismatch: expected %d bytes, file has %d" % (expect, len(data)))
        return errs, warns, {}
    if ic % 3:
        errs.append("indexCount not a multiple of 3")
    off = 24
    subs = []
    for i in range(sc):
        s = struct.unpack_from("<3I6f", data, off)
        off += 36
        subs.append(s)
    vdt = np.dtype([("p", "<f4", 3), ("n", "<f4", 3), ("uv", "<f4", 2), ("c", "u1", 4)])
    V = np.frombuffer(data, dtype=vdt, count=vc, offset=off)
    off += vc * 36
    JW = None
    if skinned:
        JW = np.frombuffer(data, dtype=np.uint8, count=vc * 8, offset=off).reshape(vc, 8)
        off += vc * 8
    I = np.frombuffer(data, dtype="<u4", count=ic, offset=off)

    for nm in ("p", "n", "uv"):
        if not np.isfinite(V[nm]).all():
            errs.append("NaN/Inf in vertex %s" % nm)
    if ic and I.max() >= vc:
        errs.append("index out of range (max %d, vertexCount %d)" % (I.max(), vc))
        return errs, warns, {}
    nl = np.linalg.norm(V["n"].astype(np.float64), axis=1)
    bad_n = int(((nl < 0.98) | (nl > 1.02)).sum())
    if bad_n:
        (errs if bad_n > vc * 0.01 else warns).append("%d non-unit normals" % bad_n)

    side = None
    jpath = os.path.splitext(path)[0] + ".json"
    if os.path.exists(jpath):
        try:
            side = json.load(open(jpath))
        except Exception as e:
            errs.append("sidecar JSON unreadable: %s" % e)
    else:
        warns.append("no sidecar JSON")
    nmat = len(side["materials"]) if side else None

    covered = np.zeros(ic, dtype=bool)
    sub_stats = []
    tot_agree = tot_tris = tot_degen = 0
    P = V["p"].astype(np.float64)
    N = V["n"].astype(np.float64)
    for si, (start, count, mat, a0, a1, a2, b0, b1, b2) in enumerate(subs):
        if start % 3 or count % 3 or start + count > ic:
            errs.append("submesh %d: bad range %d+%d" % (si, start, count))
            continue
        if covered[start:start + count].any():
            errs.append("submesh %d overlaps another" % si)
        covered[start:start + count] = True
        if nmat is not None and mat >= nmat:
            errs.append("submesh %d: materialIndex %d >= %d materials in JSON" % (si, mat, nmat))
        idx = I[start:start + count]
        if count == 0:
            warns.append("submesh %d empty" % si)
            continue
        pp = P[idx]
        mn, mx = pp.min(axis=0), pp.max(axis=0)
        amn, amx = np.array([a0, a1, a2]), np.array([b0, b1, b2])
        if (mn < amn - 1e-4).any() or (mx > amx + 1e-4).any():
            errs.append("submesh %d: AABB does not contain its vertices" % si)
        elif (np.abs(mn - amn) > 1e-3).any() or (np.abs(mx - amx) > 1e-3).any():
            warns.append("submesh %d: AABB not tight" % si)
        t = idx.reshape(-1, 3)
        a, b, c = P[t[:, 0]], P[t[:, 1]], P[t[:, 2]]
        fn = np.cross(b - a, c - a)
        area = np.linalg.norm(fn, axis=1)
        ok = area > 1e-12
        degen = int((~ok).sum())
        vn = N[t[:, 0]] + N[t[:, 1]] + N[t[:, 2]]
        dots = (fn[ok] * vn[ok]).sum(axis=1)
        agree = int((dots > 0).sum())
        ntri = int(ok.sum())
        tot_agree += agree
        tot_tris += ntri
        tot_degen += degen
        frac = agree / ntri if ntri else 1.0
        name = side["materials"][mat]["name"] if side and mat < len(side["materials"]) else str(mat)
        kind = side["materials"][mat].get("kind", "?") if side and mat < len(side["materials"]) else "?"
        sub_stats.append((name, kind, count // 3, frac, mn, mx))
        if frac < 0.97:
            (errs if frac < 0.80 else warns).append(
                "submesh %d (%s): only %.1f%% of triangles wind consistently with their normals"
                % (si, name, frac * 100))
    if not covered.all():
        warns.append("%d indices not covered by any submesh" % int((~covered).sum()))
    if tot_degen:
        warns.append("%d degenerate (zero-area) triangles" % tot_degen)
    if skinned:
        s = JW[:, 4:].astype(np.int32).sum(axis=1)
        nb = int((s != 255).sum())
        if nb:
            errs.append("%d vertices have skin weights not summing to 255" % nb)
        if side and "joints" in side:
            nj = len(side["joints"])
            used = JW[:, :4][JW[:, 4:] > 0]
            if len(used) and used.max() >= nj:
                errs.append("joint index %d >= joint count %d" % (used.max(), nj))
            for i, j in enumerate(side["joints"]):
                if j["parent"] >= i:
                    errs.append("joint %d parent does not precede it" % i)
        else:
            errs.append("skinned mesh without joints in sidecar")
    if side:
        for m in side["materials"]:
            for k in ("name", "kind", "color", "roughness", "metallic", "emissive"):
                if k not in m:
                    errs.append("material %s lacks %s" % (m.get("name"), k))
            if m.get("kind") not in ("opaque", "glass", "window", "emissive", "skin", "hair", "cutout", "paint"):
                errs.append("material %s: unknown kind %s" % (m.get("name"), m.get("kind")))
            t = m.get("texture")
            if t:
                tp = os.path.join(os.path.dirname(os.path.abspath(path)), "..", "tex", t + ".webp")
                if not os.path.exists(tp):
                    warns.append("material %s: texture %s.webp not found in ../tex" % (m["name"], t))

    stats = {"vertices": vc, "triangles": ic // 3, "submeshes": sc, "skinned": skinned,
             "bytes": len(data), "min": P.min(axis=0).tolist() if vc else None,
             "max": P.max(axis=0).tolist() if vc else None,
             "winding_agree": tot_agree / tot_tris if tot_tris else 1.0}
    if not quiet:
        print("== %s" % path)
        print("   %d verts, %d tris, %d submeshes, %s, %.1f kB" % (
            vc, ic // 3, sc, "skinned" if skinned else "static", len(data) / 1024))
        if vc:
            print("   bbox min %s max %s" % (np.round(P.min(axis=0), 3).tolist(), np.round(P.max(axis=0), 3).tolist()))
            print("   vertex colour min %s mean %s" % (V["c"].min(axis=0).tolist(), np.round(V["c"].mean(axis=0), 1).tolist()))
            print("   uv range u[%.2f, %.2f] v[%.2f, %.2f]" % (V["uv"][:, 0].min(), V["uv"][:, 0].max(), V["uv"][:, 1].min(), V["uv"][:, 1].max()))
        print("   winding/normal agreement %.2f%%" % (stats["winding_agree"] * 100))
        for name, kind, nt, frac, mn, mx in sub_stats:
            print("   - %-18s %-8s %7d tris  agree %5.1f%%  [%s .. %s]" % (
                name, kind, nt, frac * 100, " ".join("%.2f" % x for x in mn), " ".join("%.2f" % x for x in mx)))
        if side and side.get("anchors"):
            print("   anchors: %s" % ", ".join(sorted(side["anchors"].keys())))
        for w in warns:
            print("   WARN  " + w)
        for e in errs:
            print("   ERROR " + e)
        print("   RESULT: %s" % ("FAIL" if errs else "OK"))
    return errs, warns, stats


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    bad = 0
    for p in sys.argv[1:]:
        errs, _, _ = validate(p)
        bad += bool(errs)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
