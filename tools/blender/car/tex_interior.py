#!/usr/bin/env python3
"""Generate the player-car material textures (plain python3 + numpy + Pillow, NOT Blender):

  web/assets/tex/car_dash_grain.webp    tileable leather / soft-touch plastic grain (modulation map)
  web/assets/tex/car_seat_fabric.webp   tileable woven seat fabric (modulation map)
  web/assets/tex/car_carpet.webp        tileable needle-felt carpet (modulation map)
  web/assets/tex/car_displays.webp      unique atlas:  top half  (v 0..0.5) = instrument cluster
                                                       bottom half (v 0.5..1) = centre screen

Modulation maps are bright (mean ~0.8) and get multiplied with the material colour in the engine.
Usage:  python3 tools/blender/car/tex_interior.py
"""
import math
import os

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

HERE = os.path.dirname(os.path.abspath(__file__))
TEX = os.path.abspath(os.path.join(HERE, "..", "..", "..", "web", "assets", "tex"))
S = 1024
FONT_JP = "/usr/share/fonts/truetype/fonts-japanese-gothic.ttf"
FONT_SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def font(path, size):
    for p in (path, FONT_SANS):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            pass
    return ImageFont.load_default()


def tile_noise(h, w, beta=1.6, seed=0, band=None):
    """periodic fractal noise, zero mean / unit std.  band=(k0, k1) keeps only those frequencies (cycles/px)"""
    r = np.random.default_rng(seed)
    f = np.fft.fft2(r.standard_normal((h, w)))
    fy = np.fft.fftfreq(h)[:, None]
    fx = np.fft.fftfreq(w)[None, :]
    k = np.sqrt(fx * fx + fy * fy)
    k[0, 0] = 1.0
    f = f / k ** beta
    if band is not None:
        f = f * ((k >= band[0]) & (k <= band[1]))
    f[0, 0] = 0
    n = np.real(np.fft.ifft2(f))
    return (n - n.mean()) / (n.std() + 1e-12)


def save(name, img):
    img = np.clip(img, 0.0, 1.0)
    if img.ndim == 2:
        img = np.stack([img] * 3, axis=-1)
    p = os.path.join(TEX, name + ".webp")
    Image.fromarray((img * 255 + 0.5).astype(np.uint8), "RGB").save(p, "WEBP", quality=82, method=6)
    print("wrote", p, os.path.getsize(p), "bytes")


