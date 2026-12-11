"""Step 6: long straight hair worn down (scalp layer + volume shell + traced long hair cards with a side part,
face-framing locks, temple wisps), per-vertex flex for the engine's hair motion (vertex colour alpha = 1 - flex:
0 at the roots, 1 at the tips), final engine materials (umsh sidecar props) on everything, lash UVs into the hair
atlas. -> $WORK/06_hair.blend"""
import bpy, bmesh, os, sys, json, math, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from common import *
import umsh_export as ux
from mathutils import Vector
from mathutils.bvhtree import BVHTree
bpy.ops.wm.open_mainfile(filepath=os.path.join(WORK, "05_clothes.blend"))
TEX = os.environ.get("CHAR_TEX", "/tmp/char/tex"); ux.TEX_DIRS[:] = [TEX]
body = bpy.data.objects["akari_body"]; rig = bpy.data.objects["akari_rig"]
rng = np.random.default_rng(5)
def sstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)

# ------------------------------------------------------------------ materials (final)
M = {}
M["skin_face"] = ux.make_material("skin_face", kind="skin", color=(1, 1, 1, 1), roughness=0.5, texture="chr_skin_face")
M["skin_body"] = ux.make_material("skin_body", kind="skin", color=(1, 1, 1, 1), roughness=0.52, texture="chr_skin_body")
M["eye"] = ux.make_material("eye", kind="opaque", color=(1, 1, 1, 1), roughness=0.2, texture="chr_skin_face")
M["mouth"] = ux.make_material("mouth", kind="opaque", color=(1, 1, 1, 1), roughness=0.3, texture="chr_skin_face")
# (the engine draws the hair kind without culling and flips the normal of back faces: no duplicated faces needed)
M["hair"] = ux.make_material("hair", kind="hair", color=(1, 1, 1, 1), roughness=0.55, texture="chr_hair", double_sided=False)
M["hair_cap"] = ux.make_material("hair_cap", kind="hair", color=(1, 1, 1, 1), roughness=0.55, texture="chr_hair")
M["lashes"] = ux.make_material("lashes", kind="hair", color=(1, 1, 1, 1), roughness=0.6, texture="chr_hair", double_sided=True)
M["knit"] = ux.make_material("knit", kind="opaque", color=(1, 1, 1, 1), roughness=0.9, texture="chr_knit")
M["denim"] = ux.make_material("denim", kind="opaque", color=(1, 1, 1, 1), roughness=0.82, texture="chr_denim")
M["sneaker"] = ux.make_material("sneaker", kind="opaque", color=(1, 1, 1, 1), roughness=0.6, texture="chr_sneaker")
M["belt"] = ux.make_material("belt", kind="opaque", color=(0.035, 0.035, 0.04, 1), roughness=0.65)
M["metal"] = ux.make_material("metal", kind="opaque", color=(0.85, 0.80, 0.70, 1), roughness=0.25, metallic=1.0)
for name in ("hair", "hair_cap", "lashes"):          # alpha in preview renders
    m = M[name]; nt = m.node_tree
    tex = next(n for n in nt.nodes if n.type == 'TEX_IMAGE'); bsdf = next(n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED')
    nt.links.new(tex.outputs["Alpha"], bsdf.inputs["Alpha"]); m.blend_method = 'HASHED'
for n in ("skin_face", "skin_body"):
    bsdf = next(x for x in M[n].node_tree.nodes if x.type == 'BSDF_PRINCIPLED')
    bsdf.inputs["Subsurface Weight"].default_value = 0.2; bsdf.inputs["Subsurface Radius"].default_value = (0.012, 0.006, 0.004)
    bsdf.inputs["Subsurface Scale"].default_value = 0.3

def set_mats(o, names):
    mi = np.zeros(len(o.data.polygons), np.int32); o.data.polygons.foreach_get("material_index", mi)
    o.data.materials.clear()                      # (this resets every polygon's material_index)
    for n in names: o.data.materials.append(M[n])
    o.data.polygons.foreach_set("material_index", np.minimum(mi, len(names) - 1)); o.data.update()
def ensure_col(o, value=(1, 1, 1, 1)):
    me = o.data
    if "Col" not in me.color_attributes:
        ca = me.color_attributes.new("Col", 'FLOAT_COLOR', 'POINT')
        ca.data.foreach_set("color", np.tile(np.array(value, np.float32), len(me.vertices)))
    me.color_attributes.active_color = me.color_attributes["Col"]
    try: me.color_attributes.render_color_index = list(me.color_attributes).index(me.color_attributes["Col"])
    except Exception: pass

set_mats(body, ["skin_face", "skin_body"])
set_mats(bpy.data.objects["akari_eyes"], ["eye"]); set_mats(bpy.data.objects["akari_teeth"], ["mouth"]); set_mats(bpy.data.objects["akari_tongue"], ["mouth"])
set_mats(bpy.data.objects["akari_knit"], ["knit"]); set_mats(bpy.data.objects["akari_jeans"], ["denim"]); set_mats(bpy.data.objects["akari_shoes"], ["sneaker"])
la = bpy.data.objects["akari_lashes"]; set_mats(la, ["lashes"])
uv = la.data.uv_layers.active.data; a = np.zeros(len(uv) * 2); uv.foreach_get("uv", a); a = a.reshape(-1, 2)
a[:, 0] = 0.75 + a[:, 0] * 0.25; a[:, 1] = a[:, 1] * 0.5; uv.foreach_set("uv", a.ravel())

# ------------------------------------------------------------------ head measurements
dg = bpy.context.evaluated_depsgraph_get()
bvh = BVHTree.FromObject(body, dg)
def surf(direction, origin=None):
    origin = C if origin is None else origin
    d = Vector(direction).normalized()
    hit = bvh.ray_cast(origin + d * 0.5, -d)
    return hit[0] if hit[0] is not None else origin + d * 0.1
hb = rig.data.bones["head"]
C = Vector((0.0, hb.head_local.y, (hb.head_local.z + hb.tail_local.z) / 2))
C.z = surf((0, 0, 1)).z - 0.0925
C.y = (surf((0, -1, 0)).y + surf((0, 1, 0)).y) / 2 + 0.0215
# Ch: head centre of the hair layout (mid-way between forehead and occiput): azimuth 0 = front (-Y), + toward her
# left (+X); elevation from the horizontal plane through Ch. The ears span az ~75..102 deg, el ~-40..-5 deg.
Ch = Vector((0.0, C.y - 0.0215, C.z - 0.003))
print("HAIR centre", Ch, "top", surf((0, 0, 1)))
def azel(d):
    return math.degrees(math.atan2(d.x, -d.y)), math.degrees(math.asin(max(-1, min(1, d.z / d.length))))
def sph(az_deg, el_deg):
    a, e = math.radians(az_deg), math.radians(el_deg)
    return Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))

