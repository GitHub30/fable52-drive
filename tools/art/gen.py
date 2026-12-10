#!/usr/bin/env python3
"""Generate raw art with the Gemini image model ("Nano Banana 3").

Usage:  GEMINI_IMAGE_KEY=... python3 tools/art/gen.py <name> [<name> ...]   (or `all`)
Raw outputs go to $ART_RAW (default /tmp/art/raw/<name>.png); existing files are skipped
unless --force is given.  Post-processing is done by textures.py / brand.py / refs.py.
The API key is read from the environment only - never store it in the repo.
"""
import base64, io, json, os, sys, time, urllib.request, urllib.error
from PIL import Image

MODEL = os.environ.get("GEMINI_IMAGE_MODEL", "gemini-nano-banana-3")
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
RAW = os.environ.get("ART_RAW", "/tmp/art/raw")

AKARI = ("an original fictional Japanese woman aged 22 named Akari (not a likeness of any real person or "
         "celebrity): slim fashion-model build, about 168 cm tall, oval face, warm dark-brown eyes, natural "
         "light makeup, dark chestnut-brown hair tied in a high ponytail with soft side bangs, wearing a casual "
         "cream-coloured knit top, slim blue jeans and plain white sneakers with no logos")

TOPDOWN = ("Seamless tileable PBR albedo texture photograph, shot perfectly top-down (orthographic, camera "
           "looking straight down), completely flat even overcast lighting, no cast shadows, no vignette, no "
           "perspective, uniform density and brightness across the entire frame from edge to edge, no objects, "
           "no text, no borders. Subject: ")

FACADE = ("Seamless tileable architectural facade texture, photorealistic. Strictly orthographic, perfectly "
          "frontal elevation view (no perspective, no vanishing points, like an architect's elevation "
          "photo-texture), flat even overcast lighting, no cast shadows. The wall fills the ENTIRE square "
          "image edge to edge: no sky, no ground, no street, no roof line, no building edges, no people, no "
          "trees, no signage, no text, no logos. The image shows EXACTLY 4 storeys (4 identical horizontal rows) "
          "and EXACTLY 4 window bays (4 identical vertical columns), i.e. a regular 4x4 grid of identical "
          "units, each unit occupying exactly one quarter of the image width and one quarter of the image "
          "height, with the grid lines aligned so that the texture repeats seamlessly left-right and "
          "top-bottom. The windows are unlit daytime glass, clearly darker than the wall. Subject: ")

