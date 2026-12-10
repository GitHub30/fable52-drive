"""Parametric body surface of the player car (pure numpy — usable inside or outside Blender).

The half body (x >= 0, car space: +X left, +Y up, +Z forward) is ONE bicubic B-spline patch
whose four borders all lie on the centre plane x = 0:

  u (rings)  0 .. NR-1 : front centreline -> front quarter -> front corner -> ... side ...
                         -> rear corner -> rear quarter -> rear centreline
  v (rows)   0 .. 12   : bottom centre -> underside -> sill -> body side -> belt/shoulder (7)
                         -> glass -> roof rail / A-pillar ridge (9) -> roof -> top centre (12)

Rings / rows may have multiplicity 2 (tight bend) to sharpen the cowl, header etc.
Every sample carries (U, V) = fractional ORIGINAL ring / row index, plus the local metric
(metres per unit U / V) so trim regions can be described in parameter space with widths in
metres.  `TMesh.cut` splits triangles exactly along implicit curves f = 0, which is how
windows, lamps, wheel arches and panel gaps are trimmed out of the single smooth surface.
"""
import numpy as np

# ------------------------------------------------------------------------------------------
# control net:  RINGS[i][j] = (x, y, z)
# ------------------------------------------------------------------------------------------
WHEEL_Z = 1.275
WHEEL_R = 0.31
TRACK_HALF = 0.74


def _side_ring(z, yb, w, belt, glass, rail, r10, r11, top, zt=None, zoff=0.0):
    """generic body-side ring.  w = max half width, belt = (x, y), glass = (x, y), rail = (x, y),
    r10/r11 = roof points (x, y), top = y at centre.  zt = z of rows 8..12 (list of 5) or None."""
    zs = [z] * 13 if zt is None else [z] * 8 + list(zt)
    return [
        (0.0, yb, zs[0] + zoff), (0.42, yb, zs[1] + zoff * 0.5), (w - 0.072, yb + 0.012, zs[2]),
        (w - 0.018, yb + 0.10, zs[3]), (w - 0.006, 0.42, zs[4]), (w, 0.60, zs[5]), (w - 0.003, 0.79, zs[6]),
        (belt[0], belt[1], zs[7]), (glass[0], glass[1], zs[8]), (rail[0], rail[1], zs[9]),
        (r10[0], r10[1], zs[10]), (r11[0], r11[1], zs[11]), (0.0, top, zs[12]),
    ]


