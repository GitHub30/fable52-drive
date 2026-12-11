"""Step 6: hair (pulled-back cap shell + high ponytail card bundle + side-swept bangs + face-framing strands + tie),
final engine materials (umsh sidecar props) on everything, lash UVs into the hair atlas. -> $WORK/06_hair.blend"""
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
M["hair"] = ux.make_material("hair", kind="hair", color=(1, 1, 1, 1), roughness=0.55, texture="chr_hair", double_sided=True)
M["hair_cap"] = ux.make_material("hair_cap", kind="hair", color=(1, 1, 1, 1), roughness=0.55, texture="chr_hair")
M["lashes"] = ux.make_material("lashes", kind="hair", color=(1, 1, 1, 1), roughness=0.6, texture="chr_hair", double_sided=True)
M["knit"] = ux.make_material("knit", kind="opaque", color=(1, 1, 1, 1), roughness=0.9, texture="chr_knit")
M["denim"] = ux.make_material("denim", kind="opaque", color=(1, 1, 1, 1), roughness=0.82, texture="chr_denim")
M["sneaker"] = ux.make_material("sneaker", kind="opaque", color=(1, 1, 1, 1), roughness=0.6, texture="chr_sneaker")
M["belt"] = ux.make_material("belt", kind="opaque", color=(0.035, 0.035, 0.04, 1), roughness=0.65)
M["metal"] = ux.make_material("metal", kind="opaque", color=(0.85, 0.80, 0.70, 1), roughness=0.25, metallic=1.0)
M["tie"] = ux.make_material("hair_tie", kind="opaque", color=(0.02, 0.018, 0.02, 1), roughness=0.9)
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
# head centre for the hair layout, derived from the skull (the layout was tuned with top - C.z = 0.0925 and
# C.y = 0.0215 in front of the mid point between forehead and occiput)
hb = rig.data.bones["head"]
C = Vector((0.0, hb.head_local.y, (hb.head_local.z + hb.tail_local.z) / 2))
C.z = surf((0, 0, 1)).z - 0.0925
C.y = (surf((0, -1, 0)).y + surf((0, 1, 0)).y) / 2 + 0.0215
print("HAIR centre", C)
def sph(az_deg, el_deg):
    """direction from azimuth (0 = front(-Y), + toward her left(+X)) and elevation"""
    a, e = math.radians(az_deg), math.radians(el_deg)
    return Vector((math.sin(a) * math.cos(e), -math.cos(a) * math.cos(e), math.sin(e)))
top = surf((0, 0, 1)); back = surf((0, 1, 0)); print("HEAD top", top, "back", back, "front", surf((0, -1, 0.2)))

# ------------------------------------------------------------------ (a) cap shell from the scalp group
gi = body.vertex_groups["scalp"].index
me = body.data
in_scalp = np.array([any(g.group == gi and g.weight > 0.5 for g in v.groups) for v in me.vertices])
# MakeHuman's scalp group stops a little high at the forehead and temples for hair pulled straight back: grow it by
# CAP_GROW vertex rings there (front half of the head above the ears; never onto the ears)
eg_ = body.vertex_groups["ears"].index
in_ear = np.array([any(g.group == eg_ and g.weight > 0.2 for g in v.groups) for v in me.vertices])
nbr = [[] for _ in me.vertices]
for e in me.edges:
    a_, b_ = e.vertices; nbr[a_].append(b_); nbr[b_].append(a_)
for _ in range(int(os.environ.get("CAP_GROW", "3"))):
    grow = in_scalp.copy()
    for i in np.nonzero(in_scalp)[0]:
        for j in nbr[i]:
            if in_scalp[j] or in_ear[j]: continue
            d = me.vertices[j].co - C
            if d.y < 0.0 and d.z > -0.008:              # front half, above the ear tops (C: head centre, see above)
                grow[j] = True
    in_scalp = grow
