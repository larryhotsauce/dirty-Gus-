"""Overview map of barrier placements on the orthophoto -> out/barrier_map.png"""
import geopandas as gpd, rasterio, numpy as np, matplotlib
matplotlib.use("Agg"); import matplotlib.pyplot as plt
from config import WORK, OUT
o = rasterio.open(sorted(WORK.glob("ortho_*m.tif"))[0])
f = 16; img = o.read([1, 2, 3], out_shape=(3, o.height // f, o.width // f))
b = o.bounds
town = gpd.read_file(WORK / "boundary.gpkg", layer="town")
pts = gpd.read_file(WORK / "barriers.gpkg", layer="barriers")
fig, ax = plt.subplots(figsize=(12, 14), dpi=110)
ax.imshow(np.moveaxis(img, 0, -1), extent=(b.left, b.right, b.bottom, b.top))
town.boundary.plot(ax=ax, color="yellow", lw=1.5)
sty = {"public road": ("red", 40), "minor (driveway/lot)": ("orange", 18), "optional (ramp)": ("cyan", 18)}
for k, (c, s) in sty.items():
    g = pts[pts.priority == k]
    g.plot(ax=ax, color=c, markersize=s, edgecolor="black", linewidth=0.4, label=f"{k} ({len(g)})")
for _, r in pts[pts.priority == "public road"].iterrows():
    ax.annotate(r.id, (r.geometry.x, r.geometry.y), fontsize=6, color="white", xytext=(3, 3), textcoords="offset points")
ax.legend(loc="lower left"); ax.set_axis_off(); ax.set_title("Saugus barrier placements (town line in yellow)")
fig.tight_layout(); fig.savefig(OUT / "barrier_map.png")
