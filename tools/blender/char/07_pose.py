"""Step 7: seated driving pose in CAR model space, applied as the new rest (bind) pose.
  - Blender space = car space mapped by (x, y, z)_car -> (x, -z, y)_blender (the UMSH exporter's axis "-Y" maps it back).
  - Targets come from tools/blender/car/anchors_plan.json (override with CAR_ANCHORS): H-point on driver_hip, eyes on
    driver_eye (torso recline / slouch solved numerically, head levelled with a slight downward gaze), hands gripping
    the rim at 9 and 3 (two-bone arm IK + hand frame + finger curl fitted to the rim tube), right foot on the
    accelerator, left foot on the dead pedal (two-bone leg IK + foot pitch).
  - The pose is applied to all meshes and made the armature rest pose, so the exported bind pose IS the seated pose.
-> $WORK/07_pose.blend, $WORK/pose_info.json"""
import bpy, os, sys, json, math
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from mathutils import Vector, Matrix, Quaternion

bpy.ops.wm.open_mainfile(filepath=os.path.join(WORK, "06_hair.blend"))
A = json.load(open(os.environ.get("CAR_ANCHORS", os.path.join(REPO, "tools", "blender", "car", "anchors_plan.json"))))
rig = bpy.data.objects["akari_rig"]; P = rig.pose.bones; B = rig.data.bones
GAZE_DOWN = float(os.environ.get("GAZE_DOWN", "3.0"))        # degrees, head pitch below the horizon
LUMBAR = float(os.environ.get("LUMBAR_FLEX", "-6.0"))         # degrees of lumbar flexion (fixed), thoracic flex is solved


def cb(p):
    """car space -> Blender space"""
    return Vector((p[0], -p[2], p[1]))


def bc(v):
    return [round(v.x, 4), round(v.z, 4), round(-v.y, 4)]


def upd():
    bpy.context.view_layer.update()


def rot_world(pb, R, piv):
    """rotate bone pb (and therefore its subtree) by the world rotation R about the point piv"""
    pb.matrix = Matrix.Translation(piv) @ R.to_4x4() @ Matrix.Translation(-piv) @ pb.matrix
    upd()


def frame(d, n):
    d = d.normalized(); n = (n - d * n.dot(d)).normalized()
    return Matrix((d, n, d.cross(n))).transposed()


def align(d0, n0, d1, n1):
    """rotation taking the frame (d0, n0) onto (d1, n1)"""
    return frame(d1, n1) @ frame(d0, n0).transposed()


def rotx(deg):
    return Matrix.Rotation(math.radians(deg), 3, 'X')


assert abs(rig.matrix_world.to_translation().length) < 1e-6
for pb in P:
    pb.rotation_mode = 'QUATERNION'


def reset():
    for pb in P:
        pb.rotation_quaternion = (1, 0, 0, 0); pb.location = (0, 0, 0); pb.scale = (1, 1, 1)
    upd()


def hip_mid():
    return (P["upperleg01.L"].head + P["upperleg01.R"].head) / 2


def eye_mid():
    return (P["eye.L"].head + P["eye.R"].head) / 2


def head_pitch():
    R = P["head"].matrix.to_3x3() @ B["head"].matrix_local.to_3x3().inverted()
    f = R @ Vector((0, -1, 0))
    return math.degrees(math.atan2(f.z, -f.y))


# ------------------------------------------------------------------ torso: recline + slouch so the eyes land on driver_eye
H_T = cb(A["driver_hip"]); E_T = cb(A["driver_eye"])
WANT = E_T - H_T                     # eye relative to the H-point (Blender space)


def torso(tilt, ft):
    reset(); h0 = hip_mid()
    rot_world(P["root"], rotx(-tilt), h0)                       # pelvis rolls back (posterior tilt) about the H-point
    for n, w in (("spine05", .5), ("spine04", .5)):
        rot_world(P[n], rotx(LUMBAR * w), P[n].head)
    for n, w in (("spine03", .35), ("spine02", .35), ("spine01", .3)):
        rot_world(P[n], rotx(ft * w), P[n].head)                 # thoracic flexion (shoulders come forward)
    rem = -GAZE_DOWN - head_pitch()
    for n, w in (("neck01", .4), ("neck02", .2), ("neck03", .1), ("head", .3)):
        rot_world(P[n], rotx(-rem * w), P[n].head)               # level the head
    return eye_mid() - hip_mid()


