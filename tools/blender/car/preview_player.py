"""Assembled previews of the player car (+ Akari) from the shipped UMSH files, placed like the engine does.

    /opt/blender/blender -b -P tools/blender/car/preview_player.py -- [--models DIR] [--tex DIR] [--out DIR]
        [--shots passenger,chase,front,rear,side,driver,hands,feet,cabin] [--samples N] [--noakari] [--steer RAD]

Views: passenger = the default in-game camera (passenger_eye, yaw -0.16, pitch -0.04, vertical fov 60 deg);
chase = engine chase camera (7.2 m behind, 2.7 m up, looking 3.5 m ahead at 1.05 m); front / rear / side = outside.
"""
import math
import os
import sys

import bpy
import numpy as np
from mathutils import Vector

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import carlib as cl  # noqa: E402
import umsh_export as ux  # noqa: E402


def fit_check():
    """Akari vertices that lie behind a nearby car surface (penetration), grouped by the car material hit"""
    from mathutils.bvhtree import BVHTree
    dg = bpy.context.evaluated_depsgraph_get()
    ak = bpy.data.objects["akari"]
    akv = [ak.matrix_world @ v.co for v in ak.data.vertices]
    vmat = {}
    for pg in ak.data.polygons:
        for vi in pg.vertices:
            vmat[vi] = ak.material_slots[pg.material_index].material.name
    res = {}
    for o in bpy.context.scene.objects:
        if o.type != "MESH" or o.name in ("akari", "_ground"):
            continue
        bvh = BVHTree.FromObject(o, dg)
        Mi = o.matrix_world.inverted()
        for vi, v in enumerate(akv):
            lv = Mi @ v
            loc, nrm, idx, dist = bvh.find_nearest(lv, 0.04)
            if loc is None:
                continue
            if (lv - loc).dot(nrm) < -0.004:
                pg = o.data.polygons[idx]
                mname = o.material_slots[pg.material_index].material.name
                key = "%s/%s<-%s" % (o.name, mname, vmat.get(vi, "?"))
                r_ = res.setdefault(key, [0, 0.0, []])
                r_[0] += 1
                r_[1] = max(r_[1], dist)
                r_[2].append(cl.b2c(np.array(v)))
    print("FIT akari verts", len(akv))
    for k, (n, d, ps) in sorted(res.items(), key=lambda x: -x[1][0]):
        ps = np.array(ps)
        print("FIT penetrating %-32s %5d verts, max depth %.1f mm, car-space box %s .. %s" % (
            k, n, 1000 * d, np.round(ps.min(0), 3).tolist(), np.round(ps.max(0), 3).tolist()))


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    opt = {}
    it = iter(argv)
    for a in it:
        if a in ("--models", "--tex", "--out", "--shots", "--samples", "--steer", "--w", "--h"):
            opt[a] = next(it)
        elif a.startswith("--"):
            opt[a] = True
    mdir = opt.get("--models") or cl.MODELS
    tdir = opt.get("--tex") or cl.TEX
    out = opt.get("--out") or "/tmp/player_preview"
    os.makedirs(out, exist_ok=True)
    shots = (opt.get("--shots") or "passenger,chase,front,rear,side,driver,hands,feet").split(",")
    samples = int(opt.get("--samples") or 24)
    steer = float(opt.get("--steer") or 0.0)
    W, H = int(opt.get("--w") or 960), int(opt.get("--h") or 540)

    cl.reset_scene()
    ux.TEX_DIRS[:] = [tdir, cl.TEX]
    cl.setup_render(W, H, samples=samples, sun_dir=(0.55, 1.0, 0.35), interior=True)
    cl.add_ground(0.0, color=(0.18, 0.18, 0.19, 1))
    import json
    A = json.load(open(os.path.join(mdir, "car_body.json")))["anchors"]
    body = cl.load_umsh(os.path.join(mdir, "car_body.umsh"), "body")
    cl.load_umsh(os.path.join(mdir, "car_interior.umsh"), "interior")
    st = cl.load_umsh(os.path.join(mdir, "car_steering.umsh"), "steering")
    ax = np.array(A["steering_axis"], np.float64)
    ax /= np.linalg.norm(ax)
    sy = np.array([0, 1.0, 0]) - ax * ax[1]
    sy /= np.linalg.norm(sy)
    sx = np.cross(sy, ax)
    Rb = np.stack([sx, sy, ax], axis=1)
    c, s = math.cos(-steer), math.sin(-steer)
    Rz = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
    cl.place(st, A["steering_pivot"], Rb @ Rz)
    for k, side in (("wheel_fl", 1), ("wheel_fr", -1), ("wheel_rl", 1), ("wheel_rr", -1)):
        w = cl.load_umsh(os.path.join(mdir, "car_wheel.umsh"), k)
        cl.place(w, A[k], np.eye(3) if side > 0 else np.diag([-1.0, 1.0, -1.0]))
    if not opt.get("--noakari") and os.path.exists(os.path.join(mdir, "akari.umsh")):
        cl.load_umsh(os.path.join(mdir, "akari.umsh"), "akari")
    # emissive previews: lamps dim (daytime), displays lit
    for m in bpy.data.materials:
        if m.get("kind") == "emissive" and m.use_nodes:
            b = next((n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
            if b is not None:
                b.inputs["Emission Strength"].default_value = 1.6 if m.name in ("screen", "cluster") else 0.15

    # the engine culls back faces of opaque materials: mimic that (back side -> transparent)
    ak = bpy.data.objects.get("akari")
    ak_mats = set(sl.material.name for sl in ak.material_slots if sl.material) if ak else set()
    for m in bpy.data.materials:
        if m.name in ak_mats or m.get("kind") in ("glass", "hair", "cutout") or not m.use_nodes or m.name.startswith("_"):
            continue
        nt = m.node_tree
        outn = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
        if outn is None or not outn.inputs["Surface"].links:
            continue
        src = outn.inputs["Surface"].links[0].from_socket
        geo = nt.nodes.new("ShaderNodeNewGeometry")
        tr = nt.nodes.new("ShaderNodeBsdfTransparent")
        mix = nt.nodes.new("ShaderNodeMixShader")
        nt.links.new(geo.outputs["Backfacing"], mix.inputs[0])
        nt.links.new(src, mix.inputs[1])
        nt.links.new(tr.outputs[0], mix.inputs[2])
        nt.links.new(mix.outputs[0], outn.inputs["Surface"])
    if opt.get("--fit") and bpy.data.objects.get("akari"):
        fit_check()
    pe, de = np.array(A["passenger_eye"]), np.array(A["driver_eye"])

    def cam_dir(yaw, pitch):
        # engine: rotY(PI + yaw) * rotX(pitch) applied to the camera's -Z
        a = math.pi + yaw
        d = np.array([0.0, math.sin(pitch), -math.cos(pitch)])
        return np.array([d[0] * math.cos(a) + d[2] * math.sin(a), d[1], -d[0] * math.sin(a) + d[2] * math.cos(a)])

    hfov60 = math.degrees(2 * math.atan(math.tan(math.radians(30)) * W / H))
    views = {
        "passenger": (pe, pe + cam_dir(-0.16, -0.04), hfov60),
        "passenger_driver": (pe, pe + cam_dir(-1.1, -0.12), hfov60),
        "chase": ((0, 2.7, -7.2), (0, 1.05, 3.5), math.degrees(2 * math.atan(math.tan(0.45) * W / H))),
        "front": ((3.6, 1.5, 5.2), (0, 0.6, 0.2), 38),
        "rear": ((-3.8, 1.7, -5.0), (0, 0.6, -0.2), 38),
        "side": ((6.5, 1.0, 0.0), (0, 0.65, 0.0), 42),
        "driver": ((0.55, 1.15, 1.25), (-0.37, 0.85, 0.15), 55),
        "hands": ((-0.05, 1.25, 0.05), tuple(A["steering_pivot"]), 50),
        "feet": ((0.0, 0.75, 0.25), tuple(np.array(A["pedal_accel"]) * 0.5 + np.array(A["pedal_brake"]) * 0.5), 60),
        "cabin": ((0.0, 1.30, -1.2), (0.0, 0.9, 0.8), 75),
    }
    sun = bpy.data.objects.get("sun")
    for name in shots:
        if name not in views:
            continue
        eye, tgt, fov = views[name]
        inside = name in ("passenger", "passenger_driver", "driver", "hands", "feet", "cabin")
        # cutaway for the close-up cabin shots taken from outside the cabin: hide the body
        body.hide_render = name in ("driver", "hands", "feet")
        cl.render(os.path.join(out, "%s.png" % name), tuple(eye), tuple(tgt), fov=fov,
                  clip=(0.03 if inside else 0.1, 300.0))
        print("PREVIEW", os.path.join(out, "%s.png" % name), flush=True)
    body.hide_render = False


if __name__ == "__main__":
    main()