RINGS = [
    # 0 front centreline
    [(0, 0.200, 1.80), (0, 0.200, 1.93), (0, 0.215, 2.030), (0, 0.300, 2.068), (0, 0.410, 2.080),
     (0, 0.520, 2.080), (0, 0.620, 2.068), (0, 0.700, 2.035), (0, 0.748, 1.975), (0, 0.778, 1.905),
     (0, 0.802, 1.83), (0, 0.822, 1.75), (0, 0.838, 1.68)],
    # 1 front quarter
    [(0, 0.200, 1.68), (0.26, 0.200, 1.87), (0.43, 0.215, 2.000), (0.455, 0.300, 2.040), (0.465, 0.410, 2.052),
     (0.465, 0.520, 2.052), (0.455, 0.620, 2.040), (0.44, 0.705, 2.005), (0.41, 0.757, 1.945), (0.34, 0.792, 1.865),
     (0.235, 0.818, 1.77), (0.12, 0.838, 1.67), (0, 0.852, 1.59)],
    # 2 front corner
    [(0, 0.200, 1.56), (0.42, 0.200, 1.74), (0.690, 0.215, 1.865), (0.752, 0.300, 1.905), (0.775, 0.410, 1.912),
     (0.780, 0.520, 1.905), (0.775, 0.620, 1.890), (0.752, 0.715, 1.855), (0.680, 0.778, 1.800), (0.545, 0.818, 1.72),
     (0.37, 0.843, 1.62), (0.18, 0.862, 1.53), (0, 0.872, 1.47)],
    # 3 ahead of the front wheel
    [(0, 0.200, 1.42), (0.42, 0.200, 1.60), (0.745, 0.212, 1.70), (0.806, 0.300, 1.72), (0.822, 0.420, 1.72),
     (0.828, 0.540, 1.72), (0.823, 0.660, 1.71), (0.798, 0.768, 1.69), (0.715, 0.832, 1.63), (0.575, 0.868, 1.54),
     (0.39, 0.888, 1.44), (0.19, 0.902, 1.36), (0, 0.908, 1.30)],
    # 4 front axle
    [(0, 0.190, 1.20), (0.42, 0.190, 1.25), (0.765, 0.202, 1.275), (0.826, 0.290, 1.275), (0.840, 0.420, 1.275),
     (0.846, 0.560, 1.275), (0.843, 0.720, 1.275), (0.820, 0.868, 1.27), (0.745, 0.918, 1.25), (0.60, 0.938, 1.23),
     (0.40, 0.948, 1.215), (0.20, 0.955, 1.205), (0, 0.958, 1.20)],
    # 5 cowl (windscreen base)   [x2]
    [(0, 0.180, 0.95), (0.42, 0.180, 0.95), (0.776, 0.192, 0.95), (0.832, 0.280, 0.95), (0.845, 0.420, 0.95),
     (0.850, 0.580, 0.95), (0.848, 0.760, 0.95), (0.832, 0.928, 0.95), (0.795, 0.966, 0.94), (0.738, 0.986, 0.93),
     (0.50, 0.992, 1.035), (0.25, 0.997, 1.085), (0, 1.000, 1.10)],
    # 6 header (windscreen top)  [x2]
    [(0, 0.170, 0.30), (0.42, 0.170, 0.30), (0.780, 0.182, 0.30), (0.836, 0.270, 0.30), (0.848, 0.420, 0.30),
     (0.853, 0.600, 0.30), (0.851, 0.780, 0.30), (0.836, 0.955, 0.30), (0.762, 1.195, 0.27), (0.622, 1.392, 0.235),
     (0.44, 1.452, 0.30), (0.22, 1.474, 0.335), (0, 1.480, 0.345)],
    # 7 roof peak / B-pillar
    _side_ring(-0.36, 0.170, 0.853, (0.836, 0.978), (0.757, 1.225), (0.622, 1.428), (0.44, 1.488), (0.22, 1.505), 1.510),
    # 8 rear door / ahead of rear axle
    _side_ring(-1.00, 0.195, 0.850, (0.830, 1.003), (0.746, 1.235), (0.606, 1.412), (0.43, 1.470), (0.21, 1.488), 1.493),
    # 9 behind the rear axle
    [(0, 0.240, -1.40), (0.42, 0.240, -1.46), (0.752, 0.252, -1.51), (0.806, 0.330, -1.53), (0.822, 0.440, -1.54),
     (0.828, 0.600, -1.54), (0.823, 0.800, -1.535), (0.800, 1.018, -1.52), (0.720, 1.225, -1.48), (0.590, 1.385, -1.40),
     (0.41, 1.445, -1.33), (0.20, 1.462, -1.285), (0, 1.467, -1.27)],
    # 10 rear corner
    [(0, 0.260, -1.56), (0.42, 0.260, -1.67), (0.690, 0.272, -1.765), (0.748, 0.340, -1.805), (0.772, 0.450, -1.820),
     (0.778, 0.600, -1.820), (0.772, 0.800, -1.805), (0.748, 1.022, -1.775), (0.675, 1.215, -1.705), (0.560, 1.372, -1.60),
     (0.39, 1.432, -1.52), (0.19, 1.449, -1.46), (0, 1.454, -1.43)],
    # 11 rear quarter
    [(0, 0.270, -1.68), (0.26, 0.270, -1.79), (0.43, 0.282, -1.868), (0.455, 0.345, -1.902), (0.465, 0.450, -1.912),
     (0.465, 0.600, -1.912), (0.458, 0.800, -1.897), (0.44, 1.022, -1.852), (0.41, 1.205, -1.770), (0.345, 1.362, -1.655),
     (0.24, 1.426, -1.585), (0.12, 1.442, -1.535), (0, 1.447, -1.51)],
    # 12 rear centreline
    [(0, 0.280, -1.78), (0, 0.280, -1.86), (0, 0.292, -1.905), (0, 0.350, -1.922), (0, 0.450, -1.930),
     (0, 0.600, -1.930), (0, 0.800, -1.915), (0, 1.022, -1.868), (0, 1.205, -1.785), (0, 1.362, -1.675),
     (0, 1.428, -1.625), (0, 1.443, -1.57), (0, 1.448, -1.53)],
]
RING_MULT = {5: 2, 6: 2}
ROW_MULT = {}
NR = len(RINGS)
NROW = 13


def _expand(idx_count, mult):
    out = []
    for i in range(idx_count):
        out += [i] * mult.get(i, 1)
    return out