_fr = [me.vertices[i].co for i in np.nonzero(in_scalp)[0] if abs(me.vertices[i].co.x) < 0.006 and me.vertices[i].co.y < C.y]
if _fr: print("HAIRLINE front z %.4f (head top %.4f, C %.4f)" % (min(v.z for v in _fr), surf((0, 0, 1)).z, C.z))
cap = body.copy(); cap.data = body.data.copy(); cap.name = "akari_hair_cap"; bpy.context.scene.collection.objects.link(cap)
bm = bmesh.new(); bm.from_mesh(cap.data); bm.faces.ensure_lookup_table()
bmesh.ops.delete(bm, geom=[f for f in bm.faces if not all(in_scalp[v.index] for v in f.verts)], context='FACES')
bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
bmesh.ops.subdivide_edges(bm, edges=bm.edges[:], cuts=1, use_grid_fill=True, smooth=1.0)
bm.normal_update()
TIE_DIR = sph(180, float(os.environ.get("TIE_EL", "48")))
tie_skin = surf(TIE_DIR); axis = (tie_skin - C).normalized()
bverts = [v for v in bm.verts if v.is_boundary]
for _ in range(8):                               # relax the stair-stepped hairline
    newp = {}
    for v in bverts:
        nb = [e.other_vert(v) for e in v.link_edges if e.is_boundary]
        newp[v] = v.co * 0.5 + (nb[0].co + nb[1].co) * 0.25 if len(nb) == 2 else v.co.copy()
    for v, p_ in newp.items(): v.co = p_
segA = np.array([e.verts[0].co[:] for e in bm.edges if e.is_boundary]); segB = np.array([e.verts[1].co[:] for e in bm.edges if e.is_boundary])
def dist_boundary(p):
    p = np.array(p); ab = segB - segA; t = np.clip(((p - segA) * ab).sum(1) / np.maximum((ab * ab).sum(1), 1e-12), 0, 1)
    return float(np.min(np.linalg.norm(segA + ab * t[:, None] - p, axis=1)))
FADE = float(os.environ.get("HAIR_FADE", "0.014"))   # metres of hairline over which the hair thins into fine strands
def cap_param(p):
    a = math.acos(max(-1, min(1, (p - C).normalized().dot(axis))))
    dB = dist_boundary(p)
    return a, dB
pv = {}
for v in bm.verts:
    a, dB = cap_param(v.co); pv[v] = (a, dB)
    lift = 0.0025 + 0.0075 * float(sstep(0.0, 0.05, dB)) + 0.012 * float(1 - sstep(0.0, 0.3, a))
    v.co += v.normal * lift
for _ in range(3):
    bmesh.ops.smooth_vert(bm, verts=[v for v in bm.verts if not v.is_boundary], factor=0.5, use_axis_x=True, use_axis_y=True, use_axis_z=True)
bm.normal_update()
# wispy hairline fringe: extrude the boundary a little outward along the skin
info = {}
for v in bverts:
    c = Vector()
    for e in v.link_edges:
        if not e.is_boundary: c += (v.co - e.other_vert(v).co).normalized()
    info[tuple(round(x, 6) for x in v.co)] = (c.normalized() if c.length > 1e-6 else Vector(), v.normal.copy())
r = bmesh.ops.extrude_edge_only(bm, edges=[e for e in bm.edges if e.is_boundary])
fringe = [g for g in r["geom"] if isinstance(g, bmesh.types.BMVert)]
for v in fringe:
    c, n = info[tuple(round(x, 6) for x in v.co)]
    v.co += c * 0.006 - n * 0.002
fr = set(fringe)
e1 = (axis.cross(Vector((1, 0, 0)))).normalized(); e2 = axis.cross(e1)
uvl = bm.loops.layers.uv["atlas"]
KREP = 2
def vmap(a, dB):                                # -> texture v (Blender, v up): sheet region = image rows 0..0.5
    if dB >= FADE: t = 0.62 * a / (a + (dB - FADE) / 0.095 + 1e-9)
    else: t = 0.62 + 0.375 * (1 - dB / FADE) ** 0.8
    return 1.0 - 0.5 * min(t, 0.995)
for f in bm.faces:
    us, vs = [], []
    for v in f.verts:
        p = v.co - C
        us.append(math.atan2(p.dot(e2), p.dot(e1)) / (2 * math.pi) * KREP)
        vs.append(0.502 if v in fr else vmap(*pv[v]))
    ref = us[0]; us = [u - KREP * round((u - ref) / KREP) for u in us]
    if any((v not in fr) and pv[v][0] < 0.12 for v in f.verts):       # pole at the tie: avoid the azimuth pinwheel
        us = [sum(us) / len(us)] * len(us)
    for l, u, v_ in zip(f.loops, us, vs): l[uvl].uv = (u, v_)
bm.to_mesh(cap.data); bm.free()
set_mats(cap, ["hair_cap"])
for p in cap.data.polygons: p.use_smooth = True

