"""UMSH exporter (Blender-side module, Blender >= 4.1).

Shared by the CAR and CHAR pipelines.  See docs/CONTRACT.md for the format.

    import sys; sys.path.insert(0, "<repo>/tools/blender")
    import umsh_export as ux
    mat = ux.make_material("seat", kind="opaque", color=(0.1, 0.1, 0.1, 1), roughness=0.8,
                           texture="car_seat_fabric")
    ux.export_umsh("/path/car_body.umsh", objects, anchors={...}, extra={"dims": {...}})

Axis conversion
---------------
Blender is Z-up.  The contract is Y-up, +Z forward, +X = model's LEFT.  The default
`axis="-Y"` means "the model faces Blender -Y" (Blender's own front-view convention, with the
model's left at Blender +X) and maps  (bx, by, bz) -> (bx, bz, -by)  which is a pure rotation
(no winding flip).  `axis="+Y"` (model faces Blender +Y, left at Blender -X) maps
(bx, by, bz) -> (-bx, bz, by).  `axis="none"` writes coordinates unchanged.

Features: evaluated modifiers, triangulation, per-material submeshes with tight AABBs, split
(corner) normals, UV v-flip (v=0 = top of the image), vertex colours (active colour attribute,
written as linear byte multipliers), optional skinning (4 joints / u8 weights summing to 255),
vertex welding, double-sided emission for materials flagged `double_sided`, mirrored-object
winding fix.

Material sidecar data is taken from custom properties on the Blender material (set by
`make_material`): kind, color, roughness, metallic, emissive, texture, double_sided.
Materials without those properties fall back to the Principled BSDF inputs.
"""
import json
import os
import struct

import bpy
import numpy as np
from mathutils import Matrix

MAGIC = 0x48534D55
VERSION = 1

AXIS = {
    "-Y": np.array([[1, 0, 0], [0, 0, 1], [0, -1, 0]], dtype=np.float64),
    "+Y": np.array([[-1, 0, 0], [0, 0, 1], [0, 1, 0]], dtype=np.float64),
    "none": np.eye(3),
}

TEX_DIRS = []  # directories searched for <texture>.webp / .png when building preview materials


# --------------------------------------------------------------------------------------
# materials
# --------------------------------------------------------------------------------------
def make_material(name, kind="opaque", color=(0.8, 0.8, 0.8, 1.0), roughness=0.5, metallic=0.0,
                  emissive=(0.0, 0.0, 0.0), texture=None, double_sided=None):
    """Create (or fetch) a Blender material carrying the UMSH sidecar properties.
    `color` is linear RGBA.  Also builds a Principled BSDF so preview renders look right."""
    mat = bpy.data.materials.get(name)
    if mat is None:
        mat = bpy.data.materials.new(name)
    if len(color) == 3:
        color = (*color, 1.0)
    if double_sided is None:
        double_sided = kind == "glass"
    mat["kind"] = kind
    mat["color"] = [float(c) for c in color]
    mat["roughness"] = float(roughness)
    mat["metallic"] = float(metallic)
    mat["emissive"] = [float(c) for c in emissive]
    mat["texture"] = texture or ""
    mat["double_sided"] = bool(double_sided)
    mat.use_nodes = True
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    bsdf.inputs["Base Color"].default_value = color
    bsdf.inputs["Roughness"].default_value = roughness
    bsdf.inputs["Metallic"].default_value = metallic
    base_socket = None
    if texture:
        for d in TEX_DIRS:
            for ext in (".png", ".webp"):
                p = os.path.join(d, texture + ext)
                if os.path.exists(p):
                    try:
                        img = bpy.data.images.load(p, check_existing=True)
                        tex = nt.nodes.new("ShaderNodeTexImage")
                        tex.image = img
                        mul = nt.nodes.new("ShaderNodeMixRGB")
                        mul.blend_type = "MULTIPLY"
                        mul.inputs[0].default_value = 1.0
                        mul.inputs[2].default_value = color
                        nt.links.new(tex.outputs["Color"], mul.inputs[1])
                        base_socket = mul.outputs[0]
                    except Exception as e:  # preview only
                        print("texture preview load failed", p, e)
                    break
            if base_socket:
                break
    if base_socket is None:
        rgb = nt.nodes.new("ShaderNodeRGB")
        rgb.outputs[0].default_value = color
        base_socket = rgb.outputs[0]
    # multiply by vertex colour (AO) when present, like the engine does
    vc = nt.nodes.new("ShaderNodeVertexColor")
    vc.layer_name = "Col"
    mulv = nt.nodes.new("ShaderNodeMixRGB")
    mulv.blend_type = "MULTIPLY"
    mulv.inputs[0].default_value = 1.0
    nt.links.new(base_socket, mulv.inputs[1])
    nt.links.new(vc.outputs["Color"], mulv.inputs[2])
    nt.links.new(mulv.outputs[0], bsdf.inputs["Base Color"])
    if kind == "glass":
        bsdf.inputs["Alpha"].default_value = color[3]
        try:
            bsdf.inputs["Transmission Weight"].default_value = 0.0
        except KeyError:
            pass
        mat.blend_method = "BLEND"
        try:
            mat.surface_render_method = "BLENDED"
        except Exception:
            pass
    if kind == "paint":
        try:
            bsdf.inputs["Coat Weight"].default_value = 1.0
            bsdf.inputs["Coat Roughness"].default_value = 0.05
        except KeyError:
            pass
    if any(e > 0 for e in emissive):
        try:
            bsdf.inputs["Emission Color"].default_value = (*emissive, 1.0)
            bsdf.inputs["Emission Strength"].default_value = 1.0
        except KeyError:
            pass
    mat.diffuse_color = color
    mat.roughness = roughness
    mat.metallic = metallic
    return mat


