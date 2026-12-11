"""Character textures (host python):
  chr_knit / chr_denim : made tileable from the Nano Banana 3 sources tools/art/ref/chr_src_{knit,denim}.jpg
                         (procedural stockinette / 3-1 twill fallbacks when the sources are missing)
  chr_hair             : RGBA hair atlas for the engine's alpha-to-coverage `hair` material, colour from the Nano Banana 3
                         source chr_src_hair.jpg with a baked, strand-jittered sheen band and root-to-tip variation:
                         top half = tileable sheet ending in fine tapered strands (fine_tips: scalp layer, volume
                         shell, ponytail core); bottom-left = 6 hair-card locks (lock_alpha: dense / ponytail / wisp);
                         eyelash strip from MakeHuman eyelashes02 (CC0)
  chr_sneaker          : whitened MakeHuman shoes05 diffuse (CC0)
usage: python 06_textures.py WORK USERDATA OUTDIR   (env CHAR_REF = dir of the source images)"""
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

REF = os.environ.get("CHAR_REF", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "art", "ref"))
def src(name):
    p = os.path.join(REF, "chr_src_%s.jpg" % name)
    return cv2.resize(cv2.imread(p), (N, N), interpolation=cv2.INTER_AREA).astype(np.float32) if os.path.exists(p) else None

