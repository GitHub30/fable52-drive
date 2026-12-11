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
