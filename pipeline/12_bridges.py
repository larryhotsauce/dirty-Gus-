"""Bridges: the 2021 lidar DEM is bridge-removed (decks are interpolated down to the ground/water below),
so every bridge is rebuilt here.

1. Overture/OSM bridge sub-lines (is_bridge flag, level 1) on drivable roads are matched to the MassDOT
   centerlines they run along (within 10 m, < 25 deg apart, overlapping >= 50 %).
2. Each matched centerline is split: ground pieces / bridge piece. The bridge piece is extended APPROACH_M
   past each end so the deck starts and ends on solid approach grade.
3. Deck profile: cubic Hermite between the DEM heights at the extended ends, using the approach slopes
   measured 5-25 m further out. Stored as a 1 m station table.
4. Clearance check: lowest DEM under the true span vs deck height. Flags < MIN_CLEAR_M over roads.
Outputs:
  work/roads.gpkg:road_area      ground-level road surface (decks excluded, under-passing roads kept)
  work/roads.gpkg:road_area_all  ground + decks (for barrier spans and maps)
  work/bridges.gpkg:decks        one row per deck: centerline (extended), width, span stations, profile json, clearance
  out/bridges.csv                table for review"""
import json, math, numpy as np, pandas as pd, geopandas as gpd, rasterio
from shapely.geometry import Point, LineString
from shapely.ops import substring, unary_union
from config import WORK, OUT

APPROACH_M = 10.0
MIN_CLEAR_M = 4.3
DRIVABLE = {"motorway", "trunk", "primary", "secondary", "tertiary", "residential", "unclassified", "unknown", "service"}

cl = gpd.read_file(WORK / "roads.gpkg", layer="centerlines").reset_index(drop=True)
br = gpd.read_file(WORK / "overture.gpkg", layer="bridges_tunnels")
br = br[(br.kind == "bridge") & br.road_class.isin(DRIVABLE) & (br.length_m >= 5)].reset_index(drop=True)
dem = rasterio.open(WORK / "dem_1m.tif")
nd = dem.nodata
def z(pts):
    v = np.array([s[0] for s in dem.sample([(p.x, p.y) for p in pts])], dtype=float)
    v[v == nd] = np.nan
    return v

def bearing(g, d0, d1):
    a, b = g.interpolate(d0), g.interpolate(d1)
    return math.degrees(math.atan2(b.x - a.x, b.y - a.y))

def angdiff(a, b):
    d = abs((a - b + 180) % 360 - 180)
    return min(d, 180 - d)  # direction-agnostic

# ---- 1. match bridges to MassDOT lines --------------------------------------
from shapely.ops import linemerge
def match(cl):
    cuts = {}   # centerline index -> list of (s0, s1, bridge_row)
    for bi, b in br.iterrows():
        bb = b.geometry.buffer(10)
        hb = bearing(b.geometry, 0, b.geometry.length)
        for ci in cl.sindex.query(bb):
            g = cl.geometry[ci]
            piece = g.intersection(bb)
            if piece.length < 0.5 * min(b.geometry.length, g.length): continue
            s0, s1 = sorted([g.project(b.geometry.interpolate(0)), g.project(b.geometry.interpolate(b.geometry.length))])
            if s1 - s0 < 0.3 * b.geometry.length: continue
            if angdiff(bearing(g, s0, s1), hb) > 25: continue
            cuts.setdefault(ci, []).append((s0, s1, bi))
    return cuts

def end_dir(g, at_start):
    """outward bearing at a line end"""
    return bearing(g, min(5, g.length), 0) if at_start else bearing(g, max(g.length - 5, 0), g.length)

def continuation(cl, ci, at_start, used):
    """best-aligned line continuing centerline ci past one end (MassDOT splits streets at every junction)"""
    g = cl.geometry[ci]; p = Point(g.coords[0] if at_start else g.coords[-1]); out = end_dir(g, at_start)
    best, bd = None, 35
    for cj in cl.sindex.query(p.buffer(1.0)):
        if cj == ci or cj in used: continue
        h = cl.geometry[cj]
        for hs in (True, False):
            q = Point(h.coords[0] if hs else h.coords[-1])
            if q.distance(p) > 1.0: continue
            into = (end_dir(h, hs) + 180) % 360           # direction of travel entering h
            d = abs((out - into + 180) % 360 - 180)
            if cl.STREETNAME[cj] != cl.STREETNAME[ci]: d += 10
            if d < bd: best, bd = (cj, hs), d
    return best