def _basis(t):
    t2, t3 = t * t, t * t * t
    b = np.stack([(1 - t) ** 3 / 6.0, (3 * t3 - 6 * t2 + 4) / 6.0, (-3 * t3 + 3 * t2 + 3 * t + 1) / 6.0, t3 / 6.0], axis=-1)
    d = np.stack([-(1 - t) ** 2 / 2.0, (9 * t2 - 12 * t) / 6.0, (-9 * t2 + 6 * t + 3) / 6.0, t2 / 2.0], axis=-1)
    return b, d


def _samples(n_ctrl, per_span):
    """sample params s in [0, n_ctrl-1]; per_span = int or callable(span_index) -> int"""
    out = []
    for k in range(n_ctrl - 1):
        n = per_span(k) if callable(per_span) else per_span
        out += [k + i / n for i in range(n)]
    out.append(float(n_ctrl - 1))
    return np.array(out)


class Surface:
    def __init__(self, rings=None, ring_mult=None, row_mult=None):
        R = np.array(RINGS if rings is None else rings, dtype=np.float64)   # (NR, NROW, 3)
        self.ui = _expand(R.shape[0], RING_MULT if ring_mult is None else ring_mult)
        self.vi = _expand(R.shape[1], ROW_MULT if row_mult is None else row_mult)
        E = R[self.ui][:, self.vi]
        mir = np.array([-1.0, 1.0, 1.0])
        # ghost rows/rings = mirror images across x = 0
        E = np.concatenate([E[:, 1:2] * mir, E, E[:, -2:-1] * mir], axis=1)
        E = np.concatenate([E[1:2] * mir, E, E[-2:-1] * mir], axis=0)
        self.E = E
        self.nu, self.nv = len(self.ui), len(self.vi)

    def eval(self, su, sv):
        """su, sv: 1D arrays of expanded params.  Returns P, dPu, dPv with shape (len(su), len(sv), 3)."""
        E = self.E
        ku = np.clip(np.floor(su).astype(int), 0, self.nu - 2)
        kv = np.clip(np.floor(sv).astype(int), 0, self.nv - 2)
        bu, du = _basis(su - ku)
        bv, dv = _basis(sv - kv)
        iu = ku[:, None] + np.arange(4)[None, :]       # indices into E (already +1 ghost offset)
        iv = kv[:, None] + np.arange(4)[None, :]
        G = E[iu][:, :, iv]                            # (nu_s, 4, nv_s, 4, 3)
        P = np.einsum("ia,jb,iajbc->ijc", bu, bv, G)
        Pu = np.einsum("ia,jb,iajbc->ijc", du, bv, G)
        Pv = np.einsum("ia,jb,iajbc->ijc", bu, dv, G)
        return P, Pu, Pv

    def mesh(self, per_u=8, per_v=8, post=None):
        su = _samples(self.nu, per_u)
        sv = _samples(self.nv, per_v)
        P, Pu, Pv = self.eval(su, sv)
        U = np.interp(su, np.arange(self.nu), self.ui)
        V = np.interp(sv, np.arange(self.nv), self.vi)
        dU = np.gradient(U, su)
        dV = np.gradient(V, sv)
        if post is not None:
            P = post(P)
        N = np.cross(Pu, Pv)        # outward for this parametrisation
        ln = np.linalg.norm(N, axis=2, keepdims=True)
        N = N / np.where(ln < 1e-9, 1.0, ln)
        mu = np.linalg.norm(Pu, axis=2) / np.maximum(dU, 0.15)[:, None]
        mv = np.linalg.norm(Pv, axis=2) / np.maximum(dV, 0.15)[None, :]
        nu, nv = len(su), len(sv)
        UU, VV = np.meshgrid(U, V, indexing="ij")
        idx = np.arange(nu * nv).reshape(nu, nv)
        a, b, c, d = idx[:-1, :-1], idx[1:, :-1], idx[1:, 1:], idx[:-1, 1:]
        # quad (a, b, c, d): outward orientation;  split along the shorter diagonal
        Pf = P.reshape(-1, 3)
        d1 = np.linalg.norm(Pf[a] - Pf[c], axis=-1)
        d2 = np.linalg.norm(Pf[b] - Pf[d], axis=-1)
        s = (d1 <= d2)
        t1 = np.where(s[..., None], np.stack([a, b, c], -1), np.stack([a, b, d], -1))
        t2 = np.where(s[..., None], np.stack([a, c, d], -1), np.stack([b, c, d], -1))
        T = np.concatenate([t1.reshape(-1, 3), t2.reshape(-1, 3)])
        m = TMesh(Pf, N.reshape(-1, 3), UU.reshape(-1), VV.reshape(-1), mu.reshape(-1), mv.reshape(-1), T)
        m.drop_degenerate()
        return m


