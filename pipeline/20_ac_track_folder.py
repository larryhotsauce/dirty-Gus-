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
import math
from shapely.ops import linemerge
cl = gpd.read_file(WORK / "roads.gpkg", layer="centerlines")
signs_ok = cl.STREETNAME.notna() & ~cl.STREETNAME.str.startswith("RAMP")
def pretty(n):
    ab = {"STREET": "St", "AVENUE": "Ave", "ROAD": "Rd", "DRIVE": "Dr", "PARKWAY": "Pkwy", "HIGHWAY": "Hwy", "TURNPIKE": "Tpke",
          "TERRACE": "Ter", "PLACE": "Pl", "LANE": "Ln", "COURT": "Ct", "CIRCLE": "Cir"}
    w = n.split(); return " ".join([x.title() for x in w[:-1]] + [ab.get(w[-1], w[-1].title())])
def labels(ax, min_len, rdtypes, size, every=900):
    """street names along each street's longest run, repeated every `every` m"""
    sub = cl[signs_ok & cl.RDTYPE.isin(rdtypes)]
    for name, g in sub.groupby("STREETNAME"):
        u = g.union_all(); m = u if u.geom_type == "LineString" else linemerge(u)
        for part in getattr(m, "geoms", [m]):
            if part.length < min_len: continue
            for d in np.arange(part.length / 2 % every or part.length / 2, part.length, every):
                p, q = part.interpolate(max(d - 15, 0)), part.interpolate(min(d + 15, part.length))
                ang = math.degrees(math.atan2(q.y - p.y, q.x - p.x))
                if ang > 90: ang -= 180
                if ang < -90: ang += 180
                c = part.interpolate(d)
                ax.text(c.x, c.y, pretty(name), fontsize=size, rotation=ang, rotation_mode="anchor", ha="center", va="center",
                        color="white", fontweight="bold", path_effects=[matplotlib.patheffects.withStroke(linewidth=2.5, foreground="black")])
import matplotlib.patheffects
centre = (334769, 4703349)
def draw_map(path, scale, rdtypes, min_len, size, extra=False):
    w = int((maxx - minx) / scale) + 2 * MARGIN; h = int((maxy - miny) / scale) + 2 * MARGIN
    fig = plt.figure(figsize=(w / 100, h / 100), dpi=100); ax = fig.add_axes([0, 0, 1, 1]); ax.set_axis_off()
    if extra: fig.patch.set_facecolor((0.12, 0.12, 0.12))
    gpd.GeoSeries([roads]).plot(ax=ax, color="white" if not extra else (0.85, 0.85, 0.85), linewidth=0)
    town.boundary.plot(ax=ax, color=(1, 1, 1, 0.35), linewidth=1)
    labels(ax, min_len, rdtypes, size)
    ax.plot(*centre, "o", color="#e8b84a", markersize=8 if not extra else 12, markeredgecolor="black")
    ax.text(centre[0] + 40, centre[1] + 40, "Saugus Center (start)", color="#e8b84a", fontsize=size + 2, fontweight="bold",
            path_effects=[matplotlib.patheffects.withStroke(linewidth=3, foreground="black")])
    ax.set_xlim(minx - MARGIN * scale, maxx + MARGIN * scale); ax.set_ylim(miny - MARGIN * scale, maxy + MARGIN * scale)
    fig.savefig(path, **({"facecolor": fig.get_facecolor()} if extra else {"transparent": True})); plt.close(fig)
    return w, h
W, H = draw_map(dst / "map.png", SCALE, [1, 2, 3, 4], 400, 7)          # in-game map: main roads named
draw_map(OUT / "ac_track" / "saugus_street_map.png", 1.5, [1, 2, 3, 4, 5], 120, 6, extra=True)   # every street, for a 2nd screen / print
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
