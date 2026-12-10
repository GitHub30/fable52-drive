"""Procedural tileable textures (host python): chr_knit (cream stockinette), chr_denim (indigo 3/1 twill),
chr_hair (RGBA strand atlas + eyelash strip), chr_sneaker (whitened MakeHuman shoes05 diffuse, CC0).
usage: python 06_textures.py WORK USERDATA OUTDIR"""
import sys, os, numpy as np, cv2
WORK, U, OUT = sys.argv[1:4]
N = 1024
rng = np.random.default_rng(7)

def tile_noise(n, sigma, seed):
    r = np.random.default_rng(seed).standard_normal((n, n)).astype(np.float32)
    f = np.fft.fft2(r); fy = np.fft.fftfreq(n)[:, None]; fx = np.fft.fftfreq(n)[None, :]
    f *= np.exp(-2 * (np.pi * sigma) ** 2 * (fx * fx + fy * fy))
    o = np.real(np.fft.ifft2(f)); return (o / (o.std() + 1e-9)).astype(np.float32)

def wblur(img, sx, sy=None):
    """gaussian blur with wrap-around borders (keeps textures tileable)"""
    sy = sx if sy is None else sy
    px, py = int(sx * 3) + 1, int(sy * 3) + 1
    pad = [(py, py), (px, px)] + ([(0, 0)] if img.ndim == 3 else [])
    o = cv2.GaussianBlur(np.pad(img, pad, mode="wrap"), (0, 0), sigmaX=sx, sigmaY=sy)
    return o[py:-py, px:-px]

# ---------------------------------------------------------------- knit
def knit():
    WALES, ROWS = 24, 32
    y, x = np.mgrid[0:N, 0:N].astype(np.float32)
    fx = (x / N * WALES) % 1.0; fyc = (y / N * ROWS)
    h = np.zeros((N, N), np.float32)
    for dy in (0, 1):                       # stitch of this row and the one above overlapping into it
        fy = (fyc % 1.0) + dy               # 0 top .. 1 bottom (+1: the stitch whose cell is above)
        t = 1.0 - fy / 1.55                 # 1 at stitch top, 0 at its bottom tip
        for sgn in (-1, 1):
            xc = 0.5 + sgn * (0.06 + 0.27 * np.clip(t, 0, 1))
            d = np.abs(fx - xc); d = np.minimum(d, 1 - d)
            r = 0.21
            prof = np.sqrt(np.clip(1 - (d / r) ** 2, 0, 1)) * (t > -0.02) * (t < 1.02)
            lift = 0.75 + 0.25 * np.sin(np.clip(t, 0, 1) * np.pi)
            h = np.maximum(h, prof * lift)
    h = wblur(h, 1.2)
    fibre = tile_noise(N, 0.8, 1) * 0.035 + tile_noise(N, 3.0, 2) * 0.03 + tile_noise(N, 40, 3) * 0.02
    # yarn twist: fine diagonal streaks inside the strands
    tw = np.sin((x * 0.9 + y * 1.3 * np.sign(fx - 0.5)) * 0.55) * 0.03 * h
    val = 0.66 + 0.34 * h + fibre + tw
    base = np.array([198, 222, 236], np.float32)   # BGR cream
    shadow = np.array([150, 178, 196], np.float32)
    img = shadow + (base - shadow) * np.clip(val, 0, 1.08)[..., None]
    return np.clip(img, 0, 255).astype(np.uint8)

