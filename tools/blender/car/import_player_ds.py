"""Player car from the user's high-detail fable52-ds hybrid model -> web/assets/models/car_{body,interior,steering,wheel}

    /opt/blender/blender -b -P tools/blender/car/import_player_ds.py -- [--src <hybrid.glb>] [--out <models dir>]
        [--tex <tex dir>] [--preview <dir>] [--norender] [--samples N]

Source: fable52-ds/tools/models/sources/hybrid.glb (the user's own repository, cloned next to this one by default;
procedurally built there by tools/models/build/hybrid/*.py: original design, fictional plates, no badges).
140k triangles, 10 PBR materials (Paint / Details / Details2 / Wheels atlases: 2048^2 base colour + ORM + normal).
It is right-hand drive (the steering wheel sits at x < 0 = the car's right).

What this does (the old procedural pipeline build_*.py stays in the repo, unused):
  1. import, put the origin on the ground at the centre of the wheelbase, contract axes (exporter axis "-Y":
     the GLB front faces Blender -Y, the car's left is Blender +X).
  2. split: car_wheel = Wheel_FL re-centred on its axle (left wheel, styled face +X, like the engine expects);
     car_steering = the Steering object re-centred on the rim centre with local +Z = column axis (towards the
     driver), +Y = rim top, +X = car -X (anchors_plan steering_note); car_body = paint + glass + lamps + every
     Details face visible from outside (windows opaque); car_interior = all remaining Details faces.
     Wheels / steering are removed from body and interior.
  3. per face visibility (ray casts): faces whose back side can be seen (from outside through the windows, or
     from the seats) are flipped or duplicated, because the GLB is double-sided but the engine culls back faces.
  4. textures: the four base-colour atlases are kept (2048^2 -> 1024^2 car_paint / car_details / car_cabin /
     car_wheels WebP), with the normal maps baked in as a cavity term (the engine has no normal maps) and the
     atlas gutters dilated against mip bleeding.  Roughness / metalness (ORM, per texel in the source) become
     per-face material buckets (matte / satin / gloss / metal) sharing one texture layer.
  5. vertex colours = Cycles-baked ambient occlusion (windows transparent, so the cabin gets light through them).
  6. lamps: clear lenses -> headlight (front) / reverse (rear); amber -> indicator_fl/fr/rl/rr; red: centre bar ->
     taillight, outer clusters + high-mount stop lamp -> brakelight; displays -> emissive `screen` / `cluster`.
  7. anchors measured from the model (wheel axles, steering pivot / axis / grip radius, seats -> H-points, eyes,
     pedals, gear lever, cluster, mirrors) -> car_body.json + car_interior.json and tools/blender/car/anchors_plan.json
  8. export, validate, previews (unless --norender).
"""
import json
import math
import os
import subprocess
import sys
import time

import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tools", "blender"))
import umsh_export as ux  # noqa: E402
import umsh_validate as uv_  # noqa: E402

T0 = time.time()
HEADROOM = 0.135        # m between the eye point and the roof liner straight above it
HIP_ABOVE_CUSHION = 0.095   # H-point above the (rigid) cushion surface: the body sinks ~1 cm into the real foam
# the driver's seat is moved forward on its rails (the source sits it for a tall driver; Akari's arms only reach the
# 9-and-3 grips with spare at 0.05 m, which the engine IK needs while turning the wheel)
DRIVER_SEAT_SLIDE = float(os.environ.get("DRIVER_SEAT_SLIDE", "0.05"))
GLASS_MATS = ("M_glass_window", "M_glass_clear")
LENS_MATS = ("M_lens_clear", "M_lens_amber", "M_lens_red")
TEXSETS = {"M_Paint": "car_paint", "M_Details": "car_details", "M_Details2": "car_cabin", "M_Wheels": "car_wheels"}

# Source construction constants (fable52-ds tools/models/build/hybrid/interior.py, build coordinates:
# x forward, y = car left, z up).  GLB (Blender) = (y, -x, z) -- checked against the fitted steering hub below.
SRC = dict(
    hub=(0.555, -0.37, 0.905),
    seat_d=(-0.05, -0.37, 0.47),                 # seat(cx, cy, zc): rear edge of the cushion top
    pedal_accel=(0.80, -0.47, 0.385), pedal_brake=(0.80, -0.31, 0.40),
    shifter=(0.43, -0.03, 0.655), meter=(0.905, -0.37, 1.052), cscreen=(0.772, 0.0, 1.012),
    imirror=(0.35, 0.0, 1.272),
)


def log(*a):
    print("[player_ds %6.1fs]" % (time.time() - T0), *a, flush=True)


def b2c(p):
    p = np.asarray(p, np.float64)
    return np.stack([p[..., 0], p[..., 2], -p[..., 1]], axis=-1)


def c2b(p):
    p = np.asarray(p, np.float64)
    return np.stack([p[..., 0], -p[..., 2], p[..., 1]], axis=-1)


def src2glb(p):
    return np.array([p[1], -p[0], p[2]], np.float64)


def r(v, n=4):
    return [round(float(x), n) for x in v]


# --------------------------------------------------------------------------------------
# source import
# --------------------------------------------------------------------------------------
class Part:
    """triangle soup of one source object (world space, Blender axes) with per-corner normals / uvs"""

    def __init__(self, obj):
        me = obj.data
        me.calc_loop_triangles()
        M = np.array(obj.matrix_world, np.float64)
        nv, nt = len(me.vertices), len(me.loop_triangles)
        co = np.empty(nv * 3, np.float32)
        me.vertices.foreach_get("co", co)
        self.co = co.reshape(-1, 3).astype(np.float64) @ M[:3, :3].T + M[:3, 3]
        tv = np.empty(nt * 3, np.int32)
        me.loop_triangles.foreach_get("vertices", tv)
        tl = np.empty(nt * 3, np.int32)
        me.loop_triangles.foreach_get("loops", tl)
        tm = np.empty(nt, np.int32)
        me.loop_triangles.foreach_get("material_index", tm)
        cn = np.empty(len(me.loops) * 3, np.float32)
        me.corner_normals.foreach_get("vector", cn)
        cn = cn.reshape(-1, 3).astype(np.float64) @ np.linalg.inv(M[:3, :3])
        cn /= np.linalg.norm(cn, axis=1, keepdims=True) + 1e-12
        self.tri = tv.reshape(-1, 3)
        self.nrm = cn[tl].reshape(-1, 3, 3)
        uv = np.zeros((len(me.loops), 2), np.float32)
        if me.uv_layers.active is not None:
            me.uv_layers.active.data.foreach_get("uv", uv.reshape(-1))
        self.uv = uv[tl].reshape(-1, 3, 2).astype(np.float64)
        self.mats = [s.material.name if s.material else "" for s in obj.material_slots]
        self.mname = np.array(self.mats, dtype=object)[tm] if self.mats else np.array([""] * nt, dtype=object)
        self.name = obj.name
        self.update()

    def update(self):
        P = self.co[self.tri]
        n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
        self.area = np.linalg.norm(n, axis=1) * 0.5
        self.fn = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
        self.c = P.mean(axis=1)

    def translate(self, t):
        self.co = self.co + np.asarray(t, np.float64)
        self.update()


