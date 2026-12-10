#!/usr/bin/env python3
"""Build brand / PWA art from the raw generations ($ART_RAW, default /tmp/art/raw):
   web/icons/*, web/og.jpg, web/assets/ui/{title-bg*,akari-portrait}.webp
Needs a Japanese font (apt install fonts-noto-cjk) for the OG title; override with $ART_FONT.
"""
import io, os
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from textures import lowpass

RAW = os.environ.get("ART_RAW", "/tmp/art/raw")
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
WEB = os.path.join(ROOT, "web")
FONT = os.environ.get("ART_FONT", "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc")  # index 0 = JP
TITLE_JA = ("関西美女に", "運転を教える")
TITLE_EN = "Teach a Kansai Beauty to Drive"


def raw(name):
    return Image.open(os.path.join(RAW, name + ".png")).convert("RGB")


def cover(im, w, h, cx=0.5, cy=0.5):
    """Scale + crop to exactly w x h (like CSS object-fit: cover) with focus point cx, cy."""
    s = max(w / im.width, h / im.height)
    r = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    x = round((r.width - w) * cx); y = round((r.height - h) * cy)
    return r.crop((x, y, x + w, y + h))


def save_budget(im, path, fmt, max_bytes, q0=88, **kw):
    """Save at the highest quality that fits the byte budget."""
    for q in range(q0, 4, -3):
        buf = io.BytesIO()
        im.save(buf, fmt, quality=q, **kw)
        if buf.tell() <= max_bytes:
            break
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "wb").write(buf.getvalue())
    print(f"{os.path.relpath(path, ROOT)}: {im.size} q={q} {buf.tell() / 1024:.1f} KB")


def save_png(im, path):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if max(im.size) > 64:      # flat artwork: an adaptive 256-colour palette is visually lossless
        im = im.quantize(256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG)
    im.save(path, "PNG", optimize=True)
    print(f"{os.path.relpath(path, ROOT)}: {im.size} {os.path.getsize(path) / 1024:.1f} KB")


# ---------------- icons ----------------
def icons():
    src = raw("icon")
    d = os.path.join(WEB, "icons")
    for name, n in (("icon-512", 512), ("icon-192", 192), ("apple-touch-icon", 180), ("favicon-32", 32)):
        save_png(src.resize((n, n), Image.LANCZOS), os.path.join(d, name + ".png"))
    # maskable: foreground shapes scaled to 76 % (inside the 80 % safe circle) over the artwork's own
    # smooth gradient stretched to the full canvas
    n, inner = 512, 390
    small = src.resize((inner, inner), Image.LANCZOS)
    a = np.asarray(small).astype(np.float64)
    pad = (n - inner) // 2
    sat = a.max(2) - a.min(2)
    keep = ((sat > 110) & (a[..., 0] > 200)).astype(np.float64)       # vivid coral/amber background

    def blur(x, r):
        return lowpass(x, r, wrap=False)

    wsum = np.maximum(blur(keep, 45), 1e-3)
    est = np.stack([blur(a[..., c] * keep, 45) / wsum for c in range(3)], -1)     # background estimate
    fg = np.clip((np.abs(a - est).max(2) - 10) / 14, 0, 1)                         # foreground matte
    fg[:6] = 0; fg[-6:] = 0; fg[:, :6] = 0; fg[:, -6:] = 0
    bg = Image.fromarray(np.clip(est, 0, 255).astype(np.uint8)).resize((n, n), Image.BICUBIC)
    bg.paste(small, (pad, pad), Image.fromarray((fg * 255).astype(np.uint8)))
    save_png(bg, os.path.join(d, "icon-maskable-512.png"))


# ---------------- key art ----------------
def title_overlay(im):
    w, h = im.size
    # dark gradient on the left for legibility
    x = np.linspace(0, 1, w)[None, :]
    alpha = np.clip(1 - x / 0.62, 0, 1) ** 1.3 * 0.86
    yv = np.linspace(0, 1, h)[:, None]
    alpha = alpha * (0.75 + 0.25 * yv)
    a = np.asarray(im).astype(np.float64)
    tint = np.array([18, 10, 24], dtype=np.float64)
    a = a * (1 - alpha[..., None]) + tint * alpha[..., None]
    im = Image.fromarray(a.astype(np.uint8)).convert("RGBA")

    fj = ImageFont.truetype(FONT, 84, index=0)
    fe = ImageFont.truetype(FONT, 27, index=0)
    x0, y0, lh = 56, 196, 104
    # soft shadow layer
    sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ds = ImageDraw.Draw(sh)
    for i, line in enumerate(TITLE_JA):
        ds.text((x0, y0 + i * lh + 4), line, font=fj, fill=(0, 0, 0, 190))
    ds.text((x0 + 4, y0 + 2 * lh + 34), TITLE_EN, font=fe, fill=(0, 0, 0, 190))
    im = Image.alpha_composite(im, sh.filter(ImageFilter.GaussianBlur(7)))
    d = ImageDraw.Draw(im)
    # line 1 with a coral -> amber gradient fill, line 2 white
    m = Image.new("L", im.size, 0)
    ImageDraw.Draw(m).text((x0, y0), TITLE_JA[0], font=fj, fill=255)
    bx = m.getbbox()
    g = np.linspace(0, 1, bx[2] - bx[0])[None, :, None]
    grad = np.array([255, 96, 100]) * (1 - g) + np.array([255, 190, 60]) * g
    grad = np.broadcast_to(grad, (bx[3] - bx[1], bx[2] - bx[0], 3)).astype(np.uint8)
    im.paste(Image.fromarray(grad), (bx[0], bx[1]), m.crop(bx))
    d.text((x0, y0 + lh), TITLE_JA[1], font=fj, fill=(255, 255, 255, 255))
    d.rectangle((x0 + 4, y0 + 2 * lh + 18, x0 + 76, y0 + 2 * lh + 22), fill=(255, 150, 80, 255))
    d.text((x0 + 4, y0 + 2 * lh + 34), TITLE_EN, font=fe, fill=(255, 240, 225, 255))
    return im.convert("RGB")


def keyart():
    src = raw("keyart")
    og = title_overlay(cover(src, 1200, 630, 0.5, 0.35))
    save_budget(og, os.path.join(WEB, "og.jpg"), "JPEG", 200_000, q0=90, optimize=True, progressive=True)
    ui = os.path.join(WEB, "assets", "ui")
    big = cover(src, 1600, 900).filter(ImageFilter.UnsharpMask(1.2, 40, 2))
    save_budget(big, os.path.join(ui, "title-bg.webp"), "WEBP", 120_000, q0=84, method=6)
    save_budget(cover(src, 800, 450), os.path.join(ui, "title-bg-800.webp"), "WEBP", 45_000, q0=84, method=6)
    tiny = cover(src, 160, 90).filter(ImageFilter.GaussianBlur(5)).resize((40, 22), Image.LANCZOS)
    save_budget(tiny, os.path.join(ui, "title-bg-lqip.webp"), "WEBP", 2_000, q0=60, method=6)
    save_budget(cover(raw("portrait"), 512, 512), os.path.join(ui, "akari-portrait.webp"), "WEBP", 40_000,
                q0=86, method=6)


if __name__ == "__main__":
    icons()
    keyart()
