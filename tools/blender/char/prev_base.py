"""Preview renders of a work .blend:  blender -b <file.blend> -P prev_base.py -- tag [views]"""
import bpy, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
argv = sys.argv[sys.argv.index("--") + 1:]
tag = argv[0]
views = argv[1].split(",") if len(argv) > 1 else ["front", "side", "face"]
hide = argv[2].split(",") if len(argv) > 2 else []
for o in bpy.data.objects:
    if o.name in hide:
        o.hide_render = True
b = bpy.data.objects.get("akari_body")
if b and "Hide helpers" not in b.modifiers and "body" in b.vertex_groups:
    m = b.modifiers.new("Hide helpers", 'MASK'); m.vertex_group = "body"
V = {"front": ((0, -4.2, 0.9), (0, 0, 0.86), 88, 420, 640),
     "side": ((-4.2, 0, 0.9), (0, 0, 0.86), 88, 420, 640),
     "back": ((0, 4.2, 0.9), (0, 0, 0.86), 88, 420, 640),
     "torso": ((0.5, -1.9, 1.25), (0, 0, 1.15), 70, 540, 540), "legs": ((0.4, -2.4, 0.6), (0, 0, 0.5), 70, 420, 640),
     "face": ((0, -0.75, 1.57), (0, 0, 1.56), 80, 540, 540),
     "face34": ((0.42, -0.62, 1.57), (0, 0, 1.56), 80, 540, 540),
     "faceside": ((-0.75, -0.0, 1.57), (0, 0, 1.56), 80, 540, 540),
     "bust": ((0.25, -1.3, 1.45), (0, 0, 1.38), 60, 540, 540),
     "headside": ((-1.1, -0.05, 1.6), (0, 0.0, 1.55), 80, 540, 540), "headback": ((0.55, 0.95, 1.7), (0, 0.0, 1.55), 80, 540, 540),
     "head34": ((0.62, -0.92, 1.62), (0, 0, 1.56), 80, 540, 540)}
for v in views:
    loc, tgt, lens, w, h = V[v]
    render(os.path.join(PREV, f"{tag}_{v}.png"), loc, tgt, lens=lens, w=w, h=h, samples=20)
