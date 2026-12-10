"""Shared procedural-modelling helpers for the CAR pipeline (run inside Blender 4.2).

All geometry builders work in CAR / contract space:  +X = car's left, +Y = up, +Z = forward,
metres.  `add_obj` converts to Blender space (car (x,y,z) -> blender (x,-z,y)), so that the
exporter's default axis="-Y" maps everything back unchanged.

Builders return (V, F):  V = float ndarray (N,3) in car space, F = list of index tuples
(tris/quads/ngons, counter-clockwise seen from outside).
"""
import math
import os
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tools", "blender"))
import umsh_export as ux  # noqa: E402

MODELS = os.path.join(REPO, "web", "assets", "models")
TEX = os.path.join(REPO, "web", "assets", "tex")
PREVIEW = "/tmp/car_preview"
os.makedirs(PREVIEW, exist_ok=True)
ux.TEX_DIRS[:] = [TEX]


def c2b(p):
    """car/contract space -> Blender space"""
    p = np.asarray(p, dtype=np.float64)
    return np.stack([p[..., 0], -p[..., 2], p[..., 1]], axis=-1)


def b2c(p):
    p = np.asarray(p, dtype=np.float64)
    return np.stack([p[..., 0], p[..., 2], -p[..., 1]], axis=-1)


# --------------------------------------------------------------------------------------
# scene
# --------------------------------------------------------------------------------------
def reset_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for blk in (bpy.data.meshes, bpy.data.materials, bpy.data.images):
        for b in list(blk):
            blk.remove(b)
    return bpy.context.scene


def mat(name, kind="opaque", color=(0.8, 0.8, 0.8, 1.0), rough=0.5, metal=0.0, emissive=(0, 0, 0),
        texture=None, double_sided=None):
    return ux.make_material(name, kind=kind, color=color, roughness=rough, metallic=metal,
                            emissive=emissive, texture=texture, double_sided=double_sided)


def srgb(r, g, b, a=1.0):
    """sRGB 0..255 (or hex int) -> linear RGBA"""
    def f(c):
        c = c / 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    return (f(r), f(g), f(b), a)


# --------------------------------------------------------------------------------------
# numpy geometry builders (car space)
# --------------------------------------------------------------------------------------
def rot(axis, deg):
    a = math.radians(deg)
    c, s = math.cos(a), math.sin(a)
    if axis == "x":
        return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
    if axis == "y":
        return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


def xf(V, R=None, t=None, s=None, pivot=None):
    """scale -> rotate (about pivot) -> translate"""
    V = np.array(V, dtype=np.float64)
    if pivot is not None:
        V = V - np.asarray(pivot)
    if s is not None:
        V = V * np.asarray(s)
    if R is not None:
        V = V @ np.asarray(R).T
    if pivot is not None:
        V = V + np.asarray(pivot)
    if t is not None:
        V = V + np.asarray(t)
    return V


def merge(*parts):
    """merge several (V, F) into one"""
    Vs, Fs, off = [], [], 0
    for V, F in parts:
        V = np.asarray(V, dtype=np.float64).reshape(-1, 3)
        Vs.append(V)
        Fs.extend([tuple(i + off for i in f) for f in F])
        off += len(V)
    return np.concatenate(Vs) if Vs else np.zeros((0, 3)), Fs


def mirror_x(V, F):
    """mirror across the car centre plane (x -> -x), winding fixed"""
    V = np.array(V, dtype=np.float64) * np.array([-1.0, 1.0, 1.0])
    return V, [tuple(reversed(f)) for f in F]


def both_sides(V, F):
    return merge((V, F), mirror_x(V, F))


def flip(F):
    return [tuple(reversed(f)) for f in F]


def grid_faces(nu, nv, closed_u=False, closed_v=False, off=0, flip_=False):
    """quads for a (nu x nv) vertex grid stored row-major: index = i*nv + j"""
    F = []
    iu = nu if closed_u else nu - 1
    iv = nv if closed_v else nv - 1
    for i in range(iu):
        i1 = (i + 1) % nu
        for j in range(iv):
            j1 = (j + 1) % nv
            q = (off + i * nv + j, off + i1 * nv + j, off + i1 * nv + j1, off + i * nv + j1)
            F.append(tuple(reversed(q)) if flip_ else q)
    return F