# name -> dict(prompt, aspect (optional), refs (optional list of raw names passed as inline images))
JOBS = {
    # ---------- C. character reference sheet ----------
    "akari_front": dict(aspect="9:16", prompt=(
        "Photorealistic character reference sheet photo for a 3D modeller: FRONT view, full body from head to "
        "toe, of " + AKARI + ". She stands perfectly straight facing the camera in a symmetric A-pose (arms "
        "straight, held about 35 degrees away from the body, palms facing the thighs, fingers relaxed, feet "
        "shoulder-width apart, toes forward), neutral relaxed expression with closed mouth. Orthographic-like "
        "long telephoto lens, camera at waist height, no perspective distortion. Flat, even, shadowless studio "
        "lighting. Plain seamless mid-grey background, no props, no text, no watermark. The whole figure "
        "including the top of the ponytail and the soles of the shoes is inside the frame with a small margin.")),
    "akari_side": dict(aspect="9:16", refs=["akari_front"], prompt=(
        "Using the attached front-view reference photo of the same woman (identical face, hair, clothes, "
        "proportions), produce the matching SIDE view for a 3D modelling turnaround: exact 90-degree left "
        "profile, full body from head to toe, standing perfectly straight, arms hanging straight down slightly "
        "away from the torso, looking straight ahead, high ponytail clearly visible in profile. Same scale as "
        "the front view, orthographic-like telephoto lens, camera at waist height, flat even shadowless studio "
        "lighting, plain seamless mid-grey background, no props, no text. Photorealistic. The whole figure is "
        "inside the frame with a small margin.")),
    "akari_face": dict(aspect="1:1", refs=["akari_front"], prompt=(
        "Using the attached reference photo of the same woman (identical face and hair), produce a "
        "photorealistic, perfectly frontal, symmetric face close-up usable as a face texture reference for 3D "
        "modelling: head exactly facing the camera, eyes open looking into the lens, neutral expression, mouth "
        "closed, hair pulled back into the high ponytail so that forehead edges, both ears and jawline are "
        "visible (only thin side bangs). Completely flat, even, shadowless frontal lighting (ring-light / "
        "cross-polarised look, no specular highlights, no shadows under nose or chin), telephoto lens with no "
        "distortion, plain mid-grey background. The head from the top of the hair to the base of the neck fills "
        "the frame, cream knit collar just visible. No text.")),

    # ---------- A. tileable ground materials ----------
    "map_asphalt": dict(prompt=TOPDOWN + (
        "fine-grained dark grey urban road asphalt as used on Japanese city streets, small uniform aggregate, "
        "clean and dry, no road markings, no cracks, no patches, no manholes, no oil stains. About 3 metres "
        "across.")),
    "map_sidewalk": dict(prompt=TOPDOWN + (
        "Japanese city sidewalk paved with small rectangular interlocking concrete pavers (about 10 cm x 20 cm "
        "each) laid in a regular herringbone pattern, light grey with slightly warm beige tones, thin sand "
        "joints, clean, no tactile paving, no manholes, no kerb, no leaves. About 3 metres across, pattern "
        "perfectly regular and aligned to the image axes.")),
    "map_concrete": dict(prompt=TOPDOWN + (
        "smooth cast-in-place architectural concrete surface, light-medium grey, very fine texture with faint "
        "mottling, divided by subtle thin straight panel seams into a regular 2 x 2 grid of equal square "
        "panels (seams exactly along the image centre lines and image edges), no tie holes, no stains, no "
        "cracks.")),
    "map_grass": dict(prompt=TOPDOWN + (
        "short, dense, well-kept green park lawn grass, evenly mown, uniform natural green, no flowers, no "
        "bare soil, no leaves, no paths. About 2 metres across.")),
    "map_water": dict(prompt=TOPDOWN + (
        "dark calm urban river water surface, deep green-blue-grey, small subtle uniform wind ripples, no "
        "reflections of buildings or sky highlights, no sun glints, no foam, no debris, no shore. About 6 "
        "metres across.")),
    "map_roof": dict(prompt=TOPDOWN + (
        "flat commercial building rooftop seen from directly above (aerial orthophoto): grey waterproofing "
        "membrane sheet with faint straight sheet seams, subtle weathering and faint water stains, uniform "
        "medium grey overall; at most two tiny low square vent caps. No parapet, no roof edges, no large "
        "equipment, no shadows. About 12 metres across.")),

    # ---------- A. facades ----------
    "map_facade_glass": dict(prompt=FACADE + (
        "modern high-rise glass curtain wall, cool blue-grey slightly reflective glazing with thin silver "
        "aluminium mullions and a narrow opaque grey spandrel band at every floor line, like a contemporary "
        "Osaka office tower. Each of the 4x4 units is one large glass panel between mullions.")),
    "map_facade_office": dict(prompt=FACADE + (
        "Japanese office building from the 1990s, wall clad in small light beige-grey ceramic tiles, with a "
        "regular grid of identical rectangular horizontal aluminium-framed windows (dark grey glass), one "
        "window per unit, each window centred in its unit and surrounded by tile wall on all four sides.")),
    "map_facade_retail": dict(prompt=FACADE + (
        "Japanese department store upper wall: large smooth cream-coloured stone and metal cladding panels "
        "with fine joints, mostly solid wall, with one tall narrow vertical dark window slot centred in each "
        "unit, surrounded by cream panel on all four sides. Elegant and plain.")),
    "map_facade_brick": dict(prompt=FACADE + (
        "older Japanese mixed-use building from the 1970s clad in small brown glazed ceramic tiles "
        "(brick-like), slightly weathered, with one small aluminium-framed sliding window (dark glass) "
        "centred in each unit and surrounded by brown tile on all four sides, and a small white wall-mounted "
        "air-conditioner outdoor unit under some of the windows.")),
    "map_facade_apartment": dict(prompt=FACADE + (
        "Japanese 'mansion' apartment block: each unit is one balcony bay with a continuous off-white "
        "concrete balcony slab edge and a light grey solid balcony parapet across the lower part, and above "
        "it a wide dark sliding glass door with aluminium frame; thin off-white concrete partition walls "
        "between bays. No laundry, no plants, no people.")),

    # ---------- B. brand art ----------
    "icon": dict(prompt=(
        "Flat modern vector-style app icon illustration, square, full-bleed (no rounded corners, no border, "
        "no drop shadow frame): vivid smooth diagonal gradient background from coral red-pink (top-left) to "
        "warm amber yellow (bottom-right). In the centre a bold simple white three-spoke steering wheel. "
        "Overlapping the wheel's upper right, a minimal dark navy side-profile silhouette of a young woman's "
        "head with a high bouncy ponytail. In the background, lower left, a subtle simplified red Ferris "
        "wheel outline motif slightly darker than the background. Clean geometric shapes, thick lines, "
        "strong contrast, all important elements within the central 70% of the image, no text, no letters, "
        "no logos.")),
    "keyart": dict(aspect="16:9", prompt=(
        "Photorealistic cinematic photograph taken from the front passenger seat (left seat) of a compact "
        "Japanese right-hand-drive hatchback car at golden hour in Umeda, Osaka. On the RIGHT side of the "
        "frame, in the driver's seat behind the steering wheel (steering wheel is on the right side of the "
        "car), sits " + AKARI + ", seat belt on, gripping the steering wheel tightly with both hands at ten "
        "and two, glancing toward the camera with a nervous but charming smile. Through the wide windscreen, "
        "occupying the LEFT and centre of the frame: a city street leading to a large red Ferris wheel on "
        "top of a red commercial building and tall Umeda glass skyscrapers glowing in warm low sunlight, soft "
        "bokeh. The LEFT THIRD of the image is calm and uncluttered (plain dark dashboard below, soft "
        "defocused sky and buildings above) to leave space for a title. Generic unbranded car interior: no "
        "logos, no brand marks, no emblem on the steering wheel, no text, no readable signs. Warm rim light "
        "on her hair, shallow depth of field, 28 mm lens, high detail, natural skin.")),
    "portrait": dict(aspect="1:1", refs=["keyart"], prompt=(
        "Photorealistic head-and-shoulders portrait of the same woman as the driver in the attached image "
        "(identical face and hairstyle): " + AKARI + ". Friendly lively expression, bright open smile, "
        "looking at the camera, head slightly tilted, high ponytail visible. Soft natural daylight, plain "
        "neutral light warm-grey background, shallow depth of field, 85 mm lens. Face centred, head and "
        "shoulders fill the square frame with a little headroom. No text, no logos.")),
}


