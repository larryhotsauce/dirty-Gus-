"""Turn barrier points into barrier lines that span the whole paved width at that spot
(handles divided highways and flared junctions). A 80 m probe perpendicular to the road is cut by the
road-surface polygon; the piece under the point plus any piece within 12 m (medians) is kept, +1.5 m each side.
Outputs: work/barriers.gpkg:lines, out/barrier_lines.geojson"""
import math, geopandas as gpd
from shapely.geometry import LineString, Point
from shapely.ops import substring
from config import WORK, OUT

pts = gpd.read_file(WORK / "barriers.gpkg", layer="barriers")
road = gpd.read_file(WORK / "roads.gpkg", layer="road_area_all").geometry.iloc[0]
rows = []
for _, r in pts.iterrows():
    p = r.geometry; h = math.radians(r.heading_deg)
    ax = (math.cos(h), -math.sin(h))   # perpendicular to travel direction
    probe = LineString([(p.x - ax[0] * 40, p.y - ax[1] * 40), (p.x + ax[0] * 40, p.y + ax[1] * 40)])
    cut = probe.intersection(road)
    pieces = sorted([g for g in getattr(cut, "geoms", [cut]) if g.length > 0], key=lambda g: probe.project(Point(g.coords[0])))
    if not pieces:
        line, how = substring(probe, 40 - 6, 40 + 6), "default 12 m (no road surface found)"
    else:
        k = min(range(len(pieces)), key=lambda i: pieces[i].distance(p))
        lo = hi = k
        while lo > 0 and pieces[lo - 1].distance(pieces[lo]) < 12: lo -= 1
        while hi < len(pieces) - 1 and pieces[hi + 1].distance(pieces[hi]) < 12: hi += 1
        s = min(probe.project(Point(c)) for g in pieces[lo:hi + 1] for c in g.coords) - 1.5
        e = max(probe.project(Point(c)) for g in pieces[lo:hi + 1] for c in g.coords) + 1.5
        line, how = substring(probe, max(s, 0), min(e, 80)), "spans road surface"
    rows.append(dict(id=r.id, kind=r.kind, road=r.road, priority=r.priority, span_m=round(line.length, 1), note=how, geometry=line))
L = gpd.GeoDataFrame(rows, crs=pts.crs)
# drop lines that duplicate a longer one (two points on the same divided highway)
keep = []
for i, r in L.sort_values("span_m", ascending=False).iterrows():
    if any(L.at[j, "geometry"].buffer(3).contains(r.geometry.centroid) for j in keep): continue
    keep.append(i)
L = L.loc[sorted(keep)]
L.to_file(WORK / "barriers.gpkg", layer="lines")
L.to_crs(4326).to_file(OUT / "barrier_lines.geojson", driver="GeoJSON")
print(len(pts), "points ->", len(L), "barrier lines; total length", round(L.span_m.sum()), "m")
