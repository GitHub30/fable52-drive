"""Step 5: knit top + slim jeans derived from the body surface (fit + skin weights for free), rims/cuffs/collar,
tiling UVs in repeats, hidden skin removed, sneakers prepared.  -> $WORK/05_clothes.blend"""
import bpy, bmesh, os, sys, json, math, numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from mathutils import Vector
bpy.ops.wm.open_mainfile(filepath=os.path.join(WORK, "04_skin.blend"))
body = bpy.data.objects["akari_body"]; rig = bpy.data.objects["akari_rig"]
me = body.data
B = rig.data.bones
def bh(n): return np.array(B[n].head_local)
def bt(n): return np.array(B[n].tail_local)

nv = len(me.vertices)
co = np.zeros(nv * 3); me.vertices.foreach_get("co", co); co = co.reshape(-1, 3)
gname = {g.index: g.name for g in body.vertex_groups}
def wsum(pred):
    out = np.zeros(nv)
    for v in me.vertices:
        out[v.index] = sum(g.weight for g in v.groups if pred(gname[g.group]))
    return out
w_hand = wsum(lambda n: n.startswith(("wrist", "finger", "metacarpal")))
w_arm = wsum(lambda n: n.startswith(("upperarm", "lowerarm", "wrist", "finger", "metacarpal")))
w_foot = wsum(lambda n: n.startswith(("foot", "toe")))
partv = np.zeros(len(me.polygons), np.int32); me.attributes["skinpart"].data.foreach_get("value", partv)
vert_face_part = np.zeros(nv, bool)      # vertex touches a face-atlas polygon (head island)
for p in me.polygons:
    if partv[p.index] == 0:
        for vi in p.vertices: vert_face_part[vi] = True

def sstep(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)

# ------------------------------------------------------------------ region definitions (A-pose, metres)
HEM_Z = 0.905; WAIST_Z = 0.995; ANKLE_Z = 0.092
elbow = {s: bh("lowerarm01." + s) for s in "LR"}; wrist = {s: bh("wrist." + s) for s in "LR"}; shoulder = {s: bh("upperarm01." + s) for s in "LR"}
SLEEVE_END = 0.90         # fraction of the forearm covered (leaves the wrist / watch visible)
t_fore = np.zeros(nv)
for s, sel in (("L", co[:, 0] > 0), ("R", co[:, 0] <= 0)):
    ax = wrist[s] - elbow[s]; L = np.linalg.norm(ax); ax /= L
    t_fore[sel] = ((co[sel] - elbow[s]) @ ax) / L
is_armish = (w_arm > 0.5) | (np.abs(co[:, 0]) > 0.23)
# collar plane (front low, back high): crew neck sitting at the base of the neck
NECK_Z = bh("neck01")[2]          # base of the neck (top of spine01)
F = np.array([0.0, -0.067, NECK_Z - float(os.environ.get("COLLAR_FRONT", "0.04"))])
Bk = np.array([0.0, 0.03, NECK_Z + float(os.environ.get("COLLAR_BACK", "0.03"))])
d = Bk - F; n_col = np.array([0.0, -d[2], d[1]]); n_col /= np.linalg.norm(n_col)
h_col = (co - F) @ n_col
sleeve_planes = {}
for s_ in "LR":
    ax = wrist[s_] - elbow[s_]; L = np.linalg.norm(ax); ax /= L
    sleeve_planes[s_] = (elbow[s_] + ax * L * SLEEVE_END, ax)
def sweater_mask(m):
    """vertex mask of the body region covered by the top, shrunk by margin m (metres) at every opening"""
    ok = (~vert_face_part) & (h_col < -m) & (w_hand < 0.5) & (w_foot < 0.01)
    for s_ in "LR":
        p0, ax = sleeve_planes[s_]; ok &= ((co - p0) @ ax) < -m
    ok &= (co[:, 2] > HEM_Z + m) | is_armish
    return ok
def jeans_mask(m):
    return (co[:, 2] < WAIST_Z - m) & (co[:, 2] > ANKLE_Z + m) & (~is_armish) & (np.abs(co[:, 0]) < 0.30)
def face_sel(vmask):
    return np.array([any(vmask[vi] for vi in p.vertices) for p in me.polygons])
f_sw = face_sel(sweater_mask(-0.0)) & (partv == 1); f_je = face_sel(jeans_mask(0.0)) & (partv == 1)
print("sweater faces", f_sw.sum(), "jeans faces", f_je.sum())