def material_sidecar(mat):
    """Sidecar dict for a Blender material."""
    if mat is None:
        return {"name": "default", "kind": "opaque", "color": [0.8, 0.8, 0.8, 1.0], "texture": None,
                "roughness": 0.6, "metallic": 0.0, "emissive": [0, 0, 0]}
    if "kind" in mat:
        return {
            "name": mat.name,
            "kind": mat["kind"],
            "color": [round(float(c), 4) for c in mat["color"]],
            "texture": (mat["texture"] or None),
            "roughness": round(float(mat["roughness"]), 3),
            "metallic": round(float(mat["metallic"]), 3),
            "emissive": [round(float(c), 4) for c in mat["emissive"]],
        }
    d = {"name": mat.name, "kind": "opaque", "color": [0.8, 0.8, 0.8, 1.0], "texture": None,
         "roughness": 0.5, "metallic": 0.0, "emissive": [0, 0, 0]}
    if mat.use_nodes:
        for n in mat.node_tree.nodes:
            if n.type == "BSDF_PRINCIPLED":
                d["color"] = [round(float(c), 4) for c in n.inputs["Base Color"].default_value]
                d["roughness"] = round(float(n.inputs["Roughness"].default_value), 3)
                d["metallic"] = round(float(n.inputs["Metallic"].default_value), 3)
                break
    return d