# merge each bridge-carrying line with its continuations (up to 80 m each side) so the deck and its
# approaches are one continuous line even where MassDOT splits the street at a ramp junction
cuts = match(cl)
strokes, used = [], set()
for ci in cuts:
    if ci in used: continue
    members = [ci]; used.add(ci)
    for at_start in (True, False):
        cur, cur_start, ext = ci, at_start, 0.0
        while ext < 80:
            nx = continuation(cl, cur, cur_start, used)
            if nx is None: break
            cj, hs = nx; members.append(cj); used.add(cj); ext += cl.geometry[cj].length
            cur, cur_start = cj, not hs                     # leave through the far end
    strokes.append(members)
rows = []
for members in strokes:
    merged = linemerge(unary_union([cl.geometry[m] for m in members]))
    if merged.geom_type != "LineString":
        merged = max(merged.geoms, key=lambda g: g.distance(cl.geometry[members[0]].centroid) * -1e-6 + g.length * (g.distance(cl.geometry[members[0]].interpolate(0.5, normalized=True)) < 1))
    r = cl.loc[members[0]].to_dict(); r["geometry"] = merged
    rows.append(r)
keep = cl.drop(index=list(used))
cl = pd.concat([keep, gpd.GeoDataFrame(rows, crs=cl.crs)], ignore_index=True)
cl = gpd.GeoDataFrame(cl, geometry="geometry", crs=keep.crs)
cuts = match(cl)

# ---- 2. split + 3. profile ----------------------------------------------------
ground, decks = [], []
for ci, r in cl.iterrows():
    g = r.geometry
    ivs = sorted(cuts.get(ci, []))
    # merge overlapping intervals on the same line
    merged = []
    for s0, s1, bi in ivs:
        if merged and s0 <= merged[-1][1] + 2 * APPROACH_M:
            merged[-1] = (merged[-1][0], max(merged[-1][1], s1), merged[-1][2] + [bi])
        else:
            merged.append((s0, s1, [bi]))
    pos = 0.0
    for s0, s1, bis in merged:
        # approach heights / slopes from DEM beyond the extended ends (along the same centerline)
        def approach(edge, direction):
            """walk outward from the OSM bridge end: the deck lands where the DEM reaches approach grade
            (nearest point within 0.15 m of the max over the next 25 m), slope from 5-20 m beyond that"""
            ds = np.arange(0, 25.5, 1.0)
            pts = [g.interpolate(min(max(edge + direction * d, 0), g.length)) for d in ds]
            zz = z(pts)
            if np.isnan(zz).all(): return edge + direction * APPROACH_M, float("nan"), 0.0
            k = int(np.argmax(zz >= np.nanmax(zz) - 0.15))
            k = max(k, 3)                                    # at least 3 m past the OSM end
            at = min(max(edge + direction * ds[k], 0), g.length)
            far = [g.interpolate(min(max(at + direction * d, 0), g.length)) for d in (5, 10, 15, 20)]
            zf = z(far); ok = ~np.isnan(zf)
            slope = np.polyfit(np.array([5, 10, 15, 20])[ok], zf[ok], 1)[0] * direction if ok.sum() >= 2 else 0.0
            ran_off = (edge + direction * 25 < 0) or (edge + direction * 25 > g.length)
            return at, float(zz[k]), float(np.clip(slope, -0.08, 0.08)), ran_off   # slope = dz/ds along +s
        e0, z0, m0, off0 = approach(s0, -1); e1, z1, m1, off1 = approach(s1, +1)
        # bridge cut off by the clip edge (river crossings on the town line): level deck from the known side
        if off0 and not off1 and z0 < z1 - 1: z0, m0 = z1, 0.0
        if off1 and not off0 and z1 < z0 - 1: z1, m1 = z0, 0.0
        e0 = max(e0, pos)
        line = substring(g, e0, e1)
        if e0 - pos > 0.5: ground.append((r, substring(g, pos, e0)))
        L = e1 - e0
        st = np.arange(0, L + 0.5, 1.0); t = st / L
        h00 = 2*t**3 - 3*t**2 + 1; h10 = t**3 - 2*t**2 + t; h01 = -2*t**3 + 3*t**2; h11 = t**3 - t**2
        prof = h00 * z0 + h10 * L * m0 + h01 * z1 + h11 * L * m1
        # clearance under the true span
        span = substring(g, s0, s1)
        under = z([span.interpolate(d) for d in np.arange(0, span.length + 0.1, 2.0)])
        deck_on_span = np.interp(np.arange(0, span.length + 0.1, 2.0) + (s0 - e0), st, prof)
        names = sorted({str(br.at[i, "name"]) for i in bis})
        decks.append(dict(deck_id=f"BR{len(decks)+1:03d}", street=r.STREETNAME, osm_name="; ".join(names), route=r.RT_NUMBER,
                          RDTYPE=r.RDTYPE, OPERATION=r.get("OPERATION"), SURFACE_TP=r.get("SURFACE_TP"), F_CLASS=r.get("F_CLASS"), NUM_LANES=r.NUM_LANES, OPP_LANES=r.OPP_LANES, ROUTE_DIRE=r.ROUTE_DIRE,
                          width_m=r.width_m, span_start=round(s0 - e0, 2), span_end=round(s1 - e0, 2), length_m=round(L, 1),
                          span_m=round(s1 - s0, 1), z_start=round(z0, 2), z_end=round(z1, 2), max_drop_fixed=round(float(np.nanmax(deck_on_span - under)), 1),
                          profile=json.dumps(np.round(prof, 3).tolist()), geometry=line))
        pos = e1
    if g.length - pos > 0.5: ground.append((r, substring(g, pos, g.length)))

