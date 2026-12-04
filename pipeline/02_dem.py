"""Download MassGIS 2021 lidar bare-earth DEM tiles (0.5 m, NAVD88 m) for the AOI, mosaic and clip.
Outputs: work/dem_05m.tif (full res) and work/dem_1m.tif (for terrain mesh)."""
import zipfile, requests, geopandas as gpd, rasterio
from concurrent.futures import ThreadPoolExecutor
from rasterio.merge import merge
from rasterio.mask import mask
from rasterio.enums import Resampling
from config import RAW, WORK, MASSGIS

idx_zip = RAW / "LIDARINDEX_POLY_CURRENT_BEST.zip"
if not idx_zip.exists():
    idx_zip.write_bytes(requests.get(f"{MASSGIS}/shapefiles/state/LIDARINDEX_POLY_CURRENT_BEST.zip", timeout=300).content)
zipfile.ZipFile(idx_zip).extractall(RAW / "lidar_index")
idx = gpd.read_file(next((RAW / "lidar_index").rglob("*.shp")))
aoi = gpd.read_file(WORK / "boundary.gpkg", layer="aoi").to_crs(idx.crs)
tiles = idx[idx.intersects(aoi.union_all())]
print(len(tiles), "tiles;", tiles.AREA_NAME.value_counts().to_dict())
out = RAW / "dem_tiles"; out.mkdir(exist_ok=True)

def fetch(url):
    dst = out / url.rsplit("/", 1)[1]
    if not dst.exists():
        with requests.get(url, stream=True, timeout=600) as r:
            r.raise_for_status()
            with open(str(dst) + ".part", "wb") as f:
                for c in r.iter_content(1 << 20): f.write(c)
        (out / (dst.name + ".part")).rename(dst)
    sub = out / dst.stem
    if not sub.exists(): zipfile.ZipFile(dst).extractall(sub)
    return sub

subs = list(ThreadPoolExecutor(6).map(fetch, tiles.DEM_URL))
rasters = [p for s in subs for p in s.rglob("*") if p.suffix.lower() in (".tif", ".img")]
srcs = [rasterio.open(p) for p in rasters]
mos, tr = merge(srcs)
meta = srcs[0].meta | {"driver": "GTiff", "height": mos.shape[1], "width": mos.shape[2], "transform": tr,
                       "compress": "deflate", "predictor": 3, "tiled": True, "BIGTIFF": "IF_SAFER"}
tmp = WORK / "dem_mosaic.tif"
with rasterio.open(tmp, "w", **meta) as d: d.write(mos)
with rasterio.open(tmp) as d:
    clip, ctr = mask(d, aoi.to_crs(d.crs).geometry, crop=True, nodata=-9999)
    m = d.meta | {"height": clip.shape[1], "width": clip.shape[2], "transform": ctr, "nodata": -9999}
with rasterio.open(WORK / "dem_05m.tif", "w", **m) as d: d.write(clip)
with rasterio.open(WORK / "dem_05m.tif") as d:
    f = d.res[0] / 1.0
    h, w = int(d.height * f), int(d.width * f)
    data = d.read(out_shape=(1, h, w), resampling=Resampling.average)
    m1 = d.meta | {"height": h, "width": w, "transform": d.transform * d.transform.scale(d.width / w, d.height / h)}
with rasterio.open(WORK / "dem_1m.tif", "w", **m1) as o: o.write(data)
tmp.unlink()
print("crs", m["crs"], "res", d.res, "size", clip.shape, "min/max", float(clip[clip > -9000].min()), float(clip.max()))