class Soup:
    """Part-like triangle soup built from arrays"""

    def __init__(self, name, co, tri, nrm, uv, mname):
        self.name, self.co, self.tri, self.nrm, self.uv = name, co, tri, nrm, uv
        self.mname = np.array([mname] * len(tri), dtype=object)
        Part.update(self)

    def translate(self, t):
        self.co = self.co + np.asarray(t, np.float64)
        Part.update(self)


def seat_cushions(S2B):
    """The source GLB has no front seat cushion inserts (only bolsters / backrests are exported): rebuild them from
    the source spec (interior.py seat(): rounded box 0.50 x 0.40 x 0.13, r 0.045, tilted 5 deg nose-up, centred
    0.24 m ahead of the cushion rear edge, 0.045 m below its top line) for both front seats."""
    bpy.ops.mesh.primitive_cube_add(size=1.0)
    o = bpy.context.active_object
    o.scale = (0.50, 0.40, 0.13)
    bpy.ops.object.transform_apply(scale=True)
    m = o.modifiers.new("b", "BEVEL")
    m.width, m.segments, m.limit_method = 0.045, 4, "NONE"
    m2 = o.modifiers.new("s", "SUBSURF")
    m2.levels = 1
    m2.subdivision_type = "SIMPLE"
    bpy.ops.object.modifier_apply(modifier="b")
    bpy.ops.object.modifier_apply(modifier="s")
    bpy.ops.object.shade_smooth()
    p = Part(o)
    bpy.data.objects.remove(o)
    cx, cy, zc = SRC["seat_d"]
    a = math.radians(5.0)
    Ry = np.array([[math.cos(a), 0, -math.sin(a)], [0, 1, 0], [math.sin(a), 0, math.cos(a)]])   # nose up
    M = np.array([[0, 1, 0], [-1, 0, 0], [0, 0, 1]], np.float64)                                   # build -> GLB
    cos, tris, nrms, uvs = [], [], [], []
    off = 0
    for y in (cy, -cy):
        t = S2B((cx + 0.24, y, zc - 0.045))
        co = (p.co @ Ry.T) @ M.T + t
        cos.append(co)
        tris.append(p.tri + off)
        nrms.append(p.nrm @ Ry.T @ M.T)
        uvs.append(p.uv * 0.0)
        off += len(co)
    return Soup("cushions", np.concatenate(cos), np.concatenate(tris), np.concatenate(nrms), np.concatenate(uvs),
                "cushion")


def slide_driver_seat(det, cush, S2B, dz):
    """move every Details island that lies entirely inside the driver's seat volume (+ the driver cushion) forward"""
    if dz == 0:
        return
    lab = islands(det)
    lo = np.minimum(S2B((-0.42, -0.08, 0.27)), S2B((0.58, -0.66, 1.45)))
    hi = np.maximum(S2B((-0.42, -0.08, 0.27)), S2B((0.58, -0.66, 1.45)))
    fwd = src2glb((dz, 0, 0))
    moved = np.zeros(len(det.co), bool)
    nf = 0
    for l in np.unique(lab):
        f = np.nonzero(lab == l)[0]
        v = np.unique(det.tri[f].reshape(-1))
        c = det.co[v]
        if (c >= lo).all() and (c <= hi).all():
            moved[v] = True
            nf += len(f)
    det.co[moved] += fwd
    det.update()
    half = len(cush.co) // 2                     # first half = driver (built for y = cy first)
    cush.co[:half] += fwd
    Part.update(cush)
    log("driver seat slid forward %.3f m: %d faces" % (dz, nf))


