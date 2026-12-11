"""NPC traffic vehicles from the high-detail fable52-ds models -> web/assets/models/npc_<key>[_far].umsh

    /opt/blender/blender -b -P tools/blender/traffic/import_ds.py -- [all|hybrid kei taxi minivan bus evbus truck_m truck_l police firetruck st162]
        [--ds <fable52-ds repo>] [--gpt <gpt62-astra-vs-fable52 repo>] [--out web/assets/models]
        [--tex web/assets/tex] [--preview <dir>] [--norender]

Sources (the user's own repositories, cloned next to this one by default):
  fable52-ds  tools/models/sources/<key>.glb: regular traffic (procedurally built by that repo's
              tools/models/build/<key>/ scripts; fictional plates, no badges or brand lettering)
  gpt62-astra-vs-fable52: police car (大阪府警) and fire engines (大阪市消防局), imported WITH their markings at the
              user's request.  ST162 is CC BY-SA 4.0 (attribution in its sidecar "dims.licence"); its
              markings atlas has the HINO / BRIDGESTONE lettering and the real plate removed here.
Every kind bakes its exterior base colour x ambient occlusion into a 1024^2 WebP (npc_<key>.webp; the taxi
shares npc_hybrid.webp, its paint is tinted per instance by the engine like every non-emergency kind, so the
paint areas of these textures stay the neutral grey / white of the source paint).  ST162 also keeps its
alpha-masked decal faces, whose (blanked) markings atlas is downscaled into the top band of npc_livery.webp.
Run hybrid before (or together with) taxi.

Per vehicle:
  1. import the GLB, join all parts, orient (front = side away from the red lenses) and place in contract
     space: metres, Y up, +Z forward, +X = vehicle's LEFT, origin on the ground at the CENTRE OF THE
     LENGTH (not the wheelbase centre: the sim positions NPCs by their length centre and uses symmetric
     half-length boxes for following distance / collisions, so this keeps the visual and sim boxes aligned;
     for cars the two points are within a few cm).
  2. visibility by ray casting from every face (escape test against all geometry + a ground plane):
       exterior  = visible from outside with the windows treated as opaque -> kept
       cabin     = only visible through the windows -> kept as a dark low-poly "interior silhouette"
       hidden    = everything else (inside of the cabin floor, lamp backs, wheel insides ...) -> dropped
  3. per-face linear base colour x ORM ambient occlusion sampled from the textures (reference colours for the
     cabin / non-textured parts), metallic / roughness from the ORM map pick the output material bucket.
     Lamp lenses + the clear lamp covers above them become emissive head / indicator / tail lights.
  4. quadric decimation to the traffic budget (near LOD, ~30k triangles for cars, ~40k for buses / trucks),
     UVs for the textured faces (smart projection + concave repack; mirror-symmetric kinds share the texels of
     both sides; tiny islands become flat palette cells) and a closest-surface bake of the high-poly base
     colour x AO into them; the vertex colour of textured faces keeps only a weak smooth AO.
     A second, much lighter far LOD (no cabin, opaque dark glass, untextured: vertex colours = base colour
     x AO, decimated from a copy without the UV seams) for distant instances and shadows.
  5. export with tools/blender/umsh_export.py, validate, re-import the written UMSH and render previews.

Textures: 11 1024² WebP layers (npc_hybrid kei minivan bus evbus truck_m truck_l police firetruck st162 livery).
Roof beacons (police / fire, found by height) get the emissive material "beacon", which the engine flashes.
ST162 has no far LOD (decimating its thin parts further breaks it); the engine uses the near mesh at distance.
"taxi" = the hybrid with a roof lamp (andon); its body colour comes from the engine's per-instance tint.
"""
import math
import os
import sys
import time

import bmesh
import bpy
import numpy as np
from mathutils import Matrix, Vector
from mathutils.bvhtree import BVHTree
from mathutils.kdtree import KDTree

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "tools", "blender"))
sys.path.insert(0, os.path.join(REPO, "tools", "blender", "car"))
import umsh_export as ux  # noqa: E402
import umsh_validate as uv_  # noqa: E402

DS = "fable52-ds"         # tools/models/sources/<name>.glb of the user's fable52-ds repository
GPT = "gpt62"            # the user's gpt62-astra-vs-fable52 repository (police / fire engines)
# near / far: triangle budgets of the two LODs, cabin: budget of the dark interior silhouette (part of near)
# Near budgets are sized for close-up viewing (3-15 m; the engine switches to the far LOD at 55 m).
# Every kind bakes its exterior base colour x AO into its own 1024^2 texture (taxi shares the hybrid's: same
# decimated shell -> same UVs; the paint areas stay neutral grey there, the engine tints `paint` per instance).
SPEC = {
    "hybrid": dict(repo=DS, src="tools/models/sources/hybrid.glb", mirror=True, near=30000, far=2200, cabin=1000),
    "kei": dict(repo=DS, src="tools/models/sources/kei.glb", mirror=True, near=28000, far=2000, cabin=900),
    "taxi": dict(repo=DS, src="tools/models/sources/hybrid.glb", near=30000, far=2200, cabin=1000, taxi=True, mirror=True,
                 texture="npc_hybrid"),
    "minivan": dict(repo=DS, src="tools/models/sources/minivan.glb", mirror=True, near=32000, far=2300, cabin=1200),
    "bus": dict(repo=DS, src="tools/models/sources/bus.glb", mirror=True, near=40000, far=3000, cabin=2400),
    "evbus": dict(repo=DS, src="tools/models/sources/evbus.glb", near=40000, far=2800, cabin=1800),
    "truck_m": dict(repo=DS, src="tools/models/sources/truck_m.glb", near=38000, far=2700, cabin=600),
    "truck_l": dict(repo=DS, src="tools/models/sources/truck_l.glb", mirror=True, near=40000, far=3200, cabin=600),
    # emergency vehicles keep their livery and markings (lettering there is modelled geometry)
    "police": dict(repo=GPT, src="police_crown_3d_fable52/export/game/police_crown_osaka_game.glb",
                   near=32000, far=2600, cabin=1000, beacon_z=1.66),
    "firetruck": dict(repo=GPT, src="fire_truck_3d_fable52/export/game/fire_truck_osaka_st_game.glb",
                      near=40000, far=4000, cabin=800, beacon_z=2.45),
    # ST 162 (CC BY-SA 4.0, see LICENCE note in the sidecar): +X forward in the source -> rotate; its
    # markings are alpha-masked decal faces kept as-is (cutout) with the markings atlas downscaled into the top
    # band of npc_livery; the exterior colour is baked into npc_st162 like every other kind
    "st162": dict(repo=GPT, src="ST162/ST162-game.glb", near=28000, far=None, cabin=900, rot_z=90.0,
                  decal="Fleet markings and instruments", beacon_z=2.3, decal_texture="npc_livery",
                  licence="ST 162 model and adapted markings atlas: CC BY-SA 4.0 "
                          "(https://creativecommons.org/licenses/by-sa/4.0/). Reference photographs on Wikimedia Commons "
                          "by 屋根裏の提督 (大阪市消防局のスモールタンク車（ST）.jpg, 大阪市消防局スモールタンク車.jpg). "
                          "Converted for this game: decimated, colours baked to a texture, HINO / BRIDGESTONE "
                          "lettering and the registration plate removed from the markings atlas."),
}
# ST162 markings atlas (2048^2, top-left origin pixels): real brand lettering and the real registration plate
ST162_BLANK = [(236, 100, 382, 150, "clear"),      # HINO
               (382, 100, 795, 156, "clear"),      # BRIDGESTONE
               (1826, 104, 1930, 224, "clear"),    # maker sticker (round)
               (1244, 110, 1520, 248, "plate")]    # なにわ800 さ85-40 -> blank plate

# output materials (linear colours; vertex colour carries the baked base colour x AO)
MATS = {
    "paint": dict(kind="paint", color=(1, 1, 1, 1), roughness=0.3),
    "trim": dict(kind="opaque", color=(1, 1, 1, 1), roughness=0.8),
    "gloss": dict(kind="opaque", color=(1, 1, 1, 1), roughness=0.35),
    "metal": dict(kind="opaque", color=(1, 1, 1, 1), roughness=0.22, metallic=1.0),
    "glass": dict(kind="glass", color=(0.02, 0.026, 0.03, 0.78), roughness=0.05),
    "glass_dark": dict(kind="opaque", color=(0.02, 0.028, 0.04, 1), roughness=0.08, metallic=0.6),
    "cabin": dict(kind="opaque", color=(1, 1, 1, 1), roughness=0.9),
    "headlight": dict(kind="emissive", color=(0.95, 0.95, 0.9, 1), roughness=0.2, emissive=(1.0, 1.0, 0.9)),
    "indicator": dict(kind="emissive", color=(0.9, 0.42, 0.03, 1), roughness=0.3, emissive=(0.5, 0.2, 0.0)),
    "taillight": dict(kind="emissive", color=(0.55, 0.02, 0.02, 1), roughness=0.3, emissive=(0.6, 0.0, 0.0)),
    "reverse": dict(kind="opaque", color=(0.8, 0.8, 0.8, 1), roughness=0.1),
    "taxi_lamp": dict(kind="emissive", color=(0.95, 0.8, 0.35, 1), roughness=0.4, emissive=(1.0, 0.75, 0.25)),
    "beacon": dict(kind="emissive", color=(0.8, 0.03, 0.02, 1), roughness=0.2, emissive=(1.0, 0.05, 0.02)),
    "decal": dict(kind="cutout", color=(1, 1, 1, 1), roughness=0.5),
    # clear head / tail lamp covers: see-through, the housing and lens elements below are kept as geometry
    "lamp_glass": dict(kind="glass", color=(0.6, 0.62, 0.64, 0.1), roughness=0.03),
}
TEXTURED = ("paint", "trim", "gloss", "metal")
# ^ take the vehicle texture when it has one (bake=True); vertex colours mix across these four
ORDER = list(MATS)
GLASS_SRC = ("M_glass_window", "M_glass_clear", "M_visor_smoke", "Laminated slightly green glazing")
LENS_SRC = {"M_lens_clear": None, "M_lens_amber": "indicator", "M_lens_red": "taillight", "M_lens_red_dark": "taillight",
            "Prismatic clear polycarbonate": None}
EXT, CABIN, HIDDEN = 0, 1, 2
OPAQUE_IDX = tuple(ORDER.index(n) for n in TEXTURED)


def log(*a):
    print("[import_ds]", *a, flush=True)


def srgb_to_lin(c):
    c = np.asarray(c, dtype=np.float32)
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def make_mats(prefix, texture=None, decal_texture=None):
    out = {}
    for n, d in MATS.items():
        tex = texture if n in TEXTURED else decal_texture if n == "decal" else None
        m = ux.make_material(prefix + n, kind=d["kind"], color=d["color"], roughness=d.get("roughness", 0.5),
                             metallic=d.get("metallic", 0.0), emissive=d.get("emissive", (0, 0, 0)), texture=tex)
        out[n] = m
    return out