# hairline: lowest elevation of the hair region per |azimuth| (forehead, temples, sideburn in front of the ear,
# over the ear, down behind it to the nape)
HL = np.array([(0, 24), (20, 23.5), (35, 21), (47, 15.5), (56, 7), (63, -3), (68, -11), (72, -15), (75, -11),
               (78, -2), (85, 4), (95, 6), (103, 2), (107, -10), (110, -26), (118, -38), (130, -45), (150, -50), (180, -52)], float)
def el_hl(az):
    return float(np.interp(abs(az), HL[:, 0], HL[:, 1]))
def inside(d, margin=0.0):
    az, el = azel(d); return el >= el_hl(az) + margin

# scalp BVH (no ears) for the layers lying on the skull; body + knit + ears for the falling hair
eg_ = body.vertex_groups["ears"].index
in_ear = np.array([any(g.group == eg_ and g.weight > 0.2 for g in v.groups) for v in body.data.vertices])
bm = bmesh.new(); bm.from_mesh(body.data); bm.transform(body.matrix_world)
bmesh.ops.delete(bm, geom=[f for f in bm.faces if any(in_ear[v.index] for v in f.verts) or f.calc_center_median().z < 1.36], context='FACES')
bvh_s = BVHTree.FromBMesh(bm); bm.free()
def scalp(d):
    """(point, normal) where the ray from the head centre along d leaves the scalp"""
    h = bvh_s.ray_cast(Ch, Vector(d).normalized(), 0.3)
    return (h[0], h[1]) if h[0] is not None else (None, None)

class Mesh:
    """vertex/face/uv/normal/colour accumulator -> Blender object"""
    def __init__(self): self.v = []; self.f = []; self.uv = []; self.n = []; self.c = []
    def build(self, name, mat, custom_normals=True):
        me = bpy.data.meshes.new(name); me.from_pydata(self.v, [], self.f); me.update()
        ul = me.uv_layers.new(name="atlas")
        for poly in me.polygons:
            for li, vi in zip(poly.loop_indices, poly.vertices): ul.data[li].uv = self.uv[vi]
            poly.use_smooth = True
        if custom_normals: me.normals_split_custom_set_from_vertices(self.n)
        ca = me.color_attributes.new("Col", 'FLOAT_COLOR', 'POINT')
        ca.data.foreach_set("color", np.array(self.c, np.float32).ravel())
        o = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(o)
        me.materials.append(M[mat]); return o

