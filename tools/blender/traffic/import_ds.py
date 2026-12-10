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
Police and the pump engine bake their exterior colour into npc_police.webp / npc_firetruck.webp (lettering is
geometry there).  The EV bus livery is baked into the lower-left 768² of the shared npc_livery.webp; ST162 keeps
its alpha-masked decal faces, whose (blanked) markings atlas is downscaled into the top band of npc_livery.webp.
Run "all" (or evbus and st162 together) so both parts of npc_livery.webp are written.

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
  3. textures baked into vertex colours (linear base colour x ORM ambient occlusion, sampled per corner
     with a face-centre blend), metallic / roughness from the ORM map pick the output material bucket.
     Lamp lenses + the clear lamp covers above them become emissive head / indicator / tail lights.
  4. quadric decimation to the traffic budget (near LOD) and a second, much lighter far LOD
     (no cabin, opaque dark glass) for distant instances and shadows.
  5. export with tools/blender/umsh_export.py, validate, re-import the written UMSH and render previews.

Textures: 3 new 1024² WebP layers (npc_police, npc_firetruck, npc_livery); every other vehicle is vertex colour only.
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
SPEC = {
    "hybrid": dict(repo=DS, src="tools/models/sources/hybrid.glb", near=9000, far=2200, cabin=700),
    "kei": dict(repo=DS, src="tools/models/sources/kei.glb", near=8000, far=2000, cabin=600),
    "taxi": dict(repo=DS, src="tools/models/sources/hybrid.glb", near=9000, far=2200, cabin=700, taxi=True),
    "minivan": dict(repo=DS, src="tools/models/sources/minivan.glb", near=9500, far=2300, cabin=800),
    "bus": dict(repo=DS, src="tools/models/sources/bus.glb", near=13000, far=3000, cabin=1600),
    # the EV bus livery is too fine for vertex colours: baked into the lower 768^2 of the shared npc_livery texture
    "evbus": dict(repo=DS, src="tools/models/sources/evbus.glb", near=12000, far=2800, cabin=1200,
                  bake=True, texture="npc_livery", region=(0.0, 0.0, 0.75)),
    "truck_m": dict(repo=DS, src="tools/models/sources/truck_m.glb", near=12000, far=2700, cabin=400),
    "truck_l": dict(repo=DS, src="tools/models/sources/truck_l.glb", near=14000, far=3200, cabin=400),
    # emergency vehicles keep their livery and markings: their exterior colour is baked into one 1024^2
    # texture per vehicle (lettering there is modelled geometry, too fine for vertex colours)
    "police": dict(repo=GPT, src="police_crown_3d_fable52/export/game/police_crown_osaka_game.glb",
                   near=12000, far=2600, cabin=700, bake=True, beacon_z=1.66),
    "firetruck": dict(repo=GPT, src="fire_truck_3d_fable52/export/game/fire_truck_osaka_st_game.glb",
                      near=16000, far=4000, cabin=500, bake=True, beacon_z=2.45),
    # ST 162 (CC BY-SA 4.0, see LICENCE note in the sidecar): +X forward in the source -> rotate; its
    # markings are alpha-masked decal faces kept as-is (cutout) with the markings atlas downscaled to 1024^2
    "st162": dict(repo=GPT, src="ST162/ST162-game.glb", near=14000, far=None, cabin=600, rot_z=90.0,
                  decal="Fleet markings and instruments", beacon_z=2.3, texture="npc_livery",
                  licence="ST 162 model and adapted markings atlas: CC BY-SA 4.0 "
                          "(https://creativecommons.org/licenses/by-sa/4.0/). Reference photographs on Wikimedia Commons "
                          "by 屋根裏の提督 (大阪市消防局のスモールタンク車（ST）.jpg, 大阪市消防局スモールタンク車.jpg). "
                          "Converted for this game: decimated, colours baked to vertices, HINO / BRIDGESTONE "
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


def classify(A, glass_mask):
    """-> cls per face, and which side(s) of each face can be seen (pos = along its normal, neg = behind)."""
    co, fv, c, n = A["co"], A["fv"], A["c"], A["n"]
    nf = len(fv)
    t0 = time.time()
    bvh_all = build_bvh(co, fv, np.ones(nf, bool))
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


def decimate(o, target):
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
        bpy.context.view_layer.objects.active = o
        bpy.ops.object.modifier_apply(modifier="dec")
        # quadric collapse can fling a vertex far away on degenerate (flat / open) patches: drop those faces
        bm = bmesh.new()
        bm.from_mesh(o.data)
        bad = [f for f in bm.faces if any(any(v.co[k] < lo[k] or v.co[k] > hi[k] for k in range(3)) for v in f.verts)]
        if bad:
            log("decimate: dropped %d faces with vertices outside the source bounds" % len(bad))
            bmesh.ops.delete(bm, geom=bad, context="FACES")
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
    base_i, lamp_i = ORDER.index("trim"), ORDER.index("taxi_lamp")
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
    full = band
    if os.path.exists(path_webp):
        img = bpy.data.images.load(path_webp)
        a = np.empty(S * S * 4, np.float32)
        img.pixels.foreach_get(a)
        bpy.data.images.remove(img)
        full = a.reshape(S, S, 4).copy()
        full[S * 3 // 4:] = out[S * 3 // 4:]
    save_rgba(full, path_webp)


def unwrap(shell, region=(0.0, 0.0, 1.0)):
    for o in bpy.context.scene.objects:
        o.select_set(False)
    bpy.context.view_layer.objects.active = shell
    shell.select_set(True)
    me = shell.data
    uvl = me.uv_layers.new(name="bake")
    me.uv_layers.active = uvl
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_all(action="SELECT")
    bpy.ops.uv.smart_project(angle_limit=math.radians(60), island_margin=0.0025, area_weight=0.0,
                             correct_aspect=True, scale_to_bounds=True)
    bpy.ops.object.mode_set(mode="OBJECT")
    u0, v0, sz = region
    if (u0, v0, sz) != (0.0, 0.0, 1.0):
        uv = np.empty(len(me.loops) * 2, np.float32)
        uvl.data.foreach_get("uv", uv)
        uv = uv.reshape(-1, 2) * sz + np.array([u0, v0], np.float32)
        uvl.data.foreach_set("uv", uv.reshape(-1))


def bake_texture(shell, obj, mask_src, name, path_webp, region=(0.0, 0.0, 1.0), size=1024):
    """smart-UV the decimated shell and bake the high-poly base colour (Cycles, diffuse colour pass,
    selected-to-active) into one texture."""
    hi = obj.copy()
    hi.data = obj.data.copy()
    hi.name = name + "_bake_src"
    bpy.context.scene.collection.objects.link(hi)
    bm = bmesh.new()
    bm.from_mesh(hi.data)
    bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if not mask_src[f.index]], context="FACES")
    bm.to_mesh(hi.data)
    bm.free()
    img = bpy.data.images.new(name + "_bake", size, size, alpha=False)
    for slot in shell.material_slots:
        nt = slot.material.node_tree
        n = nt.nodes.new("ShaderNodeTexImage")
        n.image = img
        nt.nodes.active = n
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.device = "CPU"
    sc.cycles.samples = 4
    sc.render.bake.margin = 6
    for o in bpy.context.scene.objects:
        o.select_set(False)
    hi.select_set(True)
    shell.select_set(True)
    bpy.context.view_layer.objects.active = shell
    t0 = time.time()
    bpy.ops.object.bake(type="DIFFUSE", pass_filter={"COLOR"}, use_selected_to_active=True, cage_extrusion=0.03,
                        max_ray_distance=0.12, margin=6, target="IMAGE_TEXTURES")
    log("baked %s in %.0fs" % (name, time.time() - t0))
    for slot in shell.material_slots:           # take the bake node out again (export reads custom props only)
        nt = slot.material.node_tree
        for n in [n for n in nt.nodes if n.type == "TEX_IMAGE" and n.image == img]:
            nt.nodes.remove(n)
    a = np.empty(size * size * 4, np.float32)
    img.pixels.foreach_get(a)
    a = a.reshape(size, size, 4)
    a[..., 3] = 1.0
    merge_rgba(a, path_webp, region)
    bpy.data.objects.remove(hi)


def build(key, roots, out_dir, tex_dir):
    sp = SPEC[key]
    budget, budget_far, budget_cabin = sp["near"], sp["far"], sp["cabin"]
    path = os.path.join(roots[sp["repo"]], sp["src"])
    t0 = time.time()
    obj = import_glb(path)
    orient_and_place(obj, sp.get("rot_z", 0.0))
    A = face_arrays(obj)
    mats_src = A["mats"]
    mname = np.array(mats_src)[A["mi"]] if mats_src else np.array([""] * len(A["mi"]))
    glass = np.isin(mname, GLASS_SRC)
    lens = np.isin(mname, list(LENS_SRC))
    decal = mname == sp.get("decal", "\0")
    cls, pos, neg = classify(A, glass)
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
    gc = (mname == "M_glass_clear") & (cls == EXT)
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
    bake = bool(sp.get("bake"))
    tex_name = sp.get("texture", name)
    region = sp.get("region", (0.0, 0.0, 1.0))
    mats = make_mats("", texture=tex_name if bake else None, decal_texture=tex_name if sp.get("decal") else None)
    # reference colours for the decimated meshes: with a baked texture the vertex colour carries AO only
    fcol = col.mean(axis=1)
    if bake:
        tx = np.isin(out, [ORDER.index(n) for n in TEXTURED])
        fcol[tx] = ao.mean(axis=1)[tx, None]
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
    extra_objs = []
    if sp.get("decal"):
        dm = (cls == EXT) & decal
        dec = submesh(obj, key + "_decal", dm, out, np.ones_like(col), mats, keep_uv=True)
        dec.data.polygons.foreach_set("use_smooth", [False] * len(dec.data.polygons))
        extra_objs.append(dec)
        st162_markings(obj, sp["decal"], os.path.join(tex_dir, tex_name + ".webp"))
        log("decal faces kept as-is: %d" % len(dec.data.polygons))
    if sp.get("taxi"):
        # roof: highest body point near the middle of the length
        rp = A["P"][body & keep].reshape(-1, 3)
        roof_y = float(np.median(rp[rp[:, 2] > rp[:, 2].max() - 0.03][:, 1]))
        roof_z = float(rp[(np.abs(rp[:, 0]) < 0.25) & (np.abs(rp[:, 1] - roof_y) < 0.12)][:, 2].max())
        extra_objs.append(add_taxi_lamp(mats, roof_z, roof_y))
        dims["height"] = round(roof_z + 0.18, 3)
    lamp_tris = sum(len(o.data.polygons) for o in extra_objs)
    ns = decimate(shell, budget - nc - lamp_tris)
    if bake:
        unwrap(shell, region)         # before the copy: the far LOD keeps (decimated) UVs into the same texture
    shell_lo = shell.copy()           # undecorated copy for the far LOD
    shell_lo.data = shell.data.copy()
    bpy.context.scene.collection.objects.link(shell_lo)
    resurface(shell, ref_ext)
    if bake:
        bake_texture(shell, obj, (cls == EXT) & ~glass & ~decal, name, os.path.join(tex_dir, tex_name + ".webp"), region)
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
    mi = np.empty(len(me.polygons), np.int32)
    me.polygons.foreach_get("material_index", mi)
    mi[mi == ORDER.index("glass")] = ORDER.index("glass_dark")
    mi[mi == ORDER.index("gloss")] = ORDER.index("trim")
    mi[mi == ORDER.index("reverse")] = ORDER.index("trim")
    me.polygons.foreach_set("material_index", mi)
    nf = decimate(far, budget_far - sum(len(o.data.polygons) for o in extra_objs if not o.name.endswith("_decal")))
    ref_far = (ref_ext[0], ref_ext[1], np.where(np.isin(ref_ext[2], [ORDER.index("gloss"), ORDER.index("reverse")]),
                                                 ORDER.index("trim"), ref_ext[2]), ref_ext[3], ref_ext[4])
    resurface(far, ref_far)
    far_objs = [far] + [o for o in extra_objs if not o.name.endswith("_decal")]
    st2 = ux.export_umsh(os.path.join(out_dir, name + "_far.umsh"), far_objs, extra={"dims": dict(dims, lod="far")},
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