x = np.array([25.0, 15.0])
for it in range(12):
    e = torso(*x); r = np.array([e.y - WANT.y, e.z - WANT.z])
    if np.abs(r).max() < 2e-4:
        break
    J = np.zeros((2, 2))
    for k in range(2):
        dx = x.copy(); dx[k] += 0.5
        e2 = torso(*dx); J[:, k] = (np.array([e2.y - WANT.y, e2.z - WANT.z]) - r) / 0.5
    x = x - np.linalg.solve(J, r)
    x = np.clip(x, [-5, -10], [40, 45])
TILT, FT = [float(v) for v in x]
e = torso(TILT, FT)
print("TORSO tilt %.1f thoracic flex %.1f -> eye-hip residual mm" % (TILT, FT), 1000 * (e - WANT))
# translate so the H-point sits on driver_hip (x stays centred on the seat)
P["root"].matrix = Matrix.Translation(H_T - hip_mid()) @ P["root"].matrix; upd()

# ------------------------------------------------------------------ hands on the rim (9 and 3)
piv = cb(A["steering_pivot"]); ax = cb(A["steering_axis"]).normalized()          # axis points at the driver
rim_up = (Vector((0, 0, 1)) - ax * ax.z).normalized()                              # top of the rim (in the wheel plane)
R_RIM = A.get("steering_grip_radius", 0.5 * (A.get("steering_diameter", 0.37) - 0.032))  # grip-centre circle radius
TUBE = A.get("steering_tube_radius", 0.016)
grips = {"L": piv + Vector((1, 0, 0)) * R_RIM, "R": piv - Vector((1, 0, 0)) * R_RIM}   # car +X = her left


def rim_dist(p):
    """distance from p to the rim's tube centre circle"""
    q = p - piv; h = q.dot(ax); rad = q - ax * h
    c = piv + rad.normalized() * R_RIM if rad.length > 1e-9 else piv
    return (p - c).length


# palm normal in the wrist bone's rest frame (palm faces the thigh in the A pose)
palm_local = {}
for s in "LR":
    w = B["wrist." + s]; sg = 1 if s == "L" else -1
    d = (B["finger3-1." + s].head_local - w.head_local).normalized()
    across = B["finger2-1." + s].head_local - B["finger5-1." + s].head_local
    n = d.cross(across).normalized()
    if n.x * sg > 0:
        n = -n
    palm_local[s] = w.matrix_local.to_3x3().inverted() @ n


def palm_now(s):
    return (P["wrist." + s].matrix.to_3x3() @ palm_local[s]).normalized()


def hand_dir_now(s):
    return (P["finger3-1." + s].head - P["wrist." + s].head).normalized()


def two_bone(root_pb, mid_pb, end_head, target, pole):
    """analytic 2-bone IK on Blender bones: root_pb rotates about its head so that mid_pb.head lands on the solved
    joint, then mid_pb rotates so that end_head() reaches target. pole: direction the middle joint bends toward."""
    a_ = (mid_pb.head - root_pb.head).length; b_ = (end_head() - mid_pb.head).length
    o = root_pb.head.copy(); d = target - o; L = d.length
    if L > (a_ + b_) * 0.995:
        print("IK %s: target out of reach by %.1f mm" % (root_pb.name, 1000 * (L - (a_ + b_) * 0.995)))
        L = (a_ + b_) * 0.995
    dn = d.normalized(); pl = (pole - dn * pole.dot(dn)).normalized()
    xx = (a_ * a_ - b_ * b_ + L * L) / (2 * L); hh = math.sqrt(max(a_ * a_ - xx * xx, 0))
    j = o + dn * xx + pl * hh
    u0 = mid_pb.head - o; u1 = j - o
    c0 = (end_head() - o).normalized()
    side0 = u0 - c0 * u0.dot(c0)                       # current bend side (towards the middle joint)
    if side0.length < 1e-4:
        side0 = pl
    rot_world(root_pb, align(u0, side0, u1, pl), o)
    v0 = end_head() - mid_pb.head; v1 = (o + dn * L) - mid_pb.head
    rot_world(mid_pb, v0.rotation_difference(v1).to_matrix(), mid_pb.head)
    return j


