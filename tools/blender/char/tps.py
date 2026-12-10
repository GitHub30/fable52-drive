"""Tiny numpy thin-plate-spline (2D -> N-D) with smoothing; usable inside Blender's Python."""
import numpy as np

def _U(r2):
    with np.errstate(divide='ignore', invalid='ignore'):
        u = 0.5 * r2 * np.log(r2)
    u[~np.isfinite(u)] = 0.0
    return u

class TPS:
    def __init__(self, src, val, smooth=0.0):
        src = np.asarray(src, np.float64); val = np.asarray(val, np.float64)
        n = len(src)
        self.scale = max(np.ptp(src[:, 0]), np.ptp(src[:, 1]))
        self.off = src.mean(0)
        s = (src - self.off) / self.scale
        K = _U(((s[:, None, :] - s[None, :, :]) ** 2).sum(-1)) + smooth * np.eye(n)
        P = np.hstack([np.ones((n, 1)), s])
        A = np.zeros((n + 3, n + 3)); A[:n, :n] = K; A[:n, n:] = P; A[n:, :n] = P.T
        b = np.zeros((n + 3, val.shape[1])); b[:n] = val
        self.w = np.linalg.solve(A, b)
        self.s = s

    def __call__(self, pts):
        pts = (np.asarray(pts, np.float64) - self.off) / self.scale
        out = np.zeros((len(pts), self.w.shape[1]))
        n = len(self.s)
        for i in range(0, len(pts), 20000):
            p = pts[i:i + 20000]
            K = _U(((p[:, None, :] - self.s[None, :, :]) ** 2).sum(-1))
            out[i:i + 20000] = K @ self.w[:n] + np.hstack([np.ones((len(p), 1)), p]) @ self.w[n:]
        return out

def similarity(src, dst):
    """least-squares similarity (no reflection) mapping src->dst (2D). returns function."""
    src = np.asarray(src, np.float64); dst = np.asarray(dst, np.float64)
    ms, md = src.mean(0), dst.mean(0)
    a, b = src - ms, dst - md
    H = a.T @ b
    U, S, Vt = np.linalg.svd(H)
    d = np.sign(np.linalg.det(Vt.T @ U.T))
    D = np.diag([1, d])
    R = Vt.T @ D @ U.T
    sc = (S * np.diag(D)).sum() / (a ** 2).sum()
    return lambda p: (np.asarray(p, np.float64) - ms) @ R.T * sc + md