# --------------------------------------------------------------------------------------
# geometry extraction
# --------------------------------------------------------------------------------------
def _mesh_arrays(obj, depsgraph, armature=None, joint_index=None):
    """Return per-corner arrays of the evaluated, triangulated mesh in WORLD (Blender) space:
    pos(N,3) nrm(N,3) uv(N,2) col(N,4 float) mat(Ntri) [joints(N,4) weights(N,4)]"""
    ev = obj.evaluated_get(depsgraph)
    me = ev.to_mesh(preserve_all_data_layers=True, depsgraph=depsgraph)
    try:
        me.calc_loop_triangles()
        nt = len(me.loop_triangles)
        if nt == 0:
            return None
        nv = len(me.vertices)
        nl = len(me.loops)
        co = np.empty(nv * 3, dtype=np.float32)
        me.vertices.foreach_get("co", co)
        co = co.reshape(nv, 3).astype(np.float64)
        tl = np.empty(nt * 3, dtype=np.int32)
        me.loop_triangles.foreach_get("loops", tl)
        tv = np.empty(nt * 3, dtype=np.int32)
        me.loop_triangles.foreach_get("vertices", tv)
        tm = np.empty(nt, dtype=np.int32)
        me.loop_triangles.foreach_get("material_index", tm)
        cn = np.empty(nl * 3, dtype=np.float32)
        me.corner_normals.foreach_get("vector", cn)
        cn = cn.reshape(nl, 3).astype(np.float64)

        M = np.array(obj.matrix_world, dtype=np.float64)
        R = M[:3, :3]
        pos = co[tv] @ R.T + M[:3, 3]
        NM = np.linalg.inv(R).T
        nrm = cn[tl] @ NM.T
        flip = np.linalg.det(R) < 0

        if me.uv_layers.active is not None:
            uv = np.empty(nl * 2, dtype=np.float32)
            me.uv_layers.active.data.foreach_get("uv", uv)
            uv = uv.reshape(nl, 2)[tl].astype(np.float64)
            uv[:, 1] = 1.0 - uv[:, 1]
        else:
            uv = np.zeros((nt * 3, 2))

        col = np.ones((nt * 3, 4))
        ca = me.color_attributes.active_color if len(me.color_attributes) else None
        if ca is None and len(me.color_attributes):
            ca = me.color_attributes[0]
        if ca is not None:
            n = len(ca.data)
            c = np.empty(n * 4, dtype=np.float32)
            ca.data.foreach_get("color", c)  # linear
            c = c.reshape(n, 4)
            col = (c[tl] if ca.domain == "CORNER" else c[tv]).astype(np.float64)

        # material slot -> material
        slot_mats = [s.material for s in ev.material_slots] or [None]
        tm = np.clip(tm, 0, len(slot_mats) - 1)

        res = {"pos": pos, "nrm": nrm, "uv": uv, "col": col, "tm": tm, "mats": slot_mats, "flip": flip}

        if armature is not None and joint_index is not None:
            J = np.zeros((nv, 4), dtype=np.int32)
            W = np.zeros((nv, 4), dtype=np.float64)
            gi = {g.index: joint_index.get(g.name, -1) for g in obj.vertex_groups}
            for v in me.vertices:
                ws = [(g.weight, gi.get(g.group, -1)) for g in v.groups]
                ws = sorted([w for w in ws if w[1] >= 0 and w[0] > 0], reverse=True)[:4]
                if not ws:
                    ws = [(1.0, 0)]
                s = sum(w[0] for w in ws)
                for k, (w, j) in enumerate(ws):
                    J[v.index, k] = j
                    W[v.index, k] = w / s
            res["joints"] = J[tv]
            res["weights"] = W[tv]
        return res
    finally:
        ev.to_mesh_clear()


def _quantize_weights(W):
    """float weights (N,4) summing to 1 -> u8 summing to exactly 255."""
    q = np.floor(W * 255.0 + 0.5).astype(np.int32)
    diff = 255 - q.sum(axis=1)
    q[np.arange(len(q)), np.argmax(q, axis=1)] += diff
    return np.clip(q, 0, 255).astype(np.uint8)


def armature_joints(armature, conv=None, bone_filter=None):
    """Joint list for the sidecar (parents precede children).  Matrices are column-major,
    in contract space.  Uses the armature REST pose for inverseBind and for `rest`."""
    conv = AXIS["-Y"] if conv is None else conv
    C = np.eye(4)
    C[:3, :3] = conv
    Ci = np.linalg.inv(C)
    AW = np.array(armature.matrix_world, dtype=np.float64)
    bones = [b for b in armature.data.bones if (bone_filter is None or bone_filter(b))]
    # armature.data.bones is already ordered parents-first
    index = {b.name: i for i, b in enumerate(bones)}
    joints = []
    for b in bones:
        world = C @ AW @ np.array(b.matrix_local, dtype=np.float64) @ Ci
        p = b.parent
        while p is not None and p.name not in index:
            p = p.parent
        if p is not None:
            pworld = C @ AW @ np.array(p.matrix_local, dtype=np.float64) @ Ci
            rest = np.linalg.inv(pworld) @ world
        else:
            rest = world
        joints.append({
            "name": b.name,
            "parent": index[p.name] if p is not None else -1,
            "rest": [round(float(x), 6) for x in rest.T.reshape(-1)],
            "inverseBind": [round(float(x), 6) for x in np.linalg.inv(world).T.reshape(-1)],
        })
    return joints, index