# --------------------------------------------------------------------------------------
# import + placement
# --------------------------------------------------------------------------------------
def import_glb(path):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=path)
    objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    roles = {}
    for o in objs:
        nm = o.name.lower()
        r = 4 if "wheel" in nm else 2 if nm.startswith("glass") else 3 if nm.startswith("steering") \
            else 0 if nm.startswith("body") else 1
        a = o.data.attributes.new("role", "INT", "FACE")
        a.data.foreach_set("value", [r] * len(o.data.polygons))
        roles[o.name] = r
    # bake transforms, join
    for o in objs:
        mw = o.matrix_world.copy()
        o.parent = None
        o.matrix_world = mw
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    bpy.ops.object.join()
    obj = bpy.context.view_layer.objects.active
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    for o in list(bpy.context.scene.objects):
        if o is not obj:
            bpy.data.objects.remove(o)
    me = obj.data
    if me.has_custom_normals:
        bpy.ops.mesh.customdata_custom_splitnormals_clear()
    bm = bmesh.new()
    bm.from_mesh(me)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    me.update()
    return obj


def face_arrays(obj):
    me = obj.data
    nf = len(me.polygons)
    nv = len(me.vertices)
    co = np.empty(nv * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3).astype(np.float64)
    fv = np.empty(nf * 3, np.int32)
    me.polygons.foreach_get("vertices", fv)
    fv = fv.reshape(-1, 3)
    mi = np.empty(nf, np.int32)
    me.polygons.foreach_get("material_index", mi)
    role = np.empty(nf, np.int32)
    me.attributes["role"].data.foreach_get("value", role)
    uvs = np.zeros((nf * 3, 2), np.float32)
    if me.uv_layers.active is not None:
        u = np.empty(len(me.loops) * 2, np.float32)
        me.uv_layers.active.data.foreach_get("uv", u)
        ls = np.empty(nf, np.int32)
        me.polygons.foreach_get("loop_start", ls)
        u = u.reshape(-1, 2)
        uvs = u[(ls[:, None] + np.arange(3)[None, :]).reshape(-1)]
    P = co[fv]                                    # (nf,3,3)
    n = np.cross(P[:, 1] - P[:, 0], P[:, 2] - P[:, 0])
    area = np.linalg.norm(n, axis=1) * 0.5
    n = n / np.maximum(np.linalg.norm(n, axis=1, keepdims=True), 1e-12)
    mats = [s.material.name if s.material else "" for s in obj.material_slots]
    return dict(co=co, fv=fv, P=P, c=P.mean(axis=1), n=n, area=area, mi=mi, role=role, uv=uvs.reshape(nf, 3, 2), mats=mats)


def orient_and_place(obj, rot_z=0.0):
    """rotate so the front faces Blender -Y (= contract +Z) and put the origin on the ground at the
    centre of the length / width.  Returns dims (contract space)."""
    if rot_z:
        obj.data.transform(Matrix.Rotation(math.radians(rot_z), 4, "Z"))
        obj.data.update()
    A = face_arrays(obj)
    mats = A["mats"]
    red = [i for i, m in enumerate(mats) if m in ("M_lens_red", "M_lens_red_dark")]
    sel = np.isin(A["mi"], red)
    if not sel.any() and not rot_z:
        raise RuntimeError("no red lenses: cannot find the rear")
    rear_y = float(A["c"][sel, 1].mean()) if sel.any() else 1.0
    if rear_y < 0:            # rear at -Y -> front at +Y: turn 180 degrees about Z
        obj.data.transform(Matrix(np.diag([-1.0, -1.0, 1.0, 1.0]).tolist()))
    obj.data.update()
    co = np.empty(len(obj.data.vertices) * 3, np.float32)
    obj.data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    mn, mx = co.min(axis=0), co.max(axis=0)
    t = np.array([-(mn[0] + mx[0]) / 2, -(mn[1] + mx[1]) / 2, -mn[2]])
    M = np.eye(4)
    M[:3, 3] = t
    obj.data.transform(Matrix(M.tolist()))
    obj.data.update()
    return t


# --------------------------------------------------------------------------------------
# texture sampling
# --------------------------------------------------------------------------------------
def material_images(mat):
    """{'base','orm','crm','emis'} images of a glTF-imported material (missing keys = None).
    orm = occlusion / roughness / metallic; crm = clearcoat / roughness / metallic (no occlusion)."""
    out = dict(base=None, orm=None, crm=None, emis=None)
    if mat is None or not mat.use_nodes:
        return out
    for n in mat.node_tree.nodes:
        if n.type == "TEX_IMAGE" and n.image is not None:
            nm = n.image.name.lower()
            if "basecolor" in nm or "base colo" in nm or nm.endswith("_bc") or "albedo" in nm:
                out["base"] = n.image
            elif "orm" in nm:
                out["orm"] = n.image
            elif "clearcoat" in nm and "roughness" in nm:
                out["crm"] = n.image
            elif "emissive" in nm or "emission" in nm:
                out["emis"] = n.image
    return out


_IMG_CACHE = {}


def img_array(img, size=1024):
    if img is None:
        return None
    if img.name in _IMG_CACHE:
        return _IMG_CACHE[img.name]
    if img.size[0] != size or img.size[1] != size:
        img.scale(size, size)
    a = np.empty(size * size * 4, np.float32)
    img.pixels.foreach_get(a)
    a = a.reshape(size, size, 4)
    _IMG_CACHE[img.name] = a
    return a


def sample(arr, uv):
    """bilinear sample of an (H,W,4) array at UVs (...,2) in Blender UV convention (v=0 bottom)."""
    H, W = arr.shape[:2]
    u = (uv[..., 0] % 1.0) * W - 0.5
    v = (uv[..., 1] % 1.0) * H - 0.5
    x0 = np.floor(u).astype(np.int64)
    y0 = np.floor(v).astype(np.int64)
    fx = (u - x0)[..., None]
    fy = (v - y0)[..., None]
    x0m, x1m = x0 % W, (x0 + 1) % W
    y0m, y1m = y0 % H, (y0 + 1) % H
    a = arr[y0m, x0m] * (1 - fx) + arr[y0m, x1m] * fx
    b = arr[y1m, x0m] * (1 - fx) + arr[y1m, x1m] * fx
    return a * (1 - fy) + b * fy


def bake_colours(obj, A):
    """per-corner linear base colour x AO and AO alone, per-face metallic / roughness / emission (linear rgb)."""
    nf = len(A["mi"])
    col = np.ones((nf, 3, 3), np.float32)
    ao = np.ones((nf, 3), np.float32)
    metal = np.zeros(nf, np.float32)
    rough = np.full(nf, 0.5, np.float32)
    emis = np.zeros((nf, 3), np.float32)
    for k, s in enumerate(obj.material_slots):
        sel = np.nonzero(A["mi"] == k)[0]
        if len(sel) == 0:
            continue
        m = s.material
        im = material_images(m)
        uv = A["uv"][sel]                                   # (n,3,2)
        uvc = uv.mean(axis=1, keepdims=True)                # face centre
        if im["base"] is not None:
            B = img_array(im["base"])
            c = srgb_to_lin(sample(B, uv)[..., :3]) * 0.55 + srgb_to_lin(sample(B, uvc)[..., :3]) * 0.45
        else:
            c = np.ones((len(sel), 3, 3), np.float32)
        orm = im["orm"] or im["crm"]
        if orm is not None:
            O = img_array(orm)
            o = sample(O, uv)[..., :3] * 0.55 + sample(O, uvc)[..., :3] * 0.45
            if im["orm"] is not None:
                c = c * o[..., 0:1]
                ao[sel] = o[..., 0]
            metal[sel] = o[..., 2].mean(axis=1)
            rough[sel] = o[..., 1].mean(axis=1)
        else:
            bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) if m and m.use_nodes else None
            if bsdf is not None:
                metal[sel] = bsdf.inputs["Metallic"].default_value
                rough[sel] = bsdf.inputs["Roughness"].default_value
                if not (m.name in GLASS_SRC or m.name in LENS_SRC):
                    c = c * np.array(bsdf.inputs["Base Color"].default_value[:3], np.float32)
        if im["emis"] is not None:
            E = img_array(im["emis"])
            emis[sel] = srgb_to_lin(sample(E, uvc)[:, 0, :3])
        col[sel] = c
    return np.clip(col, 0, 1), ao, metal, rough, emis


# --------------------------------------------------------------------------------------
# visibility
# --------------------------------------------------------------------------------------
def fib_dirs(n):
    i = np.arange(n) + 0.5
    phi = np.arccos(1 - 2 * i / n)
    th = math.pi * (1 + 5 ** 0.5) * i
    return np.stack([np.cos(th) * np.sin(phi), np.sin(th) * np.sin(phi), np.cos(phi)], axis=1)


def build_bvh(co, fv, keep):
    ext = 200.0
    g0 = len(co)
    verts = [tuple(v) for v in co] + [(-ext, -ext, -0.004), (ext, -ext, -0.004), (ext, ext, -0.004), (-ext, ext, -0.004)]
    polys = [tuple(f) for f in fv[keep]] + [(g0, g0 + 1, g0 + 2), (g0, g0 + 2, g0 + 3)]
    return BVHTree.FromPolygons(verts, polys, all_triangles=True)


