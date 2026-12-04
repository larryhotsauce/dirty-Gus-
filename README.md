# Saugus, MA for Assetto Corsa: data + build pipeline (phase 1)

Fully scripted: `pipeline/run_all.sh` downloads everything from public sources and builds an FBX ready for KsEditor.
No accounts or paid data. Coordinates: NAD83(2011) / UTM 19N (EPSG:6348), metres; the FBX is shifted to a local
origin near the town centre (see `out/saugus_origin.txt`).

## Sources
| Data | Source | Notes |
|---|---|---|
| Town line | MassGIS TOWNSSURVEY_POLYM | 29.4 km², clipped data uses a 400 m buffer |
| Terrain | MassGIS 2021 lidar bare-earth DEM (USGS QL1) | 0.5 m, NAVD88 m, 30 tiles |
| Imagery | MassGIS 2025 orthophotos | 15 cm source, mosaicked at 0.3 m; textures baked at 0.5 m/px |
| Roads (geometry, lanes, widths) | MassDOT Road Inventory (via MassGIS) | lanes, surface width, shoulders, medians, ramps |
| OSM roads, buildings, land use, water | Overture Maps 2026-11-18 (OSM-derived) | OSM servers are blocked from the build box; Overture keeps OSM way ids |

## Steps
1. `01_boundary.py` town polygon, AOI, neighbouring towns
2. `02_dem.py` lidar DEM mosaic -> `dem_05m.tif`, `dem_1m.tif`
3. `03_ortho.py` orthophoto mosaic -> `ortho_0.3m.tif`
4. `04_vectors.py` MassDOT roads + Overture layers
5. `05_barriers.py` every drivable road crossing the town line, plus every Route 1 ramp -> `out/barriers.{geojson,csv}`
6. `10_road_network.py` drivable centerlines with widths, one dissolved road-surface polygon, smoothed DEM
7. `11_barrier_lines.py` barrier points -> barrier lines spanning the full paved width (handles divided Route 1)
8. `pipeline/blender/build_track.py` headless Blender (bpy 5.3): 500 m chunks, road and terrain triangulated separately
   (shared edges, no z-fighting), draped on the DEM, orthophoto UVs per chunk, jersey barriers, invisible town-line wall,
   AC empties. `--window minx,miny,maxx,maxy` for quick test builds, `--ramps` to also block Route 1 ramps.

## Object naming (Assetto Corsa)
- `1ROAD_cXX_YY` drivable asphalt, `1GRASS_cXX_YY` terrain, `1WALL_Bnnn` jersey barriers,
  `1WALL_TOWNLINE_nn` invisible wall along the town line (set to not render in KsEditor)
- `AC_START_0`, `AC_PIT_0`, `AC_HOTLAP_START_0`, `AC_TIME_0_L/R` placed on Route 1 northbound
- Every mesh is under 60k vertices (KN5 limit)

## Phase 2 additions (v0.2)
- `12_bridges.py`: 16 road bridges rebuilt (the lidar is bridge-removed). OSM bridge flags are matched to MassDOT centerlines, and each deck is a cubic profile between the approach grades. Every overpass gets about 6 m of clearance (report: `out/bridges.csv`). Decks get parapets (`1WALL_BRnnn_L/R`), slabs and abutments.
- Graded terrain: dense within 15 m of roads, coarse beyond. 6.4M -> 2.3M triangles (`--terrain-area`, `--far-area`, `--near-m`, `--edge-m`).
- `14_markings.py`: 162 km of lane markings from MassDOT lane counts, and a procedural asphalt texture on all roads.
- 12 spawn and pit slots on Route 1 NB, plus two timing lines.
- `20_ac_track_folder.py`: AC track folder (ui, map.png + map.ini) and a KsEditor input folder. See `KSEDITOR_GUIDE.md`.

## v0.3 additions
- `15_surfaces.py`: road material per segment from the MassDOT surface type and road class, corrected by OSM `surface` tags where MassDOT is stale (6 classes: new, arterial and worn asphalt, chip-seal, gravel, dirt). Curbs and sidewalks come from MassDOT CURB and sidewalk widths: 178 km of 15 cm granite curb and 0.21 km² of concrete sidewalk.
- `textures.py`: procedural tileable textures (asphalt grades with sealed cracks and patches, chip-seal, gravel, dirt, jointed concrete, granite).
- Physics: `1WORN`, `1CHIPSEAL`, `1GRAVEL`, `1DIRT`, `1CURB`, `1SIDEWALK` with a matching `data/surfaces.ini`.
- Terrain meshing switched to a graded hex grid with constrained Delaunay, which is faster and can't hang. The full town is 2.1M triangles.

## v0.4 additions
- `16_trees.py` + `ept.py`: 100,258 trees from the USGS 3DEP 2021 point cloud (EPT on AWS, vegetation classes 3/4/5). A canopy height model gives tree tops and crown radii, and the leaf-off 2025 orthophoto separates evergreen from deciduous. Each tree is 3 crossed alpha cards (`TREES_*`, no collision).
- `17_signs.py`: green street-name signs at 491 junctions, using a texture atlas with 490 names.
- The start grid is in Saugus Center (Central St north of the Central/Main/Hamilton junction, facing south). Use `--start-street` and `--start-xy` to move it.
- `map.png` names the main roads and marks the start. `saugus_street_map.png` names every street.

## Known gaps (next phase)
- Route 1 NB and SB carriageways merge into one surface where the median is narrow.
- Crosswalks, stop bars and driveway curb cuts are still to do.
- No 3D buildings yet (Overture footprints with heights are already downloaded: 15.5k buildings).

## Needs a Windows PC with Assetto Corsa
- KsEditor: import `saugus.fbx`, set shaders (ksPerPixel for terrain/road), hide `1WALL_TOWNLINE_*`, export KN5
- Track folder: `surfaces.ini` defaults are fine for ROAD/GRASS/WALL; add `ui/ui_track.json`, map.png, AI line (record in-game)
- In-game testing (scale, spawn heading, barrier collisions, FPS)