def bisect(bm, p0, n):
    """cut and discard everything on the +n side"""
    bmesh.ops.bisect_plane(bm, geom=bm.verts[:] + bm.edges[:] + bm.faces[:], dist=1e-5, plane_co=Vector(p0), plane_no=Vector(n), clear_outer=True)

def make_garment(name, fmask):
    o = body.copy(); o.data = body.data.copy(); o.name = name; o.data.name = name
    bpy.context.scene.collection.objects.link(o)
    bm = bmesh.new(); bm.from_mesh(o.data); bm.faces.ensure_lookup_table()
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if not fmask[f.index]], context='FACES')
    bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
    # drop tiny disconnected bits
    seen = set(); comps = []
    for v in bm.verts:
        if v in seen: continue
        st = [v]; seen.add(v); comp = [v]
        while st:
            x = st.pop()
            for e in x.link_edges:
                y = e.other_vert(x)
                if y not in seen: seen.add(y); st.append(y); comp.append(y)
        comps.append(comp)
    comps.sort(key=len, reverse=True)
    for c in comps[1:]:
        if len(c) < 200: bmesh.ops.delete(bm, geom=c, context='VERTS')
    return o, bm

def boundary_loops(bm):
    be = [e for e in bm.edges if e.is_boundary]
    vs = {}
    for e in be:
        for v in e.verts: vs.setdefault(v, []).append(e)
    loops = []; seen = set()
    for e in be:
        if e in seen: continue
        loop = []; st = [e]; seen.add(e)
        while st:
            x = st.pop(); loop.append(x)
            for v in x.verts:
                for y in vs[v]:
                    if y not in seen: seen.add(y); st.append(y)
        loops.append(loop)
    return loops

def add_rim(bm, loop, h, t, roll=0.35):
    """extrude a boundary loop: a rounded lip continuing the cloth by h, then folding inward by t (toward the body)"""
    verts = list({v for e in loop for v in e.verts})
    info = {}
    for v in verts:
        inner = [e.other_vert(v) for e in v.link_edges if not e.is_boundary]
        c = Vector((0, 0, 0))
        for o in inner: c += (v.co - o.co).normalized()
        if c.length < 1e-6: c = Vector((0, 0, 0))
        else: c.normalize()
        info[v] = (c, v.normal.copy())
    r1 = bmesh.ops.extrude_edge_only(bm, edges=loop)
    nv1 = [g for g in r1["geom"] if isinstance(g, bmesh.types.BMVert)]
    ne1 = [g for g in r1["geom"] if isinstance(g, bmesh.types.BMEdge)]
    # map new -> old by position
    old_by_pos = {tuple(round(c, 6) for c in v.co): v for v in verts}
    m1 = {}
    for v in nv1:
        o = old_by_pos[tuple(round(c, 6) for c in v.co)]; m1[v] = o
        c, n = info[o]; v.co = o.co + c * h - n * (t * roll)
    r2 = bmesh.ops.extrude_edge_only(bm, edges=ne1)
    nv2 = [g for g in r2["geom"] if isinstance(g, bmesh.types.BMVert)]
    pos1 = {tuple(round(c, 6) for c in v.co): v for v in nv1}
    for v in nv2:
        o = m1[pos1[tuple(round(c, 6) for c in v.co)]]
        c, n = info[o]; v.co = o.co + c * (h * 0.45) - n * t
    return nv1 + nv2

def smooth(bm, verts, it, fac=0.5):
    for _ in range(it):
        bmesh.ops.smooth_vert(bm, verts=verts, factor=fac, use_axis_x=True, use_axis_y=True, use_axis_z=True)

def fix_wrap(us, period):
    """make a face's u values contiguous across the angular wrap"""
    us = list(us); ref = us[0]
    return [u - period * round((u - ref) / period) for u in us]

# ================================================================== SWEATER
sw, bm = make_garment("akari_knit", f_sw)
bisect(bm, F, n_col)
bisect(bm, (0, 0, HEM_Z), (0, 0, -1))
for s_ in "LR": bisect(bm, *sleeve_planes[s_])
bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
bm.normal_update()
dl = bm.verts.layers.deform.verify()
gi = {g.name: g.index for g in sw.vertex_groups}
arm_g = [gi[n] for n in gi if n.startswith(("upperarm", "lowerarm"))]
def armw(v): return sum(v[dl].get(g, 0.0) for g in arm_g)
orig = {v: v.co.copy() for v in bm.verts}
for v in bm.verts:
    z = v.co.z; aw = armw(v)
    off = 0.0055
    if aw < 0.5 and abs(v.co.x) < 0.22:
        drape = float(sstep(0.93, 1.06, z) * (1 - sstep(1.10, 1.24, z)))      # loose around the waist
        off += 0.013 * drape + 0.006 * float(1 - sstep(0.90, 0.99, z))        # hem stands off the jeans
        off += 0.004 * float(sstep(1.16, 1.24, z) * (1 - sstep(1.28, 1.34, z)))
    else:
        off += 0.0025                                                             # sleeves: a little air
    v.co += v.normal * off
