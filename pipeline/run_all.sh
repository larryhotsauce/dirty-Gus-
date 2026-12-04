#!/usr/bin/env bash
# Full rebuild from public data. ~5 GB download on first run, ~3 min build afterwards.
set -euo pipefail
cd "$(dirname "$0")"
python3 01_boundary.py        # MassGIS town line + 400 m buffer
python3 02_dem.py             # MassGIS 2021 lidar DEM (0.5 m) -> dem_05m / dem_1m
python3 03_ortho.py           # MassGIS 2025 orthophotos -> ortho_0.3m.tif  (ORTHO_RES=0.15 for full res)
python3 04_vectors.py         # MassDOT roads + Overture (OSM-derived) roads/buildings/landuse/water
python3 05_barriers.py        # town-line crossings + Route 1 ramp points
python3 10_road_network.py    # road centerlines w/ widths, dissolved road surface, smoothed DEM
python3 12_bridges.py         # bridge decks rebuilt from approach grades (lidar is bridge-removed)
python3 13_barrier_lines.py   # barrier points -> full-width barrier lines
python3 14_markings.py        # lane markings from MassDOT lane data
python3 15_surfaces.py        # road materials, curbs, sidewalks (MassDOT surface/curb/sidewalk + OSM surface)
python3 16_trees.py           # trees from the USGS 3DEP lidar point cloud (~1.7 GB of EPT tiles, cached)
python3 17_signs.py           # street-name signs at junctions
python3 blender/build_track.py --name saugus "$@"   # -> out/saugus.fbx + out/texture_saugus/
python3 blender/render_preview.py ../out/saugus.blend ../out/saugus_preview.png
python3 20_ac_track_folder.py # AC track folder + KsEditor input
