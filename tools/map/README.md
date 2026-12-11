# Umeda map pipeline (`tools/map`)

Builds everything in `web/assets/map/` for the playable bbox (lat 34.5780..34.7580, lon 135.3950..135.5920,
≈18 km × 20 km: the whole of Osaka-shi, from the bay islands to Tsurumi, Higashiyodogawa to Hirano / Sumiyoshi) from
open data only. Formats follow `docs/CONTRACT.md`. `UMEDA_SMALL=1` builds the old 1.65 km Umeda-only bbox.

The ground / city / infra meshes are cut into 800 m streaming tiles: `tiles/{ground,city,infra}_{tx}_{tz}.umsq.gz`
(gzip of the quantised UMSQ form of UMSH, which the engine expands back to UMSH; tile (tx, tz) covers
x ∈ [tx·800, tx·800+800), z likewise) listed in `tiles/index.json` (`format: "umsq"`), with their materials in the
usual `{name}.json` sidecar. Building colliders are per tile too (`tiles/col_{tx}_{tz}.bin.gz`, COLU version 2: the
polygons a drivable lane runs through are already removed). The engine loads the tiles within 1.0 / 1.3 / 1.7 km of the car (quality low / medium /
high) and drops them again past +450 m. The HUD minimap uses `tiles/mm_{tx}_{tz}.webp` (1.25 m/px) over the overview
`minimap.webp`. Signals, lamps and trees are drawn from pools of the nearest ones. Street names take their readings and
translations from OSM (`name:ja-Hira`, `name:en`, ...) where `names.py` has none.

## Re-running: the whole city (chunked)

```sh
pip install numpy shapely Pillow mapbox_earcut DracoPy osmium
cd tools/map
python3 fetch_osm.py --parts      # Overpass, 49 pieces (osm_part_j_i.json); slow mirrors: also run a second copy with --reverse
python3 pbf_parts.py kansai-latest.osm.pbf   # or cut the missing pieces out of an extract (download.openstreetmap.fr / Geofabrik)
python3 fetch_plateau.py && python3 fetch_dem.py
python3 run_city.py --jobs 2      # ≈ 1.5 h on 4 cores, < 6 GB RAM
```
The city does not fit in memory at once, so `run_city.py` cuts it into 20 regions of 6 × 6 tiles. A region is built
with `UMEDA_BBOX` = its tiles + 400 m of context, `UMEDA_CORE` = its own tiles (the only ones written) and `UMEDA_WORK` =
its own pickle dir: parse_plateau + prep_buildings per region; build_roads (the whole network) and build_areas
(multipolygon relations and the sea, which a region only sees in part) once; then build_ground / build_city /
build_infra / build_meta per region; finally `build_meta.py --global` (props, POIs, spawn, the overview minimap stitched
from the tile images, map.json), fix_signals and validate. `--from B|C|D` resumes, `--only r_i_j,...` rebuilds regions.

## Re-running: a small box

```sh
pip install numpy shapely Pillow mapbox_earcut DracoPy
tools/map/run_all.sh          # ≈ 25 min on 4 cores, < 2 GB RAM; downloads (~1.6 GB) are cached in /tmp/umeda
```
`UMEDA_CACHE=/some/dir` moves the cache. Delete the cache to force fresh downloads.

| step | script | what it does |
|---|---|---|
| 1 | `fetch_osm.py` | one Overpass query (4 mirrors tried in turn) → `osm.json` |
| 2 | `fetch_plateau.py` | PLATEAU data-catalog API → Osaka-shi 2025 building 3D Tiles; downloads only the leaf `.b3dm` tiles that overlap the bbox (Kita-ku LOD2 no-texture 27 tiles ≈ 88 MB, Fukushima-ku LOD1 2 tiles ≈ 10 MB) |
| 3 | `fetch_dem.py` | 国土地理院 `dem5a_png` z15 tiles → terrain statistics only |
| 4 | `parse_plateau.py` | b3dm → Draco glTF → ECEF(+CESIUM_RTC) → local metres, split per building (batch table: gml id, name, usage, class, measuredHeight, LOD) |
| 5 | `prep_buildings.py` | footprints from the meshes (ground faces / full projection), OSM tag join, list of OSM buildings PLATEAU does not have |
| 6 | `build_roads.py` | drivable graph → `roads.bin`, road-surface polygons, list of elevated ways |
| 7 | `build_ground.py` | `ground.umsh` (asphalt, kerbs, sidewalks, filler, green, water, rail beds, lane markings, stop lines, zebra crossings) |
| 8 | `build_city.py` + `landmarks.py` | `city.umsh`, `ferris.umsh`, `colliders.bin` |
| 9 | `build_infra.py` | `infra.umsh` (expressway / Shin-Midosuji / Route 176 viaducts, railway viaducts, pedestrian bridges, piers) |
| 10 | `build_meta.py` + `names.py` | `props.json`, `pois.json`, `map.json`, `minimap.webp` |
| 11 | `validate.py` | parses every output per the contract, prints sizes / triangle counts, writes `/tmp/umeda/debug_final.png` |

