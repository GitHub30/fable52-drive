#!/usr/bin/env python3
"""Post-process raw generated textures ($ART_RAW, default /tmp/art/raw) into seamless 1024x1024 WebP
textures in web/assets/tex/.  Facades get an alpha channel: 255 = wall, GLASS_ALPHA = window glass.

Usage: python3 tools/art/textures.py [name ...]      (previews are written to /tmp/art/prev/)
"""
import os, sys
import numpy as np
from PIL import Image, ImageFilter

RAW = os.environ.get("ART_RAW", "/tmp/art/raw")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, "web", "assets", "tex")
PREV = "/tmp/art/prev"
SIZE = 1024
GLASS_ALPHA = 32


def lum(a):
    return a[..., 0] * 0.299 + a[..., 1] * 0.587 + a[..., 2] * 0.114


def lowpass(a, sigma, wrap=True):
    """Gaussian blur through the FFT (periodic).  wrap=False mirrors the image first."""
    if not wrap:
        m = np.concatenate([a, a[:, ::-1]], 1)
        m = np.concatenate([m, m[::-1]], 0)
        return lowpass(m, sigma)[: a.shape[0], : a.shape[1]]
    h, w = a.shape[:2]
    fy = np.fft.fftfreq(h)[:, None]
    fx = np.fft.rfftfreq(w)[None, :]
    g = np.exp(-2 * (np.pi * sigma) ** 2 * (fx ** 2 + fy ** 2))
    if a.ndim == 2:
        return np.fft.irfft2(np.fft.rfft2(a) * g, s=(h, w))
    return np.stack([lowpass(a[..., c], sigma) for c in range(a.shape[2])], -1)


def flatten(a, sigma, wrap=True, amount=1.0):
    """High-pass flatten: remove large-scale brightness / colour drift, keep the mean."""
    low = lowpass(a, sigma, wrap)
    return a - amount * (low - low.mean((0, 1), keepdims=True))


def seamless_stochastic(a, band=0.3, axes=(0, 1)):
    """Cross-fade with a half-shifted copy (variance preserving) - for textures without structure."""
    h, w = a.shape[:2]
    shift = [h // 2 if 0 in axes else 0, w // 2 if 1 in axes else 0]
    b = np.roll(a, shift, (0, 1))
    d = np.full((h, w), 1e9)
    if 0 in axes:
        y = np.minimum(np.arange(h), h - 1 - np.arange(h))[:, None] / (h * band)
        d = np.minimum(d, y)
    if 1 in axes:
        x = np.minimum(np.arange(w), w - 1 - np.arange(w))[None, :] / (w * band)
        d = np.minimum(d, x)
    t = np.clip(d, 0, 1)
    wgt = (t * t * (3 - 2 * t))[..., None]
    mean = a.mean((0, 1), keepdims=True)
    mix = (a - mean) * wgt + (b - mean) * (1 - wgt)
    return mix / np.sqrt(wgt ** 2 + (1 - wgt) ** 2) + mean


def find_period(a, axis, lo, hi):
    """Smallest shift in [lo,hi] along axis under which the image maps onto itself."""
    g = lum(a)
    g = g - lowpass(g, 12, wrap=False)
    if axis == 0:
        g = g.T
    n = g.shape[1]
    scores = {}
    for p in range(lo, min(hi, n - 32) + 1):
        scores[p] = np.abs(g[:, : n - p] - g[:, p:]).mean()
    best = min(scores.values())
    cand = [p for p in sorted(scores) if scores[p] <= best * 1.08]
    p = cand[0]
    # refine to the local minimum around the first good candidate
    while p + 1 in scores and scores[p + 1] < scores[p]:
        p += 1
    return p, scores[p], best


def periodic_axis(a, axis, f, k, band=10):
    """Crop k periods of length f along `axis` and cross-fade the first `band` px with the true
    continuation (taken one period earlier), giving an exactly periodic strip."""
    if axis == 0:
        return periodic_axis(a.swapaxes(0, 1), 1, f, k, band).swapaxes(0, 1)
    n = a.shape[1]
    P = int(round(k * f))
    if P > n:                      # not enough pixels: assume the full width is k periods
        P, f = n, n / k
    back = P - int(round(f))       # start of the last period
    out = a[:, :P].copy()
    band = min(band, n - back)
    t = (np.arange(band) / band)[None, :, None]
    out[:, :band] = a[:, back: back + band] * (1 - t) + a[:, :band] * t
    return out


def resize(a, size=SIZE):
    im = Image.fromarray(np.clip(a + 0.5, 0, 255).astype(np.uint8))
    return np.asarray(im.resize((size, size), Image.LANCZOS)).astype(np.float64)


# ---------------- glass masks (True = glass) ----------------
def _run(profile, frac=0.5):
    """Circular (periodic) run around the profile maximum where profile >= frac * max -> (start, length)."""
    n = len(profile); i = int(profile.argmax()); thr = profile.max() * frac
    lo = hi = i
    while hi - lo < n - 1 and profile[(lo - 1) % n] >= thr:
        lo -= 1
    while hi - lo < n - 1 and profile[(hi + 1) % n] >= thr:
        hi += 1
    return lo % n, hi - lo + 1


def glass_mask(name, a):
    """Colour/darkness segmentation, folded over the 4x4 identical units, then fitted to one
    rectangle per unit (windows are rectangles; this ignores reflections, AC units, shadows)."""
    L = lum(a)
    r, b = a[..., 0], a[..., 2]
    if name == "map_facade_glass":
        m = (b - r > 14) & (L < 200)
    elif name == "map_facade_brick":
        m = (r - b < 22) & (L < 105)
    elif name == "map_facade_apartment":
        m = L < 85
    else:
        m = L < 130
    c = SIZE // 4
    prob = m.reshape(4, c, 4, c).mean((0, 2))            # c x c probability for one unit
    # the unit may be phase-shifted (e.g. mullion on the cell edge), so everything below is periodic
    big = Image.fromarray((np.tile(prob > 0.5, (3, 3)) * 255).astype(np.uint8))
    big = big.filter(ImageFilter.MaxFilter(15)).filter(ImageFilter.MinFilter(15))  # bridge sash bars
    big = big.filter(ImageFilter.MinFilter(9)).filter(ImageFilter.MaxFilter(9))   # drop thin joints
    cell = (np.asarray(big)[c: 2 * c, c: 2 * c] > 127).astype(np.float64)
    y0, h = _run(cell.sum(1))
    inrow = (np.arange(c) - y0) % c < h
    x0, w = _run(cell[inrow].sum(0))
    rows = (np.arange(SIZE) - (y0 + 1)) % c < (h - 2)
    cols = (np.arange(SIZE) - (x0 + 1)) % c < (w - 2)
    m = np.outer(rows, cols).astype(np.float64)
    soft = Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(0.8))
    return np.asarray(soft).astype(np.float64) / 255.0


