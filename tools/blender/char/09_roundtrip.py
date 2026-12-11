"""Step 9: round-trip check of the exported akari.umsh/json and preview renders of what the engine will get.
  - re-reads the binary (independent of Blender's scene), checks joints / weights / bind pose / engine joint names,
    MAX_JOINTS (parsed from web/engine/shaders.js), triangle budget and texture files
  - ports the engine's driver animation (spine/neck/head rotations + two-bone arm IK that keeps the hands on the
    turning rim) to numpy, skins the mesh with it and measures how far the hands leave the rim
  - renders previews with car proxies (seat, rim, pedals) built from anchors_plan.json:
    face close-up, full body (side), behind her from the driver_eye area, the passenger's view, wheel turned.
-> $CHAR_PREV/akari_*.png"""
import bpy, os, sys, json, math, struct, re
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from mathutils import Vector

OUT = os.environ.get("CHAR_OUT", os.path.join(REPO, "web", "assets", "models"))
TEXD = [os.environ.get("CHAR_TEXOUT", os.path.join(REPO, "web", "assets", "tex")), os.environ.get("CHAR_TEX", "/tmp/char/tex")]
A = json.load(open(os.environ.get("CAR_ANCHORS", os.path.join(REPO, "tools", "blender", "car", "anchors_plan.json"))))
os.makedirs(PREV, exist_ok=True)
errors, warnings = [], []