def surface(fn, nu, nv, u0=0.0, u1=1.0, v0=0.0, v1=1.0, closed_u=False, closed_v=False, flip_=False):
    """sample fn(u, v) -> (x,y,z) on a grid.  Front face = d/du x d/dv unless flip_."""
    us = np.linspace(u0, u1, nu, endpoint=not closed_u)
    vs = np.linspace(v0, v1, nv, endpoint=not closed_v)
    V = np.array([[fn(u, v) for v in vs] for u in us], dtype=np.float64).reshape(-1, 3)
    return V, grid_faces(nu, nv, closed_u, closed_v, flip_=flip_)


def catmull(P, n, closed=False):
    """Catmull-Rom resample a polyline of points (K, D) -> about K*n points (interpolating)."""
    P = np.asarray(P, dtype=np.float64)
    K = len(P)
    out = []
    segs = K if closed else K - 1
    for i in range(segs):
        if closed:
            p0, p1, p2, p3 = P[(i - 1) % K], P[i], P[(i + 1) % K], P[(i + 2) % K]
        else:
            p1, p2 = P[i], P[i + 1]
            p0 = P[i - 1] if i > 0 else 2 * p1 - p2
            p3 = P[i + 2] if i + 2 < K else 2 * p2 - p1
        for k in range(n):
            t = k / n
            t2, t3 = t * t, t * t * t
            out.append(0.5 * ((2 * p1) + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2
                              + (-p0 + 3 * p1 - 3 * p2 + p3) * t3))
    if not closed:
        out.append(P[-1])
    return np.array(out)


def rrect(w, h, r, n=4, e=None):
    """rounded-rectangle outline centred on 0, CCW, (K,2).  r = corner radius, n = segments per
    corner.  If e is given a superellipse with exponent e is returned instead (K = 4n)."""
    if e is not None:
        ts = np.linspace(0, 2 * math.pi, 4 * n, endpoint=False)
        c, s = np.cos(ts), np.sin(ts)
        return np.stack([0.5 * w * np.sign(c) * np.abs(c) ** (2.0 / e),
                         0.5 * h * np.sign(s) * np.abs(s) ** (2.0 / e)], axis=1)
    r = min(r, 0.5 * w - 1e-5, 0.5 * h - 1e-5)
    pts = []
    for (cx, cy, a0) in ((0.5 * w - r, 0.5 * h - r, 0), (-0.5 * w + r, 0.5 * h - r, 90),
                         (-0.5 * w + r, -0.5 * h + r, 180), (0.5 * w - r, -0.5 * h + r, 270)):
        for k in range(n + 1):
            a = math.radians(a0 + 90.0 * k / n)
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return np.array(pts)


def circle(r, n=16):
    ts = np.linspace(0, 2 * math.pi, n, endpoint=False)
    return np.stack([r * np.cos(ts), r * np.sin(ts)], axis=1)


def ring(profile2d, origin, ax_u, ax_v):
    """place a 2D outline in 3D: origin + u*ax_u + v*ax_v"""
    p = np.asarray(profile2d, dtype=np.float64)
    return np.asarray(origin, dtype=np.float64) + p[:, :1] * np.asarray(ax_u, dtype=np.float64) \
        + p[:, 1:2] * np.asarray(ax_v, dtype=np.float64)


def loft(rings, closed=True, cap_start=False, cap_end=False, loop=False, flip_=False):
    """skin a list of rings (each (K,3), same K).  For outward-facing normals with CCW rings
    (seen from the direction the loft advances toward the viewer, i.e. looking back along the
    path) keep flip_=False:  ring ax_u x ax_v must point ALONG the path direction.
    loop=True also connects last ring to first (torus-like)."""
    R = np.asarray(rings, dtype=np.float64)
    nr, K = R.shape[0], R.shape[1]
    V = R.reshape(-1, 3)
    F = grid_faces(nr, K, closed_u=loop, closed_v=closed, flip_=not flip_)
    V = list(V)
    if cap_start:
        c = len(V)
        V.append(R[0].mean(axis=0))
        for j in range(K if closed else K - 1):
            f = (c, (j + 1) % K, j)
            F.append(tuple(reversed(f)) if flip_ else f)
    if cap_end:
        c = len(V)
        V.append(R[-1].mean(axis=0))
        o = (nr - 1) * K
        for j in range(K if closed else K - 1):
            f = (c, o + j, o + (j + 1) % K)
            F.append(tuple(reversed(f)) if flip_ else f)
    return np.array(V), F