# ------------------------------------------------------------------ card builder
class Cards:
    def __init__(self): self.v = []; self.f = []; self.uv = []; self.n = []
    def ribbon(self, pts, widths, side_dirs, normals, u0, u1, v0, v1):
        """pts: list of Vector along the strand; side_dirs: unit width direction per point; uv box (Blender v up, v0=root)"""
        base = len(self.v); n = len(pts)
        for i, (p, w, s, nr) in enumerate(zip(pts, widths, side_dirs, normals)):
            self.v += [tuple(p - s * w * 0.5), tuple(p + s * w * 0.5)]
            t = i / (n - 1); vv = v0 + (v1 - v0) * t
            self.uv += [(u0, vv), (u1, vv)]; self.n += [tuple(nr), tuple(nr)]
        for i in range(n - 1):
            a = base + 2 * i; self.f.append((a, a + 1, a + 3, a + 2))
    def build(self, name, mat):
        me = bpy.data.meshes.new(name); me.from_pydata(self.v, [], self.f); me.update()
        ul = me.uv_layers.new(name="atlas")
        for poly in me.polygons:
            for li, vi in zip(poly.loop_indices, poly.vertices): ul.data[li].uv = self.uv[vi]
            poly.use_smooth = True
        me.normals_split_custom_set_from_vertices(self.n)
        o = bpy.data.objects.new(name, me); bpy.context.scene.collection.objects.link(o)
        me.materials.append(M[mat]); return o

def catmull(P, n):
    P = [np.array(p, float) for p in P]; P = [2 * P[0] - P[1]] + P + [2 * P[-1] - P[-2]]
    out = []; segs = len(P) - 3
    for i in range(n):
        t = i / (n - 1) * segs; k = min(int(t), segs - 1); u = t - k
        p0, p1, p2, p3 = P[k:k + 4]
        out.append(Vector(0.5 * ((2 * p1) + (-p0 + p2) * u + (2 * p0 - 5 * p1 + 4 * p2 - p3) * u * u + (-p0 + 3 * p1 - 3 * p2 + p3) * u ** 3)))
    return out

cards = Cards()
SHEET = lambda: (lambda u: (u, u + rng.uniform(0.10, 0.2)))(rng.uniform(0, 0.8))        # u-slice of the dense sheet (rows 0..0.5)
def WISP(w=0.2):
    u = rng.uniform(0.01, 0.74 - w); return (u, u + w)

# ------------------------------------------------------------------ (b) ponytail
out = axis
tie_pos = tie_skin + out * 0.022
dn = Vector((0, 0, -1)); bk = Vector((0, 1, 0))
back_y = back.y
tz = tie_pos.z
ctrl = [tie_pos - out * 0.010, tie_pos + out * 0.012, tie_pos + out * 0.030 + bk * 0.020 + dn * 0.010,
        Vector((0.004, back_y + 0.052, tz - 0.070)), Vector((0.009, back_y + 0.054, tz - 0.130)),
        Vector((0.013, back_y + 0.046, tz - 0.190)), Vector((0.020, back_y + 0.040, tz - 0.250)),
        Vector((0.030, back_y + 0.048, tz - 0.305))]
NSEG = 18
cen = catmull(ctrl, NSEG)
tan = [(cen[min(i + 1, NSEG - 1)] - cen[max(i - 1, 0)]).normalized() for i in range(NSEG)]
frames = []; nprev = Vector((1, 0, 0))
for t in tan:
    nrm = (nprev - t * nprev.dot(t)).normalized(); frames.append((nrm, t.cross(nrm).normalized())); nprev = nrm
def radius(t):   # bundle radius along the tail
    return 0.010 + 0.015 * float(sstep(0.02, 0.30, t)) - 0.016 * float(sstep(0.5, 1.0, t))
def ring_dir(i, a):
    e1_, e2_ = frames[i]
    return e1_ * math.cos(a) * 1.05 + e2_ * math.sin(a) * 0.95
# solid core tube with the strand sheet (clumpy cross-section), tips fade through the texture
NR = 18
tube = Cards(); phs = rng.uniform(0, 6.28, 3)
for i in range(NSEG):
    t = i / (NSEG - 1)
    for k in range(NR + 1):
        a = 2 * math.pi * k / NR
        lump = 1 + 0.10 * math.sin(3 * a + phs[0] + 2 * t) + 0.07 * math.sin(5 * a + phs[1] - 3 * t) + 0.05 * math.sin(7 * a + phs[2])
        d = ring_dir(i, a); p = cen[i] + d * radius(t) * lump
        tube.v.append(tuple(p)); tube.n.append(tuple(d.normalized()))
        tt = 0.80 * t / 0.82 if t < 0.82 else 0.80 + 0.2 * (t - 0.82) / 0.18
        tube.uv.append((k / NR * 0.75, 0.998 - 0.496 * tt))
    if i:
        for k in range(NR):
            a0 = (i - 1) * (NR + 1) + k; b0 = i * (NR + 1) + k
            tube.f.append((a0, a0 + 1, b0 + 1, b0))
