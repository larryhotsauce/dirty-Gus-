"""Download MassGIS 2025 orthophotos (15 cm JP2, 1.5 km tiles) for the AOI and build a clipped RGB mosaic.
Output: work/ortho_<res>m.tif (JPEG-compressed GeoTIFF). Default 0.3 m keeps it ~1 GB; set ORTHO_RES=0.15 for full res."""
import os, zipfile, requests, numpy as np, geopandas as gpd, rasterio
from concurrent.futures import ThreadPoolExecutor
from rasterio.merge import merge
from rasterio.mask import mask
from rasterio.enums import Resampling
from config import RAW, WORK, MASSGIS

RES = float(os.environ.get("ORTHO_RES", "0.3"))
iz = RAW / "ortho_index.zip"
if not iz.exists():
    iz.write_bytes(requests.get(f"{MASSGIS}/images/coq2025_jp2/COQ2025INDEX_POLY.zip", timeout=300).content)
zipfile.ZipFile(iz).extractall(RAW / "ortho_index")
idx = gpd.read_file(next((RAW / "ortho_index").rglob("*.shp")))
aoi = gpd.read_file(WORK / "boundary.gpkg", layer="aoi").to_crs(idx.crs)
tiles = idx[idx.intersects(aoi.union_all())]
print(len(tiles), "ortho tiles", tiles.ZONE.unique())
out = RAW / "ortho_tiles"; out.mkdir(exist_ok=True)

def fetch(url):
    dst = out / url.rsplit("/", 1)[1]
    if not dst.exists():
        with requests.get(url, stream=True, timeout=900) as r:
            r.raise_for_status()
            with open(str(dst) + ".part", "wb") as f:
                for c in r.iter_content(1 << 20): f.write(c)
        os.rename(str(dst) + ".part", dst)
    sub = out / dst.stem
    if not sub.exists(): zipfile.ZipFile(dst).extractall(sub)
    return next(p for p in sub.rglob("*") if p.suffix.lower() == ".jp2")

jp2s = list(ThreadPoolExecutor(6).map(fetch, tiles.URL))
srcs = [rasterio.open(p) for p in jp2s]
print("source", srcs[0].count, "bands", srcs[0].dtypes[0], srcs[0].res, srcs[0].crs)
# all tiles are UTM 19N (EPSG:6348); mosaic in that CRS, the Blender step reprojects on the fly
aoi_u = aoi.to_crs(srcs[0].crs)
mos, tr = merge(srcs, bounds=tuple(aoi_u.total_bounds), res=RES, indexes=[1, 2, 3], resampling=Resampling.average)
if mos.dtype != np.uint8:  # 16-bit sources: stretch to 8-bit
    mos = np.clip(mos / 256, 0, 255).astype(np.uint8)
meta = {"driver": "GTiff", "dtype": "uint8", "count": 3, "crs": srcs[0].crs, "transform": tr,
        "height": mos.shape[1], "width": mos.shape[2], "tiled": True, "compress": "jpeg",
        "photometric": "ycbcr", "jpeg_quality": 90, "BIGTIFF": "YES"}
dst = WORK / f"ortho_{RES:g}m.tif"
with rasterio.open(dst, "w", **meta) as d:
    d.write(mos)
    d.build_overviews([2, 4, 8, 16], Resampling.average)
print("wrote", dst, mos.shape, round(dst.stat().st_size / 1e6), "MB")