def call(prompt, refs=(), aspect=None):
    key = os.environ.get("GEMINI_IMAGE_KEY")
    if not key:
        sys.exit("GEMINI_IMAGE_KEY is not set")
    parts = []
    for r in refs:
        im = Image.open(os.path.join(RAW, r + ".png")).convert("RGB")
        im.thumbnail((1280, 1280))
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=90)
        parts.append({"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode()}})
    parts.append({"text": prompt})
    body = {"contents": [{"parts": parts}]}
    if aspect:
        body["generationConfig"] = {"imageConfig": {"aspectRatio": aspect}}
    req = urllib.request.Request(URL, data=json.dumps(body).encode(),
                                 headers={"x-goog-api-key": key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            resp = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"HTTP {e.code}: {e.read().decode()[:600]}")
    for cand in resp.get("candidates", []):
        for p in cand.get("content", {}).get("parts", []):
            d = p.get("inlineData") or p.get("inline_data")
            if d:
                return Image.open(io.BytesIO(base64.b64decode(d["data"])))
    raise RuntimeError("no image in response: " + json.dumps(resp)[:600])


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    force = "--force" in sys.argv
    names = list(JOBS) if args == ["all"] else args
    os.makedirs(RAW, exist_ok=True)
    for n in names:
        out = os.path.join(RAW, n + ".png")
        if os.path.exists(out) and not force:
            print("skip", n); continue
        job = JOBS[n]
        t = time.time()
        try:
            im = call(job["prompt"], job.get("refs", ()), job.get("aspect"))
        except RuntimeError as e:
            if job.get("aspect") and "HTTP 400" in str(e):   # imageConfig unsupported -> square + crop later
                print("  aspect rejected, retrying square:", str(e)[:200])
                im = call(job["prompt"], job.get("refs", ()), None)
            else:
                print("FAIL", n, e); continue
        im.save(out)
        print(f"ok {n} {im.size} {im.mode} {time.time()-t:.0f}s")


if __name__ == "__main__":
    main()
