"""Lane markings from MassDOT lane data (MA MUTCD-style defaults).
  divided carriageway (separate NB/SB lines): yellow solid on the left edge, white solid on the right edge,
                                              white 3 m / 9 m dashes between same-direction lanes
  two-way major road (RDTYPE 3-4, >= 2 lanes): double yellow centre, white edge lines if the road is wide enough,
                                              dashes between same-direction lanes on 4-lane roads
  ramps: white edge lines.  Local streets (RDTYPE 5): none, like most of Saugus.
Markings stop 12 m short of junctions (nodes where 3+ centerlines meet).
Output: work/markings.gpkg:lines  (LineString, color, width, dash, surface = 'ground' | deck_id)"""
import math, numpy as np, geopandas as gpd, pandas as pd
from collections import Counter
from shapely.geometry import Point
from shapely.ops import substring
from config import WORK

LANE_W, LINE_W, TRIM = 3.5, 0.12, 12.0
DASH, GAP = 3.0, 9.0
g = gpd.read_file(WORK / "roads.gpkg", layer="centerlines_ground"); g["surface"] = "ground"
d = gpd.read_file(WORK / "bridges.gpkg", layer="decks").rename(columns={"street": "STREETNAME"}); d["surface"] = d.deck_id
cl = pd.concat([g, d[[c for c in g.columns if c in d.columns]]], ignore_index=True)
cl = gpd.GeoDataFrame(cl, geometry="geometry", crs=g.crs)
cl = cl[cl.geometry.geom_type == "LineString"]

key = lambda p: (round(p[0], 1), round(p[1], 1))
deg = Counter(key(c) for geom in cl.geometry for c in (geom.coords[0], geom.coords[-1]))
seam = {key(c) for geom in d.geometry for c in (geom.coords[0], geom.coords[-1])}   # deck <-> ground joints: not junctions

def travel_reversed(line, direction):
    (x0, y0), (x1, y1) = line.coords[0], line.coords[-1]
    dx, dy = x1 - x0, y1 - y0
    return {"NB": dy < 0, "SB": dy > 0, "EB": dx < 0, "WB": dx > 0}.get(str(direction), False)

out = []
cl = cl.reset_index(drop=True)
carriage = cl.buffer(cl.width_m / 2 + 0.3, cap_style="flat")
CUR = {"i": None}
def add(line, off, color, dash, surface, w=LINE_W):
    if abs(off) > 1e-3:
        line = line.offset_curve(off, join_style="round")
        if line.geom_type == "MultiLineString":
            line = max(line.geoms, key=lambda q: q.length)
    if line.is_empty or line.length < 4: return
    if CUR["ramp"]:   # ramp lines stop where they run onto another carriageway (gores, merges, ramp splits)
        others = [carriage[j] for j in carriage.sindex.query(line) if j != CUR["i"]]
        if others:
            from shapely.ops import unary_union
            line = line.difference(unary_union(others))
    for part in getattr(line, "geoms", [line]):
        if part.geom_type == "LineString" and part.length >= 4:
            out.append(dict(color=color, width=w, dash=dash, surface=surface, geometry=part))

for ci, r in cl.iterrows():
    CUR["i"], CUR["ramp"] = ci, int(r.RDTYPE) == 7
    line = r.geometry
    a = TRIM if deg[key(line.coords[0])] >= 3 and key(line.coords[0]) not in seam else 0
    b = TRIM if deg[key(line.coords[-1])] >= 3 and key(line.coords[-1]) not in seam else 0
    if line.length - a - b < 8: continue
    line = substring(line, a, line.length - b)
    lanes = int(r.NUM_LANES or 0); opp = int(r.OPP_LANES or 0); rd = int(r.RDTYPE)
    if rd in (1, 2) and opp > 0 and str(r.ROUTE_DIRE) in ("NB", "SB", "EB", "WB"):      # one carriageway of a divided road
        lanes = max(lanes, 1); half = lanes * LANE_W / 2
        sgn = -1 if travel_reversed(line, r.ROUTE_DIRE) else 1     # +offset = left of digitised direction
        add(line, sgn * half, "yellow", False, r.surface)
        add(line, -sgn * half, "white", False, r.surface)
        for k in range(1, lanes):
            add(line, sgn * (half - k * LANE_W), "white", True, r.surface)
    elif rd in (3, 4) and lanes >= 2 and r.get("OPERATION") != 1:                       # two-way major road
        add(line, 0.12, "yellow", False, r.surface); add(line, -0.12, "yellow", False, r.surface)
        per = max(lanes // 2, 1)
        if r.width_m >= lanes * 3.2 + 1.0:
            add(line, per * LANE_W, "white", False, r.surface); add(line, -per * LANE_W, "white", False, r.surface)
        for k in range(1, per):
            add(line, k * LANE_W, "white", True, r.surface); add(line, -k * LANE_W, "white", True, r.surface)
    elif rd == 7:                                                                          # ramp
        half = max(lanes, 1) * LANE_W / 2
        add(line, half, "white", False, r.surface); add(line, -half, "white", False, r.surface)

M = gpd.GeoDataFrame(out, crs=cl.crs)
M.to_file(WORK / "markings.gpkg", layer="lines")
print(len(M), "marking lines,", round(M.length.sum() / 1000, 1), "km;", M.groupby(["color", "dash"]).size().to_dict())
