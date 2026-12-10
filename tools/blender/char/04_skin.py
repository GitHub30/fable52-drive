"""Step 4: final skin materials/UVs on body + eyes/teeth/tongue using the composed atlases. -> $WORK/04_skin.blend"""
import bpy, bmesh, os, sys, json, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
bpy.ops.wm.open_mainfile(filepath=os.path.join(WORK, "03_face.blend"))
TEX = os.environ.get("CHAR_TEX", "/tmp/char/tex")
lay = json.load(open(os.path.join(WORK, "atlas_layout2.json")))["box"]

def mk_mat(name, tex, rough=0.5, sss=0.0, alpha=False, spec=0.5):
    m = bpy.data.materials.new(name); m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    if tex:
        t = m.node_tree.nodes.new("ShaderNodeTexImage")
        p = os.path.join(TEX, tex + ".png")
        t.image = bpy.data.images.get(tex + ".png") or bpy.data.images.load(p)
        m.node_tree.links.new(t.outputs["Color"], bsdf.inputs["Base Color"])
        if alpha:
            m.node_tree.links.new(t.outputs["Alpha"], bsdf.inputs["Alpha"]); m.blend_method = 'HASHED'
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Specular IOR Level"].default_value = spec
    if sss:
        bsdf.inputs["Subsurface Weight"].default_value = sss
        bsdf.inputs["Subsurface Radius"].default_value = (0.012, 0.006, 0.004)
        bsdf.inputs["Subsurface Scale"].default_value = 0.35
    return m

body = bpy.data.objects["akari_body"]; me = body.data
print("ATTRS", [(a.name, a.domain, len(a.data)) for a in me.attributes])
partv = np.zeros(len(me.polygons), np.int32); me.attributes["skinpart"].data.foreach_get("value", partv)
for n in [l.name for l in me.uv_layers if l.name != "atlas"]:
    me.uv_layers.remove(me.uv_layers[n])
if "facing" in me.color_attributes: me.color_attributes.remove(me.color_attributes["facing"])
m_face = mk_mat("skin_face", "chr_skin_face", 0.48, 0.25); m_body = mk_mat("skin_body", "chr_skin_body", 0.5, 0.25)
me.materials.clear(); me.materials.append(m_face); me.materials.append(m_body)
me.polygons.foreach_set("material_index", partv); me.update()

def remap(o, box, mat):
    b = lay[box]; uv = o.data.uv_layers.active.data
    a = np.zeros(len(uv) * 2); uv.foreach_get("uv", a); a = a.reshape(-1, 2)
    print(o.name, "uv range", a.min(0), a.max(0))
    a[:, 0] = b[0] + np.clip(a[:, 0], 0, 1) * (b[2] - b[0]); a[:, 1] = b[1] + np.clip(a[:, 1], 0, 1) * (b[3] - b[1])
    uv.foreach_set("uv", a.ravel())
    o.data.materials.clear(); o.data.materials.append(mat)
m_eye = mk_mat("eye", "chr_skin_face", 0.08, 0.0, spec=0.8); m_mouth = mk_mat("mouth", "chr_skin_face", 0.3, 0.0)
remap(bpy.data.objects["akari_eyes"], "eye", m_eye)
remap(bpy.data.objects["akari_teeth"], "teeth", m_mouth)
remap(bpy.data.objects["akari_tongue"], "tongue", m_mouth)
# --- eyes: drop the transparent cornea shells (tiny UV island in the texture corner)
ey = bpy.data.objects["akari_eyes"]
bm = bmesh.new(); bm.from_mesh(ey.data); uvl = bm.loops.layers.uv.active
eb = lay["eye"]
dead = [f for f in bm.faces if all(l[uvl].uv.x > eb[0] + 0.85 * (eb[2] - eb[0]) and l[uvl].uv.y < eb[1] + 0.15 * (eb[3] - eb[1]) for l in f.loops)]
bmesh.ops.delete(bm, geom=dead, context='FACES')
bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
bm.to_mesh(ey.data); bm.free()

# --- lashes: MakeHuman cards are very long -> shorten toward the lid
from mathutils.bvhtree import BVHTree
dg = bpy.context.evaluated_depsgraph_get()
bvh = BVHTree.FromObject(body, dg)
la = bpy.data.objects["akari_lashes"]
LASH = float(os.environ.get("LASH_SCALE", "0.26"))
for v in la.data.vertices:
    loc, nor, idx, dist = bvh.find_nearest(v.co)
    v.co = loc + (v.co - loc) * LASH

# --- profile tweaks (depth only, so the frontal photo projection stays aligned): smaller, less projecting nose
co = np.zeros(len(me.vertices) * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
mid = np.abs(co[:, 0]) < 0.004
tip = co[mid][np.argmin(co[mid][:, 1])]
print("NOSE TIP", tip)
def sstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)
d = np.linalg.norm((co - tip) * np.array([1.0, 0.6, 0.8]), axis=1)
w = 1 - sstep(0.004, 0.034, d)
co[:, 1] += w * float(os.environ.get("NOSE_BACK", "0.0045"))
co[:, 2] += w * 0.0015
# slightly softer chin projection / fuller lower face is kept as fitted
me.vertices.foreach_set("co", co.ravel()); me.update()

for o in bpy.data.objects:
    if o.type == 'MESH':
        for p in o.data.polygons: p.use_smooth = True
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(WORK, "04_skin.blend"))