def frames(path, up=(0, 1, 0), closed=False):
    """tangent / normal / binormal frames along a polyline using a fixed up hint."""
    P = np.asarray(path, dtype=np.float64)
    n = len(P)
    T = np.zeros_like(P)
    for i in range(n):
        if closed:
            T[i] = P[(i + 1) % n] - P[(i - 1) % n]
        else:
            T[i] = P[min(i + 1, n - 1)] - P[max(i - 1, 0)]
    T /= np.linalg.norm(T, axis=1, keepdims=True) + 1e-12
    up = np.asarray(up, dtype=np.float64)
    U = np.cross(up, T)
    bad = np.linalg.norm(U, axis=1) < 1e-6
    U[bad] = np.cross(np.array([1.0, 0, 0]), T[bad])
    U /= np.linalg.norm(U, axis=1, keepdims=True) + 1e-12
    W = np.cross(T, U)
    return T, U, W


def sweep(path, profile2d, up=(0, 1, 0), scale=None, closed_path=False, caps=True, twist=None):
    """sweep a closed 2D outline (CCW) along a path.  profile u -> frame U (= up x T),
    profile v -> frame W (~up).  scale: None | per-point scalar or (su, sv) list."""
    P = np.asarray(path, dtype=np.float64)
    T, U, W = frames(P, up, closed_path)
    prof = np.asarray(profile2d, dtype=np.float64)
    rings = []
    for i in range(len(P)):
        s = (1.0, 1.0)
        if scale is not None:
            si = scale[i]
            s = (si, si) if np.isscalar(si) else si
        u, w = U[i], W[i]
        if twist is not None:
            a = math.radians(twist[i])
            u, w = u * math.cos(a) + w * math.sin(a), -u * math.sin(a) + w * math.cos(a)
        rings.append(P[i] + prof[:, :1] * s[0] * u + prof[:, 1:2] * s[1] * w)
    return loft(rings, closed=True, cap_start=caps and not closed_path, cap_end=caps and not closed_path,
                loop=closed_path)


def tube(path, r, n=10, up=(0, 1, 0), closed_path=False, caps=True):
    """round tube; r scalar or per-point list"""
    scale = None if np.isscalar(r) else [x for x in r]
    r0 = r if np.isscalar(r) else 1.0
    return sweep(path, circle(r0, n), up=up, scale=scale, closed_path=closed_path, caps=caps)


def lathe(profile, n=24, origin=(0, 0, 0), axis=(0, 1, 0), ref=(1, 0, 0), closed=True, arc=360.0,
          flip_=False):
    """revolve profile [(radius, height), ...] about `axis` through `origin`.
    Outward normals when the profile runs with increasing height on the outside
    (i.e. going 'up' along the axis on the outer wall)."""
    axis = np.asarray(axis, dtype=np.float64)
    axis /= np.linalg.norm(axis)
    ref = np.asarray(ref, dtype=np.float64)
    ref = ref - axis * ref.dot(axis)
    ref /= np.linalg.norm(ref)
    bi = np.cross(axis, ref)
    prof = np.asarray(profile, dtype=np.float64)
    full = arc >= 360.0
    ts = np.linspace(0, math.radians(arc), n, endpoint=not full)
    rings = []
    for t in ts:
        d = ref * math.cos(t) + bi * math.sin(t)
        rings.append(np.asarray(origin) + prof[:, :1] * d + prof[:, 1:2] * axis)
    return loft(rings, closed=closed, loop=full, flip_=not flip_)


def box(center, size):
    cx, cy, cz = center
    sx, sy, sz = (0.5 * s for s in size)
    V = np.array([[cx + dx * sx, cy + dy * sy, cz + dz * sz] for dx in (-1, 1) for dy in (-1, 1) for dz in (-1, 1)])
    # index = (dx)*4 + (dy)*2 + dz
    F = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return V, F


def quad(p0, p1, p2, p3):
    return np.array([p0, p1, p2, p3], dtype=np.float64), [(0, 1, 2, 3)]


