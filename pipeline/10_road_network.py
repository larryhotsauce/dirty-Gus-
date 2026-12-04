"""Prepare geometry for the Blender build:
 - work/roads.gpkg:centerlines   drivable MassDOT centerlines inside town (+ a short stub past the line) with width_m
 - work/roads.gpkg:road_area     single dissolved road-surface polygon (no overlaps -> no z-fighting at junctions)
 - work/dem_smooth_1m.tif        lidar DEM, gaps filled, lightly smoothed (removes lidar speckle on road surfaces)"""
import numpy as np, geopandas as gpd, rasterio
from scipy import ndimage
from config import WORK

STUB_M = 20          # road continues this far past the town line (barrier sits 8 m inside)
FT = 0.3048
LANE_M = 3.4
town = gpd.read_file(WORK / "boundary.gpkg", layer="town")
T = town.geometry.iloc[0]
md = gpd.read_file(WORK / "roads_massdot.gpkg")
md = md[md.RDTYPE.isin([1, 2, 3, 4, 5, 7])]          # drop paths/trails (6)
md = gpd.clip(md, T.buffer(STUB_M))

def width(r):
    lanes = max(int(r.NUM_LANES or 0), 1)
    w = r.SURFACE_WD * FT if r.SURFACE_WD and r.SURFACE_WD > 0 else lanes * LANE_M
    w = max(w, lanes * 3.0, 4.5)                      # guard against bad attributes
    sh = sum((v or 0) for v in (r.SHLDR_RT_W, r.SHLDR_LT_W)) * FT
    return round(w + min(sh, 6.0), 2)                 # paved shoulders are drivable surface too

md["width_m"] = md.apply(width, axis=1)
md["is_ramp"] = md.RDTYPE == 7
md["is_route1"] = (md.RT_NUMBER == "1")
cl = md[["STREETNAME", "RT_NUMBER", "RDTYPE", "OPERATION", "NUM_LANES", "OPP_LANES", "SURFACE_TP", "CURB", "LT_SIDEWLK", "RT_SIDEWLK", "F_CLASS", "width_m", "is_ramp", "is_route1", "ROUTE_DIRE", "geometry"]]
cl = cl.explode(index_parts=False)
cl.to_file(WORK / "roads.gpkg", layer="centerlines")
area = cl.buffer(cl.width_m / 2, cap_style="flat", join_style="round", quad_segs=4)
# round caps only where segments meet, so junction corners close; flat ends at the stub ends
ends = cl.buffer(cl.width_m / 2, cap_style="round", quad_segs=4)
poly = area.union_all().union(ends.intersection(T.buffer(STUB_M - 5)).union_all())
poly = poly.buffer(0.5).buffer(-0.5).simplify(0.15)   # close slivers, light clean-up
gpd.GeoDataFrame(geometry=[poly], crs=cl.crs).to_file(WORK / "roads.gpkg", layer="road_area")
print("centerline km", round(cl.length.sum() / 1000, 1), "road area km2", round(poly.area / 1e6, 3))

with rasterio.open(WORK / "dem_1m.tif") as d:
    z = d.read(1).astype("float32"); meta = d.meta.copy(); nd = d.nodata
bad = (z == nd) | ~np.isfinite(z)
if bad.any():  # fill holes (water, edges) with nearest valid value
    idx = ndimage.distance_transform_edt(bad, return_distances=False, return_indices=True)
    z = z[tuple(idx)]
z = ndimage.gaussian_filter(z, sigma=1.0)
meta.update(nodata=None, compress="deflate", predictor=3, tiled=True)
with rasterio.open(WORK / "dem_smooth_1m.tif", "w", **meta) as o: o.write(z, 1)
print("dem", z.shape, float(z.min()), float(z.max()))