def worley(n_pts, seed, size=S, cell=64):
    """tileable F1/F2 cellular noise (distance in px), computed on a coarse grid of cells"""
    rng = np.random.default_rng(seed)
    g = size // cell
    pts = rng.random((g, g, 2)) * cell + (np.stack(np.meshgrid(np.arange(g), np.arange(g), indexing="ij"), -1) * cell)
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float64)
    f1 = np.full((size, size), 1e9)
    f2 = np.full((size, size), 1e9)
    ci, cj = (yy // cell).astype(int), (xx // cell).astype(int)
    for di in (-1, 0, 1):
        for dj in (-1, 0, 1):
            ni, nj = (ci + di) % g, (cj + dj) % g
            p = pts[ni, nj]
            # unwrap the neighbour point relative to the pixel
            py = p[..., 0] + np.where(ci + di < 0, -size, np.where(ci + di >= g, size, 0))
            px = p[..., 1] + np.where(cj + dj < 0, -size, np.where(cj + dj >= g, size, 0))
            d = np.hypot(yy - py, xx - px)
            f2 = np.minimum(f2, np.maximum(d, f1))
            f1 = np.minimum(f1, d)
    return f1, f2


# ------------------------------------------------------------------ dash / leather grain
def dash_grain():
    f1, f2 = worley(0, 11, cell=16)          # ~ 4096 cells -> pebbles ~16 px
    edge = np.clip((f2 - f1) / 3.0, 0, 1)    # 0 on the creases between pebbles
    dome = 1.0 - np.clip(f1 / 11.0, 0, 1) ** 2
    g = 0.80 + 0.08 * dome - 0.16 * (1 - edge) ** 2
    g += 0.025 * tile_noise(S, S, 1.4, 3) + 0.015 * tile_noise(S, S, 0.3, 4)
    save("car_dash_grain", g)


# ------------------------------------------------------------------ seat fabric
def seat_fabric():
    yy, xx = np.mgrid[0:S, 0:S].astype(np.float64)
    n = 256                                     # threads per repeat (4 px per thread)
    u = xx * n / S
    v = yy * n / S
    # 2/2 twill: thread over/under pattern shifting by one each row
    iu, iv = np.floor(u).astype(int), np.floor(v).astype(int)
    over = ((iu + iv) // 2) % 2 == 0
    fu, fv = u - iu, v - iv
    warp = np.sin(math.pi * fu) ** 0.7          # rounded threads across their width
    weft = np.sin(math.pi * fv) ** 0.7
    w = np.where(over, warp, weft)
    heather = tile_noise(S, S, 0.6, 21)
    slub = tile_noise(S, S, 1.8, 22)
    g = 0.62 + 0.26 * w + 0.05 * heather + 0.04 * slub
    # subtle melange of two yarn colours
    tint = (heather > 0.9)[..., None] * np.array([0.06, 0.06, 0.07])[None, None]
    rgb = np.stack([g, g, g * 1.02], -1) + tint
    save("car_seat_fabric", rgb)


# ------------------------------------------------------------------ carpet
def carpet():
    g = 0.78 + 0.10 * tile_noise(S, S, 0.25, 31) + 0.05 * tile_noise(S, S, 1.3, 32)
    fl = tile_noise(S, S, 0.0, 33)
    g += 0.06 * (fl > 1.6)
    save("car_carpet", g)


# ------------------------------------------------------------------ displays atlas
def displays():
    W, H = S, S
    img = Image.new("RGB", (W, H), (6, 7, 9))
    d = ImageDraw.Draw(img)
    # ---------------- cluster (top half: 1024 x 512) ----------------
    d.rectangle((0, 0, W, 512), fill=(8, 9, 12))
    for (cx, cy, r, vmax, step, label, val) in ((250, 262, 180, 180, 20, "km/h", 0.24), (774, 262, 180, 8, 1, "x1000 r/min", 0.10)):
        a0, a1 = math.radians(225), math.radians(-45)
        # faint ring
        d.ellipse((cx - r, cy - r, cx + r, cy + r), outline=(40, 46, 56), width=3)
        # lit arc up to the value
        d.arc((cx - r + 14, cy - r + 14, cx + r - 14, cy + r - 14), start=-225 + 0, end=-225 + 270 * val,
              fill=(70, 170, 255), width=7)
        nt = int(vmax / step)
        for k in range(nt * 2 + 1):
            t = k / (nt * 2)
            a = a0 + (a1 - a0) * t
            major = k % 2 == 0
            r0 = r - (34 if major else 22)
            red = label != "km/h" and t > 0.74
            col = (230, 60, 50) if red else (235, 238, 242)
            d.line((cx + r0 * math.cos(a), cy - r0 * math.sin(a), cx + (r - 8) * math.cos(a), cy - (r - 8) * math.sin(a)),
                   fill=col, width=5 if major else 2)
            if major:
                rn = r - 58
                txt = str(int(round(k / 2 * step)))
                f = font(FONT_BOLD, 26)
                tw = d.textlength(txt, font=f)
                d.text((cx + rn * math.cos(a) - tw / 2, cy - rn * math.sin(a) - 15), txt, font=f, fill=col)
        # needle
        a = a0 + (a1 - a0) * val
        d.line((cx - 22 * math.cos(a), cy + 22 * math.sin(a), cx + (r - 22) * math.cos(a), cy - (r - 22) * math.sin(a)),
               fill=(255, 70, 40), width=7)
        d.ellipse((cx - 26, cy - 26, cx + 26, cy + 26), fill=(30, 32, 38), outline=(90, 95, 105), width=3)
        f = font(FONT_SANS, 22)
        d.text((cx - d.textlength(label, font=f) / 2, cy + 70), label, font=f, fill=(150, 160, 175))
    # centre info strip
    d.rounded_rectangle((452, 150, 572, 380), 14, fill=(14, 16, 22), outline=(40, 46, 56), width=2)
    f = font(FONT_BOLD, 64)
    d.text((512 - d.textlength("D", font=f) / 2, 180), "D", font=f, fill=(120, 230, 140))
    f = font(FONT_SANS, 22)
    for k, t in enumerate(("ODO", "12345 km", "24.5℃")):
        d.text((512 - d.textlength(t, font=f) / 2, 268 + k * 30), t, font=f, fill=(190, 200, 210))
    # fuel / temp bars
    for k in range(8):
        d.rectangle((470 + k * 11, 412, 478 + k * 11, 432), fill=(235, 238, 242) if k < 6 else (50, 55, 62))
    # telltales
    d.polygon([(470, 60), (500, 40), (500, 80)], fill=(28, 52, 34))
    d.polygon([(554, 60), (524, 40), (524, 80)], fill=(28, 52, 34))
    d.ellipse((60, 440, 88, 468), outline=(70, 140, 255), width=4)
    # ---------------- centre screen (bottom half: 1024 x 512) ----------------
    oy = 512
    d.rectangle((0, oy, W, H), fill=(18, 24, 34))
    rng = np.random.default_rng(5)
    # map: blocks + roads
    for i in range(60):
        x0, y0 = rng.integers(170, 1000), rng.integers(oy + 60, H - 10)
        w, h = rng.integers(30, 120), rng.integers(20, 90)
        d.rectangle((x0, y0, x0 + w, y0 + h), fill=(30, 38, 50))
    for k in range(9):
        x = 170 + k * 105 + rng.integers(-20, 20)
        d.line((x, oy + 50, x + rng.integers(-80, 80), H), fill=(70, 80, 96), width=int(rng.integers(5, 11)))
    for k in range(5):
        y = oy + 90 + k * 95 + rng.integers(-20, 20)
        d.line((160, y, W, y + rng.integers(-60, 60)), fill=(70, 80, 96), width=int(rng.integers(5, 12)))
    d.line((160, oy + 300, W, oy + 230), fill=(190, 170, 120), width=16)          # main avenue
    d.line((580, H, 590, oy + 270, 860, oy + 250, 870, oy + 60), fill=(60, 150, 255), width=12, joint="curve")
    d.polygon([(585, oy + 395), (568, oy + 440), (585, oy + 428), (602, oy + 440)], fill=(255, 255, 255))
    d.ellipse((855, oy + 45, 885, oy + 75), fill=(255, 80, 80))
    fj = font(FONT_JP, 26)
    for t, x, y in (("梅田", 640, oy + 140), ("大阪駅", 300, oy + 330), ("御堂筋", 860, oy + 330), ("中之島", 250, oy + 450)):
        d.text((x, y), t, font=fj, fill=(225, 230, 240))
    # top bar + left menu
    d.rectangle((0, oy, W, oy + 44), fill=(10, 13, 20))
    f = font(FONT_BOLD, 26)
    d.text((W - 110, oy + 8), "15:30", font=f, fill=(235, 240, 248))
    d.text((180, oy + 8), "FM 85.1", font=font(FONT_SANS, 24), fill=(170, 185, 205))
    d.rectangle((0, oy + 44, 150, H), fill=(12, 16, 24))
    for k in range(5):
        y = oy + 70 + k * 88
        d.rounded_rectangle((22, y, 128, y + 70), 12, fill=(30, 40, 58))
        d.rounded_rectangle((52, y + 18, 98, y + 52), 6, outline=(160, 190, 230), width=4)
    # next-turn panel
    d.rounded_rectangle((180, oy + 62, 420, oy + 150), 12, fill=(10, 13, 20))
    d.polygon([(205, oy + 130), (205, oy + 100), (235, oy + 100), (235, oy + 88), (258, oy + 108), (235, oy + 128), (235, oy + 116), (220, oy + 116), (220, oy + 130)],
              fill=(255, 255, 255))
    d.text((275, oy + 85), "300 m", font=font(FONT_BOLD, 36), fill=(255, 255, 255))
    img = img.filter(ImageFilter.GaussianBlur(0.6))
    p = os.path.join(TEX, "car_displays.webp")
    img.save(p, "WEBP", quality=86, method=6)
    print("wrote", p, os.path.getsize(p), "bytes")


if __name__ == "__main__":
    os.makedirs(TEX, exist_ok=True)
    dash_grain()
    seat_fabric()
    carpet()
    displays()