# clavicles: a little protraction when reaching (shoulders forward), elbows down/out
PROTRACT = float(os.environ.get("PROTRACT", "24"))
info = {"tilt": TILT, "thoracic": FT}
for s in "LR":
    sg = 1 if s == "L" else -1
    rot_world(P["clavicle." + s], Matrix.Rotation(math.radians(-PROTRACT * sg), 3, 'Z'), P["clavicle." + s].head)
    G = grips[s]
    radial = Vector((sg, 0, 0))
    t = rim_up
    dH = (-ax * 0.78 - radial * 0.40 + t * 0.22).normalized()              # wrist -> knuckles: over the front of the rim
    nP = (-radial - dH * (-radial).dot(dH)).normalized()                     # palm faces the wheel centre
    Lk = (P["finger3-1." + s].head - P["wrist." + s].head).length
    W = G - dH * (0.80 * Lk) - nP * float(os.environ.get("PALM_OFF", "0.036"))
    elbow_pole = cb((sg * 0.55, -1.0, -0.25)).normalized()
    sh = P["upperarm01." + s].head
    print("ARM %s shoulder->wrist %.3f  arm length %.3f" % (s, (W - sh).length,
          (P["lowerarm01." + s].head - sh).length + (P["wrist." + s].head - P["lowerarm01." + s].head).length))
    # forearm: lowerarm01 + lowerarm02 behave as one segment for the IK (rotate lowerarm01, child follows)
    two_bone(P["upperarm01." + s], P["lowerarm01." + s], lambda: P["wrist." + s].head, W, elbow_pole)
    # hand orientation, with half of the forearm twist given to lowerarm02 (less candy-wrapping at the wrist)
    R = align(hand_dir_now(s), palm_now(s), dH, nP)
    fa = (P["wrist." + s].head - P["lowerarm01." + s].head).normalized()
    q = R.to_quaternion(); tw = Vector((q.x, q.y, q.z)).dot(fa)
    twist = Quaternion((q.w, *(fa * tw))).normalized()
    ang = twist.angle if twist.axis.dot(fa) > 0 else -twist.angle
    ang = (ang + math.pi) % (2 * math.pi) - math.pi
    rot_world(P["lowerarm02." + s], Matrix.Rotation(ang * 0.55, 3, fa), P["lowerarm02." + s].head)
    rot_world(P["wrist." + s], align(hand_dir_now(s), palm_now(s), dH, nP), P["wrist." + s].head)
    # fingers: curl each finger until its tip wraps the rim tube
    for f in (2, 3, 4, 5):
        names = ["finger%d-%d.%s" % (f, k, s) for k in (1, 2, 3)]
        base = [P[n].rotation_quaternion.copy() for n in names]
        best = None
        for c in np.linspace(0.0, 1.5, 31):
            for n, q0 in zip(names, base):
                P[n].rotation_quaternion = q0
            upd()
            for n, k in zip(names, (0.85, 1.25, 0.9)):
                pb = P[n]; d = (pb.tail - pb.head).normalized()
                axr = d.cross(palm_now(s))
                if axr.length > 1e-6:
                    rot_world(pb, Matrix.Rotation(c * k, 3, axr.normalized()), pb.head)
            tip = P[names[2]].tail
            mids = [P[n].head for n in names[1:]] + [tip]
            pen = sum(max(0.0, TUBE + 0.005 - rim_dist(m)) for m in mids)
            err = abs(rim_dist(tip) - (TUBE + 0.008)) + 4 * pen
            if best is None or err < best[0]:
                best = (err, c)
        c = best[1]
        for n, q0 in zip(names, base):
            P[n].rotation_quaternion = q0
        upd()
        for n, k in zip(names, (0.85, 1.25, 0.9)):
            pb = P[n]; d = (pb.tail - pb.head).normalized(); axr = d.cross(palm_now(s))
            if axr.length > 1e-6:
                rot_world(pb, Matrix.Rotation(c * k, 3, axr.normalized()), pb.head)
        info["curl_%d%s" % (f, s)] = round(float(c), 3)
    for n, ang_ in (("finger1-1", 0.25), ("finger1-2", 0.35), ("finger1-3", 0.3)):   # thumb resting along the rim
        pb = P["%s.%s" % (n, s)]; d = (pb.tail - pb.head).normalized(); axr = d.cross(palm_now(s))
        if axr.length > 1e-6:
            rot_world(pb, Matrix.Rotation(ang_, 3, axr.normalized()), pb.head)
    info["wrist_" + s] = bc(P["wrist." + s].head); info["grip_" + s] = bc(G)

