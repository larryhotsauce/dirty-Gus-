"""Assemble everything for the Assetto Corsa track folder except the .kn5 (which KsEditor makes on Windows):
  out/ac_track/saugus/ui/ui_track.json, ui/preview.png, ui/outline.png, map.png, data/map.ini, ai/ (empty)
  out/ac_track/kseditor_input/  saugus.fbx + texture/ (what you load into KsEditor)
Coordinates: AC X = Blender X, AC Z = -Blender Y (FBX forward -Z, up Y)."""
import json, re, shutil, numpy as np, geopandas as gpd, matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
from PIL import Image
from config import WORK, OUT

NAME = "saugus"
dst = OUT / "ac_track" / NAME
for sub in ("ui", "data", "ai"): (dst / sub).mkdir(parents=True, exist_ok=True)
ox, oy = map(float, re.findall(r"[-\d.]+", (OUT / f"{NAME}_origin.txt").read_text())[-2:])
roads = gpd.read_file(WORK / "roads.gpkg", layer="road_area_all").geometry.iloc[0]
town = gpd.read_file(WORK / "boundary.gpkg", layer="town")

# ---- map.png + map.ini ------------------------------------------------------
SCALE, MARGIN = 4.0, 20            # 4 m per pixel
minx, miny, maxx, maxy = town.buffer(30).total_bounds
W = int((maxx - minx) / SCALE) + 2 * MARGIN; H = int((maxy - miny) / SCALE) + 2 * MARGIN
fig = plt.figure(figsize=(W / 100, H / 100), dpi=100); ax = fig.add_axes([0, 0, 1, 1]); ax.set_axis_off()
gpd.GeoSeries([roads]).plot(ax=ax, color="white", linewidth=0)
town.boundary.plot(ax=ax, color=(1, 1, 1, 0.35), linewidth=1)
ax.set_xlim(minx - MARGIN * SCALE, maxx + MARGIN * SCALE); ax.set_ylim(miny - MARGIN * SCALE, maxy + MARGIN * SCALE)
fig.savefig(dst / "map.png", transparent=True); plt.close(fig)
# pixel = (AC + OFFSET) / SCALE ; AC x = E - ox, AC z = -(N - oy)
x_off = -(minx - MARGIN * SCALE - ox)
z_off = (maxy + MARGIN * SCALE - oy)
(dst / "data" / "map.ini").write_text(
    f"[PARAMETERS]\nWIDTH={W}\nHEIGHT={H}\nMARGIN={MARGIN}\nSCALE_FACTOR={SCALE}\nMAX_SIZE={max(W, H)}\n"
    f"X_OFFSET={x_off:.1f}\nZ_OFFSET={z_off:.1f}\nDRAWING_SIZE=10\n")
im = Image.open(dst / "map.png"); im.thumbnail((365, 365)); im.save(dst / "ui" / "outline.png")

# ---- surfaces.ini: custom physics keys used by the mesh names ------------------------------
SURF = [  # KEY, FRICTION, DAMPING, DIRT_ADDITIVE, SIN_HEIGHT, SIN_LENGTH, VIB_GAIN, VIB_LENGTH, WAV
    ("WORN",     0.97, 0.00, 0, 0.004, 0.6, 0.05, 0.3, ""),         # older local streets: slightly lumpy
    ("CHIPSEAL", 0.95, 0.00, 0, 0.002, 1.5, 0.10, 0.1, ""),
    ("GRAVEL",   0.78, 0.02, 1, 0.010, 1.0, 0.30, 0.5, "grass.wav"),
    ("DIRT",     0.72, 0.03, 1, 0.015, 0.5, 0.30, 0.6, "grass.wav"),
    ("CURB",     0.95, 0.00, 0, 0.000, 0.0, 0.00, 0.0, ""),
    ("SIDEWALK", 0.95, 0.00, 0, 0.000, 0.0, 0.00, 0.0, ""),
]
ini = []
for k, (key, fr, dm, dirt, sh, sl, vg, vl, wav) in enumerate(SURF):
    ini.append(f"[SURFACE_{k}]\nKEY={key}\nFRICTION={fr}\nDAMPING={dm}\nWAV={wav}\nWAV_PITCH={1 if wav else 0}\nFF_EFFECT=NULL\n"
               f"DIRT_ADDITIVE={dirt}\nIS_VALID_TRACK=1\nBLACK_FLAG_TIME=0\nSIN_HEIGHT={sh}\nSIN_LENGTH={sl}\nIS_PITLANE=0\n"
               f"VIBRATION_GAIN={vg}\nVIBRATION_LENGTH={vl}\n")
(dst / "data" / "surfaces.ini").write_text("\n".join(ini))

# ---- ui ---------------------------------------------------------------------
(dst / "ui" / "ui_track.json").write_text(json.dumps({
    "name": "Saugus, MA", "description": "1:1 Saugus, Massachusetts from 2021 state lidar, 2025 aerials and MassDOT road data. "
    "Whole town open, Route 1 included; jersey barriers where roads leave town.",
    "tags": ["usa", "city", "freeroam", "public road"], "geotags": ["42.4640 N", "71.0110 W"], "country": "USA",
    "city": "Saugus, Massachusetts", "length": "222 km of road", "width": "", "pitboxes": "12", "run": "free roam",
    "author": "Owen + scripted pipeline", "version": "0.3", "url": "", "year": 2026}, indent=2))
prev = OUT / f"{NAME}_preview.png"
if prev.exists():
    im = Image.open(prev).convert("RGB"); im.thumbnail((1022, 575)); im.save(dst / "ui" / "preview.png")

# ---- KsEditor input -----------------------------------------------------------
kin = OUT / "ac_track" / "kseditor_input"; (kin / "texture").mkdir(parents=True, exist_ok=True)
shutil.copy2(OUT / f"{NAME}.fbx", kin / f"{NAME}.fbx")
for old in (kin / "texture").glob("*.jpg"): old.unlink()
for t in (OUT / f"texture_{NAME}").glob("*.jpg"): shutil.copy2(t, kin / "texture" / t.name)
print("track folder:", dst, "| map", W, "x", H, "| kseditor input:", kin)