tail_core = tube.build("akari_hair_tail", "hair_cap")
def tail_ribbon(ang, rfrac, length=1.0, width=0.02, wob=0.004, u=None, start=0):
    pts, ws, sd, ns = [], [], [], []
    ph = rng.uniform(0, 6.28); tw = rng.uniform(-0.5, 0.5)
    n = max(5, int(round(NSEG * length)))
    for i in range(start, n):
        t = i / (NSEG - 1); a = ang + tw * t
        e1_, e2_ = frames[i]
        dirv = ring_dir(i, a)
        p = cen[i] + dirv * radius(t) * rfrac + (e1_ * math.sin(ph + t * 5) + e2_ * math.cos(ph + t * 4)) * wob * t
        nr = dirv.normalized()
        pts.append(p); ws.append(width * (0.5 + 0.5 * float(sstep(0, 0.2, t)))); sd.append(tan[i].cross(nr).normalized()); ns.append(nr)
    u0, u1 = u or WISP(0.14)
    cards.ribbon(pts, ws, sd, ns, u0, u1, 0.498, 0.002)
# a few broad locks hugging the solid tube (volume comes from the tube, not from a fan of thin cards)
for k in range(int(os.environ.get("TAIL_LOCKS", "0"))): tail_ribbon(2 * math.pi * k / 10 + rng.uniform(-0.2, 0.2), 1.02, rng.uniform(0.85, 1.0), 0.034, wob=0.004, u=WISP(0.2))

# gathered hair between scalp and tie: short ribbons converging on the tie
for k in range(int(os.environ.get("GATHER_RIBBONS", "0"))):          # (off: they read as spikes at the temples)
    a = 2 * math.pi * k / 18
    r_ = Vector((math.cos(a), 0, 0)) * 1.0 + (axis.cross(Vector((1, 0, 0)))).normalized() * math.sin(a)
    r_ = (r_ - axis * r_.dot(axis)).normalized()
    p0 = surf((axis + r_ * 0.55).normalized()); p0 = p0 + (p0 - C).normalized() * 0.008
    p1 = tie_skin + r_ * 0.020 + out * 0.014; p2 = tie_pos + r_ * 0.010
    pts = catmull([p0, (p0 + p1) / 2 + out * 0.006, p1, p2], 5)
    nr = [((p - C).normalized() + r_ * 0.6).normalized() for p in pts]
    sdv = [(pts[min(i + 1, 4)] - pts[max(i - 1, 0)]).normalized().cross(nr[i]).normalized() for i in range(5)]
    u0, u1 = SHEET()
    cards.ribbon(pts, [0.030, 0.026, 0.018, 0.012, 0.008], sdv, nr, u0, u1, 0.90, 0.60)

# ------------------------------------------------------------------ (c) bangs + face-framing strands
def strand(az0, el0, az1, el1, n=9, w0=0.024, w1=0.014, lift=0.011, tip_off=0.005, root_in=0.004, wisp_w=0.2, sag=0.0, hang=0.0):
    pts, ns = [], []
    for i in range(n):
        t = i / (n - 1)
        az = az0 + (az1 - az0) * (t ** 1.5); el = el0 + (el1 - el0) * t
        d = sph(az, el); p = surf(d)
        nrm = (p - C).normalized()
        h = root_in + (lift - root_in) * math.sin(min(t * 1.6, 1.0) * math.pi / 2) * (1 - 0.0 * t)
        h = h * (1 - t) + (tip_off + lift * 0.35) * t if t > 0.6 else h
        p = p + nrm * h + Vector((0, 0, -1)) * sag * t * t + nrm * hang * t * t
        pts.append(p); ns.append(nrm)
    tn = [(pts[min(i + 1, n - 1)] - pts[max(i - 1, 0)]).normalized() for i in range(n)]
    sd = [tn[i].cross(ns[i]).normalized() for i in range(n)]
    ws = [w0 + (w1 - w0) * i / (n - 1) for i in range(n)]
    u0, u1 = WISP(wisp_w)
    cards.ribbon(pts, ws, sd, ns, u0, u1, 0.498, 0.03)