# name -> recipe
STOCH = {"map_asphalt": 40, "map_grass": 36, "map_water": 70}          # flatten sigma (px @1024)
STRUCT = {  # (fx range, kx, fy range, ky, flatten sigma)   k=None -> as many periods as fit
    "map_sidewalk": ((60, 520), None, (60, 520), None, 90),
    "map_concrete": ((490, 534), 2, (490, 534), 2, 120),
    "map_facade_glass": ((240, 272), 4, (240, 272), 4, 160),
    "map_facade_office": ((240, 272), 4, (240, 272), 4, 160),
    "map_facade_retail": ((240, 272), 4, (240, 272), 4, 160),
    "map_facade_brick": ((240, 272), 4, (240, 272), 4, 160),
    "map_facade_apartment": ((240, 272), 4, (240, 272), 4, 160),
}


def process(name):
    a = np.asarray(Image.open(os.path.join(RAW, name + ".png")).convert("RGB")).astype(np.float64)
    if name in STOCH:
        a = flatten(a, STOCH[name], wrap=False)
        a = seamless_stochastic(a)
        a = flatten(resize(a), STOCH[name])
    elif name == "map_roof":
        # horizontal membrane seams: periodic vertically, stochastic horizontally
        a = flatten(a, 100, wrap=False)
        fy, s, b = find_period(a, 0, 40, 140)
        k = (a.shape[0] - 12) // fy
        print(f"  roof fy={fy} k={k} score={s:.2f}/{b:.2f}")
        a = periodic_axis(a, 0, fy, k)
        a = seamless_stochastic(a, band=0.12, axes=(1,))
        a = flatten(resize(a), 100)
    else:
        (xr, kx, yr, ky, sig) = STRUCT[name]
        fx, sx, bx = find_period(a, 1, *xr)
        fy, sy, by = find_period(a, 0, *yr)
        if kx is None:
            kx = (a.shape[1] - 12) // fx
            ky = (a.shape[0] - 12) // fy
        print(f"  {name} fx={fx} kx={kx} ({sx:.2f}/{bx:.2f}) fy={fy} ky={ky} ({sy:.2f}/{by:.2f})")
        a = periodic_axis(a, 1, fx, kx)
        a = periodic_axis(a, 0, fy, ky)
        a = flatten(resize(a), sig)
    rgb = np.clip(a + 0.5, 0, 255).astype(np.uint8)
    os.makedirs(OUT, exist_ok=True); os.makedirs(PREV, exist_ok=True)
    out = os.path.join(OUT, name + ".webp")
    if "facade" in name:
        m = glass_mask(name, a)
        alpha = (255 - m * (255 - GLASS_ALPHA) + 0.5).astype(np.uint8)
        Image.fromarray(np.dstack([rgb, alpha]), "RGBA").save(out, "WEBP", quality=82, method=6, exact=True)
        # mask preview: glass tinted warm yellow (as if lit at night)
        lit = rgb * (1 - m[..., None]) * 0.35 + m[..., None] * np.array([255, 214, 120])
        Image.fromarray(np.clip(lit, 0, 255).astype(np.uint8)).resize((512, 512)).save(
            os.path.join(PREV, name + "_mask.png"))
    else:
        Image.fromarray(rgb).save(out, "WEBP", quality=82, method=6)
    # 2x2 tiled preview of the final file
    t = Image.open(out).convert("RGB")
    p = Image.new("RGB", (SIZE * 2, SIZE * 2))
    for i in range(4):
        p.paste(t, ((i % 2) * SIZE, (i // 2) * SIZE))
    p.resize((1024, 1024), Image.LANCZOS).save(os.path.join(PREV, name + "_2x2.png"))
    # 1:1 crop around the tile corner for seam inspection
    p.crop((SIZE - 256, SIZE - 256, SIZE + 256, SIZE + 256)).save(os.path.join(PREV, name + "_seam.png"))
    print(f"{name}: {os.path.getsize(out) / 1024:.0f} KB {Image.open(out).mode}")


if __name__ == "__main__":
    names = sys.argv[1:] or list(STOCH) + ["map_roof"] + list(STRUCT)
    for n in names:
        process(n)
