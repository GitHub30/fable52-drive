# Shared contract (all pipelines and the engine follow this)

Game: 「関西美女に運転を教える」 / "Teach a Kansai Beauty to Drive" — original game. The player sits in the
PASSENGER seat (left seat, Japan = right-hand drive) of a compact car and coaches an AI driver
("あかり / Akari", 22, from Osaka, speaks Kansai dialect) by voice (Gemini Live) through the real
Osaka Station / Umeda area. Original character, original car design (no real brands/logos), original art.

Site root = `web/` (static, deployed to GitHub Pages under a sub-path: **all URLs must be relative**).

```
web/index.html, css/, js/, sw.js, manifest.webmanifest ...   -> WEB agent
web/engine/                                                   -> engine (main agent) — do not touch
web/assets/map/                                               -> MAP agent
web/assets/models/                                            -> CAR / CHAR agents
web/assets/tex/                                               -> textures (prefix by owner: map_*, car_*, chr_*)
web/icons/, web/og.jpg                                        -> ART agent
engine-rs/                                                    -> Rust wasm crate (main agent) — do not touch
tools/<owner>/                                                -> pipeline scripts (reproducible, committed)
```
Never commit API keys into tools/ scripts: read them from env vars (`GEMINI_IMAGE_KEY`, etc.).
Do not run `git commit` / `git push`; the main agent does that. Machine has only 2 cores / 7 GB RAM and
other agents are working in parallel: be frugal, no huge downloads kept on disk (use /tmp, clean up).

## World coordinates
- Metres. **X = east, Y = up, Z = south** (so north is −Z). Right-handed.
- Origin (0,0,0) = lat **34.702485**, lon **135.495951** (Osaka Station), ground Y = 0.
- Local tangent-plane projection: `x = (lon-lon0) * 111320 * cos(lat0)`, `z = -(lat-lat0) * 110940`.
- Playable bbox: lat 34.6950..34.7100, lon 135.4870..135.5050 (≈1.65 km × 1.66 km).

## Model-space convention (car, character)
- Metres, Y up, **+Z = forward** (direction the car drives / character faces), **+X = the model's LEFT**.
- Car origin: on the ground, centre of the wheelbase, centred laterally.
- Japan RHD: driver sits at x < 0 (right side), passenger (the player camera) at x > 0 (left side).

## UMSH mesh file (little endian)
```
u32 magic   = 0x48534D55  (bytes 'U','M','S','H')
u32 version = 1
u32 flags   (bit0 = skinned)
u32 vertexCount, u32 indexCount, u32 submeshCount
submeshCount × { u32 indexStart, u32 indexCount, u32 materialIndex, f32 min[3], f32 max[3] }   (36 bytes)
vertexCount  × { f32 pos[3], f32 normal[3], f32 uv[2], u8 rgba[4] }                           (36 bytes)
if skinned: vertexCount × { u8 joints[4], u8 weights[4] }  (weights sum to 255)                (8 bytes)
indexCount × u32   (triangle list, counter-clockwise front faces seen from outside)
```
- `rgba` is a vertex colour multiplied with the material colour (use 255,255,255,255 if unused;
  bake ambient occlusion into it where cheap — it helps a lot).
- UVs: v=0 at top of image. For tiling textures UVs are in *texture repeats* (may exceed 0..1).
- Submeshes are the culling unit: give each a tight AABB. Big meshes (city) must be chunked spatially
  (~200 m grid × material). Keep ≤ 65k–300k triangles per file where possible.

