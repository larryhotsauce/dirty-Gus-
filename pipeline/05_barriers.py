"""Barrier placement points.
 A) every drivable road crossing the Saugus town line (Overture/OSM segments, cross-checked against MassDOT)
 B) every Route 1 ramp (MassDOT RDTYPE 7), point at the end touching the Route 1 mainline
Each point gets a heading (deg, clockwise from grid north) of the road so a jersey-barrier row can be
laid perpendicular to it, and a suggested barrier width from MassDOT surface width.
Outputs: work/barriers.gpkg, out/barriers.geojson (WGS84), out/barriers.csv"""
import json, math, numpy as np, pandas as pd, geopandas as gpd
from shapely.geometry import Point
from shapely.ops import linemerge, nearest_points
from config import WORK, OUT

INSET_M = 8.0   # barrier sits this far inside the town line along the road
DRIVABLE = {"motorway", "trunk", "primary", "secondary", "tertiary", "residential", "unclassified",
            "living_street", "service", "unknown"}
town = gpd.read_file(WORK / "boundary.gpkg", layer="town")
nb = gpd.read_file(WORK / "boundary.gpkg", layer="neighbours")
T = town.geometry.iloc[0]
line = T.boundary
seg = gpd.read_file(WORK / "overture.gpkg", layer="segments")
seg = seg[(seg.subtype == "road") & seg["class"].isin(DRIVABLE)]
md = gpd.read_file(WORK / "roads_massdot.gpkg")

def heading(ls, d):
    a, b = ls.interpolate(max(d - 3, 0)), ls.interpolate(min(d + 3, ls.length))
    return (math.degrees(math.atan2(b.x - a.x, b.y - a.y)) + 360) % 360

def massdot_at(p):
    near = md.distance(p); i = near.idxmin()
    r = md.loc[i]
    return r if near[i] < 25 else None

rows = []
for _, r in seg.iterrows():
    g = r.geometry
    x = g.intersection(line)
    if x.is_empty: continue
    pts = [x] if x.geom_type == "Point" else [q for q in getattr(x, "geoms", []) if q.geom_type == "Point"]
    for p in pts:
        d = g.project(p)
        # step INSET_M along the road toward the inside of town
        cand = [g.interpolate(max(d - INSET_M, 0)), g.interpolate(min(d + INSET_M, g.length))]
        inside = [c for c in cand if T.contains(c)]
        bp = inside[0] if inside else p
        m = massdot_at(p)
        n = nb.distance(p).idxmin()
        flags = json.loads(r.road_flags) if isinstance(r.road_flags, str) else None
        rows.append(dict(kind="town_line", road=r["name"], osm_class=r["class"], subclass=r.subclass,
                         leads_to=nb.loc[n, "TOWN"].title(), heading_deg=round(heading(g, g.project(bp)), 1),
                         lanes=None if m is None else int(m.NUM_LANES or 0) + int(m.OPP_LANES or 0),
                         width_m=None if m is None or not m.SURFACE_WD else round(m.SURFACE_WD * 0.3048, 1),
                         route=None if m is None else m.RT_NUMBER, bridge="is_bridge" in str(flags),
                         overture_id=r.id, geometry=bp))
A = gpd.GeoDataFrame(rows, crs=town.crs)
# collapse duplicates: same road crossing within 30 m (dual carriageways, split segments)
A["key"] = A.road.fillna(A.osm_class)
A["cluster"] = -1
c = 0
for k, grp in A.groupby("key"):
    for i in grp.index:
        if A.at[i, "cluster"] >= 0: continue
        same = grp[grp.distance(A.at[i, "geometry"]) < 30].index
        A.loc[same, "cluster"] = c; c += 1
A = A.sort_values("width_m", ascending=False, na_position="last").groupby("cluster", as_index=False).first().set_crs(town.crs)
A = gpd.GeoDataFrame(A, geometry="geometry", crs=town.crs)
A["priority"] = np.where(A.osm_class.isin(["service"]), "minor (driveway/lot)", "public road")

# ---- Route 1 ramps ----------------------------------------------------------
main = md[(md.RT_NUMBER == "1") & (md.RDTYPE != 7)].union_all()
ramps = md[(md.RDTYPE == 7) & md.STREETNAME.str.contains(r"RTS? 1 |RT 1$|RTS 1", regex=True)]
rr = []
for name, grp in ramps.groupby("STREETNAME"):
    u = grp.union_all()
    merged = u if u.geom_type == "LineString" else linemerge(u)
    parts = list(getattr(merged, "geoms", [merged]))
    for part in parts:
        ends = [Point(part.coords[0]), Point(part.coords[-1])]
        e = min(ends, key=lambda q: q.distance(main))
        if e.distance(main) > 40: continue
        d = part.project(e)
        bp = part.interpolate(min(max(d, 15), part.length - 1) if d < 1 else max(d - 15, 1))
        rr.append(dict(kind="route1_ramp", road=name.title(), osm_class="ramp", leads_to="Saugus (local street)",
                       heading_deg=round(heading(part, part.project(bp)), 1), lanes=int(grp.NUM_LANES.max()),
                       width_m=round(grp.SURFACE_WD.max() * 0.3048, 1), route="1", priority="optional (ramp)",
                       geometry=bp))
B = gpd.GeoDataFrame(rr, crs=town.crs)
B = B[~B.geometry.duplicated()]
allp = pd.concat([A.drop(columns=["key", "cluster"]), B], ignore_index=True)
allp.insert(0, "id", [f"B{i:03d}" for i in range(1, len(allp) + 1)])
allp = gpd.GeoDataFrame(allp, geometry="geometry", crs=town.crs)
allp.to_file(WORK / "barriers.gpkg", layer="barriers")
w = allp.to_crs(4326)
w.to_file(OUT / "barriers.geojson", driver="GeoJSON")
t = w.assign(lat=w.geometry.y.round(6), lon=w.geometry.x.round(6)).drop(columns="geometry")
t.to_csv(OUT / "barriers.csv", index=False)
print(allp.groupby(["kind", "priority"]).size())
