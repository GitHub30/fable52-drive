"""Step 2 (iterative): fit the frontal face proportions of the MPFB head to the reference portrait using
MediaPipe landmarks detected on (a) the reference photo and (b) a render of the current head.
  blender -b -P 02_fit_step.py -- K        K=0: from 01_base.blend (bake targets, strip preview assets) and render
                                           K>0: apply the warp computed from render K-1's landmarks, then render K
Landmarks are produced between iterations by landmarks.py (host python). Output: $WORK/02_fit.blend, fit_K.png, fit_cam.json
"""
import bpy, os, sys, json, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from tps import TPS, similarity
from mathutils import Vector

K = int(sys.argv[sys.argv.index("--") + 1])
GAIN = float(os.environ.get("FIT_GAIN", "0.9"))
RES = 1024
CAM = dict(loc=(0.0, -1.6, 1.575), lens=135.0, sensor=36.0)

if K == 0:
    bpy.ops.wm.open_mainfile(filepath=os.path.join(WORK, "01_base.blend"))
    body = bpy.data.objects["akari_body"]
    for n in ("akari_mh_hair", "akari_mh_suit", "akari_brows", "akari_mh_shoes"):
        o = bpy.data.objects.get(n)
        if o and n != "akari_mh_shoes":
            bpy.data.objects.remove(o, do_unlink=True)
    for m in list(body.modifiers):
        if m.type == 'MASK':
            body.modifiers.remove(m)
    bpy.context.view_layer.objects.active = body
    body.select_set(True)
    bpy.ops.object.shape_key_remove(all=True, apply_mix=True)
    # delete helper geometry (everything not in 'body' group)
    import bmesh
    gi = body.vertex_groups["body"].index
    bm = bmesh.new(); bm.from_mesh(body.data)
    dl = bm.verts.layers.deform.verify()
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if gi not in v[dl]], context='VERTS')
    bm.to_mesh(body.data); bm.free()
else:
    bpy.ops.wm.open_mainfile(filepath=os.path.join(WORK, "02_fit.blend"))
    body = bpy.data.objects["akari_body"]

rig = bpy.data.objects["akari_rig"]
F = CAM["lens"] / CAM["sensor"] * RES
cx = cy = RES / 2
cam_loc = np.array(CAM["loc"])

def unproject(px, depth):
    """pixel -> world point at given depth (distance along +Y from camera)."""
    x = (px[:, 0] - cx) / F * depth
    z = -(px[:, 1] - cy) / F * depth
    return np.stack([cam_loc[0] + x, cam_loc[1] + depth, cam_loc[2] + z], 1)

if K > 0:
    lm_r = np.load(os.path.join(WORK, f"fit_{K-1}.npy"))[:468, :2]
    lm_p = np.load(os.path.join(WORK, "photo.npy"))[:468, :2]
    lm_pa = similarity(lm_p, lm_r)(lm_p)
    # raycast render landmarks onto the body mesh to get depths
    dg = bpy.context.evaluated_depsgraph_get()
    depth = np.zeros(len(lm_r)); ok = np.zeros(len(lm_r), bool)
    for i, p in enumerate(lm_r):
        d = Vector(((p[0] - cx) / F, 1.0, -(p[1] - cy) / F))
        hit, loc, nor, idx, obj, _ = bpy.context.scene.ray_cast(dg, Vector(cam_loc), d.normalized())
        if hit:
            depth[i] = loc.y - cam_loc[1]; ok[i] = True
    depth[~ok] = np.median(depth[ok])
    P0 = unproject(lm_r, depth); P1 = unproject(lm_pa, depth)
    disp = (P1 - P0) * GAIN
    print("FIT iter", K, "mean |disp| mm", 1000 * np.linalg.norm(disp, axis=1).mean(), "max", 1000 * np.linalg.norm(disp, axis=1).max(),
          "px rms", np.sqrt(((lm_pa - lm_r) ** 2).sum(1).mean()))
    tps = TPS(P0[:, [0, 2]], disp[:, [0, 2]], smooth=float(os.environ.get("FIT_SMOOTH", "0.002")))
    chin_z = P0[152, 2]; top_z = P0[10, 2]

    def sstep(a, b, x):
        t = np.clip((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)

    def warp(co, masked=True):
        d = tps(co[:, [0, 2]])
        if masked:
            m = 1 - sstep(-0.085, -0.02, co[:, 1])            # fade toward the back of the head
            m *= sstep(chin_z - 0.07, chin_z - 0.015, co[:, 2])  # fade below the chin
            m *= 1 - sstep(top_z + 0.01, top_z + 0.07, co[:, 2])  # fade into the skull cap
            m *= 1 - sstep(0.085, 0.12, np.abs(co[:, 0]))
            d = d * m[:, None]
        out = co.copy(); out[:, 0] += d[:, 0]; out[:, 2] += d[:, 1]
        return out

    def get(o):
        a = np.zeros(len(o.data.vertices) * 3); o.data.vertices.foreach_get("co", a); return a.reshape(-1, 3)

    def put(o, a):
        o.data.vertices.foreach_set("co", a.ravel()); o.data.update()

    put(body, warp(get(body)))
    la = bpy.data.objects["akari_lashes"]; put(la, warp(get(la)))
    # eyeballs: rigid per eye; teeth / tongue rigid
    ey = bpy.data.objects["akari_eyes"]; co = get(ey)
    shifts = {}
    for side, sel in (("L", co[:, 0] > 0), ("R", co[:, 0] <= 0)):
        c = co[sel].mean(0)[None]; c[0, 1] = -0.12
        s = warp(c) - c; co[sel] += s; shifts[side] = s[0]
    put(ey, co)
    for n in ("akari_teeth", "akari_tongue"):
        o = bpy.data.objects[n]; co = get(o); c = bpy.data.objects["akari_teeth"]
        cc = get(c).mean(0)[None]; cc[0, 1] = -0.13
        co += (warp(cc) - cc) * 0.7; put(o, co)
    bpy.context.view_layer.objects.active = rig
    bpy.ops.object.mode_set(mode='EDIT')
    for side in "LR":
        eb = rig.data.edit_bones["eye." + side]
        s = Vector(shifts[side]); eb.head += s; eb.tail += s
    bpy.ops.object.mode_set(mode='OBJECT')

bpy.ops.wm.save_as_mainfile(filepath=os.path.join(WORK, "02_fit.blend"))
json.dump(dict(CAM, F=F, res=RES), open(os.path.join(WORK, "fit_cam.json"), "w"))
# flat-ish portrait render for landmarking
for o in bpy.data.objects:
    if o.type == 'LIGHT':
        bpy.data.objects.remove(o, do_unlink=True)
for name, loc, energy in (("KeyL", (0.6, -2.5, 1.9), 60), ("FillL", (-1.2, -2.2, 1.5), 40)):
    l = bpy.data.lights.new(name, 'AREA'); l.energy = energy; l.size = 2.0
    o = bpy.data.objects.new(name, l); bpy.context.scene.collection.objects.link(o); o.location = loc
    look_at(o, (0, 0, 1.57))
cam = bpy.data.objects.new("PrevCam", bpy.data.cameras.new("PrevCam"))
bpy.context.scene.collection.objects.link(cam)
cam.data.sensor_width = CAM["sensor"]
render(os.path.join(WORK, f"fit_{K}.png"), CAM["loc"], (0, 0, CAM["loc"][2]), lens=CAM["lens"], w=RES, h=RES, samples=12)