# ------------------------------------------------------------------ (a) scalp layer + volume shell
# Grid in "part" coordinates: psi = angle around the X axis through the part (front 0, top 90, back 180, nape ~235),
# lam = angle from the part plane x = XP toward her left (+) or right (-). Lines of constant psi run from the part
# down the sides, i.e. the strand direction of hair parted at XP, which the sheet texture follows (rows = along the
# strands: opaque from the part, ending in fine strands at the hairline). Two layers:
#   scalp layer : 1 mm off the skin, opaque inside, ends ~4 mm beyond the hairline in fine strands (baby hairs)
#   volume shell: the hair mass, 6-13 mm off the scalp (more on top, less at the nape), dipping at the part, comes
#                 down to the scalp at its edge a few mm inside the hairline, again through a fine-strand fade
XP = float(os.environ.get("HAIR_PART_X", "0.024"))
CP = Vector((XP, Ch.y, Ch.z - 0.02))
def pdir(psi, lam):
    return Vector((math.sin(lam), -math.cos(lam) * math.cos(psi), math.cos(lam) * math.sin(psi))).normalized()
def scalp_from(c, d):
    h = bvh_s.ray_cast(c, d, 0.3)
    return (h[0], h[1]) if h[0] is not None else (None, None)
def pt_dir(psi, lam):
    """direction from Ch of the scalp point seen from CP along (psi, lam)"""
    p, n = scalp_from(CP, pdir(psi, lam))
    return ((p - Ch).normalized(), p, n) if p is not None else (None, None, None)
NPSI, NLAM = 44, 12
PSI = np.radians(np.linspace(-38, 250, NPSI + 1))
lmin, lmax = {}, {}
for sgn in (-1, 1):
    lo_, hi_ = [], []
    for psi in PSI:
        ins = []
        for k in range(0, 90):                                     # (not past the pole)
            d, p, n = pt_dir(psi, sgn * math.radians(k))
            ins.append(d is not None and inside(d))
        ins = np.array(ins)
        if not ins.any(): lo_.append(0.0); hi_.append(0.0); continue
        k0 = int(np.argmax(ins)); k1 = k0
        while k1 + 1 < len(ins) and ins[k1 + 1]: k1 += 1
        lo_.append(math.radians(k0)); hi_.append(math.radians(k1))
    lmin[sgn] = np.array(lo_); lmax[sgn] = np.array(hi_)
VALID = {sg: lmax[sg] - lmin[sg] > math.radians(4) for sg in (-1, 1)}         # rows with hair on that side
R_HEAD = 0.085
def lvol(d):
    az, el = azel(d); return 0.007 + 0.009 * float(sstep(-15, 40, el))
TILE = 0.19                                   # metres of hair per texture repeat across the strands
cap = Mesh()
LEND = {}
for sg in (-1, 1):                     # lam extent per row; rows without hair borrow their neighbours' (clamped below)
    e = lmax[sg].copy()
    for _ in range(4): e = np.maximum(e, np.maximum(np.roll(e, 1), np.roll(e, -1)) * VALID[sg] + e * 0)
    LEND[sg] = np.where(VALID[sg], lmax[sg], np.maximum(np.roll(lmax[sg], 1), np.roll(lmax[sg], -1)))