def import_source(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    parts = {}
    for o in bpy.context.scene.objects:
        if o.type == "MESH":
            parts[o.name] = Part(o)
    images = {}
    for m in bpy.data.materials:
        if not m.use_nodes:
            continue
        for nd in m.node_tree.nodes:
            if nd.type == "TEX_IMAGE" and nd.image is not None:
                nm = nd.image.name
                kind = "base" if "BaseColor" in nm else "orm" if "ORM" in nm else "normal" if "Normal" in nm else None
                if kind:
                    images[(m.name, kind)] = nd.image
    log("imported", {k: len(p.tri) for k, p in parts.items()}, "tris total", sum(len(p.tri) for p in parts.values()))
    return parts, images


def img_np(img):
    W, H = img.size
    a = np.empty(W * H * 4, np.float32)
    img.pixels.foreach_get(a)
    return a.reshape(H, W, 4)          # Blender row order: row 0 = bottom (v = 0)


def sample(arr, uv):
    H, W = arr.shape[:2]
    x = np.clip(((uv[..., 0] % 1.0) * W).astype(np.int64), 0, W - 1)
    y = np.clip(((uv[..., 1] % 1.0) * H).astype(np.int64), 0, H - 1)
    return arr[y, x]


# --------------------------------------------------------------------------------------
# visibility
# --------------------------------------------------------------------------------------
def fib_dirs(n):
    i = np.arange(n) + 0.5
    phi = np.arccos(1 - 2 * i / n)
    th = math.pi * (1 + 5 ** 0.5) * i
    return np.stack([np.cos(th) * np.sin(phi), np.sin(th) * np.sin(phi), np.cos(phi)], axis=1)


def make_bvh(parts_masks):
    V, F = [], []
    off = 0
    for p, mask in parts_masks:
        V.append(p.co)
        F.append(p.tri[mask] + off)
        off += len(p.co)
    g = np.array([[-60, -60, -0.004], [60, -60, -0.004], [60, 60, -0.004], [-60, 60, -0.004]])
    V.append(g)
    F.append(np.array([[off, off + 1, off + 2], [off, off + 2, off + 3]]))
    V = np.concatenate(V)
    F = np.concatenate(F)
    return BVHTree.FromPolygons(V.tolist(), F.tolist(), all_triangles=True)


DIRS = fib_dirs(48)
VDIRS = [Vector(d) for d in DIRS]


def side_escapes(rc, c, n, sgn, eps=0.0025):
    o = Vector(c + n * (eps * sgn))
    dn = DIRS @ n * sgn
    for k in np.nonzero(dn > 0.06)[0]:
        if rc(o, VDIRS[k], 60.0)[0] is None:
            return True
    return False


def side_sees(rc, c, n, sgn, points, eps=0.0025):
    o = c + n * (eps * sgn)
    for q in points:
        d = q - o
        L = np.linalg.norm(d)
        if np.dot(d, n) * sgn <= 0.02 * L:
            continue
        hit = rc(Vector(o), Vector(d / L), L)
        if hit[0] is None:
            return True
    return False


def visibility(part, idx, bvh_opaque, bvh_clear, cabin_pts, need_ext=True, use_cabin=True):
    """for faces idx of part: ext = seen from outside with windows opaque; front / back = side seen from
    anywhere (outside through windows, or from the cabin points)."""
    n = len(idx)
    ext = np.zeros(n, bool)
    front = np.zeros(n, bool)
    back = np.zeros(n, bool)
    rco, rcc = bvh_opaque.ray_cast, bvh_clear.ray_cast
    for j, i in enumerate(idx):
        c, nn = part.c[i], part.fn[i]
        if need_ext:
            fo = side_escapes(rco, c, nn, 1.0)
            bo = side_escapes(rco, c, nn, -1.0)
            ext[j] = fo or bo
        else:
            fo = bo = False
        back[j] = bo or side_escapes(rcc, c, nn, -1.0) or (use_cabin and side_sees(rcc, c, nn, -1.0, cabin_pts))
        if back[j]:
            front[j] = fo or side_escapes(rcc, c, nn, 1.0) or side_sees(rcc, c, nn, 1.0, cabin_pts)
        else:
            front[j] = True                      # not needed: keep the source winding
    return ext, front, back


# --------------------------------------------------------------------------------------
# output mesh building
# --------------------------------------------------------------------------------------
class Out:
    """collects triangles (Blender space) for one output object"""

    def __init__(self, name):
        self.name = name
        self.P, self.N, self.U, self.M = [], [], [], []

    def add(self, part, idx, matnames, flip=None, dup=None):
        idx = np.asarray(idx)
        if len(idx) == 0:
            return
        P = part.co[part.tri[idx]]
        N = part.nrm[idx]
        U = part.uv[idx]
        M = np.asarray(matnames, dtype=object)
        if M.ndim == 0 or M.shape == ():
            M = np.array([matnames] * len(idx), dtype=object)
        if flip is not None and flip.any():
            P, N, U = P.copy(), N.copy(), U.copy()
            P[flip] = P[flip][:, ::-1]
            N[flip] = -N[flip][:, ::-1]
            U[flip] = U[flip][:, ::-1]
        self.P.append(P)
        self.N.append(N)
        self.U.append(U)
        self.M.append(M)
        if dup is not None and dup.any():
            # the back-side twin sits 0.4 mm behind the original (never coplanar: no z-fight, no ray-tie)
            fn = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
            fn /= np.maximum(np.linalg.norm(fn, axis=1, keepdims=True), 1e-12)
            self.P.append((P - fn[:, None, :] * 0.0004)[dup][:, ::-1])
            self.N.append(-N[dup][:, ::-1])
            self.U.append(U[dup][:, ::-1])
            self.M.append(M[dup])

    def tris(self):
        return sum(len(p) for p in self.P)

    def build(self, materials, xform=None):
        P = np.concatenate(self.P)
        N = np.concatenate(self.N)
        U = np.concatenate(self.U)
        M = np.concatenate(self.M)
        if xform is not None:
            R, t = xform
            P = P @ R.T + t
            N = N @ R.T
        nt = len(P)
        flat = P.reshape(-1, 3)
        q = np.round(flat / 2e-5).astype(np.int64)
        # share vertices between corners at the same position (AO bake per vertex), but never between a face and
        # its flipped twin: key on position + rough normal direction sign
        ns = np.sign(np.round(N.reshape(-1, 3) * 2)).astype(np.int64)
        key = np.concatenate([q, ns], axis=1)
        _, first, inv = np.unique(key, axis=0, return_index=True, return_inverse=True)
        inv = inv.reshape(-1)
        verts = flat[first]
        names = list(dict.fromkeys(M.tolist()))
        mi = np.array([names.index(m) for m in M], np.int32)
        me = bpy.data.meshes.new(self.name)
        me.vertices.add(len(verts))
        me.vertices.foreach_set("co", verts.astype(np.float32).reshape(-1))
        me.loops.add(nt * 3)
        me.loops.foreach_set("vertex_index", inv.astype(np.int32))
        me.polygons.add(nt)
        me.polygons.foreach_set("loop_start", (np.arange(nt) * 3).astype(np.int32))
        me.polygons.foreach_set("loop_total", np.full(nt, 3, np.int32))
        me.polygons.foreach_set("material_index", mi)
        me.polygons.foreach_set("use_smooth", np.ones(nt, bool))
        uvl = me.uv_layers.new(name="UVMap")
        uvl.data.foreach_set("uv", U.reshape(-1).astype(np.float32))
        for n in names:
            me.materials.append(materials[n])
        me.update(calc_edges=True)
        me.normals_split_custom_set(N.reshape(-1, 3).tolist())
        obj = bpy.data.objects.new(self.name, me)
        bpy.context.scene.collection.objects.link(obj)
        return obj


# --------------------------------------------------------------------------------------
# textures
# --------------------------------------------------------------------------------------
def srgb2lin(c):
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def lin2srgb(c):
    c = np.clip(c, 0, 1)
    return np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)


def down2(a):
    H, W = a.shape[:2]
    return a.reshape(H // 2, 2, W // 2, 2, -1).mean(axis=(1, 3))


def dilate(rgb, mask, iters=12):
    rgb = rgb.copy()
    m = mask.astype(np.float32)
    for _ in range(iters):
        acc = np.zeros_like(rgb)
        cnt = np.zeros(m.shape, np.float32)
        for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0), (1, 1), (-1, -1), (1, -1), (-1, 1)):
            mm = np.roll(np.roll(m, dy, 0), dx, 1)
            acc += np.roll(np.roll(rgb * m[..., None], dy, 0), dx, 1)
            cnt += mm
        grow = (m < 0.5) & (cnt > 0)
        rgb[grow] = acc[grow] / cnt[grow][:, None]
        m = np.where(grow, 1.0, m)
    return rgb


def write_webp(rgb_blender_rows, path, quality=82):
    """(H,W,3) sRGB floats in Blender row order -> WebP (via system python3 + PIL)"""
    H, W = rgb_blender_rows.shape[:2]
    img = bpy.data.images.new("tmp_save", W, H, alpha=False)
    a = np.ones((H, W, 4), np.float32)
    a[..., :3] = rgb_blender_rows
    img.pixels.foreach_set(a.reshape(-1))
    png = path[:-5] + ".png"
    img.filepath_raw = png
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)
    subprocess.check_call(["python3", "-I", "-c", "import sys; from PIL import Image; "
                           "Image.open(sys.argv[1]).convert('RGB').save(sys.argv[2], 'WEBP', quality=%d, method=6)" % quality,
                           png, path])
    os.remove(png)


def process_texture(images, mat, out_name, tex_dir, screen_boxes=()):
    base = img_np(images[(mat, "base")])[..., :3]
    orm = img_np(images[(mat, "orm")])
    nrm = images.get((mat, "normal"))
    lin = srgb2lin(base)
    if nrm is not None:
        nm = img_np(nrm)
        if nm.shape[:2] != base.shape[:2]:
            k = base.shape[0] // nm.shape[0]
            nm = np.repeat(np.repeat(nm, k, 0), k, 1)
        nz = np.clip(nm[..., 2] * 2 - 1, 0, 1)
        nx = nm[..., 0] * 2 - 1
        ny = nm[..., 1] * 2 - 1
        # cavity: tilted normal = bevel / groove -> darker; plus a soft key light from the top of the texture
        cav = np.clip(1.0 - 1.6 * (1.0 - nz), 0.55, 1.0) * np.clip(1.0 + 0.18 * ny - 0.05 * np.abs(nx), 0.8, 1.12)
        lin = lin * cav[..., None]
    for (u0, v0, u1, v1, gain) in screen_boxes:          # displays: brighter, they are lit from inside
        H, W = lin.shape[:2]
        y0, y1 = int(v0 * H), int(math.ceil(v1 * H))
        x0, x1 = int(u0 * W), int(math.ceil(u1 * W))
        lin[y0:y1, x0:x1] = np.clip(lin[y0:y1, x0:x1] * gain, 0, 1)
    used = (orm[..., 1] > 0.004) | (base.max(axis=2) > 0.004)
    rgb = lin2srgb(lin)
    if rgb.shape[0] >= 2048:
        rgb = down2(rgb)
        used = down2(used[..., None].astype(np.float32))[..., 0] > 0.25
    rgb = dilate(rgb, used, iters=10)
    path = os.path.join(tex_dir, out_name + ".webp")
    write_webp(rgb, path)
    log("texture", path, "used %.0f%%" % (100 * used.mean()))
    return path