def disc(profile3d, flip_=False):
    """fan-fill a planar ring of 3D points"""
    P = np.asarray(profile3d, dtype=np.float64)
    K = len(P)
    V = np.concatenate([P, P.mean(axis=0, keepdims=True)])
    F = [(K, j, (j + 1) % K) for j in range(K)]
    return V, (flip(F) if flip_ else F)


# --------------------------------------------------------------------------------------
# Blender object creation
# --------------------------------------------------------------------------------------
def _link(obj, coll=None):
    (coll or bpy.context.scene.collection).objects.link(obj)


def apply_mods(obj):
    dg = bpy.context.evaluated_depsgraph_get()
    dg.update()
    ev = obj.evaluated_get(dg)
    me = bpy.data.meshes.new_from_object(ev, preserve_all_data_layers=True, depsgraph=dg)
    old = obj.data
    obj.modifiers.clear()
    obj.data = me
    if old.users == 0:
        bpy.data.meshes.remove(old)
    return obj


def add_obj(name, V, F, material=None, *, smooth=True, sharp=None, subsurf=0, bevel=None,
            solidify=None, mirror=False, uv=None, uvbox=None, weld=None, crease=None, coll=None):
    """Create a mesh object from car-space geometry.
    sharp:    auto-smooth angle in degrees (edges sharper than this become hard); None = fully smooth
    subsurf:  Catmull-Clark levels (applied)
    bevel:    (width, segments[, angle_deg]) bevel modifier (applied, before subsurf)
    solidify: thickness (applied, before bevel)
    mirror:   add the x-mirrored copy
    uv:       per-vertex UVs (N,2) in Blender convention (v up; exporter flips)
    uvbox:    float repeats-per-metre -> box-projected tiling UVs (computed after modifiers)
    weld:     merge distance (remove doubles) before modifiers
    crease:   float 0..1 subsurf crease applied to all boundary edges
    """
    V = np.asarray(V, dtype=np.float64).reshape(-1, 3)
    if mirror:
        if uv is not None:
            uv = np.concatenate([uv, uv])
        V, F = both_sides(V, F)
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(p) for p in c2b(V)], [], [tuple(int(i) for i in f) for f in F])
    me.update()
    if uv is not None:
        uvl = me.uv_layers.new(name="UVMap")
        uv = np.asarray(uv, dtype=np.float64)
        for l in me.loops:
            uvl.data[l.index].uv = uv[l.vertex_index]
    obj = bpy.data.objects.new(name, me)
    _link(obj, coll)
    if material is not None:
        me.materials.append(material)
    if weld or crease is not None:
        bm = bmesh.new()
        bm.from_mesh(me)
        if weld:
            bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld)
        if crease is not None:
            cl = bm.edges.layers.float.get("crease_edge") or bm.edges.layers.float.new("crease_edge")
            for e in bm.edges:
                if e.is_boundary:
                    e[cl] = crease
        bm.to_mesh(me)
        bm.free()
    if solidify:
        m = obj.modifiers.new("sol", "SOLIDIFY")
        m.thickness = solidify
        m.offset = -1.0
    if bevel:
        m = obj.modifiers.new("bev", "BEVEL")
        m.width = bevel[0]
        m.segments = bevel[1]
        m.limit_method = "ANGLE"
        m.angle_limit = math.radians(bevel[2] if len(bevel) > 2 else 40.0)
        m.harden_normals = False
    if subsurf:
        m = obj.modifiers.new("sub", "SUBSURF")
        m.levels = subsurf
        m.render_levels = subsurf
    if obj.modifiers:
        apply_mods(obj)
    shade(obj, smooth, sharp)
    if uvbox:
        uv_box(obj, uvbox)
    return obj


def shade(obj, smooth=True, sharp=None):
    me = obj.data
    n = len(me.polygons)
    me.polygons.foreach_set("use_smooth", [bool(smooth)] * n)
    if smooth and sharp is not None:
        try:
            me.set_sharp_from_angle(angle=math.radians(sharp))
        except Exception:
            bm = bmesh.new()
            bm.from_mesh(me)
            lim = math.radians(sharp)
            for e in bm.edges:
                if len(e.link_faces) == 2:
                    e.smooth = e.calc_face_angle(0.0) < lim
            bm.to_mesh(me)
            bm.free()
    me.update()