def layer(ext, fade, lift_fn, ao, vlim=0.995, hairline_uv=False):
    """one layer over the (psi, lam) grid; ext > 0 grows it past the hairline, < 0 keeps it inside. Grid points
    beyond the hairline (+ext) are pulled onto it along the elevation, so the edge follows the hairline curve (also
    across the forehead, where the rows end) and fades out over `fade` metres measured from that edge."""
    base = len(cap.v); W = 2 * NLAM + 1
    ext_r = ext / R_HEAD
    for i, psi in enumerate(PSI):
        for j in range(W):
            sgn = -1 if j < NLAM else 1; f_ = abs(j - NLAM) / NLAM
            a1_ = LEND[sgn][i] + ext_r
            lam_a = a1_ * (1 - (1 - f_) ** 1.3); lam = sgn * lam_a
            d, p, n = pt_dir(psi, lam)
            if d is None: d = pdir(psi, lam)
            az, el = azel(d); lim = el_hl(az) - math.degrees(ext_r)
            if el < lim or p is None:
                d = sph(az, lim); p, n = scalp(d)
                if p is None: p, n = Ch + d * R_HEAD, d
                el = lim
            dB = min(math.radians(el - lim), a1_ - lam_a) * R_HEAD
            d_in = min(math.radians(el - el_hl(az)), LEND[sgn][i] - lam_a) * R_HEAD
            span = 0.06
            cap.v.append(tuple(p + n * lift_fn(d, d_in, lam_a * R_HEAD, psi))); cap.n.append(tuple(n))
            t = 0.62 * (1 - min(dB, span) / span) * 0.5 if dB >= fade else 0.62 + (vlim - 0.62) * (1 - max(dB, 0.0) / fade)
            # scalp layer: strands across the hairline (u along it, fine tips at its edge); shell: strands from the
            # part, kept in the opaque rows (its edge lies on the scalp layer's opaque zone, hidden)
            u = (az + 180.0) / 360.0 * 3.0 if hairline_uv else psi * R_HEAD / TILE
            if not hairline_uv: t = min(t, 0.5)
            # (t >= 0.012: v = 1.0 exactly would wrap the repeat sampler onto the transparent bottom rows)
            cap.uv.append((u, 1.0 - 0.5 * max(0.012, min(t, vlim))))
            cap.c.append((ao, ao, ao, 1.0))
    for i in range(NPSI):
        for j in range(W - 1):
            a0 = base + i * W + j; b0 = a0 + W
            us = [cap.uv[k][0] for k in (a0, a0 + 1, b0 + 1, b0)]
            if max(us) - min(us) > 1.5: continue                   # u seam of the hairline mapping (nape, under the shell)
            cap.f.append((a0, a0 + 1, b0 + 1, b0))
def shell_lift_raw(d, d_in, from_part, psi):
    dip = 1.0 - 0.6 * float(sstep(0.014, 0.0, from_part)) * float(sstep(math.radians(150), math.radians(120), psi))
    return 0.0012 + lvol(d) * float(sstep(0.0, 0.032, d_in)) * dip
layer(-0.016, 0.020, shell_lift_raw, 0.8)
# scalp layer from the skin itself (no gaps): the body's faces within the hairline + SCALP_EXT, the outer vertices
# pulled onto that line along the elevation, 0.9 mm off the skin; UV u along the hairline, v from the distance to
# it (fine strands at the edge, opaque from SCALP_FADE inside)
SCALP_EXT, SCALP_FADE = 0.004, 0.010
bm = bmesh.new(); bm.from_mesh(body.data); bm.transform(body.matrix_world)
ext_deg = math.degrees(SCALP_EXT / R_HEAD)
def lim_of(co):
    az, el = azel(co - Ch); return az, el, el_hl(az) - ext_deg
keep = set()
for f in bm.faces:
    if f.calc_center_median().z < 1.40 or any(in_ear[v.index] for v in f.verts): continue
    if any(lim_of(v.co)[1] >= lim_of(v.co)[2] for v in f.verts): keep.add(f)
bmesh.ops.delete(bm, geom=[f for f in bm.faces if f not in keep], context='FACES')
bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1, use_grid_fill=True)
bm.normal_update(); bm.verts.index_update()
# the edge line (hairline + SCALP_EXT) as unit vectors: the fade uses the true distance to it (the sideburns are steep)
_az = np.linspace(-180, 180, 1441)
EDGE = np.array([tuple(sph(a, el_hl(a) - ext_deg)) for a in _az])
tv = {}
for v in bm.verts:
    az, el, lim = lim_of(v.co)
    if el < lim:
        p_, n_ = scalp(sph(az, lim))
        if p_ is not None: v.co = p_
        el = lim
    dd = np.array(tuple((v.co - Ch).normalized()))
    ang = math.acos(min(1.0, float((EDGE @ dd).max())))
    tv[v.index] = (az, ang * R_HEAD if el > lim + 1e-6 else 0.0)
bm.normal_update()
for v in bm.verts: v.co = v.co + v.normal * 0.0009
for lay in list(bm.loops.layers.uv.values()): bm.loops.layers.uv.remove(lay)              # (drop the body's UVs and
for ls in (bm.loops.layers.color, bm.loops.layers.float_color, bm.verts.layers.color, bm.verts.layers.float_color):
    for lay in list(ls.values()): ls.remove(lay)                                          #  colours)
uvl = bm.loops.layers.uv.new("atlas"); col = bm.verts.layers.float_color.new("Col")
for v in bm.verts: v[col] = (0.45, 0.45, 0.45, 1.0)
for f in bm.faces:
    us = [(tv[l.vert.index][0] + 180.0) / 120.0 for l in f.loops]
    for l, u in zip(f.loops, us):
        u = u - 3.0 * round((u - us[0]) / 3.0); dB = tv[l.vert.index][1]
        t = 0.62 + (0.995 - 0.62) * (1 - dB / SCALP_FADE) if dB < SCALP_FADE else 0.62 * (1 - min(dB, 0.08) / 0.08) * 0.6
        l[uvl].uv = (u, 1.0 - 0.5 * max(0.012, t))
    f.smooth = True