def classify(A, glass_mask, see_through=None):
    """-> cls per face, and which side(s) of each face can be seen (pos = along its normal, neg = behind).
    `see_through` faces (clear lamp covers) do not block the exterior test."""
    co, fv, c, n = A["co"], A["fv"], A["c"], A["n"]
    nf = len(fv)
    t0 = time.time()
    bvh_all = build_bvh(co, fv, np.ones(nf, bool) if see_through is None else ~see_through)
    bvh_nog = build_bvh(co, fv, ~glass_mask)
    dirs = fib_dirs(40)
    vdirs = [Vector(d) for d in dirs]
    dn = n @ dirs.T                                       # (nf, 40)
    eps = 0.003
    cls = np.full(nf, HIDDEN, np.int8)
    pos = np.zeros(nf, bool)
    neg = np.zeros(nf, bool)

    def sees(rc, ci, ni, i, sgn):
        o = Vector(ci + ni * (eps * sgn))
        for k in np.nonzero(dn[i] * sgn > 0.08)[0]:
            if rc(o, vdirs[k], 80.0)[0] is None:
                return True
        return False

    def openness(rc, ci, ni, i, sgn):
        """fraction of the hemisphere from which this side is seen (decals over paint, outer box walls ~0.5;
        the paint under a decal, inner faces of thin double layers ~0)."""
        o = Vector(ci + ni * (eps * sgn))
        ks = np.nonzero(dn[i] * sgn > 0.08)[0]
        hit = 0
        for k in ks:
            if rc(o, vdirs[k], 80.0)[0] is None:
                hit += 1
        return hit / max(len(ks), 1)
    rc_all, rc_nog = bvh_all.ray_cast, bvh_nog.ray_cast
    opn = np.zeros(nf, np.float32)
    for i in range(nf):
        ci, ni = c[i], n[i]
        p, q = openness(rc_all, ci, ni, i, 1.0), openness(rc_all, ci, ni, i, -1.0)
        if p > 0 or q > 0:
            cls[i], pos[i], neg[i], opn[i] = EXT, p > 0, q > 0, max(p, q)
            continue
        if glass_mask[i]:
            continue
        p, q = sees(rc_nog, ci, ni, i, 1.0), sees(rc_nog, ci, ni, i, -1.0)
        if p or q:
            cls[i], pos[i], neg[i] = CABIN, p, q
    # second pass, dense directions: surfaces seen only through narrow gaps (wheel-arch liners behind the tyre,
    # louvres ...) are easily missed by 40 rays -> holes in the near LOD through which the ground shows
    dirs2 = fib_dirs(320)
    vdirs2 = [Vector(d) for d in dirs2]
    rescued = 0
    for i in np.nonzero((cls != EXT) & ~glass_mask)[0]:
        ci, ni = c[i], n[i]
        dd = dirs2 @ ni
        res = []
        for sgn in (1.0, -1.0):
            o = Vector(ci + ni * (eps * sgn))
            hit = False
            for k in np.nonzero(dd * sgn > 0.05)[0]:
                if rc_all(o, vdirs2[k], 80.0)[0] is None:
                    hit = True
                    break
            res.append(hit)
        if res[0] or res[1]:
            cls[i], pos[i], neg[i], opn[i] = EXT, res[0], res[1], 0.02
            rescued += 1
    log("visibility: %d more exterior faces from the dense pass" % rescued)
    log("visibility: %d faces in %.1fs  exterior %d  cabin %d  hidden %d  back-facing %d  two-sided %d" % (
        nf, time.time() - t0, (cls == EXT).sum(), (cls == CABIN).sum(), (cls == HIDDEN).sum(),
        (neg & ~pos).sum(), (neg & pos & (cls == EXT)).sum()))
    A["open"] = opn
    return cls, pos, neg


def flip_faces(obj, sel):
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    bm.faces.ensure_lookup_table()
    bmesh.ops.reverse_faces(bm, faces=[bm.faces[i] for i in np.nonzero(sel)[0]])
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()


def islands(fv, sel, co):
    """connected components (by welded vertex position) of the faces in `sel` -> label per face (-1 elsewhere)."""
    key = np.round(co / 1e-4).astype(np.int64)
    _, vid = np.unique(key, axis=0, return_inverse=True)
    vid = vid.reshape(-1)
    idx = np.nonzero(sel)[0]
    parent = {}

    def find(a):
        while parent.setdefault(a, a) != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for i in idx:
        a, b, cc = vid[fv[i]]
        ra, rb, rc = find(a), find(b), find(cc)
        parent[rb] = ra
        parent[find(rc)] = ra
    lab = np.full(len(fv), -1, np.int64)
    for i in idx:
        lab[i] = find(vid[fv[i][0]])
    return lab


# --------------------------------------------------------------------------------------
# mesh surgery
# --------------------------------------------------------------------------------------
def submesh(src, name, mask, outmat, col, mats, keep_uv=False):
    """new object with the faces in `mask`, output material per face and corner colours."""
    o = src.copy()
    o.data = src.data.copy()
    o.name = name
    bpy.context.scene.collection.objects.link(o)
    me = o.data
    ca = me.color_attributes.new("Col", "FLOAT_COLOR", "CORNER")
    rgba = np.concatenate([col.reshape(-1, 3), np.ones((col.shape[0] * 3, 1), np.float32)], axis=1)
    ca.data.foreach_set("color", rgba.reshape(-1))
    me.color_attributes.active_color = ca
    names = ORDER
    me.materials.clear()
    for nme in names:
        me.materials.append(mats[nme])
    me.polygons.foreach_set("material_index", outmat.astype(np.int32))
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    dead = [f for f in bm.faces if not mask[f.index]]
    bmesh.ops.delete(bm, geom=dead, context="FACES")
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=2e-4)
    bm.to_mesh(me)
    bm.free()
    if not keep_uv:
        for a in list(me.uv_layers):
            me.uv_layers.remove(a)
    me.update()
    return o


def resurface(o, ref, two_sided_attr=True):
    """Final per-corner data of a decimated mesh, from the high-poly reference faces around each vertex
    (radius ~ the local low-poly edge length, area weighted):
      colour = mean colour of reference faces with the same output material that face the same way;
               thin dark features (panel gaps, seams) are averaged instead of smeared over big triangles
      normal = mean normal of reference faces (any material) within 55 degrees of the low-poly face,
               i.e. the smooth high-poly surface normal with its creases kept; folded faces keep their own.
    Faces flagged two-sided are duplicated with reversed winding first."""
    hc, hcol, hb, ha, hn = ref
    me = o.data
    if two_sided_attr and "ts" in me.attributes:
        ts = np.empty(len(me.polygons), np.int32)
        me.attributes["ts"].data.foreach_get("value", ts)
        if ts.any():
            n0 = len(me.polygons)
            bm = bmesh.new()
            bm.from_mesh(me)
            bm.faces.ensure_lookup_table()
            sel = [bm.faces[i] for i in np.nonzero(ts)[0]]
            dup = bmesh.ops.duplicate(bm, geom=sel)
            nf = [g for g in dup["geom"] if isinstance(g, bmesh.types.BMFace)]
            bmesh.ops.reverse_faces(bm, faces=nf)
            bm.to_mesh(me)
            bm.free()
            me.update()
            d = me.attributes.get("tsdup") or me.attributes.new("tsdup", "INT", "FACE")
            d.data.foreach_set("value", (np.arange(len(me.polygons)) >= n0).astype(np.int32))
    nv = len(me.vertices)
    co = np.empty(nv * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3).astype(np.float64)
    ev = np.empty(len(me.edges) * 2, np.int32)
    me.edges.foreach_get("vertices", ev)
    ev = ev.reshape(-1, 2)
    el = np.linalg.norm(co[ev[:, 0]] - co[ev[:, 1]], axis=1)
    acc = np.zeros(nv)
    cnt = np.zeros(nv)
    np.add.at(acc, ev[:, 0], el)
    np.add.at(acc, ev[:, 1], el)
    np.add.at(cnt, ev[:, 0], 1)
    np.add.at(cnt, ev[:, 1], 1)
    rad = np.clip(0.5 * acc / np.maximum(cnt, 1), 0.012, 0.25)
    nl = len(me.loops)
    np_ = len(me.polygons)
    lv = np.empty(nl, np.int32)
    me.loops.foreach_get("vertex_index", lv)
    pm = np.empty(np_, np.int32)
    me.polygons.foreach_get("material_index", pm)
    lt = np.empty(np_, np.int32)
    me.polygons.foreach_get("loop_total", lt)
    fn = np.empty(np_ * 3, np.float32)
    me.polygons.foreach_get("normal", fn)
    fn = fn.reshape(-1, 3).astype(np.float64)
    lm = np.repeat(pm, lt)
    lf = np.repeat(np.arange(np_), lt)
    kd_all = KDTree(len(hc))
    for i, p in enumerate(hc):
        kd_all.insert(p, i)
    kd_all.balance()
    colour = np.ones((nl, 4), np.float32)
    normal = fn[lf].copy()
    # gather candidates per vertex once (largest radius used by that vertex), then filter per loop
    cand = {}
    for li in range(nl):
        v = int(lv[li])
        if v not in cand:
            hits = kd_all.find_range(co[v], rad[v])
            if len(hits) == 0:
                hits = [kd_all.find(co[v])]
            j = np.fromiter((h[1] for h in hits), np.int64, len(hits))
            d = np.fromiter((h[2] for h in hits), np.float64, len(hits))
            cand[v] = (j, ha[j] * (1.0 - 0.6 * np.minimum(d / rad[v], 1.0)) + 1e-9)
        j, w = cand[v]
        f = fn[lf[li]]
        dots = hn[j] @ f
        al = np.abs(dots)
        sel = al > 0.57
        if sel.any():
            nn = (hn[j[sel]] * (np.sign(dots[sel]) * w[sel])[:, None]).sum(axis=0)
            ln = np.linalg.norm(nn)
            if ln > 1e-9:
                normal[li] = nn / ln
        b = lm[li]
        grp = OPAQUE_IDX if b in OPAQUE_IDX else (b,)
        same = np.isin(hb[j], grp)
        selc = same & (al > 0.2)
        if not selc.any():
            selc = same
        if selc.any():
            colour[li, :3] = (hcol[j[selc]] * w[selc][:, None]).sum(axis=0) / w[selc].sum()
        elif b in (ORDER.index("paint"), ORDER.index("trim"), ORDER.index("gloss"), ORDER.index("metal"), ORDER.index("cabin")):
            # nothing of that material nearby: nearest face of the material anywhere
            idx = np.nonzero(hb == b)[0]
            if len(idx):
                k = idx[np.argmin(np.linalg.norm(hc[idx] - co[v], axis=1))]
                colour[li, :3] = hcol[k]
    ca = me.color_attributes.get("Col")
    ca.data.foreach_set("color", colour.reshape(-1))
    me.polygons.foreach_set("use_smooth", [True] * np_)
    me.normals_split_custom_set([tuple(x) for x in normal])
    me.update()


def symmetry_offset(o, n=4000):
    """x of the model's mirror plane (the width centre of the bounding box is off it when doors / mirrors /
    exhausts are one-sided): the offset that pairs up the most vertices with a mirrored twin."""
    co = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3).astype(np.float64)
    kd = KDTree(len(co))
    for i, p in enumerate(co):
        kd.insert(p, i)
    kd.balance()
    smp = co[np.random.default_rng(1).choice(len(co), min(n, len(co)), replace=False)]

    def score(dx, tol):
        return sum(kd.find((2 * dx - p[0], p[1], p[2]))[2] < tol for p in smp)
    best = max(np.arange(-0.3, 0.3001, 0.003), key=lambda d: score(d, 0.002))
    best = max(np.arange(best - 0.003, best + 0.0031, 0.0002), key=lambda d: score(d, 0.0004))
    # exact: median mid-plane of the vertex pairs
    mids = []
    for p in smp:
        q, _, d = kd.find((2 * best - p[0], p[1], p[2]))
        if d < 0.0004 and abs(p[0] - best) > 0.01:
            mids.append(0.5 * (p[0] + q[0]))
    if mids:
        best = float(np.median(mids))
    log("mirror plane at x = %+.4f m (%.0f%% of sampled vertices paired)" % (best, 100 * score(best, 0.0002) / len(smp)))
    return float(best)


def shift_x(o, dx):
    o.data.transform(Matrix.Translation((dx, 0.0, 0.0)))
    o.data.update()