# ------------------------------------------------------------------------------------------
# triangle mesh with attributes + exact implicit cuts
# ------------------------------------------------------------------------------------------
class TMesh:
    ATTRS = ("P", "N", "U", "V", "mu", "mv")

    def __init__(self, P, N, U, V, mu, mv, T, label=None):
        self.P, self.N, self.U, self.V, self.mu, self.mv = P, N, U, V, mu, mv
        self.T = np.asarray(T, dtype=np.int64)
        self.label = np.zeros(len(self.T), dtype=np.int32) if label is None else label
        self.names = ["paint"]

    # -- labels -------------------------------------------------------------------------
    def lid(self, name):
        if name not in self.names:
            self.names.append(name)
        return self.names.index(name)

    def is_label(self, *names):
        ids = [self.names.index(n) for n in names if n in self.names]
        return np.isin(self.label, ids)

    def copy(self):
        m = TMesh(self.P.copy(), self.N.copy(), self.U.copy(), self.V.copy(), self.mu.copy(), self.mv.copy(),
                  self.T.copy(), self.label.copy())
        m.names = list(self.names)
        return m

    def drop_degenerate(self, eps=1e-10):
        a, b, c = self.P[self.T[:, 0]], self.P[self.T[:, 1]], self.P[self.T[:, 2]]
        ar = np.linalg.norm(np.cross(b - a, c - a), axis=1)
        keep = ar > eps
        self.T, self.label = self.T[keep], self.label[keep]

    def tri_centroid(self, attr):
        A = getattr(self, attr)
        return (A[self.T[:, 0]] + A[self.T[:, 1]] + A[self.T[:, 2]]) / 3.0

    # -- implicit cut -------------------------------------------------------------------
    def cut(self, f, mask=None, refine=2):
        """Split triangles along f = 0 (f: callable(mesh) -> per-vertex array, or an array).
        Returns boolean per-triangle array `inside` (f < 0) for the NEW triangle list.
        mask: only triangles with mask=True are split (others are classified by centroid)."""
        fn = f if callable(f) else None
        fv = np.array(fn(self) if fn else f, dtype=np.float64)
        fv = np.where(np.abs(fv) < 1e-7, -1e-7, fv)
        T = self.T
        s = fv[T] > 0
        cnt = s.sum(axis=1)
        mixed = (cnt == 1) | (cnt == 2)
        if mask is not None:
            mixed &= mask
        mi = np.nonzero(mixed)[0]
        inside_old = fv[T].mean(axis=1) < 0
        if len(mi) == 0:
            return inside_old
        Tm = T[mi]
        sm = s[mi]
        cm = cnt[mi]
        # lone vertex = the one whose sign differs from the other two
        lone_sign = cm == 1                       # lone vertex is positive
        lone = np.where(lone_sign[:, None], sm, ~sm)
        k = np.argmax(lone, axis=1)
        r = np.arange(len(mi))
        a, b, c = Tm[r, k], Tm[r, (k + 1) % 3], Tm[r, (k + 2) % 3]
        # new vertices on edges a-b and a-c
        e = np.concatenate([np.stack([a, b], 1), np.stack([a, c], 1)])
        es = np.sort(e, axis=1)
        nv0 = len(self.P)
        key = es[:, 0] * (nv0 + 1) + es[:, 1]
        uk, inv = np.unique(key, return_inverse=True)
        i0, i1 = uk // (nv0 + 1), uk % (nv0 + 1)
        f0, f1 = fv[i0], fv[i1]
        t = f0 / (f0 - f1)
        if fn is not None and refine:
            # secant refinement on the straight edge
            lo, hi = np.zeros_like(t), np.ones_like(t)
            flo, fhi = f0.copy(), f1.copy()
            for _ in range(refine):
                tmp = self._lerp(i0, i1, t)
                ft = fn(tmp)
                same = (ft > 0) == (flo > 0)
                lo, flo = np.where(same, t, lo), np.where(same, ft, flo)
                hi, fhi = np.where(same, hi, t), np.where(same, fhi, ft)
                den = flo - fhi
                t = np.where(np.abs(den) > 1e-12, lo + (hi - lo) * flo / np.where(np.abs(den) > 1e-12, den, 1.0), 0.5 * (lo + hi))
            t = np.clip(t, 1e-4, 1 - 1e-4)
        new = self._lerp(i0, i1, t)
        for name in self.ATTRS:
            setattr(self, name, np.concatenate([getattr(self, name), getattr(new, name)]))
        nm = len(mi)
        ab = nv0 + inv[:nm]
        ac = nv0 + inv[nm:]
        t_a = np.stack([a, ab, ac], 1)
        t_b = np.stack([ab, b, c], 1)
        t_c = np.stack([ab, c, ac], 1)
        keep = ~mixed
        lab_m = self.label[mi]
        a_inside = ~lone_sign        # lone positive -> lone triangle is outside
        self.T = np.concatenate([T[keep], t_a, t_b, t_c])
        self.label = np.concatenate([self.label[keep], lab_m, lab_m, lab_m])
        inside = np.concatenate([inside_old[keep], a_inside, ~a_inside, ~a_inside])
        return inside

    def _lerp(self, i0, i1, t):
        o = TMesh.__new__(TMesh)
        for name in self.ATTRS:
            A = getattr(self, name)
            tt = t[:, None] if A.ndim == 2 else t
            setattr(o, name, A[i0] * (1 - tt) + A[i1] * tt)
        ln = np.linalg.norm(o.N, axis=1, keepdims=True)
        o.N = o.N / np.where(ln < 1e-9, 1.0, ln)
        return o

    def paint(self, f, name, only=None, mask_fn=None):
        """cut along f = 0 and relabel the inside as `name`.
        only: list of label names that may be relabelled (default: any)."""
        tri_mask = None
        if only is not None:
            tri_mask = self.is_label(*only)
        inside = self.cut(f, mask=tri_mask)
        sel = inside
        if only is not None:
            sel = sel & self.is_label(*only)
        self.label[sel] = self.lid(name)
        return sel

    def displace(self, amount):
        """move vertices along -normal by `amount` (array per vertex; positive = inward)."""
        self.P = self.P - self.N * np.asarray(amount)[:, None]

    def compact(self, tri_sel=None):
        """return (P, T, label, vertex_index_map) for the selected triangles with unused verts dropped"""
        T = self.T if tri_sel is None else self.T[tri_sel]
        lab = self.label if tri_sel is None else self.label[tri_sel]
        used = np.unique(T)
        remap = -np.ones(len(self.P), dtype=np.int64)
        remap[used] = np.arange(len(used))
        return used, remap[T], lab

    def boundary_edges(self, tri_sel):
        """directed edges (i, j) of the selected triangles whose twin edge is not in the selection
        (CCW w.r.t. the selected region, seen from outside)."""
        T = self.T[tri_sel]
        e = np.concatenate([T[:, [0, 1]], T[:, [1, 2]], T[:, [2, 0]]])
        n = len(self.P) + 1
        key = e[:, 0] * n + e[:, 1]
        rkey = e[:, 1] * n + e[:, 0]
        return e[~np.isin(key, rkey)]