for lay in list(bm.verts.layers.deform.values()): bm.verts.layers.deform.remove(lay)   # (no body weights)
me_s = bpy.data.meshes.new("akari_hair_scalp"); bm.to_mesh(me_s); bm.free()
scalp_o = bpy.data.objects.new("akari_hair_scalp", me_s); bpy.context.scene.collection.objects.link(scalp_o)
me_s.materials.append(M["hair_cap"])
me_s.color_attributes.active_color = me_s.color_attributes["Col"]
print("SCALP tris", sum(len(p_.vertices) - 2 for p_ in me_s.polygons))
cap_o = cap.build("akari_hair_cap", "hair_cap")
bm = bmesh.new(); bm.from_mesh(cap_o.data); bm.faces.ensure_lookup_table()
flip = [f for f in bm.faces if f.calc_area() > 1e-9 and f.normal.dot(f.calc_center_median() - Ch) < 0]
bmesh.ops.reverse_faces(bm, faces=flip); bm.to_mesh(cap_o.data); bm.free()
cap_o.data.normals_split_custom_set_from_vertices(cap.n)
print("CAP flipped", len(flip), "of", len(cap.f))
def shell_lift(p):
    """lift of the volume shell above the scalp point p, and its distance inside the hairline"""
    v = p - CP; psi = math.atan2(v.z, -v.y) % (2 * math.pi)
    if psi > math.radians(300): psi -= 2 * math.pi
    lam = math.atan2(v.x, math.hypot(v.y, v.z)); sgn = 1 if lam > 0 else -1
    az, el = azel((p - Ch).normalized())
    d_in = min(math.radians(el - el_hl(az)), float(np.interp(psi, PSI, LEND[sgn])) - abs(lam)) * R_HEAD
    return shell_lift_raw((p - Ch).normalized(), d_in, abs(lam) * R_HEAD, psi), d_in

# ------------------------------------------------------------------ (b) long hair cards from traced guide strands
# Straight hair worn down with a side part on her LEFT (x = XP): from the part the hair goes down both sides; her
# left side (the passenger's side) is tucked behind the ear so the face stays visible from the passenger seat; on
# her right some locks fall in front of the shoulder. Each guide strand is traced from a root over the volume shell
# (flow = gravity + away from the part, projected on the head), leaves the head at the hairline / underside, then
# falls under gravity, kept a clearance off the body and knit (sliding off the shoulders to the front or the back),
# and ends past the shoulders. Each guide becomes one double-sided card (lock texture, 06_textures.py lock_alpha).
Z_SHOULDER = 1.40
def flow(p, n, front):
    rel = p - Ch; side = 1.0 if p.x > XP else -1.0
    bk = float(sstep(-0.035, 0.02, rel.y))                      # behind the crown: straight down the back
    fr = float(sstep(-0.03, -0.075, rel.y))                     # over the forehead: across, never down the face
    part = float(sstep(0.05, 0.0, abs(p.x - XP)))               # strongest right at the part
    bx = side * (1.0 - bk) * (0.6 + 1.2 * part + 2.5 * fr)
    by = bk * 0.5 + (0.9 if side > 0 else 0.12 if not front else 0.0) * (1 - bk)
    v = Vector((bx, by, -0.7))
    t = v - n * v.dot(n)
    return t.normalized() if t.length > 1e-4 else Vector((bx, by, 0)).normalized()
def g_eff(p, front, nn, contact):
    """falling direction: gravity; where the strand rests on the body (shoulders) it slides off to the front or the
    back along the surface (never out to the arms)"""
    g = Vector((0, 0, -1))
    if not front and 1.28 < p.z < 1.47 and p.y > Ch.y + 0.02:            # fan out a little over the upper back
        g.x += 0.22 * max(-1.0, min(1.0, p.x / 0.07)) * float(sstep(1.47, 1.40, p.z))
    if contact and nn is not None:
        band = float(sstep(1.53, 1.47, p.z)) * float(sstep(0.03, 0.065, abs(p.x)))
        b = Vector((0.0, -1.0 if front else 1.0, 0)) * band
        g = g + (b - nn * b.dot(nn)) * 1.2
    return g.normalized()
# the ears: smooth sphere proxies for the falling hair (the ear mesh itself would snag the strands)
EARS = []
for sgn in (-1, 1):
    ev = [Vector(v.co) for v, e in zip(body.data.vertices, in_ear) if e and v.co.x * sgn > 0.01]
    c_ = sum(ev, Vector()) / len(ev); EARS.append((c_ + Vector((sgn * 0.002, 0, 0)), 0.016))
