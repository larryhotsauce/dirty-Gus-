"""Vector data for the AOI:
 - MassDOT Road Inventory (authoritative lanes, surface width, median, route numbers)  -> work/roads_massdot.gpkg
 - Overture Maps (OSM-derived road segments, buildings w/ heights, land use/cover, water) -> work/overture.gpkg
OSM servers (Overpass/Geofabrik) are not reachable from the build box, so Overture's OSM-derived
GeoParquet on S3 is used; it carries the OSM way ids so tags can be joined later if needed."""
import zipfile, requests, geopandas as gpd, shapely
from config import RAW, WORK, CRS, MASSGIS, OVERTURE_RELEASE

aoi = gpd.read_file(WORK / "boundary.gpkg", layer="aoi")

# ---- MassDOT roads -------------------------------------------------------
z = RAW / "MassDOT_Roads_SHP.zip"
if not z.exists():
    with requests.get(f"{MASSGIS}/shapefiles/state/MassDOT_Roads_SHP.zip", stream=True, timeout=900) as r:
        with open(z, "wb") as f:
            for c in r.iter_content(1 << 20): f.write(c)
d = RAW / "massdot_roads"
if not d.exists(): zipfile.ZipFile(z).extractall(d)
shp = max(d.rglob("*.shp"), key=lambda p: p.stat().st_size)
bbox = tuple(aoi.to_crs(gpd.read_file(shp, rows=1).crs).total_bounds)
md = gpd.read_file(shp, bbox=bbox).to_crs(CRS)
md = gpd.clip(md, aoi)
md.to_file(WORK / "roads_massdot.gpkg", layer="roads")
print("MassDOT segments", len(md), "fields", list(md.columns)[:60])

# ---- Overture ------------------------------------------------------------
B = "s3://overturemaps-us-west-2/release"
rel = OVERTURE_RELEASE
if rel is None:
    import re
    x = requests.get("https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/?list-type=2&prefix=release/&delimiter=/").text
    rel = sorted(re.findall(r"<Prefix>release/([^<]+)/</Prefix>", x))[-1]
print("Overture release", rel)
w, s, e, n = aoi.to_crs(4326).total_bounds
import json, pyarrow.dataset as ds, pyarrow.fs as pafs
s3 = pafs.S3FileSystem(anonymous=True, region="us-west-2")
flt = ((ds.field("bbox", "xmin") < e) & (ds.field("bbox", "xmax") > w) &
       (ds.field("bbox", "ymin") < n) & (ds.field("bbox", "ymax") > s))
layers = {  # name: (theme, type, columns)
    "segments": ("transportation", "segment", ["id", "subtype", "class", "subclass", "names", "road_surface", "speed_limits",
                 "width_rules", "level_rules", "road_flags", "access_restrictions", "routes", "connectors", "sources"]),
    "connectors": ("transportation", "connector", ["id"]),
    "buildings": ("buildings", "building", ["id", "subtype", "class", "height", "num_floors", "roof_shape", "roof_height", "names"]),
    "land_use": ("base", "land_use", ["id", "subtype", "class", "names"]),
    "land_cover": ("base", "land_cover", ["id", "subtype"]),
    "water": ("base", "water", ["id", "subtype", "class", "names"]),
    "infrastructure": ("base", "infrastructure", ["id", "subtype", "class", "names"]),
}
def flat(v):
    if isinstance(v, (list, dict)): return json.dumps(v, default=str)
    if hasattr(v, "tolist"): return json.dumps(v.tolist(), default=str)
    return v
gpkg = WORK / "overture.gpkg"
for name, (theme, typ, cols) in layers.items():
    d = ds.dataset(f"overturemaps-us-west-2/release/{rel}/theme={theme}/type={typ}/", filesystem=s3, format="parquet")
    have = set(d.schema.names)
    t = d.to_table(columns=[c for c in cols if c in have] + ["geometry"], filter=flt)
    df = t.to_pandas()
    if "names" in df: df["name"] = df.pop("names").map(lambda x: x.get("primary") if isinstance(x, dict) else None)
    for c in df.columns:
        if c != "geometry" and df[c].dtype == object: df[c] = df[c].map(flat)
    g = gpd.GeoDataFrame(df.drop(columns="geometry"), geometry=shapely.from_wkb(df.geometry), crs=4326).to_crs(CRS)
    g = gpd.clip(g, aoi)
    g.to_file(gpkg, layer=name)
    print(name, len(g), flush=True)
