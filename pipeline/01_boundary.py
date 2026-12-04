"""Town boundary (MassGIS TOWNSSURVEY_POLYM) + buffered area of interest."""
import zipfile, requests, geopandas as gpd
from config import RAW, WORK, CRS, TOWN, AOI_BUFFER_M, MASSGIS

z = RAW / "townssurvey_shp.zip"
if not z.exists():
    z.write_bytes(requests.get(f"{MASSGIS}/shapefiles/state/townssurvey_shp.zip", timeout=300).content)
d = RAW / "townssurvey_shp"
zipfile.ZipFile(z).extractall(d)
towns = gpd.read_file(d / "TOWNSSURVEY_POLYM.shp").to_crs(CRS)
town = towns[towns.TOWN == TOWN][["TOWN", "geometry"]]
town.to_file(WORK / "boundary.gpkg", layer="town")
town.to_crs(4326).to_file(WORK / "boundary.geojson")
aoi = gpd.GeoDataFrame({"name": ["aoi"]}, geometry=town.buffer(AOI_BUFFER_M).values, crs=CRS)
aoi.to_file(WORK / "boundary.gpkg", layer="aoi")
# neighbours, for labelling which town each crossing leads into
nb = towns[towns.touches(town.geometry.iloc[0]) | towns.intersects(town.buffer(5).iloc[0])]
nb[nb.TOWN != TOWN][["TOWN", "geometry"]].to_file(WORK / "boundary.gpkg", layer="neighbours")
print("area km2", round(town.area.iloc[0] / 1e6, 2), "bounds", town.total_bounds.round(1))