bm = bmesh.new(); bm.from_mesh(body.data); bm.transform(body.matrix_world)
tmp = bpy.data.objects["akari_knit"].evaluated_get(dg).to_mesh(); bm.from_mesh(tmp); bpy.data.objects["akari_knit"].evaluated_get(dg).to_mesh_clear()
nb = len(body.data.vertices)
bmesh.ops.delete(bm, geom=[f for f in bm.faces if f.calc_center_median().z < 0.95 or any(v.index < nb and in_ear[v.index] for v in f.verts)], context='FACES')
bvh_b = BVHTree.FromBMesh(bm); bm.free()
STEP = 0.006
def collide(q, clear):
    loc, hn, _, dist = bvh_b.find_nearest(q, 0.2)
    nn = None; hit = False
    if loc is not None:
        sd = (q - loc).dot(hn)
        if sd < clear: q = q + hn * (clear - sd); hit = True
        nn = hn.copy()
    for c_, r_ in EARS:
        dv = q - c_
        if dv.length < r_ + clear * 0.6:
            q = c_ + dv.normalized() * (r_ + clear * 0.6); nn = dv.normalized(); hit = True
    return q, nn, hit
def trace(root_d, off, front, z_end, max_len=0.75):
    p0, n0 = scalp(root_d)
    if p0 is None: return None
    lift, din0 = shell_lift(p0)
    pts = [p0 + n0 * (lift + off)]; nrm = [n0.copy()]; free_at = None; DIN = [din0]
    p, n = p0, n0; dir_ = flow(p, n, front); L = 0.0; contact = False
    while L < max_len:
        if free_at is None:
            dir_ = flow(p, n, front)
            q = p + dir_ * STEP; d = (q - Ch).normalized(); h, hn = scalp(d)
            az, el = azel(d)
            if p.x > XP and 35 < az < 106 and el < 30:          # her left: tucked back above / behind the ear
                tv = Vector((0.05, 1.0, -0.06)); tv = (tv - n * tv.dot(n)).normalized()
                q = p + tv * STEP; d = (q - Ch).normalized(); h, hn = scalp(d); dir_ = tv
            if h is not None and inside(d, -1.0) and hn.z > -0.45:
                p, n = h, hn; lift, din = shell_lift(p)
                pts.append(p + n * (lift + off)); nrm.append(n.copy()); DIN.append(din); L += STEP; continue
            if abs(azel(d)[0]) < 58 or (p.x > XP and azel(d)[0] < 100):     # forehead / her left temple: the lock ends
                return (pts, nrm, len(pts) - 1, True, DIN)
            free_at = len(pts) - 1
        cur = pts[-1]
        dir_ = (dir_ * 0.3 + g_eff(cur, front, nrm[-1], contact) * 0.7).normalized()
        q, nn, contact = collide(cur + dir_ * STEP, 0.009 + 0.011 * float(sstep(1.50, 1.42, cur.z)) + off)
        if nn is None: nn = nrm[-1]
        dir_ = (q - cur).normalized(); pts.append(q); nrm.append(nn); DIN.append(1.0); L += (q - cur).length
        if q.z < z_end: break
    if free_at is None: free_at = len(pts) - 1
    return pts, nrm, free_at, False, DIN

def resample(pts, nrm, n):
    P = np.array([tuple(p) for p in pts]); Nn = np.array([tuple(x) for x in nrm])
    for _ in range(3):                                            # light smoothing (keeps the ends)
        P[1:-1] = P[1:-1] * 0.5 + (P[:-2] + P[2:]) * 0.25
        Nn[1:-1] = Nn[1:-1] * 0.5 + (Nn[:-2] + Nn[2:]) * 0.25
    seg = np.linalg.norm(np.diff(P, axis=0), axis=1); s = np.concatenate([[0], np.cumsum(seg)])
    t = np.linspace(0, s[-1], n)
    Pr = np.stack([np.interp(t, s, P[:, i]) for i in range(3)], 1)
    Nr = np.stack([np.interp(t, s, Nn[:, i]) for i in range(3)], 1)
    Nr /= np.linalg.norm(Nr, axis=1, keepdims=True) + 1e-9
    return Pr, Nr, t, s