def orm_buckets(part, idx, images, mat):
    """-> per face (rough, metal) from the ORM map (corner + centre average)"""
    orm = img_np(images[(mat, "orm")])
    uv = part.uv[idx]
    s = sample(orm, uv).mean(axis=1) * 0.6 + sample(orm, uv.mean(axis=1)) * 0.4
    return s[:, 1], s[:, 2]


def bucket_name(rough, metal):
    if metal >= 0.5:
        return "metal" if rough < 0.32 else "metal_satin"
    if rough < 0.22:
        return "gloss"
    if rough < 0.5:
        return "satin"
    if rough < 0.8:
        return "matte"
    return "fabric"


# --------------------------------------------------------------------------------------
# main build
# --------------------------------------------------------------------------------------
def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    opt = {}
    it = iter(argv)
    for a in it:
        if a in ("--src", "--out", "--tex", "--preview", "--samples"):
            opt[a] = next(it)
        elif a.startswith("--"):
            opt[a] = True
    src = opt.get("--src") or os.environ.get("PLAYER_SRC") or os.path.join(
        REPO, "..", "github30", "fable52-ds", "tools", "models", "sources", "hybrid.glb")
    out_dir = opt.get("--out") or os.path.join(REPO, "web", "assets", "models")
    tex_dir = opt.get("--tex") or os.path.join(REPO, "web", "assets", "tex")
    pdir = opt.get("--preview") or "/tmp/player_preview"
    samples = int(opt.get("--samples") or 96)
    os.makedirs(pdir, exist_ok=True)

    parts, images = import_source(src)
    body, det, gls, stw = parts["Body"], parts["Details"], parts["Glass"], parts["Steering"]
    wheels = {k: parts["Wheel_" + k] for k in ("FL", "FR", "RL", "RR")}

    # ---------------------------------------------------------------- orientation / placement checks
    wc = {k: (w.co.min(0) + w.co.max(0)) / 2 for k, w in wheels.items()}
    assert wc["FL"][0] > 0 and wc["FR"][0] < 0, "FL wheel must be on the car's left (+X)"
    assert wc["FL"][1] < wc["RL"][1], "front must face Blender -Y"
    sc = (stw.co.min(0) + stw.co.max(0)) / 2
    rhd = sc[0] < 0
    log("steering wheel centre (GLB) %s -> %s drive" % (r(sc, 3), "RIGHT-HAND" if rhd else "LEFT-HAND"))
    assert rhd, "the source car is not right-hand drive"
    y0 = 0.5 * (wc["FL"][1] + wc["RL"][1])
    zmin = min(w.co[:, 2].min() for w in wheels.values())
    shift = np.array([0.0, -y0, -zmin])
    for p in parts.values():
        p.translate(shift)
    wc = {k: v + shift for k, v in wc.items()}
    log("origin shift", r(shift), "wheelbase", round(float(wc["RL"][1] - wc["FL"][1]), 4))

    def S2B(p):                      # source build coordinates -> placed Blender coordinates
        return src2glb(p) + shift

    cush = seat_cushions(S2B)
    log("synthesised seat cushions", len(cush.tri), "tris")
    slide_driver_seat(det, cush, S2B, DRIVER_SEAT_SLIDE)

    # ---------------------------------------------------------------- steering wheel: rim fit
    stw_isl = islands(stw)
    best = None
    for lab in np.unique(stw_isl):
        f = np.nonzero(stw_isl == lab)[0]
        v = np.unique(stw.tri[f].reshape(-1))
        ext = np.ptp(stw.co[v], axis=0).max()
        if best is None or ext > best[0]:
            best = (ext, v)
    rimv = stw.co[best[1]]
    pivot_b = rimv.mean(axis=0)
    U_, S_, Vt = np.linalg.svd(rimv - pivot_b)
    axis_b = Vt[2]
    if axis_b[1] < 0:                 # towards the driver = rearwards = Blender +Y
        axis_b = -axis_b
    rel = rimv - pivot_b
    rel_in = rel - np.outer(rel @ axis_b, axis_b)
    rad = np.linalg.norm(rel_in, axis=1)
    tube = 0.5 * (np.ptp(rel @ axis_b))
    R_outer = rad.max()
    # lateral (car X) extent of the tube centre circle = 9-and-3 grip radius
    lat = np.abs(rel_in[:, 0])
    R_grip = float(lat.max() - tube)
    hub_err = np.linalg.norm(S2B(SRC["hub"]) - pivot_b)
    log("rim: pivot", r(pivot_b), "axis", r(axis_b), "outer R %.4f tube r %.4f grip R %.4f" % (R_outer, tube, R_grip),
        "| source hub mapping error %.1f mm" % (1000 * hub_err))
    assert hub_err < 0.03, "source coordinate mapping is off"

    # ---------------------------------------------------------------- classify faces
    # viewpoints inside the cabin (both front seats, rear bench, centre, footwells) for the back-face test
    eye_guess = [S2B((0.02, s, 1.18)) for s in (-0.37, 0.37)] + [S2B((-0.75, s, 1.12)) for s in (-0.37, 0.37)] + \
                [S2B((0.35, 0.0, 0.95)), S2B((-0.25, 0.0, 1.1)), S2B((0.6, -0.37, 0.7)), S2B((0.6, 0.37, 0.7))]
    cabin_pts = np.array(eye_guess)
    is_glass = np.isin(gls.mname, GLASS_MATS)
    occl = [(body, np.ones(len(body.tri), bool)), (det, np.ones(len(det.tri), bool)), (stw, np.ones(len(stw.tri), bool)),
            (cush, np.ones(len(cush.tri), bool))]
    occl += [(w, np.ones(len(w.tri), bool)) for w in wheels.values()]
    bvh_opaque = make_bvh(occl + [(gls, np.ones(len(gls.tri), bool))])
    bvh_clear = make_bvh(occl + [(gls, ~is_glass)])
    log("visibility: Details", len(det.tri), "faces ...")
    d_ext, d_front, d_back = visibility(det, np.arange(len(det.tri)), bvh_opaque, bvh_clear, cabin_pts)
    log("Details: exterior %d interior %d | back seen %d (flip %d, both %d)" % (
        d_ext.sum(), (~d_ext).sum(), d_back.sum(), (d_back & ~d_front).sum(), (d_back & d_front).sum()))
    log("visibility: Body", len(body.tri), "faces ...")
    _, b_front, b_back = visibility(body, np.arange(len(body.tri)), bvh_opaque, bvh_clear, cabin_pts, need_ext=False,
                                use_cabin=False)
    log("Body: back seen %d (flip %d, both %d)" % (b_back.sum(), (b_back & ~b_front).sum(), (b_back & b_front).sum()))

    # ---------------------------------------------------------------- materials
    MAT = {}

    def mat(name, **kw):
        if name not in MAT:
            MAT[name] = ux.make_material(name, **kw)
        return name

    def textured(prefix, part, idx, srcmat):
        rough, metal = orm_buckets(part, idx, images, srcmat)
        names = np.empty(len(idx), dtype=object)
        groups = {}
        for j in range(len(idx)):
            b = bucket_name(rough[j], metal[j])
            groups.setdefault(b, []).append(j)
        for b, js in groups.items():
            js = np.array(js)
            nm = "%s_%s" % (prefix, b)
            rr = float(np.clip(np.median(rough[js]), 0.05, 1.0))
            if b == "fabric":
                rr = 0.95
            mat(nm, kind="opaque", color=(1, 1, 1, 1), roughness=round(rr, 3),
                metallic=1.0 if b.startswith("metal") else 0.0, texture=TEXSETS[srcmat])
            names[js] = nm
        return names

    # paint
    mat("paint", kind="paint", color=(1, 1, 1, 1), roughness=0.3, metallic=0.0, texture="car_paint")
    # glass
    mat("glass", kind="glass", color=(0.03, 0.04, 0.045, 0.22), roughness=0.03)
    mat("glass_tint", kind="glass", color=(0.012, 0.016, 0.016, 0.6), roughness=0.03)
    mat("lamp_cover", kind="glass", color=(0.25, 0.27, 0.28, 0.1), roughness=0.02)
    mat("cushion", kind="opaque", color=(0.075, 0.075, 0.08, 1), roughness=0.95)
    mat("mirror", kind="opaque", color=(0.62, 0.64, 0.66, 1), roughness=0.03, metallic=1.0)
    mat("mirror_in", kind="opaque", color=(0.62, 0.64, 0.66, 1), roughness=0.03, metallic=1.0)
    LAMP = dict(
        headlight=dict(color=(0.78, 0.8, 0.84, 1), roughness=0.08, metallic=0.4, emissive=(1.0, 0.96, 0.88)),
        reverse=dict(color=(0.78, 0.8, 0.84, 1), roughness=0.08, metallic=0.4, emissive=(1.0, 1.0, 1.0)),
        taillight=dict(color=(0.32, 0.006, 0.006, 1), roughness=0.08, emissive=(1.0, 0.035, 0.02)),
        brakelight=dict(color=(0.32, 0.006, 0.006, 1), roughness=0.08, emissive=(1.0, 0.03, 0.02)),
    )
    for k in ("fl", "fr", "rl", "rr"):
        LAMP["indicator_" + k] = dict(color=(0.6, 0.2, 0.012, 1), roughness=0.08, emissive=(1.0, 0.42, 0.02))
    for k, d in LAMP.items():
        mat(k, kind="emissive", **d)
    mat("cluster", kind="emissive", color=(1, 1, 1, 1), roughness=0.12, emissive=(0.05, 0.055, 0.06), texture="car_cabin")
    mat("screen", kind="emissive", color=(1, 1, 1, 1), roughness=0.08, emissive=(0.05, 0.055, 0.065), texture="car_cabin")

    out_body, out_int = Out("car_body"), Out("car_interior")
    # body paint
    out_body.add(body, np.arange(len(body.tri)), "paint", flip=b_back & ~b_front, dup=b_back & b_front)
    # glass + lenses
    gl_isl = islands(gls)
    gnames = np.empty(len(gls.tri), dtype=object)
    lamp_report = {}
    for lab in np.unique(gl_isl):
        f = np.nonzero(gl_isl == lab)[0]
        m = gls.mname[f[0]]
        cb = b2c(gls.c[f].mean(axis=0))                   # contract space centroid
        ext_c = b2c(np.ptp(gls.co[gls.tri[f].reshape(-1)], axis=0))
        if m == "M_glass_window":
            # front door glass stays light (Japanese law: >= 70 % transmission); rear side / back glass tinted
            nm = "glass" if (abs(cb[0]) > 0.55 and cb[2] > 0.15) else "glass_tint"
        elif m == "M_glass_clear":
            nm = "glass" if abs(ext_c).max() > 0.6 else "lamp_cover"
        elif m == "M_lens_clear":
            nm = "headlight" if cb[2] > 0 else "reverse"
        elif m == "M_lens_amber":
            nm = "indicator_%s%s" % ("f" if cb[2] > 0 else "r", "l" if cb[0] > 0 else "r")
        elif m == "M_lens_red":
            hm = abs(cb[0]) < 0.25 and cb[1] > 1.0
            nm = "brakelight" if (hm or abs(cb[0]) > 0.55) else "taillight"
        else:
            nm = "glass"
        gnames[f] = nm
        lamp_report.setdefault(nm, []).append(r(cb, 2))
    for k, v in sorted(lamp_report.items()):
        log("glass/lamp", k, len(v), v[:6])
    out_body.add(gls, np.arange(len(gls.tri)), gnames)

    # Details: exterior / interior, textured buckets, mirrors, displays
    is_mirror = det.mname == "M_mirror"
    scr = screen_faces(det, S2B)
    for part_ext, out, pre in ((True, out_body, "ext"), (False, out_int, "int")):
        sel = (d_ext == part_ext)
        for srcmat in ("M_Details", "M_Details2"):
            idx = np.nonzero(sel & (det.mname == srcmat) & ~scr["any"])[0]
            if len(idx):
                names = textured("%s_%s" % (pre, "d1" if srcmat == "M_Details" else "d2"), det, idx, srcmat)
                out.add(det, idx, names, flip=d_back[idx] & ~d_front[idx], dup=d_back[idx] & d_front[idx])
        idx = np.nonzero(sel & is_mirror)[0]
        out.add(det, idx, "mirror" if part_ext else "mirror_in", flip=d_back[idx] & ~d_front[idx],
                dup=d_back[idx] & d_front[idx])
    out_int.add(cush, np.arange(len(cush.tri)), "cushion")
    for k in ("cluster", "screen"):
        idx = np.nonzero(scr[k])[0]
        out_int.add(det, idx, k)
        log("display", k, len(idx), "faces")

    # steering wheel -> own mesh (double sided: tiny)
    out_st = Out("car_steering")
    names = textured("sw", stw, np.arange(len(stw.tri)), "M_Details")
    out_st.add(stw, np.arange(len(stw.tri)), names)
    # wheel
    out_wh = Out("car_wheel")
    wfl = wheels["FL"]
    wn = textured("wheel", wfl, np.arange(len(wfl.tri)), "M_Wheels")
    out_wh.add(wfl, np.arange(len(wfl.tri)), wn)

    # ---------------------------------------------------------------- anchors (contract space)
    A = measure_anchors(parts, wc, pivot_b, axis_b, R_grip, tube, S2B, det, gls, bvh_clear, is_mirror, d_ext)

    # ---------------------------------------------------------------- build Blender objects
    ob_body = out_body.build(MAT)
    ob_int = out_int.build(MAT)
    ob_st_world = out_st.build(MAT)
    ob_wheels = []
    for k, w in wheels.items():
        o = Out("wheel_" + k)
        o.add(w, np.arange(len(w.tri)), wn)
        ob_wheels.append(o.build(MAT))
    log("objects built: body %d int %d steer %d wheel %d tris" % (out_body.tris(), out_int.tris(), out_st.tris(), out_wh.tris()))

    # ---------------------------------------------------------------- AO bake (Cycles, vertex colours)
    glass_names = {"glass", "glass_tint", "lamp_cover"}
    bake_ao([ob_body, ob_int, ob_st_world], [ob_body, ob_int, ob_st_world] + ob_wheels, samples=samples, dist=0.55,
            white_mats=glass_names | set(LAMP) | {"cluster", "screen"})
    # lone wheel (self occlusion only: it spins)
    ob_wheel = out_wh.build(MAT)
    for o in ob_wheels:
        o.hide_render = True
    ob_body.hide_render = ob_int.hide_render = ob_st_world.hide_render = True
    bake_ao([ob_wheel], [ob_wheel], samples=samples, dist=0.25)
    ob_body.hide_render = ob_int.hide_render = ob_st_world.hide_render = False

    # ---------------------------------------------------------------- local frames for steering / wheel
    piv_c = b2c(pivot_b)
    ax_c = b2c(axis_b)
    ax_c /= np.linalg.norm(ax_c)
    sy = np.array([0, 1.0, 0]) - ax_c * ax_c[1]
    sy /= np.linalg.norm(sy)
    sx = np.cross(sy, ax_c)
    Rl = np.stack([sx, sy, ax_c], axis=1)                  # local -> car
    # Blender-space transform taking the world-placed steering into Blender coordinates of the local frame
    C = np.array([[1, 0, 0], [0, 0, -1], [0, 1, 0]], np.float64)   # car -> blender
    Mst = C @ Rl.T @ C.T
    T = np.eye(4)
    T[:3, :3] = Mst
    T[:3, 3] = -Mst @ pivot_b
    ob_st_world.data.transform(Matrix(T.tolist()))
    ob_st_world.data.update()
    wcen = wc["FL"]
    Tw = np.eye(4)
    Tw[:3, 3] = -wcen
    ob_wheel.data.transform(Matrix(Tw.tolist()))
    ob_wheel.data.update()

    # ---------------------------------------------------------------- textures
    boxes = screen_uv_boxes(det, scr)
    process_texture(images, "M_Paint", "car_paint", tex_dir)
    process_texture(images, "M_Details", "car_details", tex_dir)
    process_texture(images, "M_Details2", "car_cabin", tex_dir, screen_boxes=boxes)
    process_texture(images, "M_Wheels", "car_wheels", tex_dir)

    # ---------------------------------------------------------------- export
    dims = A.pop("_dims")
    extra_plan = A.pop("_plan")
    extra = {"dims": dims, "steering_diameter": round(2 * (R_grip + tube), 4), "steering_grip_radius": round(R_grip, 4),
             "steering_tube_radius": round(tube, 4), "source": "fable52-ds tools/models/sources/hybrid.glb (user's repo), "
             "imported by tools/blender/car/import_player_ds.py"}
    extra.update(extra_plan)
    order_body = ["paint"]
    stats = {}
    stats["car_body"] = ux.export_umsh(os.path.join(out_dir, "car_body.umsh"), [ob_body], anchors=A, extra=extra,
                                       material_order=order_body)
    stats["car_interior"] = ux.export_umsh(os.path.join(out_dir, "car_interior.umsh"), [ob_int], anchors=A)
    stats["car_steering"] = ux.export_umsh(os.path.join(out_dir, "car_steering.umsh"), [ob_st_world],
                                           extra={"pivot": r(piv_c), "axis": r(ax_c), "grip_radius": round(R_grip, 4)})
    stats["car_wheel"] = ux.export_umsh(os.path.join(out_dir, "car_wheel.umsh"), [ob_wheel],
                                        extra={"radius": round(float(dims["wheelRadius"]), 4)})
    for k, s in stats.items():
        e, w, _ = uv_.validate(s["path"], quiet=True)
        log("validate", k, "tris", s["triangles"], "errors", e, "warnings", w[:3])
    log("TOTAL tris", sum(s["triangles"] for s in stats.values()))
    write_plan(A, dims, extra, R_grip, tube)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(pdir, "player_car.blend"))
    log("done")