def uv_box(obj, scale=1.0, offset=(0.0, 0.0)):
    """cube-projected tiling UVs in car space; `scale` = texture repeats per metre."""
    me = obj.data
    uvl = me.uv_layers.active or me.uv_layers.new(name="UVMap")
    nv = len(me.vertices)
    co = np.empty(nv * 3, dtype=np.float32)
    me.vertices.foreach_get("co", co)
    co = b2c(co.reshape(nv, 3))
    uvs = np.zeros((len(me.loops), 2), dtype=np.float32)
    for p in me.polygons:
        n = b2c(np.array(p.normal))
        a = int(np.argmax(np.abs(n)))
        for li in p.loop_indices:
            c = co[me.loops[li].vertex_index]
            if a == 0:
                u, v = c[2] * (1 if n[0] < 0 else -1), c[1]
            elif a == 1:
                u, v = c[0], c[2]
            else:
                u, v = c[0] * (1 if n[2] < 0 else -1), c[1]
            uvs[li] = (u * scale + offset[0], v * scale + offset[1])
    uvl.data.foreach_set("uv", uvs.reshape(-1))


def uv_planar(obj, origin, ax_u, ax_v, size_u, size_v, rect=(0, 0, 1, 1)):
    """planar-project UVs: a car-space point p maps to rect (u0, v0_top, u1, v1_bottom) in
    IMAGE coordinates (v=0 top of the image), with ax_v pointing toward the TOP of the image."""
    me = obj.data
    uvl = me.uv_layers.active or me.uv_layers.new(name="UVMap")
    origin = np.asarray(origin, dtype=np.float64)
    ax_u = np.asarray(ax_u, dtype=np.float64)
    ax_v = np.asarray(ax_v, dtype=np.float64)
    u0, v0, u1, v1 = rect
    for l in me.loops:
        c = b2c(np.array(me.vertices[l.vertex_index].co)) - origin
        s = c.dot(ax_u) / size_u + 0.5   # 0..1 left->right
        t = c.dot(ax_v) / size_v + 0.5   # 0..1 bottom->top
        u = u0 + (u1 - u0) * s
        v_img = v1 + (v0 - v1) * t       # image v (0 = top)
        uvl.data[l.index].uv = (u, 1.0 - v_img)


def join(objs, name=None):
    objs = [o for o in objs if o is not None]
    if not objs:
        return None
    for o in bpy.context.scene.objects:
        o.select_set(False)
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    if len(objs) > 1:
        bpy.ops.object.join()
    o = bpy.context.view_layer.objects.active
    if name:
        o.name = name
        o.data.name = name
    return o


def tri_count(objs):
    n = 0
    for o in objs:
        o.data.calc_loop_triangles()
        n += len(o.data.loop_triangles)
    return n


def decimate(obj, ratio):
    m = obj.modifiers.new("dec", "DECIMATE")
    m.ratio = ratio
    apply_mods(obj)
    return obj