cards = Mesh(); DEBUG_LINES = []
LOCK_U = {"dense": (0, 1), "tail": (2, 3), "wisp": (4, 5)}
def card(tr, width, kind, ao, flex_len=0.26, tip_w=0.45, npts=None, twist=0.0):
    pts, nrm, free_at, short, DIN = tr
    seg = [ (pts[i + 1] - pts[i]).length for i in range(len(pts) - 1) ]
    Ltot = sum(seg)
    if Ltot < 0.02: return 0
    n = npts or max(5, min(30, int(Ltot / 0.019) + 2))
    P, Nn, t, s = resample(pts, nrm, n)
    din_r = np.interp(t, s, np.array(DIN, float))
    DEBUG_LINES.append((P.tolist(), int(free_at), kind))
    s_free = s[min(free_at, len(s) - 1)]
    col = LOCK_U[kind][rng.integers(0, 2)] * 0.125
    u0, u1 = col + 0.004, col + 0.121
    base = len(cards.v)
    for i in range(n):
        tg = P[min(i + 1, n - 1)] - P[max(i - 1, 0)]; tg /= np.linalg.norm(tg) + 1e-9
        sd = np.cross(tg, Nn[i]); sd /= np.linalg.norm(sd) + 1e-9
        u = t[i] / t[-1]
        w = width * (0.6 + 0.4 * float(sstep(0.0, 0.05, t[i]))) * (1 - (1 - tip_w) * float(sstep(0.55, 1.0, u)))
        w = min(w, 2 * max(din_r[i] - 0.003, 0.0025))                # never wider than the hair region (hairline)
        nr = Nn[i] + sd * twist * math.sin(u * 3.0)
        for sg in (-0.5, 0.5):
            cards.v.append(tuple(P[i] + sd * w * sg))
            cards.n.append(tuple(nr / (np.linalg.norm(nr) + 1e-9)))
            cards.uv.append((u0 if sg < 0 else u1, 0.497 - 0.494 * u))
            fl = float(sstep(s_free - 0.02, s_free + flex_len, t[i]))
            a_ = ao * (0.82 + 0.18 * float(sstep(0.0, 0.08, t[i])))
            cards.c.append((a_, a_, a_, 1.0 - fl))
        if i:
            a0 = base + 2 * (i - 1); cards.f.append((a0, a0 + 1, a0 + 3, a0 + 2))
    return n

# roots: Poisson-disk samples over the hair region (a few mm inside the hairline), one set per layer
def roots(spacing, seed, margin=3.0):
    r_ = np.random.default_rng(seed); out = []
    for _ in range(6000):
        z = r_.uniform(-0.75, 1.0); a = r_.uniform(0, 2 * math.pi)
        d = Vector((math.sqrt(1 - z * z) * math.cos(a), math.sqrt(1 - z * z) * math.sin(a), z))
        if not inside(d, margin): continue
        p, _ = scalp(d)
        if p is None: continue
        if all((p - q).length > spacing for q, _ in out): out.append((p, d))
    return [d for _, d in out]
ncard = 0
LAYERS = [(0.0016, float(os.environ.get("HAIR_SP0", "0.021")), 0.72, 11), (0.0042, float(os.environ.get("HAIR_SP1", "0.026")), 0.88, 12),
          (0.0068, float(os.environ.get("HAIR_SP2", "0.034")), 1.0, 13)]
for li, (off, sp, ao, seed) in enumerate(LAYERS):
    for d in roots(sp, seed, 3.0 + 4.0 * li):
        p, _ = scalp(d); rel = p - Ch
        az_, el_ = azel(d)
        if p.x > XP and 45 < az_ < 100 and el_ < 8: continue        # her left in front of / at the ear: scalp only
        front = p.x < XP - 0.035 and rel.y < -0.01 and rng.uniform() < 0.65      # her right: some locks in front
        x_ = abs(p.x)
        z_end = (1.215 if front else 1.175 + 0.05 * float(sstep(0.0, 0.09, x_))) + rng.uniform(-0.025, 0.02)
        tr = trace(d, off + rng.uniform(0, 0.0012), front, z_end)
        if tr is None or len(tr[0]) < 4: continue
        ncard += 1
        card(tr, rng.uniform(0.026, 0.036) * (1.0 if li < 2 else 1.15), "tail" if li else "dense", ao)
print("HAIR cards", ncard)
# face-framing locks: her right, from the front hairline next to the part, falling past the cheek to the front of the
# shoulder; her left (passenger side): one slim lock in front of the ear, kept back from the cheek
for az, el, off, w, kind, front in ((-12, 29, 0.0085, 0.030, "tail", True), (-30, 26, 0.0095, 0.026, "tail", True),
                                    (-44, 20, 0.0080, 0.018, "wisp", True)):
    tr = trace(sph(az, el), off, front, 1.30 if az > 0 else 1.225)
    if tr: card(tr, w, kind, 1.0, flex_len=0.18); ncard += 1
