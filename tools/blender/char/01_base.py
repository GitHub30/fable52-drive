"""Step 1: MPFB2 base human (female / young adult / asian, slim), default rig, body parts.
Run: blender -b -P 01_base.py    -> $CHAR_WORK/01_base.blend
"""
import bpy, os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import *
from bl_ext.user_default.mpfb.services.humanservice import HumanService
from bl_ext.user_default.mpfb.services.targetservice import TargetService
from bl_ext.user_default.mpfb.services.locationservice import LocationService

bpy.ops.wm.read_factory_settings(use_empty=True)
import addon_utils
addon_utils.enable("bl_ext.user_default.mpfb")

# NB: MakeHuman gender 0.0 = female, 1.0 = male. muscle 0.45 / weight 0.55 on the 1.68 m young female give a slender
# but healthy fashion-model build of BMI ~18 (~51 kg; see the volume estimate printed below).
macro = {"gender": float(os.environ.get("MH_GENDER", "0.0")), "age": 0.5, "muscle": float(os.environ.get("MH_MUSCLE", "0.45")),
         "weight": float(os.environ.get("MH_WEIGHT", "0.55")), "proportions": 0.75, "height": 0.6,
         "cupsize": 0.42, "firmness": 0.62, "race": {"asian": 1.0, "caucasian": 0.0, "african": 0.0}}
base = HumanService.create_human(mask_helpers=False, detailed_helpers=True, extra_vertex_groups=True,
                                 feet_on_ground=True, scale=0.1, macro_detail_dict=macro)
base.name = "akari_body"

# face / body detail targets (name -> weight); tuned by looking at renders against the reference
TARGETS = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "face_targets.json")))
tdir = LocationService.get_mpfb_data("targets")
index = {}
for root, _, files in os.walk(tdir):
    for f in files:
        if f.endswith(".target.gz") or f.endswith(".target"):
            index[f.split(".target")[0]] = os.path.join(root, f)
for name, w in TARGETS.items():
    if name.startswith("_") or abs(w) < 1e-4:
        continue
    names = [name]
    if name.startswith("lr-"):   # symmetric shorthand
        names = ["l-" + name[3:], "r-" + name[3:]]
    for n in names:
        TargetService.load_target(base, index[n], weight=w, name=n)

rig = HumanService.add_builtin_rig(base, "default", import_weights=True)
rig.name = "akari_rig"

def add(kind, rel, **kw):
    path = os.path.join(USERDATA, rel)
    o = HumanService.add_mhclo_asset(path, base, asset_type=kind, subdiv_levels=0, material_type="MAKESKIN", **kw)
    return o

eyes = add("Eyes", "eyes/high-poly/high-poly.mhclo")
lashes = add("Eyelashes", "eyelashes/eyelashes02/eyelashes02.mhclo")
brows = add("Eyebrows", "eyebrows/eyebrow006/eyebrow006.mhclo")
teeth = add("Teeth", "teeth/teeth_base/teeth_base.mhclo")
tongue = add("Tongue", "tongue/tongue01/tongue01.mhclo")
hair = add("Hair", "hair/ponytail01/ponytail01.mhclo")
shoes = add("Clothes", "clothes/shoes05/shoes05.mhclo")
suit = add("Clothes", "clothes/female_casualsuit01/female_casualsuit01.mhclo")
for o, n in ((eyes, "eyes"), (lashes, "lashes"), (brows, "brows"), (teeth, "teeth"), (tongue, "tongue"),
             (hair, "mh_hair"), (shoes, "mh_shoes"), (suit, "mh_suit")):
    o.name = "akari_" + n

HumanService.set_character_skin(os.path.join(USERDATA, "skins/young_asian_female/young_asian_female.mhmat"),
                                base, skin_type="MAKESKIN", material_instances=False)
# eye material
try:
    from bl_ext.user_default.mpfb.services.materialservice import MaterialService
    from bl_ext.user_default.mpfb.entities.material.makeskinmaterial import MakeSkinMaterial
    MaterialService.delete_all_materials(eyes)
    m = MakeSkinMaterial()
    m.populate_from_mhmat(os.path.join(USERDATA, "eyes/materials/brown.mhmat"))
    bm = MaterialService.create_empty_material("akari_eye_prev", eyes)
    m.apply_node_tree(bm)
except Exception as e:
    print("EYE MATERIAL FAIL", e)

# uniform scale to 1.68 m (body verts only)
bpy.context.view_layer.update()
vg = base.vertex_groups["body"].index
zs = [v.co.z for v in base.data.vertices if any(g.group == vg for g in v.groups)]
h = max(zs) - min(zs)
print("HEIGHT before scale", h)
s = 1.68 / h
rig.scale = (s, s, s)
bpy.context.view_layer.update()
bpy.ops.object.select_all(action='DESELECT')
for o in bpy.data.objects:
    o.select_set(True)
bpy.context.view_layer.objects.active = rig
# apply scale on rig & children
bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
import bmesh
masks = [m for m in base.modifiers if m.type == 'MASK']
for m in masks: m.show_viewport = False
bm = bmesh.new(); bm.from_object(base, bpy.context.evaluated_depsgraph_get())
for m in masks: m.show_viewport = True
gi = base.vertex_groups["body"].index
keep = [v for v in base.data.vertices if any(g.group == gi for g in v.groups)]
keep = set(v.index for v in keep); bm.verts.ensure_lookup_table()
bmesh.ops.delete(bm, geom=[v for v in bm.verts if v.index not in keep], context='VERTS')
bmesh.ops.holes_fill(bm, edges=[e for e in bm.edges if e.is_boundary], sides=0)
bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
bm.transform(base.matrix_world)
vol = abs(bm.calc_volume(signed=True)); bm.free()
print("BODY volume %.4f m3 -> mass ~%.1f kg, BMI ~%.1f" % (vol, vol * 1010, vol * 1010 / 1.68 ** 2))
print("OBJECTS", [(o.name, o.type, len(o.data.vertices) if o.type == 'MESH' else 0) for o in bpy.data.objects])
bpy.ops.file.pack_all()
bpy.ops.wm.save_as_mainfile(filepath=os.path.join(WORK, "01_base.blend"))
