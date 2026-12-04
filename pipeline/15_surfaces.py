"""Road materials, curbs and sidewalks from MassDOT Road Inventory attributes.

Material per centerline (code tables: MassDOT Road Inventory data dictionary):
  asphalt_new       Route 1 / limited-access / ramps / numbered routes (RDTYPE 1,2,3,7) on asphalt
  asphalt_arterial  major roads (RDTYPE 4) on asphalt
  asphalt_worn      local streets (RDTYPE 5), SURFACE_TP 6 asphalt or 0 mixed: older, cracked, patched
  chipseal          SURFACE_TP 5 surface-treated
  gravel            SURFACE_TP 2 gravel/stone        -> physics GRAVEL
  dirt              SURFACE_TP 1 unimproved earth    -> physics DIRT
At junctions the higher class wins (order above).

Curbs: CURB 1 = left, 2 = right, 3 = both, 5 = all (divided). A side with a sidewalk width > 0 is treated as
curbed too (MA streets with sidewalks almost always have a vertical curb). Left/right = digitised direction.
Sidewalk width = MassDOT feet -> m, clamped 1.2-3.5 m; curb without sidewalk gets a 0.6 m concrete curb top.
Outputs (work/surfaces.gpkg): road_mat (polygon per material), sidewalk (polygons), curb (lines along the road edge)"""
import numpy as np, pandas as pd, geopandas as gpd, shapely
from shapely.ops import unary_union
from config import WORK

FT = 0.3048
ORDER = ["asphalt_new", "asphalt_arterial", "asphalt_worn", "chipseal", "gravel", "dirt"]
cl = gpd.read_file(WORK / "roads.gpkg", layer="centerlines_ground")
decks = gpd.read_file(WORK / "bridges.gpkg", layer="decks")
road = gpd.read_file(WORK / "roads.gpkg", layer="road_area").geometry.iloc[0]          # ground road surface
road_all = gpd.read_file(WORK / "roads.gpkg", layer="road_area_all").geometry.iloc[0]
town = gpd.read_file(WORK / "boundary.gpkg", layer="town").geometry.iloc[0]

# OSM surface tags (via Overture) override MassDOT where they say "paved": MassDOT's surface codes on local
# streets are dated (e.g. Central St is coded gravel but is paved). Unpaved/gravel/dirt tags confirm MassDOT.
ov = gpd.read_file(WORK / "overture.gpkg", layer="segments")
ov = ov[ov.road_surface.notna() & ~ov["class"].isin(["footway", "cycleway", "path", "steps"])].copy()
import json
ov["osm_surface"] = ov.road_surface.map(lambda v: json.loads(v)[0].get("value"))
j = gpd.sjoin_nearest(cl[["geometry"]], ov[["osm_surface", "geometry"]], max_distance=8, how="left")
j = j[~j.index.duplicated(keep="first")]
cl["osm_surface"] = j.osm_surface
OSM_CODE = {"paved": 6, "asphalt": 6, "concrete": 7, "paving_stones": 4, "gravel": 2, "dirt": 1, "unpaved": None}

def material(r):
    s = int(r.SURFACE_TP or 0); t = int(r.RDTYPE)
    o = OSM_CODE.get(r.osm_surface) if isinstance(r.osm_surface, str) else None
    if o is not None and (o >= 4 or s in (1, 2, 5)): s = o
    if s == 1: return "dirt"
    if s == 2: return "gravel"
    if s == 5: return "chipseal"
    if t in (1, 2, 3, 7): return "asphalt_new"
    if t == 4: return "asphalt_arterial"
    return "asphalt_worn"
cl["material"] = cl.apply(material, axis=1)

# ---- material polygons: buffer each class (+1 m so junction mouths are covered), higher class wins
rows, taken = [], shapely.Polygon()
for m in ORDER:
    sub = cl[cl.material == m]
    if sub.empty: continue
    poly = unary_union(list(sub.buffer(sub.width_m / 2 + 1.0, cap_style="round", quad_segs=4)))
    poly = poly.intersection(road).difference(taken)
    poly = poly.buffer(-0.05).buffer(0.05)
    taken = taken.union(poly)
    rows.append(dict(material=m, geometry=poly))
rest = road.difference(taken)
if rest.area > 1:   # leftovers (stub ends, odd junction corners) -> nearest class is fine as worn asphalt
    rows[[r["material"] for r in rows].index("asphalt_worn")]["geometry"] = rows[[r["material"] for r in rows].index("asphalt_worn")]["geometry"].union(rest)
RM = gpd.GeoDataFrame(rows, crs=cl.crs)
RM.to_file(WORK / "surfaces.gpkg", layer="road_mat")

# ---- sidewalks + curbs -------------------------------------------------------------------
bands = []
for _, r in cl.iterrows():
    curb = int(r.CURB or 0)
    for side, sgn, sw_ft in (("L", 1, r.LT_SIDEWLK), ("R", -1, r.RT_SIDEWLK)):
        has = curb in (3, 5) or (curb == 1 and side == "L") or (curb == 2 and side == "R") or (sw_ft or 0) > 0
        if not has or r.material in ("gravel", "dirt"): continue
        sw = float(np.clip((sw_ft or 0) * FT, 1.2, 3.5)) if (sw_ft or 0) > 0 else 0.6
        outer = r.geometry.buffer(sgn * (r.width_m / 2 + sw), single_sided=True)
        bands.append(outer)
side = unary_union(bands) if bands else shapely.Polygon()
# road surface (incl. decks and every other road) always wins; keep it inside town + short stub
side = side.difference(road_all.buffer(0.02)).intersection(town.buffer(20))
side = side.buffer(-0.25).buffer(0.25)                     # drop slivers at junction corners
side = shapely.MultiPolygon([p for p in getattr(side, "geoms", [side]) if p.geom_type == "Polygon" and p.area > 4])
gpd.GeoDataFrame(geometry=[side], crs=cl.crs).to_file(WORK / "surfaces.gpkg", layer="sidewalk")
# curb line = shared edge between sidewalk and ground road
curb = side.boundary.intersection(road.buffer(0.3))
curb = shapely.line_merge(curb) if not curb.is_empty else curb
parts = [g for g in getattr(curb, "geoms", [curb]) if g.geom_type == "LineString" and g.length > 1.0]
gpd.GeoDataFrame(geometry=parts, crs=cl.crs).to_file(WORK / "surfaces.gpkg", layer="curb")
print(RM.assign(km2=RM.area / 1e6).drop(columns="geometry").round(4).to_string(index=False))
print(f"sidewalk {side.area/1e6:.3f} km2, curb {sum(p.length for p in parts)/1000:.1f} km in {len(parts)} runs")
