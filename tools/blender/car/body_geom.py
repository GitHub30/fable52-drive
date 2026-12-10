"""Player-car body: surface evaluation + trim/label regions (pure numpy, shared by
build_body.py and build_interior.py so the cabin shell matches the outer body exactly).

The half body comes from body_surface.Surface (bicubic B-spline, all borders on x = 0).
Here every vertex additionally carries the EXPANDED spline parameters (SU, SV) plus the local
metric (metres per unit SU / SV) so trim regions are written in parameter space with widths in
metres.  Expanded parameter positions of the original control rings / rows (with the
multiplicities below; a doubled ring sits half-way between its two copies):

  rings (SU):  r0 0 | r1 1 | r2 2.5 (corner) | r3 4 | r4 5 (front axle) | r5 6.5 (cowl)
               r6 8.5 (header) | r7 10 (B-pillar) | r8 11 | r9 12 | r10 13.5 (rear corner)
               r11 15 | r12 16 (rear centre)
  rows (SV):   row0 0 | 1 | 2 | row3 3.5 (sill crease) | 4 5 | 5 6 | 6 7 | row7 8.5 (belt / shoulder)
               row8 10 (glass) | row9 11 (roof rail / A-pillar ridge) | 10 12 | 11 13 | row12 14 (top)

The full body is built by mirroring the half mesh BEFORE labelling, so asymmetric labels
(indicator_fl / indicator_fr ...) are possible.
"""
import numpy as np

import body_surface as bs
from body_surface import TMesh, inter, union, sub  # noqa: F401

RING_MULT = {2: 2, 5: 2, 6: 2, 10: 2}
ROW_MULT = {3: 2, 7: 2}
WHEEL_Z = 1.275
WHEEL_Y = 0.31
ARCH_R = 0.372


class PMesh(TMesh):
    """TMesh with expanded spline params (SU, SV) and their metrics (ku, kv: metres / unit)."""
    ATTRS = ("P", "N", "U", "V", "mu", "mv", "SU", "SV", "ku", "kv")

    def copy(self):
        m = PMesh.__new__(PMesh)
        for a in self.ATTRS:
            setattr(m, a, getattr(self, a).copy())
        m.T, m.label, m.names = self.T.copy(), self.label.copy(), list(self.names)
        return m

    def _lerp(self, i0, i1, t):
        o = PMesh.__new__(PMesh)
        for name in self.ATTRS:
            A = getattr(self, name)
            tt = t[:, None] if A.ndim == 2 else t
            setattr(o, name, A[i0] * (1 - tt) + A[i1] * tt)
        ln = np.linalg.norm(o.N, axis=1, keepdims=True)
        o.N = o.N / np.where(ln < 1e-9, 1.0, ln)
        return o

    def keep(self, sel):
        """drop the triangles where sel is False (vertices kept)"""
        self.T, self.label = self.T[sel], self.label[sel]


def _samples(n_ctrl, per_span):
    out = []
    for k in range(n_ctrl - 1):
        n = per_span(k) if callable(per_span) else per_span
        out += [k + i / n for i in range(n)]
    out.append(float(n_ctrl - 1))
    return np.array(out)


def half_mesh(per_u=9, per_v=8):
    s = bs.Surface(ring_mult=RING_MULT, row_mult=ROW_MULT)
    su = _samples(s.nu, per_u)
    sv = _samples(s.nv, per_v)
    P, Pu, Pv = s.eval(su, sv)
    N = np.cross(Pu, Pv)
    ln = np.linalg.norm(N, axis=2, keepdims=True)
    N = N / np.where(ln < 1e-9, 1.0, ln)
    nu, nv = len(su), len(sv)
    SU, SV = np.meshgrid(su, sv, indexing="ij")
    ku = np.maximum(np.linalg.norm(Pu, axis=2), 1e-3)
    kv = np.maximum(np.linalg.norm(Pv, axis=2), 1e-3)
    U = np.interp(su, np.arange(s.nu), s.ui)
    V = np.interp(sv, np.arange(s.nv), s.vi)
    UU, VV = np.meshgrid(U, V, indexing="ij")
    idx = np.arange(nu * nv).reshape(nu, nv)
    a, b, c, d = idx[:-1, :-1], idx[1:, :-1], idx[1:, 1:], idx[:-1, 1:]
    Pf = P.reshape(-1, 3)
    d1 = np.linalg.norm(Pf[a] - Pf[c], axis=-1)
    d2 = np.linalg.norm(Pf[b] - Pf[d], axis=-1)
    sh = d1 <= d2
    t1 = np.where(sh[..., None], np.stack([a, b, c], -1), np.stack([a, b, d], -1))
    t2 = np.where(sh[..., None], np.stack([a, c, d], -1), np.stack([b, c, d], -1))
    T = np.concatenate([t1.reshape(-1, 3), t2.reshape(-1, 3)])
    m = PMesh.__new__(PMesh)
    m.P, m.N = Pf, N.reshape(-1, 3)
    m.U, m.V = UU.reshape(-1), VV.reshape(-1)
    m.mu, m.mv = ku.reshape(-1), kv.reshape(-1)
    m.SU, m.SV, m.ku, m.kv = SU.reshape(-1), SV.reshape(-1), ku.reshape(-1), kv.reshape(-1)
    m.T = T.astype(np.int64)
    m.label = np.zeros(len(T), dtype=np.int32)
    m.names = ["paint"]
    m.drop_degenerate()
    # pin the seam exactly onto the centre plane
    m.P[np.abs(m.P[:, 0]) < 1e-6, 0] = 0.0
    return m