inner = [v for v in bm.verts if not v.is_boundary]
smooth(bm, inner, 6, 0.5)
# keep cloth outside of the body after smoothing: never closer than 3 mm to the original skin position along the normal
bm.normal_update()
for v in bm.verts:
    dn = (v.co - orig[v]).dot(v.normal)
    if dn < 0.0035: v.co += v.normal * (0.0035 - dn)
bm.normal_update()
for loop in boundary_loops(bm):
    c = sum((v.co for e in loop for v in e.verts), Vector()) / (2 * len(loop))
    if c.z > 1.3 and abs(c.x) < 0.1: add_rim(bm, loop, 0.011, 0.0075, 0.2)      # collar band
    elif abs(c.x) > 0.25: add_rim(bm, loop, 0.007, 0.0075)                       # cuffs
    else: add_rim(bm, loop, 0.007, 0.012)                                         # hem
bm.normal_update()
# UVs in knit repeats
TILE = 0.07
uvl = bm.loops.layers.uv["atlas"]
NT, NS = 12, 4
sax = {s: (wrist[s] - shoulder[s]) / np.linalg.norm(wrist[s] - shoulder[s]) for s in "LR"}
for f in bm.faces:
    aw = sum(armw(v) for v in f.verts) / len(f.verts)
    cx = sum(v.co.x for v in f.verts) / len(f.verts)
    if aw > 0.5:
        s = "L" if cx > 0 else "R"; a = sax[s]
        e1 = np.cross(a, [0, 1, 0]); e1 /= np.linalg.norm(e1); e2 = np.cross(a, e1)
        us, vs = [], []
        for v in f.verts:
            p = np.array(v.co) - shoulder[s]; us.append(math.atan2(p @ e2, p @ e1) / (2 * math.pi) * NS + 0.37); vs.append(-(p @ a) / TILE)
        us = fix_wrap(us, NS)
    else:
        us = fix_wrap([math.atan2(v.co.x, -(v.co.y - 0.0)) / (2 * math.pi) * NT for v in f.verts], NT); vs = [v.co.z / TILE for v in f.verts]
    for l, u, v_ in zip(f.loops, us, vs): l[uvl].uv = (u, v_)
bm.to_mesh(sw.data); bm.free()

# ================================================================== JEANS
je, bm = make_garment("akari_jeans", f_je)
bisect(bm, (0, 0, WAIST_Z), (0, 0, 1))
bisect(bm, (0, 0, ANKLE_Z), (0, 0, -1))
bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
bm.normal_update()
orig = {v: v.co.copy() for v in bm.verts}
hipj = {s_: bh("upperleg01." + s_) for s_ in "LR"}; ankj = {s_: bh("foot." + s_) for s_ in "LR"}
for v in bm.verts:
    z = v.co.z
    v.co += v.normal * 0.0045
    # slim-straight cut: denim does not hug the calf/ankle -> push away from the leg axis below the knee
    s_ = "L" if v.co.x > 0 else "R"; t = min(max((hipj[s_][2] - z) / (hipj[s_][2] - ankj[s_][2]), 0), 1)
    ax = hipj[s_] + t * (ankj[s_] - hipj[s_])
    r = Vector((v.co.x - ax[0], v.co.y - ax[1], 0)); rl = r.length
    if rl > 1e-5:
        loose = 0.004 * float(sstep(0.80, 0.55, z)) + 0.011 * float(sstep(0.50, 0.12, z))
        calf_fill = 0.010 * float(sstep(0.50, 0.38, z) * sstep(0.12, 0.26, z)) * max(0.0, -r.y / rl)   # fill the hollow in front of the shin
        v.co += r / rl * (loose + calf_fill)