def make_tileable(img, axes=(0, 1)):
    """offset cross-fade: the half-rolled copy (continuous across the wrap) shows at the borders"""
    out = img.astype(np.float32)
    for ax in axes:
        n = out.shape[ax]; t = (np.arange(n, dtype=np.float32) + 0.5) / n
        w = np.sin(np.pi * t) ** 2                                   # 1 in the middle, 0 at the borders
        w = np.clip((w - 0.15) / 0.7, 0, 1); w = w * w * (3 - 2 * w)
        sh = [1, 1, 1]; sh[ax] = n; w = w.reshape(sh[:out.ndim])
        out = out * w + np.roll(out, n // 2, axis=ax) * (1 - w)
    return out

def flatten_light(img, sigma=120):
    """remove low-frequency lighting gradients, keep the mean colour"""
    low = cv2.GaussianBlur(img, (0, 0), sigma)
    return img / np.maximum(low, 1) * img.reshape(-1, 3).mean(0)

def clumps(width, height, rng_, cw=(26, 50), tip=(0.62, 1.0), root=0.45, soft=0.05, wrap=False, taper=0.22):
    """alpha mask (height x width) of side-by-side pointed hair clumps: opaque above `root`, tips end at random
    lengths in `tip` (fractions of the height), V-shaped ends, soft edges (survive alpha test and mip-mapping)"""
    a = np.zeros((height, width), np.float32)
    ws = []
    while sum(ws) < width: ws.append(rng_.uniform(*cw))
    ws = np.array(ws) * (width / sum(ws)) if wrap else np.array(ws)
    yy = (np.arange(height, dtype=np.float32)[:, None] + 0.5) / height
    x0 = 0.0
    for w in ws:
        L = rng_.uniform(*tip); xs = np.arange(int(x0) - 2, int(x0 + w) + 3)
        xc = np.abs((xs + 0.5 - (x0 + w / 2)) / (w / 2))
        val = np.clip((L - yy - taper * xc[None, :] ** 2 * (L - root)) / soft, 0, 1)
        val = np.where(yy < root, 1.0, val)
        for j, x in enumerate(xs):
            xi = x % width if wrap else x
            if 0 <= xi < width: a[:, xi] = np.maximum(a[:, xi], val[:, j])
        x0 += w
    return cv2.GaussianBlur(a, (0, 0), 1.2)

def fine_tips(width, height, rng_, root=0.25, tip=(0.55, 1.0), count=None, wrap=False, S=4):
    """alpha mask (height x width) of a hairline / strand-end zone made of FINE tapered strands (no clumps, no
    scallops): opaque above a jittered root line, then thousands of 1-3 px strands that end at random lengths, so
    the coverage falls off smoothly from `root` to the longest tips. Drawn supersampled (S) and anti-aliased: under
    the engine's alpha-to-coverage `hair` material this reads as a soft, natural hairline."""
    W, H = width * S, height * S
    a = np.zeros((H, W), np.float32)
    yy = np.arange(H, dtype=np.float32)[:, None] / H
    def noise1(sig):                                   # periodic 1-D gaussian noise, unit std
        f = np.fft.fft(rng_.standard_normal(W)); fx = np.fft.fftfreq(W)
        o = np.real(np.fft.ifft(f * np.exp(-2 * (np.pi * sig * fx) ** 2))); return o / (o.std() + 1e-9)
    edge = root + 0.03 * np.clip(noise1(40.0 * S), -2, 2) + 0.012 * np.clip(noise1(4.0 * S), -2.5, 2.5)
    body = np.clip((edge[None, :] - yy) / 0.03, 0, 1)
    count = count or int(width * 2.2)
    for _ in range(count):
        x0 = rng_.uniform(0, W); L = root + (rng_.uniform(0, 1) ** 0.8) * (rng_.uniform(*tip) - root)
        n = 16; t = np.linspace(0, 1, n)
        y0 = min(root, float(edge[int(x0) % W])) - 0.03
        y = (y0 + t * (L - y0)) * H
        x = x0 + rng_.uniform(-1, 1) * 6 * S * t + rng_.uniform(-1, 1) * 1.5 * S * np.sin(t * 3 + rng_.uniform(0, 6))
        w0 = rng_.uniform(0.9, 2.6) * S
        val = float(rng_.uniform(0.75, 1.0))
        for i in range(n - 1):                         # tapered: full width at the root, a point at the tip
            w = max(1, int(round(w0 * (1 - t[i]) ** 0.7)))
            for off in ((-W, 0, W) if wrap else (0,)):
                p0 = (int(x[i] + off), int(y[i])); p1 = (int(x[i + 1] + off), int(y[i + 1]))
                cv2.line(a, p0, p1, val * (1 - 0.35 * t[i]), w, cv2.LINE_AA)
    a = np.maximum(a, body)
    a = cv2.resize(cv2.GaussianBlur(a, (0, 0), 0.5 * S), (width, height), interpolation=cv2.INTER_AREA)
    return np.clip(a, 0, 1)

def lock_alpha(width, height, rng_, kind, S=2):
    """alpha (height x width) of ONE hair-card lock, root at the top row, tips at the bottom: an opaque core that
    narrows toward the tip, surrounded by separate tapered strands (longer near the centre), clear at the column
    borders. kind: 'dense' (shell cards), 'tail' (ponytail layers), 'wisp' (a few loose hairs)"""
    W, H = width * S, height * S
    a = np.zeros((H, W), np.float32)
    xc = W / 2
    if kind == "wisp":
        hw0, core_len, n, sig, wmax = 0.0, 0.0, 26, 0.16, 1.8
    elif kind == "tail":
        hw0, core_len, n, sig, wmax = 0.30, 0.80, 360, 0.24, 2.6
    else:
        hw0, core_len, n, sig, wmax = 0.26, 0.62, 300, 0.24, 2.6
    yy = (np.arange(H, dtype=np.float32)[:, None] + 0.5) / H
    xs = (np.arange(W, dtype=np.float32)[None, :] + 0.5 - xc) / W            # -0.5 .. 0.5
    if hw0 > 0:
        t = np.clip(yy / core_len, 0, 1)
        hw = hw0 * (1 - t ** 1.6) + 0.02
        a = np.clip((hw - np.abs(xs)) / 0.03, 0, 1) * (yy < core_len)
    for _ in range(n):
        x0 = xc + np.clip(rng_.normal(0, sig), -0.42, 0.42) * W
        cen = 1 - abs(x0 - xc) / (0.5 * W)
        L = (0.35 + 0.63 * cen ** 0.7) * rng_.uniform(0.75, 1.0)
        if kind == "wisp": L = rng_.uniform(0.6, 0.98)
        y0 = rng_.uniform(0, 0.06)
        m = 18; tt = np.linspace(0, 1, m)
        x = x0 + rng_.uniform(-1, 1) * 0.06 * W * tt + rng_.uniform(-1, 1) * 0.02 * W * np.sin(tt * rng_.uniform(2, 5) + rng_.uniform(0, 6))
        y = (y0 + tt * (L - y0)) * H
        w0 = rng_.uniform(0.9, wmax) * S; val = float(rng_.uniform(0.8, 1.0))
        for i in range(m - 1):
            w = max(1, int(round(w0 * (1 - tt[i]) ** 0.6)))
            cv2.line(a, (int(x[i]), int(y[i])), (int(x[i + 1]), int(y[i + 1])), val * (1 - 0.3 * tt[i]), w, cv2.LINE_AA)
    a *= np.clip(yy / 0.035, 0, 1)                                          # soft start at the root end
    a = cv2.resize(cv2.GaussianBlur(a, (0, 0), 0.45 * S), (width, height), interpolation=cv2.INTER_AREA)
    b = np.clip(np.minimum(np.arange(width), width - 1 - np.arange(width)) / 5.0, 0, 1)[None, :]    # clear borders
    return np.clip(a, 0, 1) * b

def sheen(width, height, rng_, centre, amp, wrap=False):
    """baked 'anisotropic' highlight: a band across the strands (rows) whose position jitters per strand column,
    so it breaks up like the specular ring of real hair; returns a brightness multiplier (height x width)"""
    f = np.fft.fft(rng_.standard_normal(width)); fx = np.fft.fftfreq(width)
    jit = np.real(np.fft.ifft(f * np.exp(-2 * (np.pi * 3.0 * fx) ** 2))); jit /= jit.std() + 1e-9
    f2 = np.fft.fft(rng_.standard_normal(width))
    big = np.real(np.fft.ifft(f2 * np.exp(-2 * (np.pi * 40.0 * fx) ** 2))); big /= big.std() + 1e-9
    yy = (np.arange(height, dtype=np.float32)[:, None] + 0.5) / height
    c = centre + 0.018 * jit[None, :] + 0.03 * big[None, :]
    band = np.exp(-((yy - c) / 0.055) ** 2) * (0.75 + 0.25 * np.clip(jit[None, :], -1.5, 1.5))
    return 1 + amp * band

def hair_nb(hs):
    r = np.random.default_rng(42)
    H2 = N // 2; XB = N * 3 // 4
    base = flatten_light(hs, 200) * float(os.environ.get("HAIR_GAIN", "1.9"))
    g = base.mean(2, keepdims=True); base = g + (base - g) * 0.8
    warm = np.array([0.86, 0.95, 1.08], np.float32)                                     # BGR: highlights a bit warmer
    rgb = np.zeros((N, N, 3), np.float32); alpha = np.zeros((N, N), np.float32)
    # A: sheet (rows 0..H2), tileable in x, used by the scalp layer, the volume shell and the ponytail core:
    #    row 0 = at the tie (gathered, a little darker), opaque to 0.62*H2, then fine strands = the hairline
    sheet = cv2.resize(make_tileable(base, (1,)), (N, H2), interpolation=cv2.INTER_AREA)
    yy = (np.arange(H2, dtype=np.float32)[:, None, None] + 0.5) / H2
    sheet *= (0.82 + 0.18 * sstep_np(0.0, 0.3, yy)) * (1 + 0.08 * sstep_np(0.6, 1.0, yy))
    sh = sheen(N, H2, r, 0.30, 0.42, wrap=True)[..., None]
    rgb[:H2] = sheet * (1 + (sh - 1) * warm)
    z0 = int(0.62 * H2)
    alpha[:z0] = 1.0
    alpha[z0:H2] = fine_tips(N, H2 - z0, r, root=0.35, tip=(0.62, 0.99), wrap=True)
    # B: hair-card locks (rows H2..N, cols 0..XB) in 6 columns of N/8: 0-1 dense (scalp cards), 2-3 ponytail
    #    locks, 4-5 loose wisps; root at row H2, tips at the bottom, root-to-tip: slightly lighter, warmer tips
    CW = XB // 6
    hB = N - H2
    yb = (np.arange(hB, dtype=np.float32)[:, None, None] + 0.5) / hB
    for c, kind in enumerate(("dense", "dense", "tail", "tail", "wisp", "wisp")):
        x0 = c * CW
        o_ = (c * 97) % (N - hB); col = base[o_:o_ + hB, x0:x0 + CW].copy()
        col = col * (0.9 + 0.2 * yb) * (1 + (sheen(CW, hB, r, 0.24, 0.38)[..., None] - 1) * warm)
        rgb[H2:, x0:x0 + CW] = col
        alpha[H2:, x0:x0 + CW] = lock_alpha(CW, hB, r, kind)
    # C: eyelashes (MakeHuman eyelashes02, CC0) into the block [0.75..1] x [0.5..1]
    la = cv2.imread(os.path.join(U, "eyelashes/eyelashes02/eyelashes02.png"), cv2.IMREAD_UNCHANGED)
    la = cv2.resize(la, (N // 4, N // 2), interpolation=cv2.INTER_AREA).astype(np.float32)
    rgb[H2:, XB:] = (18, 20, 24); alpha[H2:, XB:] = la[..., 3] / 255.0
    # transparent texels carry the hair colour too (no dark fringes from filtering)
    return np.dstack([np.clip(rgb, 0, 255), np.clip(alpha, 0, 1) * 255]).astype(np.uint8)

def sstep_np(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1); return t * t * (3 - 2 * t)

ks, ds, hs = src("knit"), src("denim"), src("hair")
cv2.imwrite(os.path.join(OUT, "chr_knit.png"), np.clip(make_tileable(flatten_light(ks)), 0, 255).astype(np.uint8) if ks is not None else knit())
cv2.imwrite(os.path.join(OUT, "chr_denim.png"), np.clip(make_tileable(flatten_light(ds)), 0, 255).astype(np.uint8) if ds is not None else denim())
cv2.imwrite(os.path.join(OUT, "chr_hair.png"), hair_nb(hs) if hs is not None else hair())
print("texture sources:", {k: (v is not None) for k, v in (("knit", ks), ("denim", ds), ("hair", hs))})
cv2.imwrite(os.path.join(OUT, "chr_sneaker.png"), sneaker())
print("textures done")