def mirrored(m):
    """full body: half + its x-mirror (winding flipped)."""
    o = m.copy()
    n = len(m.P)
    mir = np.array([-1.0, 1.0, 1.0])
    for a in PMesh.ATTRS:
        A = getattr(m, a)
        B = A * mir if a in ("P", "N") else A
        setattr(o, a, np.concatenate([A, B]))
    o.T = np.concatenate([m.T, m.T[:, ::-1] + n])
    o.label = np.concatenate([m.label, m.label])
    return o


# ------------------------------------------------------------------------------------------
# parameter-space half-planes (metric, negative inside)
# ------------------------------------------------------------------------------------------
def su_ge(m, s0):
    return (s0 - m.SU) * m.ku


def su_le(m, s0):
    return (m.SU - s0) * m.ku


def sv_ge(m, s0):
    return (s0 - m.SV) * m.kv


def sv_le(m, s0):
    return (m.SV - s0) * m.kv


def rect(m, su0, su1, sv0, sv1, r=0.0, grow=0.0):
    return inter(su_ge(m, su0), su_le(m, su1), sv_ge(m, sv0), sv_le(m, sv1), r=r) - grow


def side_dist(m, pts):
    """unsigned distance in the side view (z, y) to a polyline [(z, y), ...]"""
    return bs.poly_line(m, pts, axes=(2, 1))


def side_poly(m, pts):
    """signed distance (negative inside) to a closed polygon in side view (z, y)"""
    pts = np.asarray(pts, dtype=np.float64)
    a, b = m.P[:, 2], m.P[:, 1]
    d = bs.poly_line(m, list(map(tuple, np.vstack([pts, pts[:1]]))), axes=(2, 1))
    inside = np.zeros(len(a), dtype=bool)
    for (x0, y0), (x1, y1) in zip(pts, np.roll(pts, -1, axis=0)):
        c = ((y0 > b) != (y1 > b)) & (a < (x1 - x0) * (b - y0) / np.where(y1 == y0, 1e-12, y1 - y0) + x0)
        inside ^= c
    return np.where(inside, -d, d)


def arch(m, zc, r=ARCH_R, xmin=0.45):
    """wheel-arch region: side-view circle, only on the outer part of the body"""
    return np.maximum(np.hypot(m.P[:, 2] - zc, m.P[:, 1] - WHEEL_Y) - r, xmin - np.abs(m.P[:, 0]))


# ------------------------------------------------------------------------------------------
# design regions (all symmetric unless noted).  Returned as callables f(mesh) -> metric SDF.
# ------------------------------------------------------------------------------------------
def R_windscreen(m, grow=0.0):
    return rect(m, 6.62, 8.38, 11.25, 30.0, r=0.05, grow=grow)


def R_backlight(m, grow=0.0):
    return rect(m, 13.9, 30.0, 9.75, 12.25, r=0.05, grow=grow)


def R_side_glass(m, grow=0.0):
    """front door glass, rear door glass, rear quarter glass (side DLO split by pillars)"""
    fd = rect(m, 6.75, 9.82, 9.2, 10.85, r=0.03, grow=grow)
    # front door glass: trim the front corner along the A-pillar (diagonal in param space)
    fd = np.maximum(fd, ((7.25 - m.SU) * m.ku - (m.SV - 9.2) * m.kv * 0.55) - grow)
    rd = rect(m, 10.18, 11.55, 9.2, 10.85, r=0.03, grow=grow)
    qd = rect(m, 11.72, 13.05, 9.25, 10.6, r=0.04, grow=grow)
    qd = np.maximum(qd, ((m.SU - 12.3) * m.ku + (m.SV - 9.25) * m.kv * 0.9 - 0.06) - grow)
    return union(fd, rd, qd)