# --------------------------------------------------------------------------------------
# ambient occlusion -> vertex colours ("Col", point domain)
# --------------------------------------------------------------------------------------
def _world_tris(objs):
    Vs, Ts, off = [], [], 0
    for o in objs:
        me = o.data
        me.calc_loop_triangles()
        nv = len(me.vertices)
        co = np.empty(nv * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        co = co.reshape(nv, 3).astype(np.float64)
        M = np.array(o.matrix_world)
        co = co @ M[:3, :3].T + M[:3, 3]
        t = np.empty(len(me.loop_triangles) * 3, dtype=np.int32)
        me.loop_triangles.foreach_get("vertices", t)
        Vs.append(co)
        Ts.append(t.reshape(-1, 3) + off)
        off += nv
    return np.concatenate(Vs), np.concatenate(Ts)


def bake_ao(targets, occluders=None, dist=0.5, samples=24, strength=1.0, floor=0.25, gamma=1.0,
            ground=None, bias=0.004, seed=1, tint=None):
    """Ray-cast AO baked into the float colour attribute 'Col' (point domain) of each target.
    occluders: objects that block light (default = targets).  dist: max ray length (m).
    ground: car-space y of an infinite-ish ground plane occluder (None = no ground).
    Result per vertex = floor + (1-floor) * (1 - strength*occlusion)^gamma.
    Double-sided handling: rays start `bias` off the surface along the vertex normal."""
    occluders = list(occluders if occluders is not None else targets)
    V, T = _world_tris(occluders)
    if ground is not None:
        g = np.array([[-30, -30, ground], [30, -30, ground], [30, 30, ground], [-30, 30, ground]], dtype=np.float64)
        T = np.concatenate([T, np.array([[0, 1, 2], [0, 2, 3]]) + len(V)])
        V = np.concatenate([V, g])
    bvh = BVHTree.FromPolygons([tuple(v) for v in V], [tuple(int(i) for i in t) for t in T], all_triangles=True)
    rng = np.random.default_rng(seed)
    # cosine-weighted hemisphere directions (local z = normal)
    u1, u2 = rng.random(samples), rng.random(samples)
    r, th = np.sqrt(u1), 2 * np.pi * u2
    L = np.stack([r * np.cos(th), r * np.sin(th), np.sqrt(1 - u1)], axis=1)
    for o in targets:
        me = o.data
        nv = len(me.vertices)
        co = np.empty(nv * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        no = np.empty(nv * 3, dtype=np.float32)
        me.vertices.foreach_get("normal", no)
        M = np.array(o.matrix_world)
        co = co.reshape(nv, 3).astype(np.float64) @ M[:3, :3].T + M[:3, 3]
        no = no.reshape(nv, 3).astype(np.float64) @ np.linalg.inv(M[:3, :3])
        no /= np.linalg.norm(no, axis=1, keepdims=True) + 1e-12
        # tangent frames
        a = np.where(np.abs(no[:, :1]) > 0.9, np.array([[0.0, 1.0, 0.0]]), np.array([[1.0, 0.0, 0.0]]))
        tx = np.cross(no, a)
        tx /= np.linalg.norm(tx, axis=1, keepdims=True) + 1e-12
        ty = np.cross(no, tx)
        occ = np.zeros(nv)
        rc = bvh.ray_cast
        for i in range(nv):
            n = no[i]
            p = Vector(co[i] + n * bias)
            D = L[:, :1] * tx[i] + L[:, 1:2] * ty[i] + L[:, 2:3] * n
            h = 0.0
            for d in D:
                hit = rc(p, Vector(d), dist)
                if hit[0] is not None:
                    h += 1.0 - 0.5 * (hit[3] / dist)   # nearer hits occlude more
            occ[i] = h / samples
        ao = floor + (1.0 - floor) * np.clip(1.0 - strength * occ, 0.0, 1.0) ** gamma
        col = np.ones((nv, 4), dtype=np.float32)
        col[:, :3] = ao[:, None]
        if tint is not None:
            col[:, :3] *= np.asarray(tint, dtype=np.float32)
        ca = me.color_attributes.get("Col")
        if ca is not None:
            me.color_attributes.remove(ca)
        ca = me.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
        ca.data.foreach_set("color", col.reshape(-1))
        me.color_attributes.active_color = ca
        try:
            me.color_attributes.render_color_index = me.color_attributes.find("Col")
        except Exception:
            pass
        me.update()


def smooth_ao(obj, iterations=1):
    """Laplacian blur of the 'Col' attribute over mesh edges (hides sampling noise)."""
    me = obj.data
    ca = me.color_attributes.get("Col")
    if ca is None:
        return
    nv = len(me.vertices)
    c = np.empty(nv * 4, dtype=np.float32)
    ca.data.foreach_get("color", c)
    c = c.reshape(nv, 4)
    e = np.empty(len(me.edges) * 2, dtype=np.int32)
    me.edges.foreach_get("vertices", e)
    e = e.reshape(-1, 2)
    for _ in range(iterations):
        acc = c.copy()
        cnt = np.ones(nv, dtype=np.float32)
        np.add.at(acc, e[:, 0], c[e[:, 1]])
        np.add.at(acc, e[:, 1], c[e[:, 0]])
        np.add.at(cnt, e[:, 0], 1)
        np.add.at(cnt, e[:, 1], 1)
        c = acc / cnt[:, None]
    ca.data.foreach_set("color", c.reshape(-1))


# --------------------------------------------------------------------------------------
# preview rendering (Cycles CPU, small + denoised)
# --------------------------------------------------------------------------------------
def setup_render(w=960, h=540, samples=24, sun_dir=(0.5, 1.0, 0.6), sky=1.0, sun=3.0, film_transparent=False,
                 interior=False):
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = samples
    sc.cycles.use_denoising = True
    sc.cycles.max_bounces = 4 if not interior else 6
    sc.cycles.diffuse_bounces = 2 if not interior else 4
    sc.cycles.transparent_max_bounces = 8
    sc.render.threads_mode = "FIXED"
    sc.render.threads = 2
    sc.render.resolution_x = w
    sc.render.resolution_y = h
    sc.render.resolution_percentage = 100
    sc.render.film_transparent = film_transparent
    sc.view_settings.view_transform = "Filmic" if "Filmic" in [
        i.identifier for i in bpy.types.ColorManagedViewSettings.bl_rna.properties["view_transform"].enum_items] else "Standard"
    try:
        sc.view_settings.view_transform = "AgX"
    except Exception:
        pass
    world = bpy.data.worlds.new("w")
    sc.world = world
    world.use_nodes = True
    nt = world.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputWorld")
    bg = nt.nodes.new("ShaderNodeBackground")
    d = c2b(np.array(sun_dir, dtype=np.float64))
    d = d / np.linalg.norm(d)
    # simple vertical gradient sky (horizon white -> zenith blue, ground grey)
    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    mp = nt.nodes.new("ShaderNodeMapRange")
    mp.inputs[1].default_value = -1.0
    mp.inputs[2].default_value = 1.0
    nt.links.new(tc.outputs["Generated"], sep.inputs[0])
    nt.links.new(sep.outputs["Z"], mp.inputs[0])
    nt.links.new(mp.outputs[0], ramp.inputs[0])
    els = ramp.color_ramp.elements
    els[0].position, els[0].color = 0.0, (0.22, 0.22, 0.22, 1)
    els[1].position, els[1].color = 1.0, (0.25, 0.45, 0.9, 1)
    for p, c in ((0.49, (0.3, 0.3, 0.3, 1)), (0.51, (0.9, 0.93, 1.0, 1)), (0.65, (0.5, 0.68, 1.0, 1))):
        e = els.new(p)
        e.color = c
    bg.inputs[1].default_value = sky
    nt.links.new(ramp.outputs[0], bg.inputs[0])
    nt.links.new(bg.outputs[0], out.inputs[0])
    ld = bpy.data.lights.new("sun", "SUN")
    ld.energy = sun
    ld.angle = math.radians(3)
    lo = bpy.data.objects.new("sun", ld)
    sc.collection.objects.link(lo)
    lo.rotation_euler = Vector(d).to_track_quat("Z", "Y").to_euler()
    return sc


def add_ground(y=0.0, color=(0.25, 0.25, 0.26, 1)):
    m = mat("_ground", color=color, rough=0.8)
    return add_obj("_ground", *quad((-40, y, -40), (-40, y, 40), (40, y, 40), (40, y, -40)), m, smooth=False)


def add_light(pos, energy=30.0, radius=0.2, color=(1, 1, 1)):
    ld = bpy.data.lights.new("pl", "POINT")
    ld.energy = energy
    ld.shadow_soft_size = radius
    ld.color = color
    lo = bpy.data.objects.new("pl", ld)
    bpy.context.scene.collection.objects.link(lo)
    lo.location = tuple(c2b(np.array(pos, dtype=np.float64)))
    return lo


def render(path, eye, target, fov=50.0, up=(0, 1, 0), clip=(0.02, 200.0)):
    """render a view; eye/target in car space, fov = horizontal degrees."""
    sc = bpy.context.scene
    cam = sc.camera
    if cam is None:
        cd = bpy.data.cameras.new("cam")
        cam = bpy.data.objects.new("cam", cd)
        sc.collection.objects.link(cam)
        sc.camera = cam
    cam.data.sensor_fit = "HORIZONTAL"
    cam.data.angle = math.radians(fov)
    cam.data.clip_start, cam.data.clip_end = clip
    e = Vector(c2b(np.array(eye, dtype=np.float64)))
    t = Vector(c2b(np.array(target, dtype=np.float64)))
    cam.location = e
    cam.rotation_euler = (t - e).to_track_quat("-Z", "Y").to_euler()
    for o in sc.objects:      # preview materials multiply by 'Col' -> make sure it exists
        if o.type == "MESH" and o.data.color_attributes.get("Col") is None:
            ca = o.data.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
            ca.data.foreach_set("color", [1.0] * (4 * len(o.data.vertices)))
    sc.render.filepath = path
    sc.render.image_settings.file_format = "PNG" if path.endswith(".png") else "JPEG"
    sc.render.image_settings.quality = 88
    bpy.ops.render.render(write_still=True)
    return path


def export(name, objs, anchors=None, extra=None, **kw):
    return ux.export_umsh(os.path.join(MODELS, name + ".umsh"), objs, anchors=anchors, extra=extra, **kw)


def load_umsh(path, name=None):
    """import a UMSH (+ sidecar) back into Blender as one object (for assembled previews)."""
    import json
    import struct
    data = open(path, "rb").read()
    magic, ver, flags, vc, ic, sc = struct.unpack_from("<6I", data, 0)
    off = 24
    subs = [struct.unpack_from("<3I6f", data, off + 36 * i) for i in range(sc)]
    off += 36 * sc
    vdt = np.dtype([("p", "<f4", 3), ("n", "<f4", 3), ("uv", "<f4", 2), ("c", "u1", 4)])
    V = np.frombuffer(data, dtype=vdt, count=vc, offset=off)
    off += vc * 36 + (vc * 8 if flags & 1 else 0)
    I = np.frombuffer(data, dtype="<u4", count=ic, offset=off).reshape(-1, 3)
    side = json.load(open(os.path.splitext(path)[0] + ".json"))
    name = name or os.path.splitext(os.path.basename(path))[0]
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(p) for p in c2b(V["p"].astype(np.float64))], [], [tuple(int(i) for i in t) for t in I])
    tri_mat = np.zeros(len(I), dtype=np.int32)
    for k, sm in enumerate(subs):
        md = side["materials"][sm[2]]
        m = bpy.data.materials.get(md["name"]) or mat(md["name"], md["kind"], md["color"], md["roughness"],
                                                      md["metallic"], md["emissive"], md.get("texture"))
        me.materials.append(m)
        tri_mat[sm[0] // 3:(sm[0] + sm[1]) // 3] = k
    me.polygons.foreach_set("material_index", tri_mat)
    me.polygons.foreach_set("use_smooth", [True] * len(I))
    uvl = me.uv_layers.new(name="UVMap")
    uv = V["uv"][I.reshape(-1)].astype(np.float32).copy()
    uv[:, 1] = 1.0 - uv[:, 1]
    uvl.data.foreach_set("uv", uv.reshape(-1))
    ca = me.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
    ca.data.foreach_set("color", (V["c"].astype(np.float32) / 255.0).reshape(-1))
    try:
        me.normals_split_custom_set_from_vertices([tuple(n) for n in c2b(V["n"].astype(np.float64))])
    except Exception as e:
        print("custom normals failed", e)
    me.update()
    obj = bpy.data.objects.new(name, me)
    _link(obj)
    return obj


def place(obj, pos=(0, 0, 0), R=None, scale=(1, 1, 1)):
    """place an object given a car-space position, 3x3 car-space rotation matrix and scale"""
    from mathutils import Matrix
    C = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], dtype=np.float64)   # car -> blender
    Rc = np.eye(3) if R is None else np.asarray(R, dtype=np.float64)
    Mb = C @ (Rc * np.asarray(scale, dtype=np.float64)[None, :]) @ C.T
    M = np.eye(4)
    M[:3, :3] = Mb
    M[:3, 3] = c2b(np.asarray(pos, dtype=np.float64))
    obj.matrix_world = Matrix(M.tolist())
    return obj


def tmesh_obj(name, P, T, labels, names, materials, weld=None, sharp=35.0, mirror=None):
    """Blender object from triangle arrays with per-triangle label -> material slot.
    materials: {label_name: bpy material}."""
    me = bpy.data.meshes.new(name)
    me.from_pydata([tuple(p) for p in c2b(np.asarray(P))], [], [tuple(int(i) for i in t) for t in T])
    used = sorted(set(int(l) for l in np.unique(labels)))
    slot = {}
    for l in used:
        slot[l] = len(me.materials)
        me.materials.append(materials[names[l]])
    me.polygons.foreach_set("material_index", [slot[int(l)] for l in labels])
    me.update()
    obj = bpy.data.objects.new(name, me)
    _link(obj)
    if weld:
        bm = bmesh.new()
        bm.from_mesh(me)
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=weld)
        bm.to_mesh(me)
        bm.free()
    shade(obj, True, sharp)
    return obj
