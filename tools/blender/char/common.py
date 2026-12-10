"""Shared helpers for the Akari character pipeline (Blender 4.2, headless)."""
import bpy, os, math
from mathutils import Vector, Matrix

WORK = os.environ.get("CHAR_WORK", "/tmp/char/work")
PREV = os.environ.get("CHAR_PREV", "/tmp/char/prev")
REPO = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
USERDATA = os.environ.get("MPFB_DATA", os.path.expanduser("~/.config/blender/4.2/extensions/.user/user_default/mpfb/data"))


def look_at(obj, target):
    d = Vector(target) - obj.location
    obj.rotation_euler = d.to_track_quat('-Z', 'Y').to_euler()


def setup_render(w=640, h=540, samples=24, engine='CYCLES'):
    sc = bpy.context.scene
    sc.render.engine = engine
    if engine == 'CYCLES':
        sc.cycles.samples = samples
        sc.cycles.use_denoising = True
        sc.cycles.device = 'CPU'
        sc.cycles.max_bounces = 4
    sc.render.resolution_x = w
    sc.render.resolution_y = h
    sc.render.resolution_percentage = 100
    sc.render.threads_mode = 'FIXED'
    sc.render.threads = 2
    sc.view_settings.view_transform = 'Standard'
    w_ = sc.world or bpy.data.worlds.new("W")
    sc.world = w_
    w_.use_nodes = True
    bg = w_.node_tree.nodes.get("Background")
    bg.inputs[0].default_value = (0.55, 0.57, 0.6, 1)
    bg.inputs[1].default_value = 0.6


def ensure_lights():
    if bpy.data.objects.get("KeyL"):
        return
    for name, loc, energy, size in (("KeyL", (1.2, -2.5, 2.2), 110, 1.5), ("FillL", (-2.0, -1.5, 1.2), 45, 2.5),
                                    ("RimL", (0.5, 2.5, 2.5), 60, 1.0)):
        l = bpy.data.lights.new(name, 'AREA')
        l.energy = energy
        l.size = size
        o = bpy.data.objects.new(name, l)
        bpy.context.scene.collection.objects.link(o)
        o.location = loc
        look_at(o, (0, 0, 1.2))


def render(path, cam_loc, target, lens=50, w=640, h=540, samples=24, engine='CYCLES'):
    setup_render(w, h, samples, engine)
    ensure_lights()
    cam = bpy.data.objects.get("PrevCam")
    if cam is None:
        cam = bpy.data.objects.new("PrevCam", bpy.data.cameras.new("PrevCam"))
        bpy.context.scene.collection.objects.link(cam)
    cam.data.lens = lens
    cam.data.clip_start = 0.01
    cam.location = cam_loc
    look_at(cam, target)
    bpy.context.scene.camera = cam
    bpy.context.scene.render.filepath = path
    bpy.ops.render.render(write_still=True)
    print("RENDERED", path)