# --------------------------------------------------------------------------------------
def islands(part):
    co = part.co
    q = np.round(co / 1e-5).astype(np.int64)
    _, vid = np.unique(q, axis=0, return_inverse=True)
    vid = vid.reshape(-1)
    par = np.arange(vid.max() + 1)

    def find(a):
        while par[a] != a:
            par[a] = par[par[a]]
            a = par[a]
        return a
    T = vid[part.tri]
    for a, b, c in T:
        ra, rb, rc = find(a), find(b), find(c)
        par[rb] = ra
        par[find(rc)] = ra
    return np.array([find(v) for v in T[:, 0]])


def screen_faces(det, S2B):
    """display quads: faces on the plane of the meter / centre screen slabs (source interior.py), facing the cabin"""
    out = {}
    specs = {"cluster": (SRC["meter"], (-math.cos(math.radians(20)), 0, math.sin(math.radians(20))), 0.186, 0.058),
             "screen": (SRC["cscreen"], (-0.965, -0.10, 0.24), 0.292, 0.118)}
    anym = np.zeros(len(det.tri), bool)
    for k, (c, n, w, h) in specs.items():
        n = np.array(n, np.float64)
        n /= np.linalg.norm(n)
        nb = src2glb(n)
        cb = S2B(c)
        ev = np.array([0, 0, 1.0]) - nb * nb[2]
        ev /= np.linalg.norm(ev)
        eu = np.cross(ev, nb)
        d = det.c - cb
        on = (np.abs(d @ nb) < 0.0003) & (np.abs(d @ eu) < w / 2 + 0.002) & (np.abs(d @ ev) < h / 2 + 0.002) & \
             (det.fn @ nb > 0.9)
        out[k] = on
        anym |= on
    out["any"] = anym
    return out