# ------------------------------------------------------------------ read
data = open(os.path.join(OUT, "akari.umsh"), "rb").read()
side = json.load(open(os.path.join(OUT, "akari.json")))
magic, ver, flags, vc, ic, sc = struct.unpack_from("<6I", data, 0)
o = 24
subs = [struct.unpack_from("<3I6f", data, o + 36 * i) for i in range(sc)]; o += 36 * sc
vdt = np.dtype([("p", "<f4", 3), ("n", "<f4", 3), ("uv", "<f4", 2), ("c", "u1", 4)])
V = np.frombuffer(data, vdt, vc, o); o += 36 * vc
JW = np.frombuffer(data, np.uint8, vc * 8, o).reshape(vc, 8); o += 8 * vc
I = np.frombuffer(data, "<u4", ic, o).reshape(-1, 3)
Jn, Wt = JW[:, :4].astype(int), JW[:, 4:].astype(np.float64) / 255.0
joints = side["joints"]; nj = len(joints)
names = [j["name"] for j in joints]
MAXJ = int(re.search(r"MAX_JOINTS\s*=\s*(\d+)", open(os.path.join(REPO, "web", "engine", "shaders.js")).read()).group(1))
print("ROUNDTRIP verts", vc, "tris", ic // 3, "subs", sc, "joints", nj, "/ MAX_JOINTS", MAXJ, "skinned", bool(flags & 1))
if not flags & 1: errors.append("not skinned")
if nj > MAXJ: errors.append("too many joints")
if ic // 3 > 60000: errors.append("triangle budget exceeded: %d" % (ic // 3))
for n in ("spine", "neck", "head", "jaw", "upperarm_L", "forearm_L", "hand_L", "upperarm_R", "forearm_R", "hand_R"):
    if n not in names: errors.append("missing joint " + n)
for i, j in enumerate(joints):
    if j["parent"] >= i: errors.append("parent order " + j["name"])
if np.any(JW[:, 4:].sum(1) != 255): errors.append("weights do not sum to 255")
if Jn.max() >= nj: errors.append("joint index out of range")
M = lambda a: np.array(a, np.float64).reshape(4, 4).T          # column-major -> matrix
rest = [M(j["rest"]) for j in joints]; ibm = [M(j["inverseBind"]) for j in joints]; par = [j["parent"] for j in joints]
restW = []
for i in range(nj):
    restW.append(restW[par[i]] @ rest[i] if par[i] >= 0 else rest[i])
bind_err = max(np.abs(restW[i] @ ibm[i] - np.eye(4)).max() for i in range(nj))
print("bind pose: max |restWorld*inverseBind - I| =", bind_err)
if bind_err > 1e-3: errors.append("bind pose mismatch")
texs = sorted({m["texture"] for m in side["materials"] if m.get("texture")})
print("materials", [(m["name"], m["kind"], m.get("texture")) for m in side["materials"]])
print("textures", texs, "(%d)" % len(texs))
if len(texs) > 6: errors.append("more than 6 character textures")
for t in texs:
    if not any(os.path.exists(os.path.join(d, t + e)) for d in TEXD for e in (".webp", ".png")): errors.append("texture file missing " + t)
J = {n: i for i, n in enumerate(names)}
pos = lambda m: m[:3, 3].copy()
for s in "LR":
    w = pos(restW[J["hand_" + s]]); g = np.array(side["anchors"]["grip_" + s])
    print("hand_%s joint %s  grip %s  dist %.3f" % (s, np.round(w, 3), g, np.linalg.norm(w - g)))
eye = np.array(side["anchors"]["eye"]); print("eye", eye, "driver_eye", A["driver_eye"], "err mm", 1000 * np.linalg.norm(eye - A["driver_eye"]))


# ------------------------------------------------------------------ engine animation port (web/engine/engine.js animateDriver)
def T(p):
    m = np.eye(4); m[:3, 3] = p; return m


def about(R, p):
    return T(p) @ R @ T(-np.asarray(p))


def axis_rot(ax, a):
    ax = np.asarray(ax, float) / np.linalg.norm(ax); x, y, z = ax; c, s = math.cos(a), math.sin(a); t = 1 - c
    R = np.eye(4)
    R[:3, :3] = [[t * x * x + c, t * x * y - s * z, t * x * z + s * y], [t * x * y + s * z, t * y * y + c, t * y * z - s * x],
                 [t * x * z - s * y, t * y * z + s * x, t * z * z + c]]
    return R


def from_to(a, b):
    a = a / np.linalg.norm(a); b = b / np.linalg.norm(b); ax = np.cross(a, b); l = np.linalg.norm(ax); d = a @ b
    if l < 1e-6:
        if d > 0: return np.eye(4)
        ax = np.cross(a, [1, 0, 0]) if abs(a[0]) < 0.9 else np.cross(a, [0, 1, 0]); l = np.linalg.norm(ax)
    return axis_rot(ax / l, math.acos(max(-1, min(1, d))))


def rotX(a): return axis_rot([1, 0, 0], a)
def rotY(a): return axis_rot([0, 1, 0], a)
def rotZ(a): return axis_rot([0, 0, 1], a)


def animate(wheel, yaw=0.0, pitch=0.0, jaw=0.0, lat=0.0):
    rot = {}
    if "neck" in J: rot[J["neck"]] = rotY(yaw * 0.4) @ rotX(-pitch * 0.4)
    rot[J["head"]] = rotY(yaw * 0.6) @ rotX(-pitch * 0.6) @ rotZ(lat * 1.5)
    rot[J["jaw"]] = rotX(jaw * 0.2)
    rot[J["spine"]] = rotZ(-lat * 2.2)
    world = [None] * nj

    def fk(over):
        for i in range(nj):
            if i in over: world[i] = over[i]; continue
            w = world[par[i]] @ rest[i] if par[i] >= 0 else rest[i].copy()
            if i in rot: w = about(rot[i], pos(w)) @ w
            world[i] = w
    fk({})
    pivot = np.array(A["steering_pivot"]); axv = np.array(A["steering_axis"]); axv /= np.linalg.norm(axv)
    hand = max(-1.25, min(1.25, wheel))
    Rw = axis_rot(axv, hand); RwP = about(Rw, pivot)
    over = {}
    for s in "LR":
        iu, iff, ih = J["upperarm_" + s], J["forearm_" + s], J["hand_" + s]
        pU, pF, pH = pos(world[iu]), pos(world[iff]), pos(world[ih])
        a, b = np.linalg.norm(pF - pU), np.linalg.norm(pH - pF)
        pT = (RwP @ np.append(pH, 1))[:3]; toT = pT - pU; d = np.linalg.norm(toT); maxR = (a + b) * 0.995
        if d > maxR: toT *= maxR / d; d = maxR; pT = pU + toT
        dr = toT / d
        pole = pF - pU; pole = pole - dr * (pole @ dr)
        pole = pole / np.linalg.norm(pole) if np.linalg.norm(pole) > 1e-4 else np.array([0, -1, 0])
        x = (a * a - b * b + d * d) / (2 * d); h = math.sqrt(max(0, a * a - x * x))
        nF = pU + dr * x + pole * h
        R1 = from_to(pF - pU, nF - pU)
        wU = about(R1, pU) @ world[iu]
        fDir = R1[:3, :3] @ (pH - pF); fDir /= np.linalg.norm(fDir)
        R2 = from_to(fDir, pT - nF) @ R1
        wF = R2 @ world[iff]; fb = (R2 @ np.append(pF, 1))[:3]; wF[:3, 3] += nF - fb
        wH = Rw @ world[ih]; hb = (Rw @ np.append(pH, 1))[:3]; wH[:3, 3] += pT - hb
        over[iu], over[iff], over[ih] = wU, wF, wH
    fk(over)
    return [world[i] @ ibm[i] for i in range(nj)], pivot, axv, Rw


def skin(mats):
    P = np.c_[V["p"].astype(np.float64), np.ones(vc)]
    out = np.zeros((vc, 3))
    for k in range(4):
        Mk = np.stack(mats)[Jn[:, k]]
        out += Wt[:, k:k + 1] * np.einsum("nij,nj->ni", Mk, P)[:, :3]
    return out


R_RIM = A.get("steering_grip_radius", 0.5 * (A.get("steering_diameter", 0.37) - 0.032))


def rim_dist(p, pivot, axv):
    q = p - pivot; h = q @ axv; rad = q - np.outer(h, axv); rl = np.linalg.norm(rad, axis=1, keepdims=True)
    c = pivot + rad / np.maximum(rl, 1e-9) * R_RIM
    return np.linalg.norm(p - c, axis=1)


hand_v = {s: np.nonzero((Jn[:, 0] == J["hand_" + s]) & (Wt[:, 0] > 0.9))[0] for s in "LR"}
mats0, pivot, axv, _ = animate(0.0)
P0 = skin(mats0)
print("rest skinning max |delta| mm", 1000 * np.abs(P0 - V["p"]).max())
d0 = {s: np.percentile(rim_dist(P0[hand_v[s]], pivot, axv), 5) for s in "LR"}
for wa in (0.6, -0.6, 1.2):
    mats, pivot, axv, Rw = animate(wa, yaw=0.3)
    Pw = skin(mats)
    # the hand should rotate rigidly with the rim: compare with the rest hand rotated by the wheel
    for s in "LR":
        ref = (about(Rw, pivot) @ np.c_[P0[hand_v[s]], np.ones(len(hand_v[s]))].T).T[:, :3]
        print("wheel %+.1f rad hand_%s drift from rim-locked pose: max %.1f mm" % (wa, s, 1000 * np.abs(Pw[hand_v[s]] - ref).max()))
        if np.abs(Pw[hand_v[s]] - ref).max() > 0.01:
            # beyond ~1 rad the far hand runs out of arm reach in the engine IK (it clamps at 0.995 * arm length)
            (errors if abs(wa) < 1.0 else warnings).append("hand %s leaves the rim at wheel %.1f" % (s, wa))
print("fingers/palm closest approach to rim centre circle (5th pct) mm", {s: round(1000 * d0[s], 1) for s in "LR"})

# ------------------------------------------------------------------ build preview scene (Blender space = (x, -z, y) of car space)
bpy.ops.wm.read_factory_settings(use_empty=True)
cb = lambda p: Vector((p[0], -p[2], p[1]))


def make_mesh(name, P):
    Pb = np.c_[P[:, 0], -P[:, 2], P[:, 1]]
    me = bpy.data.meshes.new(name)
    me.vertices.add(vc); me.vertices.foreach_set("co", Pb.astype(np.float32).ravel())
    me.loops.add(len(I) * 3); me.loops.foreach_set("vertex_index", I.astype(np.int32).ravel())
    me.polygons.add(len(I)); me.polygons.foreach_set("loop_start", np.arange(0, len(I) * 3, 3, dtype=np.int32))
    me.polygons.foreach_set("loop_total", np.full(len(I), 3, np.int32))
    mi = np.zeros(len(I), np.int32)
    for st, cnt, m, *_ in subs: mi[st // 3:(st + cnt) // 3] = m
    me.update(); me.validate()
    uv = me.uv_layers.new(name="uv"); u = V["uv"][I.ravel()].astype(np.float64).copy(); u[:, 1] = 1 - u[:, 1]
    uv.data.foreach_set("uv", u.ravel())
    col = me.color_attributes.new("Col", 'FLOAT_COLOR', 'POINT'); c = V["c"].astype(np.float32) / 255.0
    col.data.foreach_set("color", c.ravel())
    for mm in mats_bl: me.materials.append(mm)
    me.polygons.foreach_set("material_index", mi)
    me.polygons.foreach_set("use_smooth", np.ones(len(I), bool))
    # stored normals as custom split normals
    n = V["n"][I.ravel()].astype(np.float64); nb = np.c_[n[:, 0], -n[:, 2], n[:, 1]]
    me.normals_split_custom_set([tuple(x) for x in nb])
    ob = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(ob)
    return ob


def tex_path(t):
    for d in TEXD:
        for e in (".png", ".webp"):
            if os.path.exists(os.path.join(d, t + e)): return os.path.join(d, t + e)


mats_bl = []
for m in side["materials"]:
    mm = bpy.data.materials.new(m["name"]); mm.use_nodes = True; nt = mm.node_tree; b = nt.nodes["Principled BSDF"]
    b.inputs["Roughness"].default_value = m["roughness"]; b.inputs["Metallic"].default_value = m["metallic"]
    col = nt.nodes.new("ShaderNodeMix"); col.data_type = 'RGBA'; col.blend_type = 'MULTIPLY'; col.inputs[0].default_value = 1
    col.inputs[7].default_value = m["color"]
    vcn = nt.nodes.new("ShaderNodeVertexColor"); vcn.layer_name = "Col"
    mul2 = nt.nodes.new("ShaderNodeMix"); mul2.data_type = 'RGBA'; mul2.blend_type = 'MULTIPLY'; mul2.inputs[0].default_value = 1
    if m.get("texture"):
        t = nt.nodes.new("ShaderNodeTexImage"); t.image = bpy.data.images.load(tex_path(m["texture"]))
        nt.links.new(t.outputs["Color"], col.inputs[6])
        if m["kind"] in ("hair", "cutout"):
            # emulate the engine: alpha TEST at 0.42 (no blending)
            thr = nt.nodes.new("ShaderNodeMath"); thr.operation = 'GREATER_THAN'; thr.inputs[1].default_value = 0.42
            nt.links.new(t.outputs["Alpha"], thr.inputs[0]); nt.links.new(thr.outputs[0], b.inputs["Alpha"])
            mm.blend_method = 'CLIP'
    else:
        col.inputs[6].default_value = (1, 1, 1, 1)
    nt.links.new(col.outputs[2], mul2.inputs[6]); nt.links.new(vcn.outputs["Color"], mul2.inputs[7])
    nt.links.new(mul2.outputs[2], b.inputs["Base Color"])
    if m["kind"] == "skin":
        b.inputs["Subsurface Weight"].default_value = 0.15; b.inputs["Subsurface Radius"].default_value = (0.012, 0.006, 0.004)
        b.inputs["Subsurface Scale"].default_value = 0.3
    mats_bl.append(mm)
akari = make_mesh("akari", V["p"].astype(np.float64))

# car proxies
def proxy_mat(name, c, r=0.7):
    m = bpy.data.materials.new(name); m.use_nodes = True; b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*c, 1); b.inputs["Roughness"].default_value = r; return m
dark = proxy_mat("px_dark", (0.03, 0.03, 0.035), 0.5); seatm = proxy_mat("px_seat", (0.12, 0.12, 0.13), 0.9)
props = []
bpy.ops.mesh.primitive_torus_add(major_radius=R_RIM, minor_radius=0.016, major_segments=64, minor_segments=12,
                                 location=cb(A["steering_pivot"]))
rim = bpy.context.active_object; rim.rotation_euler = cb(A["steering_axis"]).to_track_quat('Z', 'Y').to_euler()
rim.data.materials.append(dark); props.append(rim)
bpy.ops.mesh.primitive_cylinder_add(radius=0.05, depth=0.04, location=cb(A["steering_pivot"]) - cb(A["steering_axis"]) * 0.02)
hub = bpy.context.active_object; hub.rotation_euler = rim.rotation_euler; hub.data.materials.append(dark); props.append(hub)
for sx in (1, -1):
    bpy.ops.mesh.primitive_cube_add(size=1, location=cb(A["steering_pivot"]) + Vector((sx * R_RIM * 0.5, 0, 0)))
    sp = bpy.context.active_object; sp.scale = (R_RIM, 0.012, 0.02); sp.rotation_euler = rim.rotation_euler
    sp.data.materials.append(dark); props.append(sp)
H = A["driver_hip"]; S = A["seat"]
bpy.ops.mesh.primitive_cube_add(size=1)
cu = bpy.context.active_object; cu.scale = (0.5, 0.42, 0.10)
cu.rotation_euler = (math.radians(S["cushion_tilt_deg"]), 0, 0)
cu.location = cb((H[0], S["cushion_top_y_at_hip"] - 0.05, H[2] + 0.17)); cu.data.materials.append(seatm); props.append(cu)
bpy.ops.mesh.primitive_cube_add(size=1)
bk = bpy.context.active_object; bk.scale = (0.5, 0.10, 0.62)
bk.rotation_euler = (math.radians(-S["back_angle_deg_from_vertical"]), 0, 0)
ang = math.radians(S["back_angle_deg_from_vertical"])
bk.location = cb((H[0], H[1] + 0.25 * math.cos(ang), H[2] - 0.11 - 0.05 - 0.25 * math.sin(ang))); bk.data.materials.append(seatm); props.append(bk)
bpy.ops.mesh.primitive_cube_add(size=1, location=cb((H[0], S["headrest_center_y"] if "headrest_center_y" in S else 1.20, H[2] - 0.33)))
hr = bpy.context.active_object; hr.scale = (0.26, 0.09, 0.18); hr.data.materials.append(seatm); props.append(hr)
bpy.ops.mesh.primitive_plane_add(size=1.6, location=cb((-0.2, S["floor_y"], 0.5)))
fl = bpy.context.active_object; fl.data.materials.append(proxy_mat("px_floor", (0.08, 0.08, 0.08), 1)); props.append(fl)
for k in ("pedal_accel", "pedal_brake", "dead_pedal"):
    bpy.ops.mesh.primitive_cube_add(size=1, location=cb(A[k]))
    pd = bpy.context.active_object; pd.scale = (0.06 if k != "pedal_brake" else 0.09, 0.012, 0.09)
    pd.rotation_euler = (math.radians(-45), 0, 0); pd.data.materials.append(dark); props.append(pd)

sc = bpy.context.scene
sun = bpy.data.objects.new("Sun", bpy.data.lights.new("Sun", 'SUN')); sun.data.energy = 2.2; sun.data.angle = 0.2
sc.collection.objects.link(sun); sun.rotation_euler = (math.radians(50), math.radians(-25), math.radians(200))
key = bpy.data.objects.new("Key", bpy.data.lights.new("Key", 'AREA')); key.data.energy = 25; key.data.size = 1.0
sc.collection.objects.link(key)
E = cb(A["driver_eye"])


def shot(name, cam, tgt, lens=50, w=640, h=540, hide_props=(), key_at=None):
    only = os.environ.get("PREV_SHOTS")
    if only and name.split(".")[0].replace("akari_", "") not in only.split(","):
        return
    for p in props: p.hide_render = p in hide_props
    key.location = key_at if key_at is not None else cam + Vector((0.4, 0.3, 0.5))
    look_at(key, tgt)
    render(os.path.join(PREV, name), cam, tgt, lens=lens, w=w, h=h, samples=int(os.environ.get("PREV_SAMPLES", "32")))


setup_render()
sc.world.node_tree.nodes["Background"].inputs[1].default_value = 0.9
shot("akari_face.png", E + Vector((0.08, -0.5, -0.02)), E + Vector((0, -0.01, -0.03)), lens=85, hide_props=props)
shot("akari_face34.png", E + Vector((0.42, -0.36, 0.0)), E + Vector((0, 0, -0.03)), lens=85, hide_props=props)
shot("akari_body_side.png", cb((-1.9, 0.8, 0.35)), cb((-0.36, 0.72, 0.32)), lens=40, w=640, h=640, hide_props=[hr],
     key_at=cb((-1.2, 1.6, 0.9)))
shot("akari_body_front.png", cb((-0.36, 1.0, 1.9)), cb((-0.36, 0.78, 0.2)), lens=35, w=640, h=640,
     hide_props=[rim, hub] + [p for p in props if p.name.startswith("Cube") and p.scale.x == R_RIM])
shot("akari_hands.png", cb((-0.36, 1.25, 0.05)), cb((-0.36, 0.9, 0.45)), lens=30, w=800, h=540, hide_props=[hr, bk],
     key_at=cb((-0.36, 1.5, 0.3)))
shot("akari_hand_L.png", cb((0.05, 1.05, 0.30)), cb((-0.19, 0.9, 0.47)), lens=50, w=640, h=540, hide_props=[hr, bk],
     key_at=cb((0.2, 1.4, 0.2)))
bk.hide_render = True
for p_ in (hr, bk): props.remove(p_)
shot("akari_behind.png", cb((-0.22, 1.36, -0.50)), cb((-0.36, 0.95, 0.6)), lens=26, w=800, h=540, key_at=cb((0.2, 1.4, 0.4)))
shot("akari_passenger.png", cb(A["passenger_eye"]), cb((-0.36, 1.0, 0.12)), lens=24, w=800, h=540, key_at=cb((0.6, 1.4, 0.8)))
# wheel turned 0.8 rad with the engine animation
mats, pivot, axv, Rw = animate(0.8, yaw=0.25)
Pw = skin(mats)
akari.hide_render = True
ak2 = make_mesh("akari_turn", Pw)
rim.rotation_mode = 'QUATERNION'
from mathutils import Matrix, Quaternion
Rb = Matrix.Rotation(0.8, 3, cb(A["steering_axis"]).normalized())
for p in (rim, hub) + tuple(p for p in props if p.name.startswith("Cube") and abs(p.scale.x - R_RIM) < 1e-6):
    p.rotation_mode = 'QUATERNION'
    p.rotation_quaternion = (Rb @ p.matrix_world.to_3x3()).to_quaternion()
    p.location = cb(A["steering_pivot"]) + Rb @ (p.location - cb(A["steering_pivot"]))
shot("akari_turn.png", cb(A["passenger_eye"]), cb((-0.36, 1.0, 0.12)), lens=24, w=800, h=540, key_at=cb((0.6, 1.4, 0.8)))
print("WARNINGS", warnings if warnings else "none")
print("ERRORS", errors if errors else "none")