PART = -14.0     # hair part: slightly toward her right
# The engine draws `hair` with alpha-to-coverage (MSAA; alpha test at 0.42 without MSAA). Optional bangs (BANGS=1;
# off by default: the reference has all hair pulled back) are ONE continuous curved sheet over the forehead (no
# overlapping cards), textured with the tileable sheet region of chr_hair, ending in fine strands (06_textures.py).
# Side-swept toward her left.
NB_AZ, NB_EL = 24, 9
bang_v, bang_f, bang_uv, bang_n = [], [], [], []
AZ0, AZ1 = -40.0, 40.0
for j in range(NB_EL):
    t = j / (NB_EL - 1)
    for i in range(NB_AZ):
        s_ = i / (NB_AZ - 1); az_r = AZ0 + (AZ1 - AZ0) * s_
        az = az_r + 9.0 * t * (1 - abs(2 * s_ - 1) ** 2)                      # sweep toward her left (+az)
        edge = abs(2 * s_ - 1)
        el_tip = 11.0 + 16.0 * edge ** 2.2 + 2.5 * math.sin(7 * s_ + 1.3)     # shorter toward the temples
        el = 64.0 + (el_tip - 64.0) * t
        p = surf(sph(az, el)); nrm = (p - C).normalized()
        lift = 0.0045 + 0.0055 * math.sin(math.pi * min(t * 1.3, 1.0)) * (1 - t) + 0.002 * edge * (1 - t)   # tucked under the cap at the root
        bang_v.append(tuple(p + nrm * lift)); bang_n.append(tuple(nrm))
        # u: ~1.3 tiles across, v: from the opaque body (row 0.30*H/2) to the clump zone at the lower edge
        bang_uv.append((s_ * 1.3, 1.0 - 0.5 * (0.22 + 0.77 * t)))
for j in range(NB_EL - 1):
    for i in range(NB_AZ - 1):
        a0 = j * NB_AZ + i; bang_f.append((a0, a0 + NB_AZ, a0 + 1 + NB_AZ, a0 + 1))      # outward winding
if os.environ.get("BANGS", "0") == "1":
    base_ = len(cards.v)
    cards.v += bang_v; cards.uv += bang_uv; cards.n += bang_n
    cards.f += [tuple(base_ + k for k in f) for f in bang_f]
for sgn in (-1, 1):                                # face-framing locks in front of the ears
    for k, (az_r, az_t, el_t, w) in enumerate(((52, 57, -26, 0.018),)[:int(os.environ.get("SIDE_LOCKS", "0"))]):
        strand(sgn * az_r, 44, sgn * az_t, el_t, n=11, w0=w + 0.006, w1=w * 0.7, lift=0.010, tip_off=0.012, wisp_w=0.2, hang=0.010)
hair = cards.build("akari_hair", "hair") if cards.f else None

# tie (small elastic)
bpy.ops.mesh.primitive_torus_add(major_radius=0.0135, minor_radius=0.0048, major_segments=20, minor_segments=8, location=tie_pos + out * 0.004)
tie = bpy.context.active_object; tie.name = "akari_hair_tie"
tie.rotation_euler = out.to_track_quat('Z', 'Y').to_euler()
bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
tie.data.materials.append(M["tie"])
for p in tie.data.polygons: p.use_smooth = True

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

# bind the new rigid head parts to the head bone
for o in (hair, tail_core, tie, cap, bpy.data.objects["akari_earring_L"], bpy.data.objects["akari_earring_R"]):
    if o is None: continue
    if o is not cap:
        o.vertex_groups.new(name="head").add(range(len(o.data.vertices)), 1.0, 'REPLACE')
    else:
        for g in list(o.vertex_groups): o.vertex_groups.remove(g)
        o.vertex_groups.new(name="head").add(range(len(o.data.vertices)), 1.0, 'REPLACE')
    o.parent = rig
    for m_ in list(o.modifiers): o.modifiers.remove(m_)
    mod = o.modifiers.new("Armature", 'ARMATURE'); mod.object = rig
for o in bpy.data.objects:
    if o.type == 'MESH': ensure_col(o)
json.dump({"tie": list(tie_pos), "C": list(C), "axis": list(axis)}, open(os.path.join(WORK, "hair_info.json"), "w"))
for o in bpy.data.objects:
    if o.type == 'MESH': print(o.name, "tris", sum(len(p.vertices) - 2 for p in o.data.polygons))
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(WORK, "06_hair.blend"))