# ------------------------------------------------------------------------------------------
# signed-distance helpers (negative inside); every argument is "distance in metres"
# ------------------------------------------------------------------------------------------
def inter(*a, r=0.0):
    """intersection of half-spaces / regions with corner radius r"""
    A = np.stack(a)
    if r <= 0:
        return A.max(axis=0)
    return np.minimum(A.max(axis=0), -r) + np.linalg.norm(np.maximum(A + r, 0.0), axis=0)


def union(*a):
    return np.stack(a).min(axis=0)


def sub(a, b):
    return np.maximum(a, -b)


def vge(m, v0):
    """half-space V >= v0 (metres)"""
    return (v0 - m.V) * m.mv


def vle(m, v0):
    return (m.V - v0) * m.mv


def uge(m, u0):
    return (u0 - m.U) * m.mu


def ule(m, u0):
    return (m.U - u0) * m.mu


def circ(m, cz, cy, r):
    return np.hypot(m.P[:, 2] - cz, m.P[:, 1] - cy) - r


def poly_line(m, pts, axes=(2, 1)):
    """signed distance-ish to the left side of an (open) polyline in a projection plane:
    returns unsigned distance to the polyline"""
    a = m.P[:, axes[0]]
    b = m.P[:, axes[1]]
    d = np.full(len(a), 1e9)
    for (x0, y0), (x1, y1) in zip(pts[:-1], pts[1:]):
        dx, dy = x1 - x0, y1 - y0
        L2 = dx * dx + dy * dy
        t = np.clip(((a - x0) * dx + (b - y0) * dy) / L2, 0, 1)
        d = np.minimum(d, np.hypot(a - (x0 + t * dx), b - (y0 + t * dy)))
    return d