# ---------------------------------------------------------------- denim
def denim():
    T = 4                                    # px per thread -> 256 threads / tile
    y, x = np.mgrid[0:N, 0:N]
    ix, iy = x // T, y // T
    weft = ((ix + iy) % 4) == 0              # 3/1 right-hand twill: white weft shows every 4th
    cols = np.random.default_rng(3).standard_normal(N // T).astype(np.float32)
    col_var = cols[ix] * 0.05
    slub = tile_noise(N, 6, 11)[:, :1].repeat(N, 1).T * 0.0     # (reserved)
    streak = cv2.resize(tile_noise(256, 1.2, 5), (N, N), interpolation=cv2.INTER_LINEAR)
    streak = wblur(streak, 1.5, 40) * 0.10
    fx = (x % T) / T - 0.5; fy = (y % T) / T - 0.5
    thread = 1 - 1.4 * fx * fx                      # warp thread roundness
    indigo = np.array([112, 66, 38], np.float32)    # BGR
    light = np.array([196, 170, 150], np.float32)
    v = (0.80 + col_var + streak) * thread
    img = indigo[None, None] * v[..., None]
    wv = (1 - 1.6 * fy * fy) * (0.75 + 0.25 * np.random.default_rng(9).random((N // T, N // T)).astype(np.float32)[iy, ix])
    img = np.where(weft[..., None], indigo * 0.62 + light * 0.38 * wv[..., None], img)
    img = wblur(img, 0.7)
    img *= (1 + tile_noise(N, 60, 21) * 0.06 + tile_noise(N, 1.0, 22) * 0.05 + wblur(tile_noise(N, 1.0, 23), 1.0, 30) * 0.5)[..., None]
    return np.clip(img, 0, 255).astype(np.uint8)

# ---------------------------------------------------------------- hair
def hair():
    S = 2                                           # supersample
    M = N * S
    BASE = (15, 19, 28)                             # BGR dark brown
    r = np.random.default_rng(42)
    def canvas():
        c = np.zeros((M, M, 3), np.float32); c[:] = BASE
        return c, np.zeros((M, M), np.float32)
    def strands(rgb, alpha, x0, x1, y0, y1, count, wmin, wmax, len_min, len_max, amin, wrap=True, wave=6.0):
        W = x1 - x0; H = y1 - y0
        for _ in range(count):
            xs = r.uniform(x0, x1); L = r.uniform(len_min, len_max) * H
            t = np.linspace(0, 1, 24)
            ph = r.uniform(0, 6.28); amp = r.uniform(0.2, 1.0) * wave * S; drift = r.uniform(-1, 1) * wave * S * 1.5
            px = xs + amp * np.sin(t * r.uniform(1.5, 4.0) + ph) + drift * t
            py = y0 + t * L
            k = r.uniform(0, 1)
            col = np.array([16, 20, 30], np.float32) * (1 - k) + np.array([34, 48, 74], np.float32) * k
            if r.uniform() < 0.05: col = np.array([46, 66, 100], np.float32)       # a few lighter hairs
            col = col * (0.7 + 0.45 * r.uniform(0.6, 1.0) ** 2)
            w = max(1, int(round(r.uniform(wmin, wmax) * S))); a = r.uniform(amin, 1.0)
            for off in ((-W, 0, W) if wrap else (0,)):
                pts = np.stack([px + off, py], 1).astype(np.int32).reshape(-1, 1, 2)
                if pts[:, 0, 0].max() < x0 - 8 or pts[:, 0, 0].min() > x1 + 8: continue
                cv2.polylines(rgb, [pts], False, tuple(float(c) for c in col), w, cv2.LINE_AA)
                cv2.polylines(alpha, [pts], False, float(a), w, cv2.LINE_AA)
    H2 = M // 2; XB = int(M * 0.75)
    # A: dense sheet (top half), tileable in x: opaque root zone, then tips thinning out
    rgb, alpha = canvas()
    strands(rgb, alpha, 0, M, 0, H2, 3200, 1.2, 3.2, 0.66, 1.0, 0.9, wave=5.0)
    yy = np.arange(H2, dtype=np.float32)[:, None] / H2
    alpha[:H2] = np.maximum(alpha[:H2], np.clip((0.70 - yy) / 0.10, 0, 1))
    alpha[H2 - 8 * S:H2] *= np.linspace(1, 0, 8 * S, dtype=np.float32)[:, None]
    alpha[H2:] = 0
    # B: wispy cards (bottom half, left 3/4): separated strands with visible gaps, soft tips
    rgbB, alphaB = canvas()
    strands(rgbB, alphaB, 0, XB, H2, M, 330, 1.0, 2.6, 0.45, 1.0, 0.75, wrap=False, wave=9.0)
    strands(rgbB, alphaB, 0, XB, H2, M, 90, 0.8, 1.6, 0.3, 0.9, 0.5, wrap=False, wave=16.0)
    yy = (np.arange(M - H2, dtype=np.float32)[:, None]) / (M - H2)
    alphaB[H2:, :XB] *= np.clip((1.02 - yy) / 0.10, 0, 1)
    xs = np.arange(XB)[None, :]
    alphaB[H2:, :XB] *= np.clip(np.minimum(xs, XB - 1 - xs) / (10.0 * S), 0, 1)
    rgb[H2:, :XB] = rgbB[H2:, :XB]; alpha[H2:, :XB] = alphaB[H2:, :XB]
    rgb = cv2.GaussianBlur(rgb, (0, 0), 0.6 * S); alpha = cv2.GaussianBlur(alpha, (0, 0), 0.5 * S)
    rgb = cv2.resize(rgb, (N, N), interpolation=cv2.INTER_AREA); alpha = cv2.resize(alpha, (N, N), interpolation=cv2.INTER_AREA)
    # C: eyelashes (MakeHuman eyelashes02, CC0) into the block [0.75..1] x [0.5..1]
    la = cv2.imread(os.path.join(U, "eyelashes/eyelashes02/eyelashes02.png"), cv2.IMREAD_UNCHANGED)
    la = cv2.resize(la, (N // 4, N // 2), interpolation=cv2.INTER_AREA).astype(np.float32)
    x0 = N * 3 // 4; y0 = N // 2
    rgb[y0:, x0:] = (18, 20, 24); alpha[y0:, x0:] = la[..., 3] / 255.0
    return np.dstack([np.clip(rgb, 0, 255), np.clip(alpha, 0, 1) * 255]).astype(np.uint8)

# ---------------------------------------------------------------- sneaker
def sneaker():
    im = cv2.imread(os.path.join(U, "clothes/shoes05/shoes05_diffuse.png")).astype(np.float32)
    im = cv2.resize(im, (N, N), interpolation=cv2.INTER_AREA)
    g = cv2.cvtColor(im.astype(np.uint8), cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
    # white leather sneaker: keep the structure (stitching, eyelets, sole tread) as soft grey shading on white
    v = np.clip(0.62 + 0.55 * g, 0, 1)
    dark = g < 0.16                                  # sole / lining stay mid-grey
    v = np.where(dark, 0.42 + g, v)
    out = np.dstack([v * 244, v * 246, v * 248])
    return np.clip(out, 0, 255).astype(np.uint8)

cv2.imwrite(os.path.join(OUT, "chr_knit.png"), knit())
cv2.imwrite(os.path.join(OUT, "chr_denim.png"), denim())
cv2.imwrite(os.path.join(OUT, "chr_hair.png"), hair())
cv2.imwrite(os.path.join(OUT, "chr_sneaker.png"), sneaker())
print("textures done")