G = gpd.GeoDataFrame([dict(r.drop("geometry").to_dict(), geometry=geom) for r, geom in ground], crs=cl.crs)
D = gpd.GeoDataFrame(decks, crs=cl.crs)
# what does each deck pass over?  (ground roads crossing the true span -> road overpass, else water/rail/ground)
def over(d):
    """roads crossing under the true span, and deck clearance above each crossing point"""
    span = substring(d.geometry, d.span_start, d.span_end)
    hb = bearing(span, 0, span.length); prof = json.loads(d.profile)
    hits = G[G.intersects(span.buffer(d.width_m / 2))]
    names, clears = set(), []
    for _, h in hits.iterrows():
        if h.STREETNAME == d.street or angdiff(bearing(h.geometry, 0, h.geometry.length), hb) <= 25: continue
        x = h.geometry.intersection(d.geometry)
        if x.is_empty: continue
        p = x if x.geom_type == "Point" else x.centroid
        st = d.geometry.project(p)
        clears.append(float(np.interp(st, np.arange(len(prof)), prof)) - float(z([p])[0]))
        names.add(str(h.STREETNAME).title())
    return pd.Series({"passes_over": "; ".join(sorted(names)) or "water/rail/ground",
                      "clearance_m": round(min(clears), 1) if clears else np.nan})
if len(D):
    D[["passes_over", "clearance_m"]] = D.apply(over, axis=1)
D["check"] = np.where(D.clearance_m < MIN_CLEAR_M, "LOW CLEARANCE", "ok")
D.to_file(WORK / "bridges.gpkg", layer="decks")
D.drop(columns=["geometry", "profile"]).to_csv(OUT / "bridges.csv", index=False)

# ---- road surfaces --------------------------------------------------------------
def flat(gdf): return gdf.buffer(gdf.width_m / 2, cap_style="flat", join_style="round", quad_segs=4)
deck_poly = unary_union(list(flat(D))) if len(D) else None
seam_pts = [Point(d.geometry.coords[i]) for _, d in D.iterrows() for i in (0, -1)]
discs = []
for _, r in G.iterrows():  # round joints at ground endpoints, except where a deck continues the road
    for p in (Point(r.geometry.coords[0]), Point(r.geometry.coords[-1])):
        if any(p.distance(s) < 0.5 for s in seam_pts): continue
        discs.append(p.buffer(r.width_m / 2, quad_segs=4))
ground_area = unary_union(list(flat(G)) + discs).buffer(0.5).buffer(-0.5).simplify(0.15)
G.to_file(WORK / "roads.gpkg", layer="centerlines_ground")
gpd.GeoDataFrame(geometry=[ground_area], crs=cl.crs).to_file(WORK / "roads.gpkg", layer="road_area")
allp = ground_area if deck_poly is None else ground_area.union(deck_poly)
gpd.GeoDataFrame(geometry=[allp], crs=cl.crs).to_file(WORK / "roads.gpkg", layer="road_area_all")
print(f"{len(br)} OSM bridge lines -> {len(D)} decks on the MassDOT network")
print(D[["deck_id", "street", "passes_over", "span_m", "z_start", "z_end", "max_drop_fixed", "clearance_m", "check"]].to_string())