Sidecar `<name>.json` next to every `<name>.umsh`:
```json
{
  "materials": [
    { "name": "body_paint", "kind": "opaque", "color": [r,g,b,a], "texture": "car_seat_fabric" | null,
      "roughness": 0.5, "metallic": 0.0, "emissive": [0,0,0] }
  ],
  "joints": [ { "name": "head", "parent": -1, "rest": [16 floats], "inverseBind": [16 floats] } ],
  "anchors": { "name": [x,y,z] }
}
```
- colours are linear RGB 0..1. `kind` ∈ `opaque | glass | window | emissive | skin | hair | cutout | paint` | mirror`.
  `mirror` glass shows a live reflection on medium/high quality (one render target per mirror: the car's
  `mirror_l`, `mirror_r` and `mirror_in` anchors) and falls back to polished metal on low.
  `window` = building facade whose texture alpha/brightness marks glass (engine lights windows at night);
  `glass` = alpha-blended transparent (car windows); `paint` = car clear-coat; `cutout` = alpha test.
- `texture` is a name → `web/assets/tex/<name>.webp`. **All textures are 1024×1024 WebP, sRGB**, quality ≈ 82,
  tileable unless they are unique unwraps. Keep the total texture count small (whole game ≤ ~28 layers:
  map ≤ 14, car ≤ 6, character ≤ 6).
- matrices are column-major 4×4 (glTF order). `rest` = local transform relative to parent in the
  exported pose, `inverseBind` = inverse of the joint's model-space bind matrix. Parents precede children.

## Road graph `web/assets/map/roads.bin` (little endian)
```
u32 magic = 0x53445255 ('U','R','D','S'), u32 version = 1
u32 nodeCount, u32 edgeCount, u32 pointCount, u32 reserved
nodeCount × { f32 x, f32 z, u32 flags }            flags bit0 = traffic signal at this node
edgeCount × { u32 a, u32 b, u32 pointStart, u32 pointCount, f32 width, u32 lanes, u32 oneway,
              f32 maxspeedKmh, u32 nameId, u32 klass }                                   (40 bytes)
pointCount × { f32 x, f32 z }
```
- Nodes are intersections / dead ends of the *drivable surface* network; edges are split at nodes.
  Edge polyline runs a→b and includes both end points (points[pointStart] == node a position).
- `oneway`=1 means traffic flows a→b only. `lanes` = total lanes (both directions). `width` = carriageway metres.
- `klass`: 0 trunk/primary, 1 secondary, 2 tertiary, 3 residential/unclassified/service-like.
- `nameId` indexes `streetNames` in map.json (0 = unnamed).
- Exclude motorways (Hanshin Expressway), tunnels and anything not at ground level from the graph. The graph
  must be one connected component (drop small islands) and geometrically match the rendered road mesh.

## Colliders `web/assets/map/colliders.bin`
```
u32 magic = 0x4C4F4355 ('U','C','O','L'), u32 version = 1, u32 polyCount, u32 pointCount
polyCount × { u32 pointStart, u32 pointCount, f32 height, f32 minX, f32 minZ, f32 maxX, f32 maxZ }  (28 bytes)
pointCount × { f32 x, f32 z }
```
Building footprint outer rings (simplified, ≤ ~24 points each), only parts that touch the ground.

## `web/assets/map/map.json`
```json
{ "origin": {"lat":34.702485,"lon":135.495951},
  "bounds": {"minX":..,"maxX":..,"minZ":..,"maxZ":..},
  "streetNames": ["", {"ja":"御堂筋","en":"Midosuji", "zh":"..","ko":"..","vi":".."}, ...],
  "minimap": {"file":"minimap.webp","minX":..,"maxX":..,"minZ":..,"maxZ":..},
  "meshes": ["ground","city", ...],
  "spawn": {"x":..,"z":..,"headingDeg":..},
  "attribution": "© OpenStreetMap contributors (ODbL) / 国土交通省 PLATEAU / 国土地理院" }