def screen_uv_boxes(det, scr):
    boxes = []
    for k in ("cluster", "screen"):
        idx = np.nonzero(scr[k])[0]
        if not len(idx):
            continue
        uv = det.uv[idx].reshape(-1, 2) % 1.0
        mn, mx = uv.min(0), uv.max(0)
        boxes.append((mn[0], mn[1], mx[0], mx[1], 1.6))
    return boxes


def ray_hit(bvh, o, d, dist=3.0):
    d = np.asarray(d, np.float64)
    d = d / np.linalg.norm(d)
    h = bvh.ray_cast(Vector(o), Vector(d), dist)
    return None if h[0] is None else np.array(h[0])


def measure_anchors(parts, wc, pivot_b, axis_b, R_grip, tube, S2B, det, gls, bvh, is_mirror, d_ext):
    A = {}
    names = {"FL": "wheel_fl", "FR": "wheel_fr", "RL": "wheel_rl", "RR": "wheel_rr"}
    for k, n in names.items():
        A[n] = r(b2c(wc[k]))
    A["steering_pivot"] = r(b2c(pivot_b))
    ax = b2c(axis_b)
    A["steering_axis"] = r(ax / np.linalg.norm(ax))
    # ---- seats: cushion top under the H-point, backrest behind it (ray casts against the real seat mesh)
    plan = {}
    for side, sgn in (("driver", -1), ("passenger", 1)):
        cx, cy, zc = SRC["seat_d"]
        y = abs(cy) * sgn                                               # build y = car left
        top = ray_hit(bvh, S2B((cx + 0.13, y, 1.0)), (0, 0, -1), 1.0)   # cushion top, 0.13 m ahead of its rear edge
        topc = b2c(top)
        hip = np.array([topc[0], topc[1] + HIP_ABOVE_CUSHION, topc[2]])
        back = ray_hit(bvh, c2b(hip + np.array([0, 0, 0.35])), c2b(np.array([0, 0, -1.0])), 1.0)   # backrest front
        hip[2] = b2c(back)[2] + 0.135
        top2 = ray_hit(bvh, c2b(hip + np.array([0, 0.3, 0])), (0, 0, -1), 1.0)
        hip[1] = b2c(top2)[1] + HIP_ABOVE_CUSHION
        bz = back
        # eye: 0.67 m above the H-point, 0.10 m behind it (seat back 22-24 deg)
        # (the roof is low: keep >= HEADROOM between the eye and the liner, so the head + hair clears it)
        eye = hip + np.array([0.0, 0.67, -0.10])
        liner = b2c(ray_hit(bvh, c2b(np.array([eye[0], 1.0, eye[2]])), (0, 0, 1), 1.0))[1]
        eye[1] = min(eye[1], liner - HEADROOM)
        log(side, "cushion", r(topc), "backrest", r(b2c(back)), "hip", r(hip), "eye", r(eye))
        roof = ray_hit(bvh, c2b(eye), (0, 0, 1), 1.0)
        head = b2c(roof)[1] - eye[1]
        A[side + "_hip"] = r(hip)
        A[side + "_eye"] = r(eye)
        plan[side + "_cushion_y"] = round(float(b2c(top2)[1]), 4)
        plan[side + "_headroom_above_eye"] = round(float(head), 4)
        log("%s: cushion top y %.3f, backrest z %.3f -> hip %s eye %s, liner %.3f above the eye" % (
            side, b2c(top2)[1], b2c(bz)[2], r(hip, 3), r(eye, 3), head))
    # ---- pedals: centre of the pedal pad face (pads are 12 mm thick, tilted 25 deg)
    tilt = math.radians(25)
    face_off = np.array([-math.cos(tilt), 0, math.sin(tilt)]) * 0.006
    for k in ("pedal_accel", "pedal_brake"):
        p = np.array(SRC[k]) + face_off
        A[k] = r(b2c(S2B(p)))
    # left foot rest: floor / toe board left of the brake pedal
    fx, fy = 0.62, -0.235                       # left of the brake pedal, clear of the console side (y -0.11)
    hit = ray_hit(bvh, S2B((fx, fy, 0.6)), (0, 0, -1), 1.0)
    fwd = ray_hit(bvh, S2B((0.5, fy, 0.34)), src2glb((1, 0, 0)), 1.0)
    dp = b2c(fwd) + np.array([0, 0.012, -0.055]) if fwd is not None else b2c(hit) + np.array([0, 0.06, 0])
    A["dead_pedal"] = r(dp)
    fl = ray_hit(bvh, S2B((0.62, -0.47, 0.6)), (0, 0, -1), 1.0)
    A["heel_point_accel"] = r(b2c(fl))
    A["gear_lever"] = r(b2c(S2B(np.array(SRC["shifter"]) + np.array([0, 0, 0.025]))))
    A["handbrake"] = r(b2c(S2B((0.30, 0.04, 0.634))))
    A["cluster_center"] = r(b2c(S2B(SRC["meter"])))
    A["screen_center"] = r(b2c(S2B(SRC["cscreen"])))
    A["mirror_in"] = r(b2c(S2B(SRC["imirror"])))
    mi = np.nonzero(is_mirror & d_ext)[0]
    mc = b2c(det.c[mi])
    for nm, s in (("mirror_l", 1), ("mirror_r", -1)):
        sel = mc[:, 0] * s > 0.5
        A[nm] = r(mc[sel].mean(axis=0))
    # ---- dims
    allco = np.concatenate([parts[k].co for k in ("Body", "Details", "Glass")])
    bodyco = parts["Body"].co
    c_all = b2c(allco)
    c_body = b2c(bodyco)
    wr = float(np.ptp(parts["Wheel_FL"].co[:, 2]) / 2)
    dims = {"length": round(float(np.ptp(c_body[:, 2])), 4), "width": round(float(np.ptp(c_body[:, 0])), 4),
            "width_mirrors": round(float(np.ptp(c_all[:, 0])), 4), "height": round(float(c_all[:, 1].max()), 4),
            "wheelbase": round(float(A["wheel_fl"][2] - A["wheel_rl"][2]), 4),
            "track": round(float(A["wheel_fl"][0] - A["wheel_fr"][0]), 4), "track_rear": round(float(A["wheel_rl"][0] - A["wheel_rr"][0]), 4),
            "wheelRadius": round(wr, 4), "front_z": round(float(c_body[:, 2].max()), 4), "rear_z": round(float(c_body[:, 2].min()), 4)}
    # roof liner and door trim near the driver
    eye = np.array(A["driver_eye"])
    up = ray_hit(bvh, c2b(eye), (0, 0, 1), 1.0)
    side = ray_hit(bvh, c2b(eye - np.array([0, 0.45, 0])), (-1, 0, 0), 1.5)
    plan["roof_inner_y"] = round(float(b2c(up)[1]), 4)
    plan["door_inner_x"] = round(float(abs(b2c(side)[0])), 4)
    A["_dims"] = dims
    A["_plan"] = plan
    for k, v in A.items():
        if not k.startswith("_"):
            log("anchor %-18s %s" % (k, v))
    log("dims", dims)
    return A


