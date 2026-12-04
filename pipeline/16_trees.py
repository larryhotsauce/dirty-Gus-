"""Individual trees from the USGS 3DEP 2021 lidar point cloud (EPT on AWS, MA_CentralEastern_1_2021).
 1. vegetation returns (classes 3/4/5) for the AOI, down to octree depth EPT_DEPTH
 2. canopy height model (1 m) = max vegetation height above the bare-earth DEM
 3. tree tops = local maxima (window grows with height), >= MIN_H m; crown radius from the CHM profile
 4. evergreen vs deciduous from the 2025 leaf-off orthophoto: green crown = evergreen
Trees whose trunk would stand on a road, sidewalk or bridge are dropped (crowns may overhang).
Output: work/trees.gpkg:trees (point, height_m, crown_r, kind), work/chm_1m.tif"""
import os, numpy as np, geopandas as gpd, rasterio
from pyproj import Transformer
from scipy import ndimage
from ept import EPT
from config import RAW, WORK, CRS

EPT_URL = "https://s3-us-west-2.amazonaws.com/usgs-lidar-public/MA_CentralEastern_1_2021"
EPT_DEPTH = int(os.environ.get("EPT_DEPTH", "10"))
MIN_H = 4.0
aoi = gpd.read_file(WORK / "boundary.gpkg", layer="aoi")
bb = aoi.to_crs(3857).total_bounds
e = EPT(EPT_URL, RAW / "ept")
keys = e.keys(bb, EPT_DEPTH)
print(len(keys), "EPT nodes to depth", EPT_DEPTH, flush=True)

dem = rasterio.open(WORK / "dem_1m.tif"); Z = dem.read(1); tr = dem.transform; nd = dem.nodata
H = np.zeros(Z.shape, dtype="float32")
to_utm = Transformer.from_crs(3857, CRS, always_xy=True)
for k0 in range(0, len(keys), 200):                       # stream in batches to keep memory flat
    for pts in e.read_all(keys[k0:k0 + 200]):
        veg = np.isin(pts["classification"], (3, 4, 5))
        if not veg.any(): continue
        x, y = to_utm.transform(pts["x"][veg], pts["y"][veg]); z = pts["z"][veg]
        c, r = (~tr) * (x, y); c = c.astype(int); r = r.astype(int)
        ok = (c >= 0) & (r >= 0) & (c < Z.shape[1]) & (r < Z.shape[0])
        c, r, z = c[ok], r[ok], z[ok]
        h = z - Z[r, c]
        ok = (Z[r, c] != nd) & (h > 0) & (h < 45)
        np.maximum.at(H, (r[ok], c[ok]), h[ok].astype("float32"))
    print(f"  {min(k0 + 200, len(keys))}/{len(keys)}", flush=True)

H = ndimage.grey_closing(H, size=3)                        # fill pulse gaps inside crowns
Hs = ndimage.gaussian_filter(H, 1.0)
meta = dem.meta | {"dtype": "float32", "nodata": None, "compress": "deflate"}
with rasterio.open(WORK / "chm_1m.tif", "w", **meta) as o: o.write(Hs, 1)

# tree tops: local maxima with a height-dependent window (small trees 5 m, tall trees 9 m)
tops = []
for lo, hi, win in ((MIN_H, 10, 5), (10, 18, 7), (18, 60, 9)):
    mx = ndimage.maximum_filter(Hs, size=win)
    m = (Hs == mx) & (Hs >= lo) & (Hs < hi)
    tops.append(np.argwhere(m))
rc = np.vstack(tops)
# drop near-duplicates from overlapping height bands (keep taller)
hval = Hs[rc[:, 0], rc[:, 1]]
order = np.argsort(-hval); rc, hval = rc[order], hval[order]
taken = np.zeros(Hs.shape, bool); keep = []
for (r, c), h in zip(rc, hval):
    if taken[r, c]: continue
    keep.append((r, c, h)); rad = int(max(2, 0.15 * h))
    taken[max(r - rad, 0):r + rad + 1, max(c - rad, 0):c + rad + 1] = True
keep = np.array(keep)
# crown radius: walk 8 directions until the CHM drops below half the top height
rads = []
for r, c, h in keep:
    r, c = int(r), int(c); d = []
    for dr, dc in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)):
        step = np.hypot(dr, dc); k = 1
        while k < 12:
            rr, cc = r + dr * k, c + dc * k
            if not (0 <= rr < Hs.shape[0] and 0 <= cc < Hs.shape[1]) or Hs[rr, cc] < 0.5 * h: break
            k += 1
        d.append(k * step)
    rads.append(float(np.clip(np.median(d), 1.2, 9.0)))
xs, ys = tr * (keep[:, 1] + 0.5, keep[:, 0] + 0.5)
T = gpd.GeoDataFrame({"height_m": keep[:, 2].round(1), "crown_r": np.round(rads, 1)},
                     geometry=gpd.points_from_xy(xs, ys), crs=CRS)
# no trunks on roads, sidewalks or decks; keep inside the AOI
road_all = gpd.read_file(WORK / "roads.gpkg", layer="road_area_all").geometry.iloc[0]
side = gpd.read_file(WORK / "surfaces.gpkg", layer="sidewalk").geometry.iloc[0]
blocked = road_all.union(side).buffer(0.8)
T = T[~T.geometry.intersects(blocked) & T.geometry.within(aoi.geometry.iloc[0])]
# evergreen vs deciduous from orthophoto colour at the crown (2025 flight is leaf-off spring)
o = rasterio.open(sorted(WORK.glob("ortho_*m.tif"))[0])
rgb = np.array([v for v in o.sample([(p.x, p.y) for p in T.geometry])], float)
green = rgb[:, 1] - (rgb[:, 0] + rgb[:, 2]) / 2
T["kind"] = np.where(green > 6, "evergreen", "deciduous")
T.to_file(WORK / "trees.gpkg", layer="trees")
print(len(T), "trees;", T.kind.value_counts().to_dict(), "height median", T.height_m.median(), "p90", T.height_m.quantile(0.9))