`preview.py out.png cx cz radius azimuth elevation ground city infra ferris` renders an oblique software preview of the
final UMSH files (azimuth 0 = camera in the south looking north).

## Outputs

* `ground.umsh` – y = 0 carriageway, y = 0.12 everything else (kerb faces along the carriageway edge), markings at y = 0.015.
  Materials: `asphalt`, `sidewalk`, `concrete`, `grass`, `water`, `kerb`, `rail_bed`, `marking_white`, `marking_yellow`, `rail_steel`.
* `city.umsh` – buildings; materials `facade_{glass,office,retail,brick,apartment}` (kind `window`, textures `map_facade_*`),
  `roof` (`map_roof`), `structure` (`map_concrete`), untextured `steel_red/steel_white/dark_metal`.
  Wall UVs: u = metres along the wall / 12.8, v = metres below the building top / 12.8. Vertex colour = per-building tint × street-level AO.
* `infra.umsh` – elevated, non-drivable structures (not in the road graph, no colliders).
* `ferris.umsh` – HEP FIVE wheel centred on its hub at the origin; `map.json.ferris = {mesh,x,y,z,radius,axis}` (rotate about `axis`, then translate).
* `roads.bin`, `colliders.bin`, `map.json`, `pois.json` – as in the contract. Extra keys: `map.json.spawn.edge`, `map.json.props`,
  `pois[].target` (the real location of the place; `x,z` is the arrival point on the carriageway next to it) and `pois[].edge`.
* `props.json` – `signals[{x,z,headingDeg,node,edge}]` (one per approach, far-left corner; `headingDeg` = compass direction the lamps face),
  `trees[{x,z,h,kind?}]`, `lamps[{x,z,headingDeg}]` (`headingDeg` = arm direction, towards the carriageway).
* `minimap.webp` – 2048², north up, covers exactly `map.json.bounds`.

## Sources and licences

* **OpenStreetMap** © OpenStreetMap contributors, ODbL 1.0 – roads (geometry, lanes, oneway, maxspeed, names), traffic signals, crossings,
  railways, footbridges, water, parks/green, trees, building names/types, and the ~200 buildings PLATEAU does not contain (newer towers etc.).
* **PLATEAU** (国土交通省 Project PLATEAU, 大阪市 2025 年度 3D 都市モデル, CC BY 4.0 / 政府標準利用規約) – building geometry:
  LOD2 meshes (real roof shapes) for ≈1,200 buildings, LOD1 (surveyed footprint × measured height) for ≈3,100.
* **国土地理院** 基盤地図情報 数値標高モデル (dem5a 標高タイル) – terrain check only: the bbox is −0.8 … +4.3 m (1st–99th percentile, median 0.7 m;
  raw min/max −3.3 / +8.3 m on railway embankments and underpasses), so the ground is modelled flat at Y = 0.
* No Google Maps / Street View data was used.

## Precision actually achieved

* Building footprints / heights: PLATEAU survey grade (map level 2500 ≈ ±1.75 m plan, heights from airborne LiDAR, ≈ ±1 m).
  Every building is shifted vertically so that its lowest vertex sits on Y = 0.
* Road centre lines: OSM (typically 1–3 m). Carriageway widths are **derived**, not surveyed: `width` tag → else lanes × 3.0–3.25 m + margin →
  else class default, then narrowed where the real PLATEAU building-to-building clearance is smaller. Lane markings are procedural from the lane count.
* Elevated decks use nominal heights per OSM `layer` (6.5 / 12.5 / 18 m roads, 7 / 11.5 m rail) with slope-limited ramps – not surveyed.
* Hand-authored: HEP FIVE wheel (75 m, top 106 m; position/orientation taken from the PLATEAU LOD2 slab it replaces), Osaka Station great roof
  (PLATEAU only has a 49 m LOD1 block), Osaka Maru Building cylinder (demolished for rebuilding in the 2025 data; re-created as the classic 124 m tower).