def write_plan(A, dims, extra, R_grip, tube):
    piv = np.array(A["steering_pivot"])
    ax = np.array(A["steering_axis"])
    sy = np.array([0, 1.0, 0]) - ax * ax[1]
    sy /= np.linalg.norm(sy)
    tilt = math.degrees(math.acos(max(-1, min(1, sy[1]))))
    plan = {
        "_note": "Player car = fable52-ds hybrid (the user's repo, tools/models/sources/hybrid.glb), imported by "
                 "tools/blender/car/import_player_ds.py which MEASURES these values from the model and rewrites this file. "
                 "Car model space: metres, +Y up, +Z forward, +X = car LEFT. RHD: driver at x<0. The character pose "
                 "(tools/blender/char/07_pose.py) is built around them.",
        "_previous": "Until 2026-12 the procedural car (build_*.py, 3.995 m) used: driver_hip [-0.36,0.55,0.05], "
                     "driver_eye [-0.36,1.17,-0.03], steering_pivot [-0.36,0.90,0.47], axis [0,0.4226,-0.9063].",
        "dims": dims,
    }
    for k in ("driver_hip", "driver_eye", "passenger_hip", "passenger_eye", "steering_pivot", "steering_axis"):
        plan[k] = A[k]
    grips = [r(piv + np.array([s * R_grip, 0, 0])) for s in (1, -1)]
    plan["steering_note"] = ("steering mesh local +Z (rotation axis, pointing at the driver) -> steering_axis; local +Y "
                             "(top of rim) -> car %s; local +X -> car -X (driver's right hand side). Wheel plane tilted "
                             "%.1f deg from vertical. Rim outer diameter %.3f m, tube radius %.4f m, grip-centre radius "
                             "(9 and 3 o'clock) %.4f m. 9-and-3 grips in car space: left hand (car +X side) at %s, right "
                             "hand at %s." % (r(sy), tilt, extra["steering_diameter"], tube, R_grip, grips[0], grips[1]))
    plan["steering_diameter"] = extra["steering_diameter"]
    plan["steering_grip_radius"] = round(R_grip, 4)
    plan["steering_tube_radius"] = round(tube, 4)
    plan["steering_rim_up"] = r(sy)
    plan["seat"] = {
        "back_angle_deg_from_vertical": 22, "cushion_top_y_at_hip": extra.get("driver_cushion_y"),
        "cushion_tilt_deg": 5, "floor_y": 0.265,
        "cushion_note": "source seat (fable52-ds interior.py seat()): cushion 0.50 m long, 0.40 m wide insert + bolsters, "
                        "seat width 0.50 m centred on x = -0.37 (driver) / +0.37 (passenger); H-point 0.095 m above the "
                        "cushion surface and 0.135 m in front of the backrest surface",
        "backrest_note": "backrest leans back 22 deg, 0.60 m tall, headrest above",
    }
    for k in ("pedal_accel", "pedal_brake", "dead_pedal", "heel_point_accel", "gear_lever", "handbrake", "cluster_center",
              "screen_center", "mirror_l", "mirror_r", "mirror_in", "wheel_fl", "wheel_fr", "wheel_rl", "wheel_rr"):
        plan[k] = A[k]
    plan["roof_inner_y"] = extra.get("roof_inner_y")
    plan["door_inner_x"] = extra.get("door_inner_x")
    plan["headroom_above_driver_eye"] = extra.get("driver_headroom_above_eye")
    p = os.path.join(HERE, "anchors_plan.json")
    with open(p, "w") as f:
        json.dump(plan, f, indent=1)
    log("wrote", p)