```
`web/assets/map/pois.json`: `[{"id":"hep_five","kind":"landmark","x":..,"z":..,"name":{"ja":..,"en":..,"zh":..,"ko":..,"vi":..}}]`

## Engine JS API (provided by `web/engine/engine.js`, ES module, loaded lazily after the player presses Start)
```js
import { createEngine } from './engine/engine.js';
const eng = await createEngine(canvas, {
  assetsBase: 'assets/',            // relative URL
  quality: 'auto',                  // 'low' | 'medium' | 'high' | 'auto'
  onProgress(fraction, label) {},   // loading progress 0..1
  onEvent(ev) {},                   // see events
});                                 // rejects with err.code === 'NO_WEBGPU' when WebGPU is unavailable
eng.start(); eng.pause(); eng.resume(); eng.dispose();
eng.resize();                        // call after canvas CSS size changes (engine also observes)
eng.command(name, arg)               // coach instruction to the AI driver -> { ok:boolean, message:string }
eng.setOverride({ steer, brake })    // player grabs wheel (steer −1..1 or null) / pulls handbrake (0..1)
eng.look(dxPixels, dyPixels)         // look around from the passenger seat (drag, or pointer-lock mouse movement)
eng.setCamera('passenger'|'chase'|'hood'|'orbit')
eng.setTimeOfDay(hours)              // 0..24
eng.setQuality(q)
eng.setDestination(poiId | null)     // route guidance target
eng.respawn(x?, z?, headingDeg?)     // car back to the map spawn (or given point), parked, destination cleared
eng.setVoiceLevel(0..1)              // current TTS loudness → mouth / head animation
eng.getState()  // { speedKmh, limitKmh, gear:'P'|'D'|'R', signal:'off'|'left'|'right'|'hazard', steer,
                //   pos:[x,z], headingDeg (0 = north, clockwise), street:{ja,en,..}|null,
                //   light:'none'|'green'|'yellow'|'red', lightDistance, nextTurn:'left'|'right'|'straight'|null,
                //   intersectionDistance, dest:{id,distance,bearingDeg}|null, score, stress (0..1 driver panic),
                //   timeOfDay, fps }
eng.pois         // parsed pois.json
eng.mapInfo      // parsed map.json
```
Commands (`eng.command`): `start`, `stop`, `emergency_stop`, `set_speed` (km/h number), `faster`, `slower`,
`turn_left`, `turn_right`, `go_straight` (apply at the next intersection), `u_turn`, `pull_over`,
`reverse` (metres, default 5), `signal` ('left'|'right'|'hazard'|'off' — 'off' returns to automatic indicators), `horn`, `lights` (true/false),
`navigate_to` (poiId — she follows the route by herself), `look_at` ('player'|'road'),
`emote` ('happy'|'scared'|'angry'|'neutral'|'proud').

Traffic is solid: NPCs never drive through each other or the player's car (they queue, yield at junctions,
and a car stuck in a deadlock is removed out of the player's sight). `score` is not clamped at 0, so a
penalty always shows up in a mission's score delta. `respawn()` also resets the driver state (pending turn,
set speed, indicators, three-point turn). `setDestination()` with a new target keeps navigation running.
NPC instance tint.a = 1.25 + 0.02 × (braking + 2 × indicator), indicator 0 off / 1 left / 2 right.

Events (`onEvent`): `{type:'ready'}`, `{type:'collision', severity:0..1, with:'building'|'car'}`,
`{type:'near_miss'}`, `{type:'red_light_ahead', distance}`, `{type:'red_light_run'}`,
`{type:'speeding', speedKmh, limitKmh}`, `{type:'arrived', poiId}`, `{type:'turn_done', dir}`,
`{type:'stopped'}`, `{type:'street_changed', street}`, `{type:'score', delta, reason, total}`,
`{type:'wrong_way'}`, `{type:'stalled'}` (stopped for long with no instruction).

## Data-source rules
- Allowed: OpenStreetMap (ODbL, attribute), PLATEAU (国土交通省, CC BY 4.0 / 政府標準利用規約), 国土地理院 tiles
  (attribute). **Do not scrape Google Maps / Street View imagery or geometry** (ToS) — use them at most as a
  human-visual reference for what a landmark looks like.