def decimate(o, target, symmetric=False):
    n = len(o.data.polygons)
    co = np.empty(len(o.data.vertices) * 3, np.float32)
    o.data.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    lo, hi = co.min(axis=0) - 0.03, co.max(axis=0) + 0.03
    if n > target:
        md = o.modifiers.new("dec", "DECIMATE")
        md.decimate_type = "COLLAPSE"
        md.ratio = target / n
        md.use_collapse_triangulate = True
        if symmetric:            # mirror-symmetric result about the length axis (shared mirrored UVs)
            md.use_symmetry = True
            md.symmetry_axis = "X"
        bpy.context.view_layer.objects.active = o
        bpy.ops.object.modifier_apply(modifier="dec")
        # quadric collapse can fling a vertex far away on degenerate (flat / open) patches: drop those faces
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bad = [f for f in bm.faces if any(any(v.co[k] < lo[k] or v.co[k] > hi[k] for k in range(3)) for v in f.verts)]
        if bad:
            log("decimate: dropped %d faces with vertices outside the source bounds" % len(bad))
            bmesh.ops.delete(bm, geom=bad, context="FACES")
        # zero-area slivers (they break the UV packer and add nothing)
        bm.faces.ensure_lookup_table()
        deg = [f for f in bm.faces if f.calc_area() < 1e-9]
        if deg:
            log("decimate: dropped %d zero-area faces" % len(deg))
            bmesh.ops.delete(bm, geom=deg, context="FACES_ONLY")
        if bad or deg:
            bm.to_mesh(o.data)
        bm.free()
    return len(o.data.polygons)


