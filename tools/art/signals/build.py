#!/usr/bin/env python3
"""Nano Banana 3 sources (tools/art/signals/src, see gen.sh) -> web/assets/tex/sig_*.webp (1024^2, stretched onto
their quads: sig_face 2.09x0.90 m vehicle head front, sig_led round lens, sig_ped 0.55x0.73 m pedestrian head front,
sig_ped_stop / sig_ped_walk lit pictograms)."""
import os
from PIL import Image
H = os.path.dirname(os.path.abspath(__file__)); S = H + '/src/'; T = H + '/../../../web/assets/tex/'
def out(img, name): img.convert('RGB').resize((1024, 1024), Image.LANCZOS).save(T + name + '.webp', quality=88, method=6)
out(Image.open(S + 'face.jpg'), 'sig_face')
out(Image.open(S + 'led.jpg'), 'sig_led')
out(Image.open(S + 'pface.jpg'), 'sig_ped')
for n in ('stop', 'walk'):
    im = Image.open(S + n + '.jpg'); w, h = im.size; m = int(w * 0.09)
    out(im.crop((m, m, w - m, h - m)), 'sig_ped_' + n)

# intersection-name plates (交差点名標識), styled after the Nano Banana 3 sign (src/sign.jpg: road-sign blue, white
# border, kanji + romaji), drawn with Noto Sans CJK so the text is exact; 2x4 atlas of 512x256 plates -> sig_names
from PIL import ImageDraw, ImageFont
import numpy as np
NAMES = [('梅田新道', 'Umeda-shinmichi'), ('曽根崎', 'Sonezaki'), ('西梅田', 'Nishi-Umeda'), ('茶屋町', 'Chayamachi'),
         ('堂島', 'Dojima'), ('桜橋', 'Sakurabashi'), ('大江橋', 'Oebashi'), ('中之島', 'Nakanoshima')]
sg = np.asarray(Image.open(S + 'sign.jpg').convert('RGB')); h, w, _ = sg.shape
blue = tuple(int(v) for v in np.median(sg[int(h * 0.75):int(h * 0.8), int(w * 0.05):int(w * 0.15)].reshape(-1, 3), axis=0))
F = '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc'
atlas = Image.new('RGB', (1024, 1024), blue); d = ImageDraw.Draw(atlas)
for k, (jp, ro) in enumerate(NAMES):
    x0, y0 = (k % 2) * 512, (k // 2) * 256
    d.rounded_rectangle((x0 + 10, y0 + 10, x0 + 501, y0 + 245), 14, outline='white', width=6)
    for txt, size, cy, idx in ((jp, 112, 100, 0), (ro, 44, 196, 0)):
        while True:
            f = ImageFont.truetype(F, size, index=idx); bb = d.textbbox((0, 0), txt, font=f)
            if bb[2] - bb[0] <= 440: break
            size -= 2
        d.text((x0 + 256 - (bb[0] + bb[2]) / 2, y0 + cy - (bb[1] + bb[3]) / 2), txt, font=f, fill='white')
atlas.save(T + 'sig_names.webp', quality=90, method=6)
