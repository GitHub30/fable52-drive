"""Extra helpers for build_wheel.py / build_steering.py (on top of carlib, Blender 4.2)."""
import math

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

import carlib as cl


def face_normal(P):
    """Newell normal of a polygon (K,3) (not normalised)"""
    Q = np.roll(P, -1, axis=0)
    return np.array([np.sum((P[:, 1] - Q[:, 1]) * (P[:, 2] + Q[:, 2])),
                     np.sum((P[:, 2] - Q[:, 2]) * (P[:, 0] + Q[:, 0])),
                     np.sum((P[:, 0] - Q[:, 0]) * (P[:, 1] + Q[:, 1]))])


def signed_volume(V, F):
    V = np.asarray(V, dtype=np.float64)
    vol = 0.0
    for f in F:
        p0 = V[f[0]]
        for k in range(1, len(f) - 1):
            vol += float(np.dot(p0, np.cross(V[f[k]], V[f[k + 1]])))
    return vol / 6.0


def outward(V, F):
    """make a CLOSED (V, F) face outward (positive signed volume)"""
    V = np.asarray(V, dtype=np.float64)
    return (V, F) if signed_volume(V, F) >= 0 else (V, cl.flip(F))


def orient_by(V, F, dirfn):
    """per face: flip so that normal . dirfn(centroid) >= 0"""
    V = np.asarray(V, dtype=np.float64)
    out = []
    for f in F:
        P = V[list(f)]
        n = face_normal(P)
        out.append(tuple(f) if float(np.dot(n, dirfn(P.mean(axis=0)))) >= 0 else tuple(reversed(f)))
    return V, out


def lathe_x(profile, n, flip=False, closed=False, phase=0.0):
    """revolve profile [(x, r), ...] about the X axis:  p = (x, r cos t, r sin t).
    vertex index = i*K + j  (i = angle step, j = profile point).
    Unflipped normal = LEFT of the travel direction in the (x right, r up) half plane,
    i.e. travelling toward +x gives radially-outward normals, travelling toward the axis
    (r decreasing) gives +x normals."""
    prof = np.asarray(profile, dtype=np.float64)
    K = len(prof)
    th = phase + np.arange(n) * 2 * math.pi / n
    V = np.zeros((n, K, 3))
    V[:, :, 0] = prof[None, :, 0]
    V[:, :, 1] = prof[None, :, 1] * np.cos(th)[:, None]
    V[:, :, 2] = prof[None, :, 1] * np.sin(th)[:, None]
    F = cl.grid_faces(n, K, closed_u=True, closed_v=closed, flip_=flip)
    return V.reshape(-1, 3), F


def lathe_z(profile, n, flip=False, closed=False, phase=0.0):
    """revolve profile [(r, z), ...] about the Z axis: p = (r cos t, r sin t, z).
    Unflipped normal: travelling toward +r gives +z normals... (verify with signed volume /
    `outward` for closed parts)."""
    prof = np.asarray(profile, dtype=np.float64)
    K = len(prof)
    th = phase + np.arange(n) * 2 * math.pi / n
    V = np.zeros((n, K, 3))
    V[:, :, 0] = prof[None, :, 0] * np.cos(th)[:, None]
    V[:, :, 1] = prof[None, :, 0] * np.sin(th)[:, None]
    V[:, :, 2] = prof[None, :, 1]
    F = cl.grid_faces(n, K, closed_u=True, closed_v=closed, flip_=flip)
    return V.reshape(-1, 3), F


def bvh_of(objs):
    V, T = cl._world_tris(objs)
    return BVHTree.FromPolygons([tuple(v) for v in V], [tuple(int(i) for i in t) for t in T], all_triangles=True)


def ray_car(bvh, origin, direction, dist=10.0):
    """ray cast in car space -> (hit point, normal) in car space or (None, None)"""
    o = Vector(cl.c2b(np.asarray(origin, dtype=np.float64)))
    d = Vector(cl.c2b(np.asarray(direction, dtype=np.float64)))
    hit = bvh.ray_cast(o, d, dist)
    if hit[0] is None:
        return None, None
    return cl.b2c(np.array(hit[0])), cl.b2c(np.array(hit[1]))


def backface_debug(objs):
    """replace all materials with a grey / RED-when-backfacing debug material (render check
    for the winding: the engine culls back faces)."""
    m = bpy.data.materials.new("_bf")
    m.use_nodes = True
    nt = m.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix = nt.nodes.new("ShaderNodeMixShader")
    geo = nt.nodes.new("ShaderNodeNewGeometry")
    dif = nt.nodes.new("ShaderNodeBsdfDiffuse")
    dif.inputs[0].default_value = (0.6, 0.6, 0.6, 1)
    em = nt.nodes.new("ShaderNodeEmission")
    em.inputs[0].default_value = (1, 0, 0, 1)
    em.inputs[1].default_value = 3.0
    nt.links.new(geo.outputs["Backfacing"], mix.inputs[0])
    nt.links.new(dif.outputs[0], mix.inputs[1])
    nt.links.new(em.outputs[0], mix.inputs[2])
    nt.links.new(mix.outputs[0], out.inputs[0])
    for o in objs:
        o.data.materials.clear()
        o.data.materials.append(m)
        for p in o.data.polygons:
            p.material_index = 0
