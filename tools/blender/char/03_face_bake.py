"""Step 3: new UV atlases for skin (uv 'atlas'), camera-projection UV of the warped portrait, and bake of the projected
photo + its blend mask into the atlas layout.  -> $WORK/03_face.blend, proj_rgb.png, proj_mask.png"""
import bpy, bmesh, os, sys, json, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
bpy.ops.wm.open_mainfile(filepath=os.path.join(WORK, "02_fit.blend"))
body = bpy.data.objects["akari_body"]; me = body.data
cam = json.load(open(os.path.join(WORK, "fit_cam.json")))
F, RES = cam["F"], cam["res"]; cl = np.array(cam["loc"])

# ---- UV islands of the MakeHuman layout -> classify
bm = bmesh.new(); bm.from_mesh(me)
uvl = bm.loops.layers.uv.active
at = bm.loops.layers.uv.new("atlas")
pr = bm.loops.layers.uv.new("proj")
bk = bm.loops.layers.uv.new("bakeuv")
col = bm.loops.layers.color.new("facing")
fm = bm.faces.layers.int.new("skinpart")   # 0 = face texture, 1 = body texture
uvl = bm.loops.layers.uv[0]
bm.faces.ensure_lookup_table()
parent = {}
def find(x):
    while parent[x] != x:
        parent[x] = parent[parent[x]]; x = parent[x]
    return x
def key(l):
    return (l.vert.index, round(l[uvl].uv.x, 5), round(l[uvl].uv.y, 5))
for f in bm.faces:
    ks = [key(l) for l in f.loops]
    for k in ks: parent.setdefault(k, k)
    for k in ks[1:]: parent[find(k)] = find(ks[0])
isl = {}
for f in bm.faces:
    isl.setdefault(find(key(f.loops[0])), []).append(f)
def classify(fs):
    uv = np.array([l[uvl].uv[:] for f in fs for l in f.loops]); co = np.array([v.co[:] for f in fs for v in f.verts])
    c = co.mean(0); n = len(fs)
    if n > 3500: return "torso"
    if n > 2500: return "head"
    if c[2] < 0.3: return "foot"
    if abs(c[0]) > 0.25: return "hand_L" if c[0] > 0 else "hand_R"
    if n > 350: return "mouth"
    return "socket"
# atlas boxes (Blender UV space, v up): name -> (u0, v0, u1, v1), shared with 03_compose.py
BOX = {"head": (0.004, 0.004, 0.780, 0.996), "mouth": (0.79, 0.80, 0.995, 0.995), "socket": (0.79, 0.66, 0.89, 0.79),
       "hand_L": (0.004, 0.504, 0.496, 0.996), "hand_R": (0.504, 0.504, 0.996, 0.996), "torso": (0.004, 0.004, 0.996, 0.496),
       "foot": (0.9, 0.0, 1.0, 0.05)}
info = {}
MAG = float(os.environ.get("HEAD_MAG", "4.0"))      # face magnification in the head island (more texels for the face)
def magnify(u, v, cu, cv, a):
    """radial Moebius magnification of the unit box around (cu,cv); box boundary stays fixed. Shared with 03_compose.py"""
    du, dv = u - cu, v - cv
    r = (du * du + dv * dv) ** 0.5
    if r < 1e-9: return u, v
    R = min(((1 - cu) / du if du > 0 else (-cu / du if du < 0 else 1e9)), ((1 - cv) / dv if dv > 0 else (-cv / dv if dv < 0 else 1e9))) * r
    t = min(r / R, 1.0)
    g = a * t / (1 + (a - 1) * t)
    return cu + du / r * R * g, cv + dv / r * R * g
for r, fs in isl.items():
    c = classify(fs)
    uv = np.array([l[uvl].uv[:] for f in fs for l in f.loops])
    if c == "torso":   # only the neck / upper chest part is ever visible: box on that part
        sel = np.array([l.vert.co.z > 1.30 and abs(l.vert.co.x) < 0.17 for f in fs for l in f.loops])
        lo, hi = uv[sel].min(0), uv[sel].max(0)
    else:
        lo, hi = uv.min(0), uv.max(0)
    b = BOX[c]
    info.setdefault(c, []).append([float(lo[0]), float(lo[1]), float(hi[0]), float(hi[1])])
    if c == "head":
        # MakeHuman's head island spends most texels on scalp/neck: magnify radially around the nose tip
        nose = min((l for f in fs for l in f.loops if abs(l.vert.co.x) < 0.004), key=lambda l: l.vert.co.y)
        cu, cv = (nose[uvl].uv.x - lo[0]) / (hi[0] - lo[0]), (nose[uvl].uv.y - lo[1]) / (hi[1] - lo[1])
        info["head_center"] = [cu, cv]; info["head_mag"] = MAG
    for f in fs:
        f[fm] = 0 if c in ("head", "mouth", "socket") else 1
        for l in f.loops:
            u, v = l[uvl].uv
            u, v = (u - lo[0]) / (hi[0] - lo[0]), (v - lo[1]) / (hi[1] - lo[1])
            if c == "head":
                u, v = magnify(u, v, cu, cv, MAG)
            l[at].uv = (b[0] + u * (b[2] - b[0]), b[1] + v * (b[3] - b[1]))