inner = [v for v in bm.verts if not v.is_boundary]
smooth(bm, inner, 4, 0.5)
crotch = [v for v in inner if 0.74 < v.co.z < 0.93 and abs(v.co.x) < 0.075]
smooth(bm, crotch, 16, 0.5)
bm.normal_update()
for v in bm.verts:
    dn = (v.co - orig[v]).dot(v.normal)
    if dn < 0.003: v.co += v.normal * (0.003 - dn)
bm.normal_update()
for loop in boundary_loops(bm):
    c = sum((v.co for e in loop for v in e.verts), Vector()) / (2 * len(loop))
    if c.z < 0.3: add_rim(bm, loop, 0.006, 0.006)
    else: add_rim(bm, loop, 0.004, 0.004)
bm.normal_update()
TILE_D = 0.075; NL = 6
uvl = bm.loops.layers.uv["atlas"]
hip = {s: bh("upperleg01." + s) for s in "LR"}; ank = {s: bh("foot." + s) for s in "LR"}
for f in bm.faces:
    cx = sum(v.co.x for v in f.verts) / len(f.verts); s = "L" if cx > 0 else "R"; sg = 1 if s == "L" else -1
    us, vs = [], []
    for v in f.verts:
        z = v.co.z; t = (hip[s][2] - z) / (hip[s][2] - ank[s][2])
        axx = hip[s][0] + max(t, 0) * (ank[s][0] - hip[s][0]); axy = hip[s][1] + max(t, 0) * (ank[s][1] - hip[s][1])
        th = math.atan2(-(v.co.y - axy), sg * (v.co.x - axx))        # 0 = outward, +-pi = inseam / centre seam
        us.append(th / (2 * math.pi) * NL + (0.5 if s == "R" else 0.0)); vs.append(z / TILE_D)
    us = fix_wrap(us, NL)
    for l, u, v_ in zip(f.loops, us, vs): l[uvl].uv = (u, v_)
bm.to_mesh(je.data); bm.free()

# ================================================================== remove hidden skin
deep_v = sweater_mask(0.022) | jeans_mask(0.022) | (sweater_mask(0.0) & jeans_mask(0.0)) | ((co[:, 2] < WAIST_Z) & (co[:, 2] > HEM_Z - 0.03) & ~is_armish)
dg_name = [g.name for g in body.vertex_groups if g.name.startswith("Delete.shoes")]
shoe_del = wsum(lambda n: n in dg_name) > 0.5 if dg_name else (w_foot > 0.9)
kill = deep_v | shoe_del
bm = bmesh.new(); bm.from_mesh(me); bm.faces.ensure_lookup_table()
bmesh.ops.delete(bm, geom=[f for f in bm.faces if all(kill[v.index] for v in f.verts)], context='FACES')
bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
bm.to_mesh(me); bm.free()
print("body faces left", len(me.polygons))

# ================================================================== materials (preview), shoes
TEX = os.environ.get("CHAR_TEX", "/tmp/char/tex")
def simple(name, col, rough=0.8):
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]; b.inputs["Base Color"].default_value = (*col, 1); b.inputs["Roughness"].default_value = rough
    return m
for o, m in ((sw, simple("knit", (0.82, 0.76, 0.62))), (je, simple("denim", (0.10, 0.20, 0.42)))):
    o.data.materials.clear(); o.data.materials.append(m)
    for p in o.data.polygons: p.material_index = 0; p.use_smooth = True
sh = bpy.data.objects["akari_mh_shoes"]; sh.name = "akari_shoes"
bm = bmesh.new(); bm.from_mesh(sh.data)
bisect(bm, (0, 0, ANKLE_Z + 0.022), (0, 0, 1))        # the asset includes a long sock: keep only a low sock under the hem
bmesh.ops.delete(bm, geom=[v for v in bm.verts if not v.link_faces], context='VERTS')
bm.to_mesh(sh.data); bm.free()
# smoother silhouettes: one Catmull-Clark level on the garments
for o in (sw, je):
    for m_ in list(o.modifiers):
        if m_.type != 'ARMATURE': o.modifiers.remove(m_)
    sub = o.modifiers.new("sub", 'SUBSURF'); sub.levels = 1; sub.boundary_smooth = 'PRESERVE_CORNERS'
    bpy.context.view_layer.objects.active = o
    while o.modifiers[0].name != "sub": bpy.ops.object.modifier_move_up(modifier="sub")
    bpy.ops.object.modifier_apply(modifier="sub")
for o in (sw, je, body):
    print(o.name, "faces", len(o.data.polygons), "tris", sum(len(p.vertices) - 2 for p in o.data.polygons))
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(WORK, "05_clothes.blend"))