def add_taxi_lamp(mats, roof_z, roof_y):
    """roof sign (andon): a rounded trapezoid prism across the roof, plus a dark base plate."""
    me = bpy.data.meshes.new("taxi_lamp")
    bm = bmesh.new()
    W, D0, D1, H = 0.46, 0.20, 0.10, 0.16   # width (x), depth at bottom / top (y), height
    z0 = roof_z - 0.01
    ring = lambda z, d, w: [bm.verts.new((sx * w / 2, roof_y + sy * d / 2, z)) for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
    a = ring(z0, D0 + 0.04, W + 0.04)
    b = ring(z0 + 0.03, D0 + 0.04, W + 0.04)
    c = ring(z0 + 0.03, D0, W)
    d = ring(z0 + 0.03 + H, D1, W - 0.04)
    faces = []

    def band(r0, r1, m):
        for k in range(4):
            f = bm.faces.new((r0[k], r0[(k + 1) % 4], r1[(k + 1) % 4], r1[k]))
            f.material_index = m
            faces.append(f)
    base_i, lamp_i = ORDER.index("cabin"), ORDER.index("taxi_lamp")     # (untextured: the lamp has no UVs)
    band(a, b, base_i)
    f = bm.faces.new(b)
    f.material_index = base_i
    band(c, d, lamp_i)
    f = bm.faces.new(d)
    f.material_index = lamp_i
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bmesh.ops.triangulate(bm, faces=bm.faces)
    bm.to_mesh(me)
    bm.free()
    for n in ORDER:
        me.materials.append(mats[n])
    ca = me.color_attributes.new("Col", "FLOAT_COLOR", "CORNER")
    cc = np.ones((len(me.loops), 4), np.float32)
    mi = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("material_index", mi)
    for p in me.polygons:
        if p.material_index == base_i:
            for li in p.loop_indices:
                cc[li, :3] = 0.03
    ca.data.foreach_set("color", cc.reshape(-1))
    me.color_attributes.active_color = ca
    me.polygons.foreach_set("use_smooth", [False] * len(me.polygons))
    o = bpy.data.objects.new("taxi_lamp", me)
    bpy.context.scene.collection.objects.link(o)
    return o


# --------------------------------------------------------------------------------------
# one vehicle
# --------------------------------------------------------------------------------------
def to_webp(png, webp, quality=82):
    """Blender cannot be trusted to write WebP with the right colour handling everywhere: convert with PIL
    (system python3)."""
    import subprocess
    subprocess.check_call(["python3", "-c", "import sys; from PIL import Image; Image.open(sys.argv[1]).save(sys.argv[2], 'WEBP', quality=%d, method=6)" % quality, png, webp])
    os.remove(png)


def merge_rgba(arr, path_webp, region):
    """write `arr` (Blender row order) into the (u0, v0, size) region of a shared texture, keeping the rest of
    an existing file (the shared npc_livery texture is written by two vehicles)."""
    S = 1024
    full = np.zeros((S, S, 4), np.float32)
    full[..., 3] = 1.0
    if os.path.exists(path_webp):
        img = bpy.data.images.load(path_webp)
        if tuple(img.size) == (S, S):
            a = np.empty(S * S * 4, np.float32)
            img.pixels.foreach_get(a)
            full = a.reshape(S, S, 4)
        bpy.data.images.remove(img)
    u0, v0, sz = region
    c0, r0, n = int(u0 * S), int(v0 * S), int(round(sz * S))
    full[r0:r0 + n, c0:c0 + n] = arr[r0:r0 + n, c0:c0 + n] if arr.shape[0] == S else arr
    save_rgba(full, path_webp)


def save_rgba(arr, path_webp):
    """(H,W,4) float array, Blender row order (bottom row first), sRGB-encoded values -> WebP."""
    H, W = arr.shape[:2]
    img = bpy.data.images.new("tmp_save", W, H, alpha=True)
    img.pixels.foreach_set(np.ascontiguousarray(arr, np.float32).reshape(-1))
    png = path_webp[:-5] + ".png"
    img.filepath_raw = png
    img.file_format = "PNG"
    img.save()
    bpy.data.images.remove(img)
    to_webp(png, path_webp)


def st162_markings(obj, mat_name, path_webp):
    """the ST162 markings atlas (2048^2 RGBA) without brand lettering / the real plate, downscaled to 1024^2."""
    m = next(s.material for s in obj.material_slots if s.material and s.material.name == mat_name)
    img = next(n.image for n in m.node_tree.nodes if n.type == "TEX_IMAGE" and n.image is not None)
    W, H = img.size
    a = np.empty(W * H * 4, np.float32)
    img.pixels.foreach_get(a)
    a = a.reshape(H, W, 4)
    sx, sy = W / 2048.0, H / 2048.0
    for x0, y0, x1, y1, what in ST162_BLANK:
        c0, c1 = int(x0 * sx), int(x1 * sx)
        r0, r1 = H - int(y1 * sy), H - int(y0 * sy)          # top-down pixel rows -> Blender rows
        if what == "clear":
            a[r0:r1, c0:c1, 3] = 0.0
        else:
            a[r0:r1, c0:c1] = (0.92, 0.92, 0.9, 1.0)
            b = max(2, int(6 * sx))
            for sl in ((slice(r0, r0 + b), slice(c0, c1)), (slice(r1 - b, r1), slice(c0, c1)),
                       (slice(r0, r1), slice(c0, c0 + b)), (slice(r0, r1), slice(c1 - b, c1))):
                a[sl] = (0.55, 0.56, 0.55, 1.0)
    # 2x2 box filter, colour weighted by alpha (no dark fringes around the cut-outs)
    a = a[: H // 2 * 2, : W // 2 * 2].reshape(H // 2, 2, W // 2, 2, 4)
    al = a[..., 3:4]
    rgb = (a[..., :3] * al).sum(axis=(1, 3)) / np.maximum(al.sum(axis=(1, 3)), 1e-6)
    out = np.concatenate([rgb, al.mean(axis=(1, 3))], axis=-1)
    # markings live in the top 448 of 2048 rows (Blender v > 0.78): only the top 256 rows of the shared texture
    S = out.shape[0]
    band = np.zeros_like(out)
    band[S * 3 // 4:] = out[S * 3 // 4:]
    band[: S * 3 // 4, :, 3] = 1.0           # (unused)
    save_rgba(band, path_webp)


PALETTE_AREA = 0.0012       # m^2: UV islands smaller than this get one flat palette colour (no own UV island)
PALETTE_CELL = 4            # texels per palette cell side (top rows of the texture)
UV_ANGLE = 60.0             # smart-projection angle limit (degrees)
UV_MARGIN = 0.003           # packing margin (fraction of the texture)
UV_SHAPE = "CONCAVE"


def uv_islands(me, sel):
    """UV island label per face (-1 for faces not in `sel`): faces sharing a corner (same vertex, same UV)."""
    nl = len(me.loops)
    lv = np.empty(nl, np.int32)
    me.loops.foreach_get("vertex_index", lv)
    uv = np.empty(nl * 2, np.float32)
    me.uv_layers.active.data.foreach_get("uv", uv)
    lt = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("loop_total", lt)
    lf = np.repeat(np.arange(len(me.polygons)), lt)
    m = sel[lf]
    key = np.c_[lv[m], np.round(uv.reshape(-1, 2)[m] * 2 ** 16).astype(np.int64)]
    _, kid = np.unique(key, axis=0, return_inverse=True)
    kid = kid.reshape(-1)
    faces = lf[m]
    parent = np.arange(len(me.polygons))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    first = {}
    for k, f in zip(kid.tolist(), faces.tolist()):
        g = first.setdefault(k, f)
        if g != f:
            ra, rb = find(g), find(f)
            if ra != rb:
                parent[rb] = ra
    lab = np.full(len(me.polygons), -1, np.int64)
    for f in np.nonzero(sel)[0]:
        lab[f] = find(f)
    return lab


FAR_MIN_PART = 0.02         # m^2: loose parts smaller than this are left out of the far LOD
MIRROR_BAND = 0.25          # m: faces this close to the centre plane keep their own UVs (plates are centred)


def mirror_pairs(me, sel):
    """faces in `sel` on the -X side (beyond MIRROR_BAND) whose exact mirror image (+X) is also in `sel` with the
    same material -> {face: (mirror face, {vertex: mirror vertex})}."""
    nv = len(me.vertices)
    co = np.empty(nv * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3)
    kd = KDTree(nv)
    for i, p in enumerate(co):
        kd.insert(p, i)
    kd.balance()
    mv = np.full(nv, -1, np.int64)
    for i, p in enumerate(co):
        _, j, d = kd.find((-p[0], p[1], p[2]))
        if d < 2e-4:
            mv[i] = j
    fv = np.empty(len(me.polygons) * 3, np.int32)
    me.polygons.foreach_get("vertices", fv)
    fv = fv.reshape(-1, 3)
    pm = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("material_index", pm)
    cx = co[fv][:, :, 0].mean(axis=1)
    index = {tuple(sorted(fv[f])): f for f in np.nonzero(sel & (cx > MIRROR_BAND))[0]}
    pairs = {}
    for f in np.nonzero(sel & (cx < -MIRROR_BAND))[0]:
        m = mv[fv[f]]
        if (m < 0).any():
            continue
        g = index.get(tuple(sorted(m)))
        if g is not None and pm[g] == pm[f]:
            pairs[f] = (g, {int(a): int(b) for a, b in zip(fv[f], m)})
    return pairs


DETAIL_AREA = 0.12          # m^2: islands larger than this get a texel density by how much detail they carry


def unwrap(shell, region=(0.0, 0.0, 1.0), ref=None, mirror=False, sampler=None):
    """UVs for the textured faces only (paint / trim / gloss / metal): smart projection, then a tight concave
    repack so the 1024^2 texture is used as fully as possible.  Glass, lamps and the cabin never sample the
    texture: their UVs are collapsed onto one corner texel.
    Tiny islands (bolts, slivers, fragments of small parts: thousands of them, each costing a packing margin)
    are not packed: they map onto one flat colour cell of a palette strip along the top of the texture,
    coloured from the high-poly reference `ref` = (face centres, linear base x AO colours, output material).
    Returns the palette [(u, v, linear rgb)] for bake_texture()."""
    for o in bpy.context.scene.objects:
        o.select_set(False)
    bpy.context.view_layer.objects.active = shell
    shell.select_set(True)
    me = shell.data
    me.uv_layers.active = me.uv_layers.new(name="bake")
    pm = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("material_index", pm)
    tx = np.isin(pm, [ORDER.index(n) for n in TEXTURED])
    # mirrored half: these faces take the UVs of their +X twins (shared texels -> ~2x the texel density)
    pairs = mirror_pairs(me, tx) if mirror else {}
    copy = np.zeros(len(me.polygons), bool)
    copy[list(pairs)] = True
    a = me.attributes.get("uvcopy") or me.attributes.new("uvcopy", "INT", "FACE")
    a.data.foreach_set("value", copy.astype(np.int32))
    if mirror:
        fa = np.empty(len(me.polygons), np.float32)
        me.polygons.foreach_get("area", fa)
        log("unwrap: mirrored faces %d of %d textured (%.0f%% of the area)" % (
            copy.sum(), tx.sum(), 100 * fa[copy].sum() / max(fa[tx].sum(), 1e-9)))
    own = tx & ~copy

    def select_faces(sel):
        """edit mode with exactly the faces in `sel` selected (mesh + UV selection)"""
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_mode(type="FACE")
        bm = bmesh.from_edit_mesh(me)
        bm.faces.ensure_lookup_table()
        for f in bm.faces:
            f.select_set(False)
        for f in bm.faces:
            if sel[f.index]:
                f.select_set(True)
        bm.select_flush_mode()
        bmesh.update_edit_mesh(me)

    def get_uv():
        # (re-fetch the layer: python references to mesh data go stale across edit-mode toggles)
        u = np.empty(len(me.loops) * 2, np.float32)
        me.uv_layers["bake"].data.foreach_get("uv", u)
        return u.reshape(-1, 2)
    select_faces(own)
    bpy.ops.uv.smart_project(angle_limit=math.radians(UV_ANGLE), island_margin=UV_MARGIN, area_weight=0.0,
                             correct_aspect=True, scale_to_bounds=False)
    bpy.ops.object.mode_set(mode="OBJECT")
    lt = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("loop_total", lt)
    ltx = np.repeat(tx, lt)
    lf = np.repeat(np.arange(len(me.polygons)), lt)
    lv = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", lv)
    farea = np.empty(len(me.polygons), np.float32)
    me.polygons.foreach_get("area", farea)
    fcen = np.empty(len(me.polygons) * 3, np.float32)
    me.polygons.foreach_get("center", fcen)
    fcen = fcen.reshape(-1, 3)

    # ----- tiny islands -> palette
    lab = uv_islands(me, own)         # (uses the active layer = "bake")
    ids, inv = np.unique(lab[own], return_inverse=True)
    iarea = np.bincount(inv, weights=farea[own])
    # "tiny" in texels: below ~40 texels at the density this vehicle can expect (~35% of the texture used)
    d_est = 1024 * math.sqrt(0.35 / max(farea[own].sum(), 1e-9))
    small_isl = iarea < max(PALETTE_AREA, 40.0 / d_est ** 2)
    small = np.zeros(len(me.polygons), bool)
    small[np.nonzero(own)[0][small_isl[inv]]] = True
    log("unwrap: %d UV islands, %d tiny ones (%.3f m^2 of %.2f m^2) -> palette" % (
        len(ids), small_isl.sum(), iarea[small_isl].sum(), iarea.sum()))
    palette, cells = [], {}
    face_cell = {}
    if small.any() and ref is not None:
        rc, rcol, rout = ref
        trees = {}
        for mi in np.unique(pm[small]):
            idx = np.nonzero(rout == mi)[0]
            if len(idx) == 0:
                idx = np.nonzero(np.isin(rout, [ORDER.index(n) for n in TEXTURED]))[0]
            kd = KDTree(len(idx))
            for j, i in enumerate(idx):
                kd.insert(Vector(rc[i]), j)
            kd.balance()
            trees[mi] = (kd, idx)
        sf = np.nonzero(small)[0]
        slab = lab[sf]
        for L in np.unique(slab):
            fs = sf[slab == L]
            kd, idx = trees[pm[fs[0]]]
            acc, wsum = np.zeros(3), 0.0
            for f in fs:
                for _, j, d in kd.find_n(Vector(fcen[f]), 3):
                    w = farea[f] / (0.002 + d)
                    acc += rcol[idx[j]] * w
                    wsum += w
            c = acc / max(wsum, 1e-12)
            q = tuple(np.round(np.clip(c, 0, 1) ** (1 / 2.2) * 63).astype(int))     # palette quantisation
            if q not in cells:
                cells[q] = len(cells)
            for f in fs:
                face_cell[f] = cells[q]
    S = 1024
    per_row = S // PALETTE_CELL
    strip = PALETTE_CELL * ((len(cells) + per_row - 1) // per_row)
    scale = 1.0 - (strip + 4) / S if cells else 1.0

    uv_sp = get_uv()
    # texel density by detail: large islands of near-uniform colour (truck boxes, bus sides, roofs, bonnets)
    # are scaled down before packing (down to 0.25x), the texture space goes to the detailed parts
    big = own & ~small
    if sampler is not None:
        fv = np.empty(len(me.polygons) * 3, np.int32)
        me.polygons.foreach_get("vertices", fv)
        fv = fv.reshape(-1, 3)
        co = np.empty(len(me.vertices) * 3, np.float32)
        me.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3).astype(np.float64)
        rng = np.random.default_rng(7)
        cand = [(L, np.nonzero((lab == L) & big)[0]) for L in np.unique(lab[big])]
        cand = [(L, fs) for L, fs in cand if farea[fs].sum() > DETAIL_AREA]
        pts, bks, owner = [], [], []
        for j, (L, fs) in enumerate(cand):
            n = 96
            f = rng.choice(fs, n, p=farea[fs] / farea[fs].sum())
            r1, r2 = rng.random(n), rng.random(n)
            fl = r1 + r2 > 1
            r1[fl], r2[fl] = 1 - r1[fl], 1 - r2[fl]
            T = co[fv[f]]
            pts.append(T[:, 0] + r1[:, None] * (T[:, 1] - T[:, 0]) + r2[:, None] * (T[:, 2] - T[:, 0]))
            bks.append(pm[f])
            owner.append(np.full(n, j))
        if cand:
            c, hit = sampler.colours(np.concatenate(pts), np.concatenate(bks))
            owner = np.concatenate(owner)
            srgb = np.clip(c, 0, 1) ** (1 / 2.2)
            uvw = uv_sp.copy()
            scales = []
            for j, (L, fs) in enumerate(cand):
                k = (owner == j) & hit
                det = float(srgb[k].std(axis=0).mean()) if k.sum() > 8 else 1.0
                sc = float(np.clip(0.25 + det / 0.1, 0.25, 1.0))
                scales.append(sc)
                if sc < 1.0:
                    lsel = np.isin(lf, fs)
                    cen = uvw[lsel].mean(axis=0)
                    uvw[lsel] = cen + (uvw[lsel] - cen) * sc
            me.uv_layers["bake"].data.foreach_set("uv", uvw.reshape(-1))
            sa = np.array([farea[fs].sum() for _, fs in cand])
            scales = np.array(scales)
            log("unwrap: detail scaling of %d large islands (%.1f m^2): mean scale %.2f, %d at the 0.25 floor" % (
                len(cand), sa.sum(), (scales * sa).sum() / sa.sum(), (scales <= 0.2501).sum()))
            uv_sp = uvw
    # pack only the islands that keep their own UVs; the concave packer occasionally returns NaN / far-off
    # UVs for degenerate slivers -> then keep the smart-project layout
    select_faces(big)
    bpy.ops.uv.select_all(action="SELECT")
    try:
        bpy.ops.uv.pack_islands(rotate=True, rotate_method="ANY", scale=True, margin_method="FRACTION",
                                margin=UV_MARGIN, shape_method=UV_SHAPE)
    except Exception as e:
        log("pack_islands failed: %s" % e)
    bpy.ops.object.mode_set(mode="OBJECT")
    lbig = np.repeat(big, lt)
    uv = get_uv()
    u = uv[lbig]
    ok = np.isfinite(u).all() and u.min() >= -1e-4 and u.max() <= 1.0001
    if not ok:
        log("pack_islands: bad result (%d non-finite) -> smart-project layout" % (~np.isfinite(u)).any(axis=1).sum())
        uv = uv_sp.copy()
    uv[lbig] *= scale
    uv[~ltx] = 0.5 / S
    cell_uv = np.array([((k % per_row + 0.5) * PALETTE_CELL / S, 1.0 - ((k // per_row) + 0.5) * PALETTE_CELL / S)
                        for k in range(len(cells))], np.float32).reshape(-1, 2)
    if face_cell:
        fc = np.full(len(me.polygons), -1, np.int64)
        for f, k in face_cell.items():
            fc[f] = k
        lc = fc[lf]
        uv[lc >= 0] = cell_uv[lc[lc >= 0]]
    if pairs:
        ls = np.empty(len(me.polygons), np.int32)
        me.polygons.foreach_get("loop_start", ls)
        for f, (g, vm) in pairs.items():
            src = {int(lv[l]): uv[l] for l in range(ls[g], ls[g] + lt[g])}
            for l in range(ls[f], ls[f] + lt[f]):
                uv[l] = src[vm[int(lv[l])]]
    u0, v0, sz = region
    uv = uv * sz + np.array([u0, v0], np.float32)
    me.uv_layers["bake"].data.foreach_set("uv", uv.reshape(-1))
    for q, k in cells.items():
        palette.append((float(cell_uv[k, 0] * sz + u0), float(cell_uv[k, 1] * sz + v0),
                        tuple((np.array(q) / 63.0) ** 2.2)))
    used = uv[lbig].reshape(-1, 3, 2)          # (triangulated mesh)
    e1, e2 = used[:, 1] - used[:, 0], used[:, 2] - used[:, 0]
    cov = 0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]).sum() / (sz * sz)
    fa_b = farea[big]
    fd = S * sz * np.sqrt(0.5 * np.abs(e1[:, 0] * e2[:, 1] - e1[:, 1] * e2[:, 0]) / (sz * sz) / np.maximum(fa_b, 1e-12))
    o = np.argsort(fd)
    cw = np.cumsum(fa_b[o]) / max(fa_b.sum(), 1e-12)
    d50, d90 = fd[o][np.searchsorted(cw, 0.5)], fd[o][min(np.searchsorted(cw, 0.9), len(o) - 1)]
    log("unwrap: %d textured faces (%d on %d palette cells, strip %d rows), coverage %.0f%%, texels/m: "
        "median %.0f, detailed parts %.0f" % (tx.sum(), small.sum(), len(cells), strip, cov * 100, d50, d90))
    return palette


_FULL_CACHE = {}


def img_full(img):
    """an image's pixels at native resolution, (H, W, 4) float32, Blender row order (v=0 bottom)."""
    if img is None:
        return None
    if img.name not in _FULL_CACHE:
        W, H = img.size
        a = np.empty(W * H * 4, np.float32)
        img.pixels.foreach_get(a)
        _FULL_CACHE[img.name] = a.reshape(H, W, 4)
    return _FULL_CACHE[img.name]


def raster_uv(uv, P, size, ss=2):
    """sample points of UV triangles: for every texel centre (ss x ss sub-samples) inside a triangle ->
    (flat texel index, 3D point, triangle index).  uv: (n,3,2) in [0,1], P: (n,3,3)."""
    offs = (np.arange(ss) + 0.5) / ss - 0.5
    tex_i, pts, tri = [], [], []
    px = uv * size
    for t in range(len(px)):
        a, b, c = px[t]
        x0, x1 = int(np.floor(min(a[0], b[0], c[0]))), int(np.ceil(max(a[0], b[0], c[0])))
        y0, y1 = int(np.floor(min(a[1], b[1], c[1]))), int(np.ceil(max(a[1], b[1], c[1])))
        x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, size), min(y1, size)
        if x1 <= x0 or y1 <= y0:
            continue
        xs = np.arange(x0, x1) + 0.5
        ys = np.arange(y0, y1) + 0.5
        shp = (len(ys), len(xs), ss, ss)
        X = np.broadcast_to(xs[None, :, None, None] + offs[None, None, None, :], shp).reshape(-1)
        Y = np.broadcast_to(ys[:, None, None, None] + offs[None, None, :, None], shp).reshape(-1)
        v0, v1 = b - a, c - a
        den = v0[0] * v1[1] - v1[0] * v0[1]
        if abs(den) < 1e-12:
            continue
        wx, wy = X - a[0], Y - a[1]
        l1 = (wx * v1[1] - v1[0] * wy) / den
        l2 = (v0[0] * wy - wx * v0[1]) / den
        l0 = 1 - l1 - l2
        ins = (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6)
        if not ins.any():
            continue
        l0, l1, l2 = l0[ins], l1[ins], l2[ins]
        pts.append(l0[:, None] * P[t, 0] + l1[:, None] * P[t, 1] + l2[:, None] * P[t, 2])
        tex_i.append(np.floor(Y[ins]).astype(np.int64) * size + np.floor(X[ins]).astype(np.int64))
        tri.append(np.full(ins.sum(), t, np.int64))
    if not pts:
        return np.zeros(0, np.int64), np.zeros((0, 3)), np.zeros(0, np.int64)
    return np.concatenate(tex_i), np.concatenate(pts), np.concatenate(tri)


def dilate(rgb, filled, n):
    """grow filled texels into empty ones (n rings, mean of filled 8-neighbours): bilinear / mip margin."""
    rgb, filled = rgb.copy(), filled.copy()
    for _ in range(n):
        acc = np.zeros_like(rgb)
        cnt = np.zeros(filled.shape, np.float32)
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                if dx == 0 and dy == 0:
                    continue
                f = np.roll(np.roll(filled, dy, 0), dx, 1)
                acc += np.roll(np.roll(rgb * filled[..., None], dy, 0), dx, 1)
                cnt += f
        new = ~filled & (cnt > 0)
        if not new.any():
            break
        rgb[new] = acc[new] / cnt[new][:, None]
        filled = filled | new
    return rgb, filled


class SurfaceSampler:
    """linear base colour x ORM occlusion of the high-poly surface closest to given points, searching only the
    faces of the same output material bucket (so e.g. a wheel-arch liner never picks up the tyre behind it)."""

    def __init__(self, obj, A, src_mask, src_out):
        self.obj, self.A, self.mask, self.out = obj, A, src_mask, src_out
        self.bvh = {}
        self.verts = [tuple(v) for v in A["co"]]

    def tree(self, b):
        if b not in self.bvh:
            hs = np.nonzero(self.mask & (self.out == b))[0]
            if len(hs) == 0:
                hs = np.nonzero(self.mask & np.isin(self.out, [ORDER.index(n) for n in TEXTURED]))[0]
            self.bvh[b] = (BVHTree.FromPolygons(self.verts, [tuple(f) for f in self.A["fv"][hs]], all_triangles=True), hs)
        return self.bvh[b]

    def colours(self, pts, buckets):
        A = self.A
        col = np.zeros((len(pts), 3), np.float64)
        hit = np.zeros(len(pts), bool)
        for b in np.unique(buckets):
            bvh, hs = self.tree(int(b))
            q = np.nonzero(buckets == b)[0]
            face = np.full(len(q), -1, np.int64)
            loc = np.zeros((len(q), 3))
            fn = bvh.find_nearest
            for k, i in enumerate(q):
                r = fn(Vector(pts[i]), 0.25)
                if r[0] is not None:
                    loc[k] = r[0]
                    face[k] = hs[r[2]]
            ok = face >= 0
            q, face, loc = q[ok], face[ok], loc[ok]
            # barycentric coordinates on the high-poly triangle -> source UV
            T = A["P"][face]
            v0, v1, v2 = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0], loc - T[:, 0]
            d00, d01, d11 = (v0 * v0).sum(1), (v0 * v1).sum(1), (v1 * v1).sum(1)
            d20, d21 = (v2 * v0).sum(1), (v2 * v1).sum(1)
            den = np.where(np.abs(d00 * d11 - d01 * d01) < 1e-20, 1e-20, d00 * d11 - d01 * d01)
            w1 = np.clip((d11 * d20 - d01 * d21) / den, 0, 1)
            w2 = np.clip((d00 * d21 - d01 * d20) / den, 0, 1)
            w0 = np.clip(1 - w1 - w2, 0, 1)
            suv = (A["uv"][face] * np.stack([w0, w1, w2], 1)[:, :, None]).sum(1)
            for mi in np.unique(A["mi"][face]):
                k = A["mi"][face] == mi
                m = self.obj.material_slots[int(mi)].material
                im = material_images(m)
                if im["base"] is not None:
                    c = srgb_to_lin(sample(img_full(im["base"]), suv[k])[:, :3])
                else:
                    c = np.ones((k.sum(), 3), np.float32)
                    bsdf = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None) \
                        if m and m.use_nodes else None
                    if bsdf is not None and im["orm"] is None and im["crm"] is None:
                        c = c * np.array(bsdf.inputs["Base Color"].default_value[:3], np.float32)
                if im["orm"] is not None:
                    c = c * sample(img_full(im["orm"]), suv[k])[:, 0:1]
                col[q[k]] = c
            hit[q] = True
        return col, hit


def bake_texture(shell, sampler, path_webp, region=(0.0, 0.0, 1.0), size=1024, palette=()):
    """Texture bake by closest-surface lookup (no ray casting): every texel (2x2 sub-samples) of the shell's own
    UV islands is mapped to its 3D point, the closest high-poly face of the SAME output material bucket is found
    and its source textures are sampled there: linear base colour x ORM occlusion.  Matching by material keeps
    e.g. the wheel-arch liner from picking up the tyre behind it, as a ray-cast bake does.
    Islands are then dilated by 8 texels (bilinear / mip margins) and the palette cells are painted."""
    t0 = time.time()
    me = shell.data
    nfc = len(me.polygons)
    pm = np.empty(nfc, np.int32)
    me.polygons.foreach_get("material_index", pm)
    use = np.isin(pm, [ORDER.index(n) for n in TEXTURED])
    for an in ("uvcopy", "tsdup"):          # mirrored twins share their texels; reversed back faces too
        if an in me.attributes:
            v = np.empty(nfc, np.int32)
            me.attributes[an].data.foreach_get("value", v)
            use &= v == 0
    lt = np.empty(nfc, np.int32)
    me.polygons.foreach_get("loop_total", lt)
    assert (lt == 3).all()
    co = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", co)
    co = co.reshape(-1, 3).astype(np.float64)
    lv = np.empty(len(me.loops), np.int32)
    me.loops.foreach_get("vertex_index", lv)
    uv = np.empty(len(me.loops) * 2, np.float32)
    me.uv_layers["bake"].data.foreach_get("uv", uv)
    uv = uv.reshape(-1, 3, 2).astype(np.float64)
    P = co[lv].reshape(-1, 3, 3)
    sel = np.nonzero(use)[0]
    # palette faces (all corners on one cell centre) have no area in UV space -> skipped by the rasteriser
    tex_i, pts, tri = raster_uv(uv[sel], P[sel], size)
    tri_out = pm[sel][tri]
    col, hit = sampler.colours(pts, tri_out)
    # average the sub-samples per texel
    tex_i, col = tex_i[hit], col[hit]
    acc = np.zeros((size * size, 3))
    cnt = np.zeros(size * size)
    np.add.at(acc, tex_i, col)
    np.add.at(cnt, tex_i, 1)
    filled = cnt > 0
    rgb = np.zeros((size * size, 3))
    rgb[filled] = acc[filled] / cnt[filled][:, None]
    rgb, filled = dilate(rgb.reshape(size, size, 3), filled.reshape(size, size), 8)
    lin = np.clip(rgb, 0, 1)
    srgb = np.where(lin <= 0.0031308, lin * 12.92, 1.055 * lin ** (1 / 2.4) - 0.055)
    a = np.ones((size, size, 4), np.float32)
    a[..., :3] = srgb
    h = max(1, int(round(PALETTE_CELL * region[2]))) / 2.0
    for u, v, c in palette:                # flat colour cells of the tiny islands
        c = np.clip(np.array(c), 0, 1)
        x, y = u * size, v * size
        a[int(round(y - h)):int(round(y + h)), int(round(x - h)):int(round(x + h)), :3] = \
            np.where(c <= 0.0031308, c * 12.92, 1.055 * c ** (1 / 2.4) - 0.055)
    if region != (0.0, 0.0, 1.0):
        merge_rgba(a, path_webp, region)
    else:
        save_rgba(a, path_webp)
    log("baked %s: %d faces, %d texels (%d sub-samples) in %.0fs" % (
        os.path.basename(path_webp), len(sel), int((cnt > 0).sum()), len(pts), time.time() - t0))


def unify_corners(o):
    """corners of one vertex with the same material: share one colour and (where they agree within ~6
    degrees) one normal, so the exporter can weld them -> roughly half the vertices of a per-corner mesh."""
    me = o.data
    nl = len(me.loops)
    lv = np.empty(nl, np.int32)
    me.loops.foreach_get("vertex_index", lv)
    pm = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("material_index", pm)
    lt = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("loop_total", lt)
    lm = np.repeat(pm, lt)
    cn = np.empty(nl * 3, np.float32)
    me.corner_normals.foreach_get("vector", cn)
    cn = cn.reshape(-1, 3).astype(np.float64)
    ca = me.color_attributes.get("Col")
    col = np.empty(nl * 4, np.float32)
    ca.data.foreach_get("color", col)
    col = col.reshape(-1, 4)
    key = lv.astype(np.int64) * 64 + lm
    order = np.argsort(key, kind="stable")
    ks = key[order]
    starts = np.nonzero(np.r_[True, ks[1:] != ks[:-1]])[0]
    ends = np.r_[starts[1:], len(ks)]
    for s0, s1 in zip(starts, ends):
        if s1 - s0 < 2:
            continue
        g = order[s0:s1]
        c = col[g]
        if np.abs(c - c.mean(axis=0)).max() < 0.06:
            col[g] = c.mean(axis=0)
        rest = list(g)
        while rest:
            ref = cn[rest[0]]
            grp = [li for li in rest if cn[li] @ ref > 0.9945]
            if len(grp) > 1:
                m = cn[grp].sum(axis=0)
                cn[grp] = m / max(np.linalg.norm(m), 1e-9)
            rest = [li for li in rest if li not in grp]
    ca.data.foreach_set("color", col.reshape(-1))
    me.normals_split_custom_set([tuple(x) for x in cn])
    me.update()


def build(key, roots, out_dir, tex_dir):
    sp = SPEC[key]
    budget, budget_far, budget_cabin = sp["near"], sp["far"], sp["cabin"]
    path = os.path.join(roots[sp["repo"]], sp["src"])
    t0 = time.time()
    # the image caches are keyed by image name, and different sources reuse names ("Body_BaseColor",
    # "Paint_BaseColor" ...): never carry them over from the previous vehicle of the same run
    _IMG_CACHE.clear()
    _FULL_CACHE.clear()
    obj = import_glb(path)
    orient_and_place(obj, sp.get("rot_z", 0.0))
    A = face_arrays(obj)
    mats_src = A["mats"]
    mname = np.array(mats_src)[A["mi"]] if mats_src else np.array([""] * len(A["mi"]))
    glass = np.isin(mname, GLASS_SRC)
    lens = np.isin(mname, list(LENS_SRC))
    decal = mname == sp.get("decal", "\0")
    # clear lamp covers (small M_glass_clear islands next to lenses): transparent, so the lamp housing and the
    # lens elements below them count as exterior
    gc_all = mname == "M_glass_clear"
    lamp_cover = np.zeros(len(mname), bool)
    lens_i = np.nonzero(lens)[0]
    if gc_all.any() and len(lens_i):
        kd = KDTree(len(lens_i))
        for j, i in enumerate(lens_i):
            kd.insert(Vector(A["c"][i]), j)
        kd.balance()
        lab = islands(A["fv"], gc_all, A["co"])
        for L in np.unique(lab[lab >= 0]):
            fs = np.nonzero(lab == L)[0]
            if A["area"][fs].sum() < 0.4 and \
                    min(kd.find(Vector(A["c"][i]))[2] for i in fs[:: max(1, len(fs) // 12)]) < 0.12:
                lamp_cover[fs] = True
    log("see-through lamp covers: %d faces" % lamp_cover.sum())
    cls, pos, neg = classify(A, glass, see_through=lamp_cover)
    # faces seen only from behind are wound inward in the source (double-sided materials): turn them round
    flip_faces(obj, neg & ~pos)
    opn = A["open"]
    A = face_arrays(obj)
    two_sided = (pos & neg & (cls == EXT) & ~glass & ~decal)
    a = obj.data.attributes.new("ts", "INT", "FACE")
    a.data.foreach_set("value", two_sided.astype(np.int32))
    col, ao, metal, rough, emis = bake_colours(obj, A)

    # ----- output material per face
    out = np.full(len(mname), ORDER.index("trim"), np.int32)
    out[(rough < 0.55)] = ORDER.index("gloss")
    out[(metal > 0.5) | (mname == "M_mirror")] = ORDER.index("metal")
    out[np.isin(mname, ("M_Paint", "M_Body"))] = ORDER.index("paint")
    out[glass] = ORDER.index("glass")
    # lenses: clear -> headlight at the front (contract +Z = Blender -Y), reversing lamp at the rear
    cy, zc = A["c"][:, 1], A["c"][:, 2]
    for m, tgt in LENS_SRC.items():
        s = mname == m
        if tgt is None:
            out[s & (cy < 0)] = ORDER.index("headlight")
            out[s & (cy >= 0)] = ORDER.index("reverse")
        else:
            out[s] = ORDER.index(tgt)
    # lamps drawn by an emission texture (police light bar, lamps in M_Details)
    lit = (emis.max(axis=1) > 0.25) & ~glass & ~lens
    if lit.any():
        r, g, b = emis[:, 0], emis[:, 1], emis[:, 2]
        red = (r > 2.5 * g) & (r > 2.5 * b)
        amber = ~red & (r > 1.6 * b) & (g > 0.25 * r) & (b < 0.6 * g)
        out[lit & red] = ORDER.index("taillight")
        out[lit & amber] = ORDER.index("indicator")
        out[lit & ~red & ~amber & (cy < 0)] = ORDER.index("headlight")
        out[lit & ~red & ~amber & (cy >= 0)] = ORDER.index("reverse")
        log("emission-textured lamp faces: %d (red %d, amber %d)" % (lit.sum(), (lit & red).sum(), (lit & amber).sum()))
    if sp.get("beacon_z"):
        bz = sp["beacon_z"]
        bsel = (lens | lit) & (zc > bz) & (out != ORDER.index("indicator"))
        out[bsel] = ORDER.index("beacon")
        log("roof beacon faces above %.2f m: %d" % (bz, bsel.sum()))
    col[lens | lit] = 1.0
    out[decal] = ORDER.index("decal")
    # clear lamp covers (small M_glass_clear islands next to lenses) take the colour of the lens below
    out[lamp_cover] = ORDER.index("lamp_glass")
    col[lamp_cover] = 1.0
    gc = (mname == "M_glass_clear") & (cls == EXT) & ~lamp_cover
    lab = islands(A["fv"], gc, A["co"])
    lens_idx = np.nonzero(lens | lit)[0]
    covers = 0
    if len(lens_idx):
        kd = KDTree(len(lens_idx))
        for j, i in enumerate(lens_idx):
            kd.insert(Vector(A["c"][i]), j)
        kd.balance()
        for L in np.unique(lab[lab >= 0]):
            fs = np.nonzero(lab == L)[0]
            ar = A["area"][fs].sum()
            dmin = min(kd.find(Vector(A["c"][i]))[2] for i in fs[:: max(1, len(fs) // 12)])
            if ar < 0.4 and dmin < 0.12:
                covers += 1
                for i in fs:
                    _, j, _ = kd.find(Vector(A["c"][i]))
                    out[i] = out[lens_idx[j]]
                col[fs] = 1.0
    log("lamp covers -> lights: %d islands" % covers)
    col[glass] = 1.0

    # ----- dims (contract space: x = blender x, y = blender z, z = -blender y)
    keep = cls != HIDDEN
    body = (A["role"] == 0)
    pts = A["P"][keep].reshape(-1, 3)
    bpts = A["P"][keep].reshape(-1, 3)
    bpts = bpts[(bpts[:, 2] > 0.35) & (bpts[:, 2] < 0.8)]          # below the mirrors
    wheels = A["role"] == 4
    wp = A["P"][wheels].reshape(-1, 3)
    axle_z = []
    if len(wp):
        order = np.sort(-A["c"][wheels, 1])   # cluster wheel face centroids along the length into axles
        groups = [[order[0]]]
        for z in order[1:]:
            if z - groups[-1][-1] > 0.25:
                groups.append([])
            groups[-1].append(z)
        axle_z = [round(float((g[0] + g[-1]) / 2), 3) for g in groups if len(g) > 50]
    dims = {
        "length": round(float(pts[:, 1].max() - pts[:, 1].min()), 3),
        "width_body": round(float(bpts[:, 0].max() - bpts[:, 0].min()), 3) if len(bpts) else None,
        "width_mirrors": round(float(pts[:, 0].max() - pts[:, 0].min()), 3),
        "height": round(float(pts[:, 2].max()), 3),
        "front": round(float(-pts[:, 1].min()), 3),
        "rear": round(float(-pts[:, 1].max()), 3),
        "axles": axle_z,
        "wheel_radius": round(float(wp[:, 2].max() / 2), 3) if len(wp) else None,
        "origin": "ground, centre of length and width",
        "source": "%s: %s" % ({DS: "github30/fable52-ds", GPT: "github30/gpt62-astra-vs-fable52"}[sp["repo"]], sp["src"]),
    }
    if sp.get("licence"):
        dims["licence"] = sp["licence"]
    log(key, "dims", dims)

    name = "npc_" + key
    bake = bool(sp.get("bake", True))
    tex_name = sp.get("texture", name)
    region = sp.get("region", (0.0, 0.0, 1.0))
    dec_tex = sp.get("decal_texture", tex_name)
    mats = make_mats("", texture=tex_name if bake else None, decal_texture=dec_tex if sp.get("decal") else None)
    # reference colours for the decimated meshes: the baked texture already holds base colour x AO; the
    # vertex colour of textured faces keeps a weak, smooth AO (the shader also uses it to occlude reflections)
    fcol = col.mean(axis=1)
    if bake:
        tx = np.isin(out, [ORDER.index(n) for n in TEXTURED])
        fcol[tx] = (np.clip(ao.mean(axis=1), 0.0, 1.0) ** 0.3)[tx, None]
    # ----- near LOD
    cab = submesh(obj, key + "_cabin", cls == CABIN, np.full(len(out), ORDER.index("cabin")), col * 0.45, mats)
    shell = submesh(obj, key + "_shell", (cls == EXT) & ~decal, out, col, mats)
    E, C = (cls == EXT) & ~decal, cls == CABIN
    wgt = A["area"] * (0.03 + opn) ** 2           # what you can actually see dominates the vertex colour
    ref_ext = (A["c"][E], fcol[E], out[E], wgt[E], A["n"][E])
    ref_cab = (A["c"][C], fcol[C] * 0.45, np.full(C.sum(), ORDER.index("cabin")), A["area"][C], A["n"][C])
    nc = decimate(cab, budget_cabin) if len(cab.data.polygons) else 0
    if nc:
        resurface(cab, ref_cab, two_sided_attr=False)
        unify_corners(cab)
    extra_objs = []
    if sp.get("decal"):
        dm = (cls == EXT) & decal
        dec = submesh(obj, key + "_decal", dm, out, np.ones_like(col), mats, keep_uv=True)
        dec.data.polygons.foreach_set("use_smooth", [False] * len(dec.data.polygons))
        extra_objs.append(dec)
        st162_markings(obj, sp["decal"], os.path.join(tex_dir, dec_tex + ".webp"))
        log("decal faces kept as-is: %d" % len(dec.data.polygons))
    if sp.get("taxi"):
        # roof: highest body point near the middle of the length
        rp = A["P"][body & keep].reshape(-1, 3)
        roof_y = float(np.median(rp[rp[:, 2] > rp[:, 2].max() - 0.03][:, 1]))
        roof_z = float(rp[(np.abs(rp[:, 0]) < 0.25) & (np.abs(rp[:, 1] - roof_y) < 0.12)][:, 2].max())
        extra_objs.append(add_taxi_lamp(mats, roof_z, roof_y))
        dims["height"] = round(roof_z + 0.18, 3)
    lamp_tris = sum(len(o.data.polygons) for o in extra_objs)
    # (the taxi decimates exactly like the hybrid, lamp not subtracted: same shell -> same UVs -> shared texture)
    mirror = bool(sp.get("mirror"))
    sym_dx = symmetry_offset(shell) if mirror else 0.0
    shift_x(shell, -sym_dx)           # mirror plane on x = 0 for the symmetric decimation / mirrored UVs
    ns = decimate(shell, budget - nc - (0 if sp.get("taxi") else lamp_tris), symmetric=mirror)
    # undecorated copy for the far LOD, taken BEFORE the UVs: the near atlas has hundreds of islands, and the
    # seams pin the collapse so hard that a 10x decimation tears the mesh apart.  The far LOD stays vertex
    # coloured (base x AO), as it always was for the regular traffic.
    shell_lo = shell.copy()
    shell_lo.data = shell.data.copy()
    bpy.context.scene.collection.objects.link(shell_lo)
    if bake:
        txr = E & np.isin(out, [ORDER.index(n) for n in TEXTURED])
        sampler = SurfaceSampler(obj, A, (cls == EXT) & ~glass & ~decal & ~lens, out)
        palette = unwrap(shell, region, ref=(A["c"][txr], col.mean(axis=1)[txr], out[txr]), mirror=mirror,
                         sampler=sampler)
    shift_x(shell, sym_dx)
    shift_x(shell_lo, sym_dx)
    resurface(shell, ref_ext)
    unify_corners(shell)
    if bake:
        bake_texture(shell, sampler, os.path.join(tex_dir, tex_name + ".webp"), region, palette=palette)
    log("near LOD: shell %d + cabin %d + extra %d tris" % (ns, nc, lamp_tris))
    near_objs = [shell] + ([cab] if nc else []) + extra_objs
    st = ux.export_umsh(os.path.join(out_dir, name + ".umsh"), near_objs, extra={"dims": dict(dims, lod="near")},
                        material_order=ORDER)

    # ----- far LOD: further decimated shell, no cabin, opaque glass, merged trims
    if not budget_far:
        # ST162 (at most one in traffic, heavily non-manifold source that does not survive a strong
        # decimation): no far LOD, the engine draws the near mesh at every distance
        p_far = os.path.join(out_dir, name + "_far.umsh")
        for f in (p_far, p_far[:-5] + ".json"):
            if os.path.exists(f):
                os.remove(f)
        log("%s done in %.0fs: near %d tris, no far LOD" % (key, time.time() - t0, st["triangles"]))
        return dims, st, None
    far = shell_lo
    far.name = key + "_far"
    me = far.data
    # far: no see-through lamp covers (the lens elements below them are the lamps)
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.material_index == ORDER.index("lamp_glass")], context="FACES_ONLY")
    bm.to_mesh(me)
    bm.free()
    me.update()
    # small loose parts (bolts, brackets, emblem pieces ... thousands of them at the near density) cannot be
    # collapsed below a few triangles each and leave the quadric decimation too little budget for the body
    # panels, which then tear: drop parts under FAR_MIN_PART m^2 (invisible beyond the 55 m switch anyway)
    nfp = len(me.polygons)
    fvv = np.empty(nfp * 3, np.int32)
    me.polygons.foreach_get("vertices", fvv)
    fvv = fvv.reshape(-1, 3)
    cov = np.empty(len(me.vertices) * 3, np.float32)
    me.vertices.foreach_get("co", cov)
    cov = cov.reshape(-1, 3).astype(np.float64)
    far_ = np.empty(nfp, np.float32)
    me.polygons.foreach_get("area", far_)
    lab = islands(fvv, np.ones(nfp, bool), cov)
    _, inv = np.unique(lab, return_inverse=True)
    parea = np.bincount(inv, weights=far_)
    drop = parea[inv] < FAR_MIN_PART
    bm = bmesh.new()
    bm.from_mesh(me)
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[bm.faces[i] for i in np.nonzero(drop)[0]], context="FACES")
    bm.to_mesh(me)
    bm.free()
    me.update()
    log("far LOD: dropped %d small loose parts (%d faces, %.2f m^2)" % (
        (parea < FAR_MIN_PART).sum(), drop.sum(), far_[drop].sum()))
    mi = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("material_index", mi)
    mi[mi == ORDER.index("glass")] = ORDER.index("glass_dark")
    mi[mi == ORDER.index("gloss")] = ORDER.index("trim")
    mi[mi == ORDER.index("reverse")] = ORDER.index("trim")
    me.polygons.foreach_set("material_index", mi)
    nf = decimate(far, budget_far - sum(len(o.data.polygons) for o in extra_objs if not o.name.endswith("_decal")))
    fcol_far = col.mean(axis=1)[E]           # untextured: the vertex colour carries base colour x AO
    ref_far = (ref_ext[0], fcol_far, np.where(np.isin(ref_ext[2], [ORDER.index("gloss"), ORDER.index("reverse")]),
                                                 ORDER.index("trim"), ref_ext[2]), ref_ext[3], ref_ext[4])
    resurface(far, ref_far)
    unify_corners(far)
    far_objs = [far] + [o for o in extra_objs if not o.name.endswith("_decal")]
    st2 = ux.export_umsh(os.path.join(out_dir, name + "_far.umsh"), far_objs, extra={"dims": dict(dims, lod="far")},
                         material_overrides={n: {"texture": None} for n in TEXTURED},
                         material_order=ORDER)
    log("%s done in %.0fs: near %d tris, far %d tris" % (key, time.time() - t0, st["triangles"], st2["triangles"]))
    return dims, st, st2


# --------------------------------------------------------------------------------------
# previews (from the written UMSH files)
# --------------------------------------------------------------------------------------
def previews(key, out_dir, pdir, tex_dir):
    import carlib as cl
    ux.TEX_DIRS[:] = [tex_dir, cl.TEX]
    cl.reset_scene()
    cl.setup_render(900, 520, samples=16, sun_dir=(0.6, 1.0, 0.45))
    cl.add_ground(0.0)
    near = cl.load_umsh(os.path.join(out_dir, "npc_%s.umsh" % key), "near")
    pf = os.path.join(out_dir, "npc_%s_far.umsh" % key)
    far = cl.load_umsh(pf, "far") if os.path.exists(pf) else None
    # show the paint with a typical NPC tint in the preview (engine: paint colour x instance tint)
    tint = {"taxi": (0.9, 0.62, 0.05), "hybrid": (0.55, 0.03, 0.04), "kei": (0.2, 0.42, 0.62),
            "minivan": (0.04, 0.04, 0.045)}.get(key, (0.9, 0.9, 0.9))
    pm = bpy.data.materials.get("paint")
    if pm is not None:
        for n in pm.node_tree.nodes:
            if n.type == "RGB":
                n.outputs[0].default_value = (*tint, 1)
    ys = [v.co.y for v in near.data.vertices]
    L = max(ys) - min(ys)
    if far:
        far.hide_render = True
    d = max(L, 3.0) * 1.2
    paths = []
    for tag, eye in (("front", (d * 0.62, d * 0.32, d * 0.95)), ("rear", (-d * 0.65, d * 0.38, -d * 0.9)),
                     ("side", (d * 1.25, d * 0.12, 0.0))):
        p = os.path.join(pdir, "%s_%s.jpg" % (key, tag))
        cl.render(p, eye, (0, min(1.1, d * 0.18), 0), fov=42)
        paths.append(p)
    if far:
        near.hide_render = True
        far.hide_render = False
        p = os.path.join(pdir, "%s_far.jpg" % key)
        cl.render(p, (d * 0.62, d * 0.32, d * 0.95), (0, min(1.1, d * 0.18), 0), fov=42)
        paths.append(p)
    return paths


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    opt = {}
    keys = []
    it = iter(argv)
    for a in it:
        if a in ("--ds", "--gpt", "--out", "--tex", "--preview"):
            opt[a] = next(it)
        elif a.startswith("--"):
            opt[a] = True
        else:
            keys.append(a)
    if not keys or "all" in keys:
        keys = list(SPEC)
    roots = {
        DS: opt.get("--ds") or os.environ.get("DS_REPO") or os.path.join(REPO, "..", "github30", "fable52-ds"),
        GPT: opt.get("--gpt") or os.environ.get("GPT62_REPO") or os.path.join(REPO, "..", "github30", "gpt62-astra-vs-fable52"),
    }
    out = opt.get("--out") or os.path.join(REPO, "web", "assets", "models")
    tex = opt.get("--tex") or os.path.join(REPO, "web", "assets", "tex")
    os.makedirs(tex, exist_ok=True)
    pdir = opt.get("--preview") or "/tmp/traffic_preview"
    os.makedirs(pdir, exist_ok=True)
    summary = {}
    for k in keys:
        dims, st, st2 = build(k, roots, out, tex)
        errs = []
        for f in ("npc_%s.umsh" % k, "npc_%s_far.umsh" % k):
            if not os.path.exists(os.path.join(out, f)):
                continue
            e, w, s = uv_.validate(os.path.join(out, f), quiet=True)
            errs += e
            log("validate", f, "errors", e, "warnings", w[:4])
        summary[k] = (dims, st["triangles"], st2["triangles"] if st2 else 0, errs)
        if not opt.get("--norender"):
            log("previews", previews(k, out, pdir, tex))
    for k, (dims, a, b, e) in summary.items():
        log("SUMMARY %-8s near %5d far %5d len %.2f w %.2f h %.2f axles %s errors %d" % (
            k, a, b, dims["length"], dims["width_body"] or 0, dims["height"], dims["axles"], len(e)))


if __name__ == "__main__":
    main()