json.dump({"box": BOX, "src": info}, open(os.path.join(WORK, "atlas_layout.json"), "w"), indent=1)
print("ISLANDS", list(info.keys()))

# ---- projection uv + facing mask
bm.normal_update()
fuv = []
for f in bm.faces:
    for l in f.loops:
        p = np.array(l.vert.co[:]); d = p - cl
        l[pr].uv = (0.5 + d[0] / d[1] * F / RES, 0.5 + d[2] / d[1] * F / RES)
        nrm = np.array(l.vert.normal[:]); vd = -d / np.linalg.norm(d)
        fa = float(np.clip((nrm @ vd - 0.22) / 0.38, 0, 1)); fa = fa * fa * (3 - 2 * fa)
        if f[fm] != 0 or l.vert.co.y > -0.03: fa = 0.0
        l[col] = (fa, fa, fa, 1)
        l[bk].uv = l[at].uv if f[fm] == 0 else (0.0, 0.0)
        if fa > 0.5 and l[at].uv.x < 0.78: fuv.append(l[at].uv[:])
fuv = np.array(fuv); print("FACE UV BBOX", fuv.min(0), fuv.max(0))
bm.to_mesh(me); bm.free()

# ---- bake
img_src = bpy.data.images.load(os.path.join(WORK, "photo_warped.png"))
img_src.alpha_mode = 'CHANNEL_PACKED'
N = 2048
def bake(name, use_mask):
    mat = bpy.data.materials.new("bake_" + name); mat.use_nodes = True
    nt = mat.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial"); em = nt.nodes.new("ShaderNodeEmission")
    uvn = nt.nodes.new("ShaderNodeUVMap"); uvn.uv_map = "proj"
    tex = nt.nodes.new("ShaderNodeTexImage"); tex.image = img_src; tex.extension = 'EXTEND'
    nt.links.new(uvn.outputs[0], tex.inputs[0])
    if use_mask:
        vc = nt.nodes.new("ShaderNodeVertexColor"); vc.layer_name = "facing"
        mul = nt.nodes.new("ShaderNodeMath"); mul.operation = 'MULTIPLY'
        nt.links.new(tex.outputs["Alpha"], mul.inputs[0]); nt.links.new(vc.outputs[0], mul.inputs[1])
        nt.links.new(mul.outputs[0], em.inputs[0])
    else:
        nt.links.new(tex.outputs["Color"], em.inputs[0])
    nt.links.new(em.outputs[0], out.inputs[0])
    tgt = nt.nodes.new("ShaderNodeTexImage")
    im = bpy.data.images.new("bk_" + name, N, N, alpha=False)
    if use_mask: im.colorspace_settings.name = 'Non-Color'
    tgt.image = im; nt.nodes.active = tgt
    me.materials.clear(); me.materials.append(mat)
    me.uv_layers.active = me.uv_layers["bakeuv"]
    for o in bpy.data.objects: o.select_set(False)
    body.select_set(True); bpy.context.view_layer.objects.active = body
    sc = bpy.context.scene; sc.render.engine = 'CYCLES'; sc.cycles.samples = 1; sc.cycles.device = 'CPU'
    bpy.ops.object.bake(type='EMIT', margin=6, use_clear=True)
    im.filepath_raw = os.path.join(WORK, f"proj_{name}.png"); im.file_format = 'PNG'; im.save()
old = [s.material for s in body.material_slots]
# only bake face-part polygons: temporarily move others off the atlas is unnecessary since mask=0 there
bake("rgb", False); bake("mask", True)
me.uv_layers.active = me.uv_layers["atlas"]
me.uv_layers["atlas"].active_render = True
me.materials.clear()
for m in old: me.materials.append(m)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(WORK, "03_face.blend"))
print("BAKED")