def R_dlo_trim(m):
    """black window surround (pillars, frames): grown glass + B/C pillar bands"""
    g = union(R_side_glass(m, grow=0.022), R_windscreen(m, grow=0.012), R_backlight(m, grow=0.016))
    bp = rect(m, 9.6, 10.4, 9.2, 10.85, r=0.01, grow=0.015)       # B-pillar applique
    cp = rect(m, 11.35, 11.92, 9.25, 10.85, r=0.01, grow=0.012)    # rear door frame / C-pillar
    return union(g, bp, cp)


def R_headlight(m, side):
    """side = +1 (left, +x) / -1 (right).  Swept lamp wrapping the front corner."""
    f = rect(m, 0.85, 3.9, 6.55, 9.2, r=0.035)
    # slanted lower edge (sweeps up toward the outside)
    f = np.maximum(f, (6.55 + 0.42 * (m.SU - 0.85) - m.SV) * m.kv)
    return np.maximum(f, -side * m.P[:, 0])


def R_indicator_front(m, side):
    f = rect(m, 3.15, 3.9, 8.0, 9.2, r=0.012)
    return np.maximum(f, -side * m.P[:, 0])


def R_taillight(m, side):
    f = rect(m, 12.95, 15.25, 7.35, 9.65, r=0.03)
    f = np.maximum(f, (m.SV - (9.65 - 0.55 * np.clip(m.SU - 14.2, 0, None))) * m.kv)
    return np.maximum(f, -side * m.P[:, 0])


def R_brake_in_tail(m, side):
    f = rect(m, 14.25, 15.25, 8.0, 9.3, r=0.02)
    return np.maximum(f, -side * m.P[:, 0])


def R_indicator_rear(m, side):
    f = rect(m, 13.0, 14.1, 7.4, 8.05, r=0.012)
    return np.maximum(f, -side * m.P[:, 0])


def R_reverse(m, side):
    f = rect(m, 14.35, 15.2, 7.45, 7.85, r=0.01)
    return np.maximum(f, -side * m.P[:, 0])


def R_hmsl(m):
    """high-mount stop lamp at the top of the tailgate (centre)"""
    return rect(m, 15.25, 30.0, 12.55, 12.95, r=0.01)


def R_grille(m):
    lower = rect(m, -1.0, 1.6, 3.9, 5.9, r=0.05)
    lower = np.maximum(lower, (m.SV - 5.9 + 0.5 * np.clip(m.SU - 0.9, 0, None)) * m.kv)
    upper = rect(m, -1.0, 0.9, 7.3, 8.05, r=0.015)
    return union(lower, upper)


def R_cladding(m):
    """black lower bumpers / side sills"""
    front = np.maximum(sv_le(m, 3.05), su_le(m, 4.3))
    rear = np.maximum(sv_le(m, 3.45), su_ge(m, 12.4))
    sill = np.maximum(sv_le(m, 3.1), np.maximum(su_ge(m, 4.0), su_le(m, 13.0)))
    return union(front, rear, sill)


def R_cowl(m):
    return rect(m, 6.05, 6.62, 10.6, 30.0)


def G_panel_gaps(m, w=0.0028):
    """thin panel gaps (unsigned-distance bands): doors (side view), hood, tailgate"""
    side = 0.6 - np.abs(m.P[:, 0])                              # only on the body side
    ys, yt = 0.215, 0.99
    fd = [(0.905, ys + 0.03), (0.92, 0.62), (0.935, yt)]           # front door leading edge
    bp = [(-0.355, ys + 0.01), (-0.36, yt)]                         # front / rear door split
    rd = [(-0.99, yt), (-0.985, 0.62)] + [(-1.275 + (ARCH_R + 0.045) * np.cos(a), WHEEL_Y + (ARCH_R + 0.045) * np.sin(a))
                                          for a in np.linspace(np.radians(35), np.radians(10), 4)]
    doors = np.minimum.reduce([side_dist(m, fd), side_dist(m, bp), side_dist(m, rd)])
    doors = np.maximum(doors - w, np.maximum(side, (m.SV - 9.0) * m.kv))
    doors = np.maximum(doors, (2.85 - m.SV) * m.kv)
    # door bottom edge along the sill (just above the cladding)
    bottom = np.maximum(np.abs((m.SV - 3.35) * m.kv) - w, np.maximum(su_ge(m, 6.62), su_le(m, 11.6)))
    # hood: iso-line SV = 9.35 forward of the cowl + the cowl line
    hood = np.maximum(np.abs((m.SV - 9.35) * m.kv) - w, su_le(m, 6.1))
    hood2 = np.maximum(np.abs((m.SU - 6.1) * m.ku) - w, sv_ge(m, 9.35))
    # tailgate: around backlight + down the D-pillar to the bumper
    tg_side = np.maximum(np.abs((m.SU - 13.35) * m.ku) - w, np.maximum(sv_ge(m, 3.6), sv_le(m, 12.75)))
    tg_top = np.maximum(np.abs((m.SV - 12.75) * m.kv) - w, su_ge(m, 13.35))
    tg_bot = np.maximum(np.abs((m.SV - 3.6) * m.kv) - w, su_ge(m, 13.35))
    # front bumper / fender split (vertical, ahead of the wheel arch)
    fb = np.maximum(np.abs((m.SU - 3.85) * m.ku) - w, np.maximum(sv_le(m, 7.25), sv_ge(m, 3.05)))
    rb = np.maximum(np.abs((m.SU - 12.6) * m.ku) - w, np.maximum(sv_le(m, 7.3), sv_ge(m, 3.45)))
    return union(doors, bottom, hood, hood2, tg_side, tg_top, tg_bot, fb, rb)