def despeckle(me, ao, iters=3, tol=0.08):
    """vertex AO outliers (single vertices that start their rays under a nearby panel / gap strip show up as dark
    triangular smudges on big flat panels): lift a vertex to its neighbours' mean minus tol when it is darker"""
    e = np.empty(len(me.edges) * 2, np.int32)
    me.edges.foreach_get("vertices", e)
    e = e.reshape(-1, 2)
    ao = ao.astype(np.float64).copy()
    for _ in range(iters):
        acc = np.zeros(len(ao))
        cnt = np.zeros(len(ao))
        np.add.at(acc, e[:, 0], ao[e[:, 1]])
        np.add.at(acc, e[:, 1], ao[e[:, 0]])
        np.add.at(cnt, e[:, 0], 1)
        np.add.at(cnt, e[:, 1], 1)
        mean = np.where(cnt > 0, acc / np.maximum(cnt, 1), ao)
        ao = np.maximum(ao, mean - tol)
    return ao.astype(np.float32)


def bake_ao(targets, occluders, samples=64, dist=0.5, white_mats=(), floor=0.18, gamma=0.85):
    """Cycles AO -> 'Col' (point colour attribute) of each target; faces whose material is in white_mats get 1.0"""
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = samples
    sc.render.threads_mode = "FIXED"
    sc.render.threads = 2
    if sc.world is None:
        sc.world = bpy.data.worlds.new("bake")
    sc.world.light_settings.distance = dist
    keep = set(o.name for o in occluders)
    hidden = []
    for o in sc.objects:
        if o.type == "MESH" and o.name not in keep and not o.hide_render:
            o.hide_render = True
            hidden.append(o)
    # glass is transparent for the AO: move glass faces out of the way by hiding? -> handled by baking glass-free copies
    for t in targets:
        me = t.data
        ca = me.color_attributes.get("Col") or me.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
        me.color_attributes.active_color = ca
    # temporarily remove glass faces from occlusion: split them into a separate hidden object
    tmp = []
    for t in list(occluders):
        gi = [i for i, s in enumerate(t.material_slots) if s.material and s.material.get("kind") == "glass"]
        if not gi:
            continue
        mi = np.empty(len(t.data.polygons), np.int32)
        t.data.polygons.foreach_get("material_index", mi)
        if not np.isin(mi, gi).any():
            continue
        tmp.append((t, gi))
    # Cycles: make glass materials fully transparent during the bake (AO ignores shaders, so use a holdout trick:
    # AO rays do hit transparent surfaces; instead we bake with a copy that has no glass faces)
    copies = {}
    for t, gi in tmp:
        c = t.copy()
        c.data = t.data.copy()
        sc.collection.objects.link(c)
        import bmesh
        bm = bmesh.new()
        bm.from_mesh(c.data)
        bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.material_index in gi], context="FACES")
        bm.to_mesh(c.data)
        bm.free()
        t.hide_render = True
        copies[t.name] = c
    for t in targets:
        tgt = copies.get(t.name, t)
        if tgt is not t:
            # bake on the glass-free copy, transfer by vertex index is impossible -> bake the original with the
            # original hidden from occlusion is not possible either; so bake the copy and map by position
            pass
        bpy.ops.object.select_all(action="DESELECT")
        tgt.hide_render = False
        tgt.select_set(True)
        bpy.context.view_layer.objects.active = tgt
        me = tgt.data
        ca = me.color_attributes.get("Col") or me.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
        me.color_attributes.active_color = ca
        t1 = time.time()
        bpy.ops.object.bake(type="AO", target="VERTEX_COLORS")
        log("AO bake", t.name, len(me.vertices), "verts %.1fs" % (time.time() - t1))
        n = len(me.vertices)
        c = np.empty(n * 4, np.float32)
        ca.data.foreach_get("color", c)
        ao = c.reshape(n, 4)[:, 0]
        if tgt is not t:
            # map copy vertices -> original vertices by exact position (copy keeps the same coordinates)
            co_c = np.empty(n * 3, np.float32)
            me.vertices.foreach_get("co", co_c)
            no = len(t.data.vertices)
            co_o = np.empty(no * 3, np.float32)
            t.data.vertices.foreach_get("co", co_o)
            kc = {tuple(v): a for v, a in zip(np.round(co_c.reshape(-1, 3) / 2e-5).astype(np.int64).tolist(), ao)}
            ao = np.array([kc.get(tuple(v), 1.0) for v in np.round(co_o.reshape(-1, 3) / 2e-5).astype(np.int64).tolist()],
                          np.float32)
        me_o = t.data
        ao = despeckle(me_o, ao)
        val = floor + (1 - floor) * np.clip(ao, 0, 1) ** gamma
        if white_mats:
            wi = [i for i, s in enumerate(t.material_slots) if s.material and s.material.name in white_mats]
            if wi:
                mi = np.empty(len(me_o.polygons), np.int32)
                me_o.polygons.foreach_get("material_index", mi)
                lv = np.empty(len(me_o.loops), np.int32)
                me_o.loops.foreach_get("vertex_index", lv)
                ls = np.empty(len(me_o.polygons), np.int32)
                me_o.polygons.foreach_get("loop_start", ls)
                wf = np.isin(mi, wi)
                wv = lv[(ls[wf][:, None] + np.arange(3)[None, :]).reshape(-1)]
                val[wv] = 1.0
        col = np.ones((len(val), 4), np.float32)
        col[:, :3] = val[:, None]
        cao = me_o.color_attributes.get("Col") or me_o.color_attributes.new("Col", "FLOAT_COLOR", "POINT")
        cao.data.foreach_set("color", col.reshape(-1))
        me_o.color_attributes.active_color = cao
    for t, gi in tmp:
        t.hide_render = False
        c = copies[t.name]
        bpy.data.objects.remove(c)
    for o in hidden:
        o.hide_render = False


if __name__ == "__main__":
    main()