# baby hairs / wisps at the temples and a few flyaways off the crown (short, thin, loose)
for az, el in ((-58, 9), (-63, 0), (-38, 21)):
    tr = trace(sph(az, el + 2), 0.0012, False, 1.50, max_len=0.035)
    if tr: card(tr, 0.009, "wisp", 1.0, flex_len=0.02, tip_w=0.3, npts=5)
for az, el in ((150, 50), (-160, 40), (120, 35)):
    tr = trace(sph(az, el), 0.011, False, 1.0, max_len=0.09)
    if tr: card(tr, 0.012, "wisp", 1.0, flex_len=0.05, npts=7)
hair = cards.build("akari_hair", "hair")
if os.environ.get("HAIR_DEBUG"): json.dump(DEBUG_LINES, open(os.environ["HAIR_DEBUG"], "w"))
print("HAIR card tris", 2 * len(cards.f), "cap tris", 2 * len(cap.f))

# stud earrings on the ear lobes (lowest vertices of the 'ears' group)
eg = body.vertex_groups["ears"].index
ev = [v for v in body.data.vertices if any(g.group == eg and g.weight > 0.5 for g in v.groups)]
for sgn in (-1, 1):
    side = [v for v in ev if v.co.x * sgn > 0]
    zmin = min(v.co.z for v in side)
    lobe_v = [v for v in side if v.co.z < zmin + 0.007]
    lobe = sum((v.co for v in lobe_v), Vector()) / len(lobe_v)
    outw = max(v.co.x * sgn for v in lobe_v)
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.0027, segments=10, ring_count=6, location=Vector((sgn * (outw + 0.0012), lobe.y - 0.002, lobe.z + 0.001)))
    e = bpy.context.active_object; e.name = "akari_earring_" + ("L" if sgn > 0 else "R"); e.data.materials.append(M["metal"])
    for p in e.data.polygons: p.use_smooth = True
    print("EARRING", e.name, e.location)

# bind: the scalp layers and the earrings to the head bone; the long hair blends from the head (above the jaw)
# to the weights of the nearest torso skin vertex (spine / chest / neck / clavicles, never the arms), so the hair
# lying on the shoulders and back follows the seated pose and the engine's spine lean
from mathutils.kdtree import KDTree
TORSO = ("spine", "neck", "head", "clavicle", "shoulder01", "breast", "pelvis", "root")
gname = {g.index: g.name for g in body.vertex_groups}
bodyv = [v for v in body.data.vertices if 0.95 < v.co.z < 1.52]
kd = KDTree(len(bodyv))
for i, v in enumerate(bodyv): kd.insert(v.co, i)
kd.balance()
def torso_w(p):
    acc = {}
    for co, i, dist in kd.find_n(p, 6):
        for g in bodyv[i].groups:
            nm = gname.get(g.group, "")
            if g.weight > 0 and nm.startswith(TORSO) and not nm.startswith(("helper", "joint")):
                acc[nm] = acc.get(nm, 0) + g.weight / (dist + 0.01)
    s_ = sum(acc.values()) or 1.0
    return {k: v / s_ for k, v in acc.items()} if acc else {"spine02": 1.0}
for o in (hair, cap_o, scalp_o, bpy.data.objects["akari_earring_L"], bpy.data.objects["akari_earring_R"]):
    for g in list(o.vertex_groups): o.vertex_groups.remove(g)
    groups = {}
    def vg(n):
        if n not in groups: groups[n] = o.vertex_groups.new(name=n)
        return groups[n]
    for v in o.data.vertices:
        b = float(sstep(1.475, 1.395, v.co.z)) if o is hair else 0.0
        if b < 1e-3: vg("head").add([v.index], 1.0, 'REPLACE'); continue
        if b < 1 - 1e-3: vg("head").add([v.index], 1 - b, 'REPLACE')
        for nm, w in torso_w(v.co).items(): vg(nm).add([v.index], w * b, 'ADD')
    o.parent = rig
    for m_ in list(o.modifiers): o.modifiers.remove(m_)
    mod = o.modifiers.new("Armature", 'ARMATURE'); mod.object = rig
for o in bpy.data.objects:
    if o.type == 'MESH': ensure_col(o)
json.dump({"C": list(Ch), "part_x": XP, "cards": ncard}, open(os.path.join(WORK, "hair_info.json"), "w"))
for o in bpy.data.objects:
    if o.type == 'MESH': print(o.name, "tris", sum(len(p.vertices) - 2 for p in o.data.polygons))
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(WORK, "06_hair.blend"))