def export_umsh(path, objects, *, anchors=None, extra=None, axis="-Y", weld=True,
                armature=None, bone_filter=None, material_order=None, material_overrides=None,
                write_json=True, pos_quant=1e-5, verbose=True):
    """Export `objects` (mesh objects; modifiers are evaluated) into one UMSH + sidecar JSON.

    anchors:            {name: (x, y, z)} ALREADY in contract space (written verbatim).
    extra:              extra keys merged into the JSON root (e.g. {"dims": {...}}).
    armature:           armature object -> skinned export (vertex groups named like bones).
    material_order:     optional list of material names that should come first, in this order.
    material_overrides: {material_name: {sidecar fields}} patched onto the JSON entries.
    Returns a stats dict."""
    conv = AXIS[axis] if isinstance(axis, str) else np.asarray(axis, dtype=np.float64)
    dg = bpy.context.evaluated_depsgraph_get()
    joints_json, jindex = (None, None)
    if armature is not None:
        joints_json, jindex = armature_joints(armature, conv, bone_filter)

    mats = []  # Blender materials in output order
    mat_ids = {}

    def mid(m):
        key = m.name if m is not None else "\0default"
        if key not in mat_ids:
            mat_ids[key] = len(mats)
            mats.append(m)
        return mat_ids[key]

    if material_order:
        for n in material_order:
            m = bpy.data.materials.get(n)
            if m is not None:
                mid(m)

    P, N, U, C, T, J, W = [], [], [], [], [], [], []
    for obj in objects:
        if obj.type != "MESH":
            continue
        a = _mesh_arrays(obj, dg, armature, jindex)
        if a is None:
            continue
        pos, nrm, uv, col = a["pos"], a["nrm"], a["uv"], a["col"]
        tmat = np.array([mid(m) for m in a["mats"]], dtype=np.int32)[a["tm"]]
        nt = len(tmat)
        idx = np.arange(nt * 3).reshape(nt, 3)
        if a["flip"]:
            idx = idx[:, ::-1]
        ds = np.array([bool(m is not None and m.get("double_sided", False)) for m in mats])[tmat]
        blocks = [(idx, 1.0, tmat)]
        if ds.any():
            blocks.append((idx[ds][:, ::-1], -1.0, tmat[ds]))
        for ix, sgn, tmb in blocks:
            f = ix.reshape(-1)
            P.append(pos[f])
            N.append(nrm[f] * sgn)
            U.append(uv[f])
            C.append(col[f])
            T.append(tmb)
            if armature is not None:
                J.append(a["joints"][f])
                W.append(a["weights"][f])
    if not P:
        raise RuntimeError("export_umsh: nothing to export")
    P = np.concatenate(P) @ conv.T
    N = np.concatenate(N) @ conv.T
    ln = np.linalg.norm(N, axis=1, keepdims=True)
    N = N / np.where(ln < 1e-12, 1.0, ln)
    U = np.concatenate(U)
    C = np.clip(np.concatenate(C), 0.0, 1.0)
    T = np.concatenate(T)
    skinned = armature is not None
    if skinned:
        J = np.concatenate(J).astype(np.uint8)
        W = _quantize_weights(np.concatenate(W))

    # sort triangles by material
    order = np.argsort(T, kind="stable")
    T = T[order]
    corner = (order[:, None] * 3 + np.arange(3)[None, :]).reshape(-1)
    P, N, U, C = P[corner], N[corner], U[corner], C[corner]
    if skinned:
        J, W = J[corner], W[corner]

    vdt = np.dtype([("p", "<f4", 3), ("n", "<f4", 3), ("uv", "<f4", 2), ("c", "u1", 4)])
    V = np.zeros(len(P), dtype=vdt)
    V["p"], V["n"], V["uv"] = P, N, U
    V["c"] = np.floor(C * 255.0 + 0.5).astype(np.uint8)
    cmat = np.repeat(T, 3)

    if weld:
        kdt = [("p", "<i4", 3), ("n", "<i2", 3), ("uv", "<i4", 2), ("c", "u1", 4), ("m", "<i4")]
        if skinned:
            kdt += [("j", "u1", 4), ("w", "u1", 4)]
        K = np.zeros(len(P), dtype=np.dtype(kdt))
        K["p"] = np.round(P / pos_quant)
        K["n"] = np.round(N * 2000.0)
        K["uv"] = np.round(U * 8192.0)
        K["c"] = V["c"]
        K["m"] = cmat  # never weld across materials (keeps submesh vertex ranges simple)
        if skinned:
            K["j"], K["w"] = J, W
        Kv = np.ascontiguousarray(K).view(np.dtype((np.void, K.dtype.itemsize)))
        _, first, inv = np.unique(Kv, return_index=True, return_inverse=True)
        # keep first-occurrence order so vertices stay grouped by material
        rank = np.argsort(np.argsort(first))
        keep = np.sort(first)
        indices = rank[inv.reshape(-1)].astype(np.uint32)
        V = V[keep]
        if skinned:
            J, W = J[keep], W[keep]
    else:
        indices = np.arange(len(P), dtype=np.uint32)

    # drop degenerate triangles
    tri = indices.reshape(-1, 3)
    good = (tri[:, 0] != tri[:, 1]) & (tri[:, 1] != tri[:, 2]) & (tri[:, 0] != tri[:, 2])
    tri, T = tri[good], T[good]
    indices = tri.reshape(-1)

    subs = []
    for m in range(len(mats)):
        sel = np.nonzero(T == m)[0]
        if len(sel) == 0:
            continue
        start, count = int(sel[0]) * 3, int(len(sel)) * 3
        pp = V["p"][indices[start:start + count]]
        subs.append((start, count, m, pp.min(axis=0), pp.max(axis=0)))

    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "wb") as f:
        f.write(struct.pack("<6I", MAGIC, VERSION, 1 if skinned else 0, len(V), len(indices), len(subs)))
        for start, count, m, mn, mx in subs:
            f.write(struct.pack("<3I6f", start, count, m, *[float(x) for x in mn], *[float(x) for x in mx]))
        f.write(V.tobytes())
        if skinned:
            jw = np.concatenate([J, W], axis=1).astype(np.uint8)
            f.write(jw.tobytes())
        f.write(indices.astype("<u4").tobytes())

    side = {"materials": [material_sidecar(m) for m in mats]}
    if material_overrides:
        for m in side["materials"]:
            if m["name"] in material_overrides:
                m.update(material_overrides[m["name"]])
    if joints_json is not None:
        side["joints"] = joints_json
    side["anchors"] = {k: [round(float(c), 5) for c in v] for k, v in (anchors or {}).items()}
    if extra:
        side.update(extra)
    if write_json:
        with open(os.path.splitext(path)[0] + ".json", "w") as f:
            json.dump(side, f, indent=1, ensure_ascii=False)
    stats = {"path": path, "vertices": int(len(V)), "triangles": int(len(indices) // 3),
             "submeshes": len(subs), "materials": [m["name"] for m in side["materials"]],
             "min": V["p"].min(axis=0).tolist(), "max": V["p"].max(axis=0).tolist(),
             "bytes": os.path.getsize(path)}
    if verbose:
        print("UMSH", os.path.basename(path), "verts", stats["vertices"], "tris", stats["triangles"],
              "subs", stats["submeshes"], "bytes", stats["bytes"],
              "bbox", np.round(stats["min"], 3).tolist(), np.round(stats["max"], 3).tolist())
    return stats