def label_body(m):
    """apply all design regions to the FULL mirrored body mesh (in order; later wins)."""
    m.paint(R_cladding, "trim_black")
    m.paint(G_panel_gaps, "gap", only=["paint"])
    m.paint(R_grille, "grille")
    m.paint(R_cowl, "trim_black")
    m.paint(R_dlo_trim, "trim_black")
    m.paint(R_windscreen, "glass")
    m.paint(R_backlight, "glass")
    m.paint(R_side_glass, "glass")
    m.paint(R_hmsl, "brakelight_hm")
    for s, tag in ((1, "l"), (-1, "r")):
        m.paint(lambda q, s=s: R_headlight(q, s), "headlight_" + tag)
        m.paint(lambda q, s=s: R_indicator_front(q, s), "indicator_f" + tag)
        m.paint(lambda q, s=s: R_taillight(q, s), "taillight_" + tag)
        m.paint(lambda q, s=s: R_brake_in_tail(q, s), "brakelight_" + tag)
        m.paint(lambda q, s=s: R_indicator_rear(q, s), "indicator_r" + tag)
        m.paint(lambda q, s=s: R_reverse(q, s), "reverse_" + tag)
    for zc in (WHEEL_Z, -WHEEL_Z):
        ins = m.cut(lambda q, zc=zc: arch(q, zc))
        m.keep(~ins)
    # black arch mouldings (thin band around the cut)
    m.paint(lambda q: np.minimum(arch(q, WHEEL_Z, ARCH_R + 0.03), arch(q, -WHEEL_Z, ARCH_R + 0.03)), "trim_black",
            only=["paint", "gap", "trim_black"])
    return m


def build(per_u=9, per_v=8):
    return label_body(mirrored(half_mesh(per_u, per_v)))


# ------------------------------------------------------------------------------------------
# direct surface evaluation (left half, x >= 0) at expanded params
# ------------------------------------------------------------------------------------------
_SURF = None


def surf_eval(su, sv):
    """points / unit normals of the left half surface at expanded params (arrays broadcast)."""
    global _SURF
    if _SURF is None:
        _SURF = bs.Surface(ring_mult=RING_MULT, row_mult=ROW_MULT)
    su, sv = np.broadcast_arrays(np.atleast_1d(np.asarray(su, dtype=np.float64)),
                                 np.atleast_1d(np.asarray(sv, dtype=np.float64)))
    P, N = [], []
    for a, b in zip(su.ravel(), sv.ravel()):
        p, pu, pv = _SURF.eval(np.array([a]), np.array([b]))
        n = np.cross(pu[0, 0], pv[0, 0])
        P.append(p[0, 0])
        N.append(n / (np.linalg.norm(n) + 1e-12))
    return np.array(P).reshape(su.shape + (3,)), np.array(N).reshape(su.shape + (3,))


ANCHORS_PLAN = None


def anchors_plan():
    import json
    import os
    global ANCHORS_PLAN
    if ANCHORS_PLAN is None:
        ANCHORS_PLAN = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "anchors_plan.json")))
    return ANCHORS_PLAN


def all_anchors():
    """every anchor of anchors_plan.json + the wheel centres, ready for the sidecar JSON"""
    A = anchors_plan()
    out = {
        "wheel_fl": [0.74, WHEEL_Y, WHEEL_Z], "wheel_fr": [-0.74, WHEEL_Y, WHEEL_Z],
        "wheel_rl": [0.74, WHEEL_Y, -WHEEL_Z], "wheel_rr": [-0.74, WHEEL_Y, -WHEEL_Z],
    }
    for k, v in A.items():
        if isinstance(v, list) and len(v) == 3 and all(isinstance(c, (int, float)) for c in v):
            out[k] = v
    return out