# ------------------------------------------------------------------ legs / feet on the pedals
def ball(s):
    return (P["toe1-1." + s].head + P["toe5-1." + s].head) / 2


feet = {"R": (A["pedal_accel"], float(os.environ.get("FOOT_PITCH_R", "20"))),
        "L": (A["dead_pedal"], float(os.environ.get("FOOT_PITCH_L", "15")))}
for s in "LR":
    sg = 1 if s == "L" else -1
    pedal, pitch = feet[s]
    bt = cb(pedal) + cb((0.0, 0.02, -0.02))                                  # ball of the foot just on the pedal face
    fdir = cb((0.0, math.sin(math.radians(pitch)), math.cos(math.radians(pitch))))
    L_ab = (ball(s) - P["foot." + s].head).length
    ank = bt - fdir * L_ab
    knee_pole = cb((sg * 0.18, 1.0, 0.35)).normalized()
    two_bone(P["upperleg01." + s], P["lowerleg01." + s], lambda: P["foot." + s].head, ank, knee_pole)
    v0 = ball(s) - P["foot." + s].head; v1 = bt - P["foot." + s].head
    rot_world(P["foot." + s], v0.rotation_difference(v1).to_matrix(), P["foot." + s].head)
    info["ankle_" + s] = bc(P["foot." + s].head); info["ball_" + s] = bc(ball(s)); info["ball_target_" + s] = bc(bt)
    print("FOOT %s ball err mm %.1f, heel-ish height %.3f" % (s, 1000 * (ball(s) - bt).length, P["foot." + s].head.z))

info["eye"] = bc(eye_mid()); info["hip"] = bc(hip_mid())
info["eye_err_mm"] = round(1000 * (eye_mid() - E_T).length, 2)
info["head"] = bc(P["head"].head)
print("EYE", info["eye"], "target", A["driver_eye"], "err mm", info["eye_err_mm"])
for s in "LR":
    print("GRIP %s wrist %s fingertips->rim mm %s" % (s, info["wrist_" + s],
          [round(1000 * rim_dist(P["finger%d-3.%s" % (f, s)].tail), 1) for f in (2, 3, 4, 5)]))

# ------------------------------------------------------------------ apply: posed meshes become the new rest
meshes = [o for o in bpy.data.objects if o.type == 'MESH' and any(m.type == 'ARMATURE' for m in o.modifiers)]
for o in meshes:
    bpy.context.view_layer.objects.active = o
    for m in list(o.modifiers):
        if m.type == 'ARMATURE':
            bpy.ops.object.modifier_apply(modifier=m.name)
bpy.ops.object.select_all(action='DESELECT')
bpy.context.view_layer.objects.active = rig; rig.select_set(True)
bpy.ops.object.mode_set(mode='POSE')
bpy.ops.pose.armature_apply(selected=False)
bpy.ops.object.mode_set(mode='OBJECT')
for o in meshes:
    m = o.modifiers.new("Armature", 'ARMATURE'); m.object = rig
json.dump(info, open(os.path.join(WORK, "pose_info.json"), "w"), indent=1)
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(WORK, "07_pose.blend"))
print("POSED", len(meshes), "meshes")
