"""Step 8: game export.  Reduces the MakeHuman rig (163 bones) to the 20-joint engine skeleton (names the engine
animates: spine, neck, head, jaw, upperarm_L/R, forearm_L/R, hand_L/R), merges the skin weights accordingly,
decimates the heaviest meshes to the triangle budget and writes akari.umsh + akari.json (skinned, car model space).
-> $CHAR_OUT/akari.umsh, akari.json, $WORK/08_export.blend"""
import bpy, os, sys, json
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from common import *
import umsh_export as ux

bpy.ops.wm.open_mainfile(filepath=os.path.join(WORK, "07_pose.blend"))
OUT = os.environ.get("CHAR_OUT", os.path.join(REPO, "web", "assets", "models"))
TEX = os.environ.get("CHAR_TEX", "/tmp/char/tex"); ux.TEX_DIRS[:] = [TEX]
rig = bpy.data.objects["akari_rig"]
info = json.load(open(os.path.join(WORK, "pose_info.json")))

# ------------------------------------------------------------------ engine skeleton
# joint name -> (representative MakeHuman bone, parent joint); parents precede children
JOINTS = [("hips", "root", None), ("spine", "spine04", "hips"), ("chest", "spine02", "spine"),
          ("neck", "neck01", "chest"), ("head", "head", "neck"), ("jaw", "jaw", "head")]
for s in "LR":
    JOINTS += [("clavicle_" + s, "clavicle." + s, "chest"), ("upperarm_" + s, "upperarm01." + s, "clavicle_" + s),
               ("forearm_" + s, "lowerarm01." + s, "upperarm_" + s), ("hand_" + s, "wrist." + s, "forearm_" + s)]
for s in "LR":
    JOINTS += [("thigh_" + s, "upperleg01." + s, "hips"), ("shin_" + s, "lowerleg01." + s, "thigh_" + s),
               ("foot_" + s, "foot." + s, "shin_" + s)]
# MakeHuman bone -> joint (a bone not listed inherits the joint of its nearest listed ancestor)
MAP = {"root": "hips", "pelvis.L": "hips", "pelvis.R": "hips", "spine05": "hips", "spine04": "spine", "spine03": "spine",
       "spine02": "chest", "spine01": "chest", "breast.L": "chest", "breast.R": "chest",
       "neck01": "neck", "neck02": "neck", "neck03": "neck", "head": "head", "jaw": "jaw"}
for s in "LR":
    MAP.update({"clavicle." + s: "clavicle_" + s, "shoulder01." + s: "clavicle_" + s,
                "upperarm01." + s: "upperarm_" + s, "upperarm02." + s: "upperarm_" + s,
                "lowerarm01." + s: "forearm_" + s, "lowerarm02." + s: "forearm_" + s, "wrist." + s: "hand_" + s,
                "upperleg01." + s: "thigh_" + s, "upperleg02." + s: "thigh_" + s,
                "lowerleg01." + s: "shin_" + s, "lowerleg02." + s: "shin_" + s, "foot." + s: "foot_" + s})


def joint_of(bone):
    b = bone
    while b is not None:
        if b.name in MAP:
            return MAP[b.name]
        b = b.parent
    return "hips"


bmap = {b.name: joint_of(b) for b in rig.data.bones}
# extra check: lower-face bones that are not jaw children but move with the mandible stay on the head (static is fine)

arm = bpy.data.armatures.new("akari_skel"); skel = bpy.data.objects.new("akari_skel", arm)
bpy.context.scene.collection.objects.link(skel)
bpy.context.view_layer.objects.active = skel
bpy.ops.object.mode_set(mode='EDIT')
for name, src, parent in JOINTS:
    sb = rig.data.bones[src]
    eb = arm.edit_bones.new(name)
    eb.head = sb.head_local; eb.tail = sb.tail_local
    eb.matrix = sb.matrix_local
    eb.length = max(sb.length, 0.02)
    if parent:
        eb.parent = arm.edit_bones[parent]
bpy.ops.object.mode_set(mode='OBJECT')
names = [j[0] for j in JOINTS]
assert [b.name for b in arm.bones] == names, [b.name for b in arm.bones]

# ------------------------------------------------------------------ meshes: decimate, merge weights, rebind
DECIMATE = {"akari_teeth": 0.16, "akari_knit": float(os.environ.get("DEC_KNIT", "0.55")),
            "akari_jeans": float(os.environ.get("DEC_JEANS", "0.6")), "akari_tongue": 0.5, "akari_shoes": 0.75}
meshes = [o for o in bpy.data.objects if o.type == 'MESH']
for o in meshes:
    for m in list(o.modifiers):
        o.modifiers.remove(m)
    if o.name in DECIMATE:
        d = o.modifiers.new("dec", 'DECIMATE'); d.ratio = DECIMATE[o.name]; d.use_collapse_triangulate = True
        bpy.context.view_layer.objects.active = o
        bpy.ops.object.modifier_apply(modifier="dec")
    me = o.data
    gname = {g.index: g.name for g in o.vertex_groups}
    nv = len(me.vertices)
    W = np.zeros((nv, len(names)))
    jidx = {n: i for i, n in enumerate(names)}
    for v in me.vertices:
        for g in v.groups:
            n = gname[g.group]
            if n in bmap and g.weight > 0:
                W[v.index, jidx[bmap[n]]] += g.weight
    empty = W.sum(1) <= 1e-9
    if empty.any():
        print("WARN", o.name, int(empty.sum()), "unweighted vertices -> head/hips")
        W[empty, jidx["head" if o.name.startswith(("akari_hair", "akari_ear")) else "hips"]] = 1.0
    # keep the 4 strongest influences, drop tiny ones
    order = np.argsort(-W, axis=1)
    keep = np.zeros_like(W, bool); np.put_along_axis(keep, order[:, :4], True, axis=1)
    W = np.where(keep & (W > 0.01), W, 0.0); W /= W.sum(1, keepdims=True)
    for g in list(o.vertex_groups):
        o.vertex_groups.remove(g)
    for j, n in enumerate(names):
        sel = np.nonzero(W[:, j] > 0)[0]
        if len(sel):
            vg = o.vertex_groups.new(name=n)
            for w_, idx in zip(W[sel, j], sel):
                vg.add([int(idx)], float(w_), 'REPLACE')
    o.parent = skel
    o.matrix_parent_inverse.identity()
    m = o.modifiers.new("Armature", 'ARMATURE'); m.object = skel
bpy.data.objects.remove(rig, do_unlink=True)
for o in meshes:
    print(o.name, "tris", sum(len(p.vertices) - 2 for p in o.data.polygons))

# ------------------------------------------------------------------ export
anchors = {"eye": info["eye"], "hip": info["hip"], "grip_L": info["grip_L"], "grip_R": info["grip_R"],
           "wrist_L": info["wrist_L"], "wrist_R": info["wrist_R"]}
order = ["skin_face", "skin_body", "eye", "mouth", "lashes", "hair_cap", "hair", "hair_tie", "metal", "knit", "denim", "sneaker"]
st = ux.export_umsh(os.path.join(OUT, "akari.umsh"), meshes, anchors=anchors, axis="-Y", armature=skel,
                    material_order=order,
                    extra={"character": {"name": "Akari", "height_m": 1.68, "pose": "seated_driver",
                                         "space": "car model space (metres, +Y up, +Z forward, +X = car left)",
                                         "pose_solve": {k: info[k] for k in ("tilt", "thoracic", "eye_err_mm")}}})
print("EXPORT", json.dumps(st))
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(WORK, "08_export.blend"))
