"""Headless Blender build of the Saugus Assetto Corsa track.

Run with the bpy module (pip install bpy==5.3.0, Python 3.13) or inside Blender:
    python3 blender/build_track.py [--window minx,miny,maxx,maxy] [--chunk 500] [--terrain-area 12] [--road-area 3]
    blender -b -P blender/build_track.py -- [same args]

Produces out/saugus.blend, out/saugus.fbx and out/texture_<name>/*.jpg.
AC conventions used:
  1ROAD_cX_Y   drivable asphalt (physics: ROAD)        1GRASS_cX_Y  terrain (physics: GRASS)
  LINES_<color>_cX_Y  lane markings (visual only, 3 cm above the road)
  1ROAD_BRnnn  bridge decks, 1WALL_BRnnn_L/R parapets, BRIDGE_BRnnn_slab (visual only)
  1WALL_Bnnn   jersey barriers (physics: WALL)      1WALL_TOWNLINE_nn  invisible wall on the town line         AC_START_0 / AC_PIT_0 / AC_HOTLAP_START_0 / AC_TIME_0_L/R
Every mesh is kept under 65k vertices (KN5 uses 16-bit indices)."""
import sys, os, math, argparse, json
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import numpy as np, geopandas as gpd, rasterio, triangle, shapely, shapely.affinity, shapely.ops
from shapely.geometry import box, Polygon, MultiPolygon
from rasterio.windows import from_bounds
from rasterio.enums import Resampling
import bpy
from config import WORK, OUT

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
ap = argparse.ArgumentParser()
ap.add_argument("--window", help="minx,miny,maxx,maxy in EPSG:6348 metres (test builds)")
ap.add_argument("--chunk", type=float, default=500)
ap.add_argument("--terrain-area", type=float, default=25.0, help="max triangle area m2 for terrain")
ap.add_argument("--far-area", type=float, default=150.0, help="max triangle area m2 for terrain > --near-m from roads")
ap.add_argument("--near-m", type=float, default=15.0, help="terrain within this distance of a road keeps --terrain-area")
ap.add_argument("--edge-m", type=float, default=3.0, help="vertex spacing along road edges / chunk borders")
ap.add_argument("--min-angle", type=float, default=20, help="triangle quality (min angle, deg); lower = faster size grading")
ap.add_argument("--road-area", type=float, default=5.0, help="max triangle area m2 for road surface")
ap.add_argument("--tex-res", type=float, default=0.5, help="orthophoto texture metres/pixel")
ap.add_argument("--tex-group", type=int, default=4, help="chunks per orthophoto texture side (4 x 500 m at 0.5 m = 4096 px)")
ap.add_argument("--ramps", action="store_true", help="also place barriers on Route 1 ramps")
ap.add_argument("--name", default="saugus")
ap.add_argument("--fbx-scale", type=float, default=1.0, help="FBX global scale (use 0.01 if KsEditor shows the track 100x too big)")
a = ap.parse_args(argv)
MAXV = 60000
DASH_M, GAP_M = 3.0, 9.0

# ---------- data ----------
town = gpd.read_file(WORK / "boundary.gpkg", layer="town").geometry.iloc[0]
aoi = gpd.read_file(WORK / "boundary.gpkg", layer="aoi").geometry.iloc[0]
roads = gpd.read_file(WORK / "roads.gpkg", layer="road_area").geometry.iloc[0]
dem = rasterio.open(WORK / "dem_smooth_1m.tif")
Z = dem.read(1); inv = ~dem.transform
ortho_path = sorted(WORK.glob("ortho_*m.tif"))[0]
ortho = rasterio.open(ortho_path)
road_near = roads.buffer(a.near_m, quad_segs=2).simplify(2.0)
ext = aoi if not a.window else aoi.intersection(box(*map(float, a.window.split(","))))
ORIGIN = np.round(np.array(town.centroid.coords[0]) / 100) * 100   # local origin (AC wants coords near 0)

def zat(x, y):
    """bilinear DEM sample"""
    c, r = inv * (np.asarray(x), np.asarray(y))
    c = np.clip(c - 0.5, 0, Z.shape[1] - 2); r = np.clip(r - 0.5, 0, Z.shape[0] - 2)
    c0 = np.floor(c).astype(int); r0 = np.floor(r).astype(int); fc = c - c0; fr = r - r0
    return (Z[r0, c0] * (1 - fc) * (1 - fr) + Z[r0, c0 + 1] * fc * (1 - fr) +
            Z[r0 + 1, c0] * (1 - fc) * fr + Z[r0 + 1, c0 + 1] * fc * fr)

def pslg(geom, seg_len):
    """polygon(s) -> triangle PSLG dict with densified rings and hole markers"""
    V, S, H = [], [], []
    polys = [geom] if isinstance(geom, Polygon) else [g for g in getattr(geom, "geoms", []) if isinstance(g, Polygon)]
    for p in polys:
        if p.area < 1: continue
        p = shapely.segmentize(p, seg_len)
        for k, ring in enumerate([p.exterior, *p.interiors]):
            pts = np.asarray(ring.coords)[:-1]
            if len(pts) < 3: continue
            n0 = len(V); V.extend(pts.tolist())
            S.extend([[n0 + i, n0 + (i + 1) % len(pts)] for i in range(len(pts))])
            if k > 0: H.append(Polygon(ring).representative_point().coords[0])
    if not V: return None
    d = {"vertices": np.array(V), "segments": np.array(S)}
    if H: d["holes"] = np.array(H)
    return d

def tri(geom, max_area, seg_len):
    d = pslg(geom, seg_len)
    if d is None: return None, None
    t = triangle.triangulate(d, f"pq{a.min_angle:g}a{max_area}")
    return t["vertices"], t["triangles"]

def tri_zoned(geom, zones, seg_len):
    """triangulate geom with a max triangle area per zone: zones = [(polygon, max_area), ...] covering geom.
    One PSLG (shared zone edges, no cracks); triangle's regional area constraints do the grading."""
    base = pslg(geom, seg_len)
    if base is None: return None, None
    V = [tuple(np.round(v, 3)) for v in base["vertices"]]; S = [tuple(x) for x in base["segments"]]
    idx = {v: i for i, v in enumerate(V)}
    def vid(v):
        v = tuple(np.round(v, 3))
        if v not in idx: idx[v] = len(V); V.append(v)
        return idx[v]
    regions = []
    for zpoly, area in zones:
        polys = [zpoly] if isinstance(zpoly, Polygon) else [g for g in getattr(zpoly, "geoms", []) if isinstance(g, Polygon)]
        for p in polys:
            if p.area < 1: continue
            regions.append([*p.representative_point().coords[0], 0, area])
            p = shapely.segmentize(p, seg_len)
            for ring in [p.exterior, *p.interiors]:
                pts = np.asarray(ring.coords)[:-1]
                ids = [vid(q) for q in pts]
                S.extend((ids[i], ids[(i + 1) % len(ids)]) for i in range(len(ids)) if ids[i] != ids[(i + 1) % len(ids)])
    d = {"vertices": np.array(V), "segments": np.array(sorted({tuple(sorted(x)) for x in S}))}
    if "holes" in base: d["holes"] = base["holes"]
    if regions: d["regions"] = np.array(regions)
    t = triangle.triangulate(d, f"pq{a.min_angle:g}Aa")
    return t["vertices"], t["triangles"]

def chunk_texture(name, bounds):
    """crop orthophoto for this chunk -> out/texture/<name>.jpg ; returns path, uv bounds"""
    from rasterio.warp import transform_bounds
    tdir = OUT / f"texture_{a.name}"; tdir.mkdir(exist_ok=True)
    w = from_bounds(*bounds, ortho.transform)
    px = int(round((bounds[2] - bounds[0]) / a.tex_res)); py = int(round((bounds[3] - bounds[1]) / a.tex_res))
    img = ortho.read([1, 2, 3], window=w, out_shape=(3, py, px), boundless=True, fill_value=0, resampling=Resampling.average)
    from PIL import Image
    p = tdir / f"{name}.jpg"
    Image.fromarray(np.moveaxis(img, 0, -1)).save(p, quality=88)
    return p

def asphalt_texture():
    """procedural, tileable asphalt (periodic FFT noise) -> out/texture_<name>/asphalt.jpg"""
    from PIL import Image
    p = OUT / f"texture_{a.name}" / "asphalt.jpg"
    if p.exists(): return p
    p.parent.mkdir(exist_ok=True)
    rng = np.random.default_rng(1630)  # Saugus founded 1629/1630
    n = 1024; f = np.fft.fftfreq(n)[:, None] ** 2 + np.fft.fftfreq(n)[None, :] ** 2
    img = np.zeros((n, n))
    for sigma, w in ((0.002, 0.5), (0.02, 0.3), (0.25, 1.0)):   # patches, grain, aggregate
        img += w * np.real(np.fft.ifft2(np.fft.fft2(rng.standard_normal((n, n))) * np.exp(-f / sigma)))
    img = (img - img.mean()) / img.std()
    g = np.clip(70 + 12 * img, 0, 255)
    speck = rng.random((n, n)) > 0.997; g[speck] = 120
    rgb = np.stack([g, g * 0.99, g * 0.97], -1).astype(np.uint8)
    Image.fromarray(rgb).save(p, quality=92)
    return p

ASPHALT_TILE_M = 8.0

def make_mesh(name, V2, T, bounds, mat, world_uv=False):
    z = zat(V2[:, 0], V2[:, 1])
    co = np.column_stack([V2 - ORIGIN, z])
    me = bpy.data.meshes.new(name)
    me.from_pydata(co.tolist(), [], T.tolist())
    uv = me.uv_layers.new(name="UVMap")
    if world_uv:
        u = (V2[:, 0] - ORIGIN[0]) / ASPHALT_TILE_M; v = (V2[:, 1] - ORIGIN[1]) / ASPHALT_TILE_M
    else:
        u = (V2[:, 0] - bounds[0]) / (bounds[2] - bounds[0]); v = (V2[:, 1] - bounds[1]) / (bounds[3] - bounds[1])
    loop_v = np.empty(len(me.loops), dtype=int); me.loops.foreach_get("vertex_index", loop_v)
    uv.data.foreach_set("uv", np.column_stack([u[loop_v], v[loop_v]]).ravel())
    me.materials.append(mat)
    me.validate(); me.update()
    ob = bpy.data.objects.new(name, me); bpy.context.collection.objects.link(ob)
    return ob

def material(name, img_path=None, color=(0.3, 0.3, 0.3, 1)):
    m = bpy.data.materials.new(name); m.use_nodes = True
    bsdf = m.node_tree.nodes["Principled BSDF"]
    bsdf.inputs["Roughness"].default_value = 0.9
    if img_path:
        tex = m.node_tree.nodes.new("ShaderNodeTexImage")
        tex.image = bpy.data.images.load(str(img_path))
        m.node_tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
    else:
        bsdf.inputs["Base Color"].default_value = color
    return m

# ---------- build ----------
bpy.ops.wm.read_factory_settings(use_empty=True)
for old in (OUT / f"texture_{a.name}").glob("ortho_*.jpg"): old.unlink()   # stale textures from earlier builds of this name
asphalt_mat = material("asphalt", asphalt_texture())
tex_mats = {}
minx, miny, maxx, maxy = ext.bounds
C = a.chunk
nx, ny = math.ceil((maxx - minx) / C), math.ceil((maxy - miny) / C)
stats = {"road_obj": 0, "grass_obj": 0, "verts": 0, "tris": 0}
for i in range(nx):
    for j in range(ny):
        b = (minx + i * C, miny + j * C, min(minx + (i + 1) * C, maxx), min(miny + (j + 1) * C, maxy))
        cell = box(*b).intersection(ext)
        if cell.is_empty or cell.area < 10: continue
        tag = f"c{i:02d}_{j:02d}"
        # one orthophoto texture per group of TEX_GROUP x TEX_GROUP chunks keeps the material count low for KsEditor
        gi, gj = i // a.tex_group, j // a.tex_group
        gb = (minx + gi * C * a.tex_group, miny + gj * C * a.tex_group,
              minx + (gi + 1) * C * a.tex_group, miny + (gj + 1) * C * a.tex_group)
        gtag = f"g{gi}_{gj}"
        if gtag not in tex_mats:
            tex_mats[gtag] = material(f"ortho_{gtag}", chunk_texture(f"ortho_{gtag}", gb))
        mat = tex_mats[gtag]
        rd = cell.intersection(roads)
        gr = cell.difference(roads)
        for kind, geom, area, seg in (("1ROAD", rd, a.road_area, a.edge_m), ("1GRASS", gr, a.terrain_area, a.edge_m)):
            if geom.is_empty: continue
            if kind == "1GRASS":   # dense next to roads (kerbs, embankments), coarse scenery further away
                near = geom.intersection(road_near)
                V2, T = tri_zoned(geom, [(near, a.terrain_area), (geom.difference(road_near), a.far_area)], seg)
            else:
                V2, T = tri(geom, area, seg)
            if V2 is None or len(T) == 0: continue
            # split if over the KN5 vertex limit
            parts = [(V2, T)]
            if len(V2) > MAXV:
                k = math.ceil(len(V2) / MAXV) + 1
                cen = V2[T].mean(axis=1)
                order = np.argsort(cen[:, 0] if (b[2] - b[0]) >= (b[3] - b[1]) else cen[:, 1])
                parts = []
                for sl in np.array_split(order, k):
                    used, inv_idx = np.unique(T[sl], return_inverse=True)
                    parts.append((V2[used], inv_idx.reshape(-1, 3)))
            for n, (pv, pt) in enumerate(parts):
                nm = f"{kind}_{tag}" + (f"_{n}" if len(parts) > 1 else "")
                make_mesh(nm, pv, pt, gb, asphalt_mat if kind == "1ROAD" else mat, world_uv=(kind == "1ROAD"))
                stats["road_obj" if kind == "1ROAD" else "grass_obj"] += 1
                stats["verts"] += len(pv); stats["tris"] += len(pt); stats[kind + "_tris"] = stats.get(kind + "_tris", 0) + len(pt)

# ---------- bridge decks (from 12_bridges.py) ----------
# The lidar is bridge-removed, so decks follow a profile built from the approach grades instead of the DEM.
from shapely.geometry import Point as _P
from shapely.ops import substring as _sub
decks = gpd.read_file(WORK / "bridges.gpkg", layer="decks")
decks = decks[decks.geometry.intersects(ext)]
concrete = material("bridge_concrete", color=(0.55, 0.54, 0.52, 1))
BLEND_M = 4.0   # crossfall blends from DEM to the profile over the first/last 4 m

def strip_mesh(name, left, right, mat, ob_hide=False):
    me = bpy.data.meshes.new(name)
    n = len(left); verts = list(left) + list(right)
    faces = [(i, i + 1, n + i + 1, n + i) for i in range(n - 1)]
    me.from_pydata(verts, [], faces); me.materials.append(mat); me.update()
    ob = bpy.data.objects.new(name, me); bpy.context.collection.objects.link(ob); return ob

def box_along(name, line, zf, w, h, below, mat):
    """closed box swept along a 2D line; zf(station)->base z; top at base+h, bottom at base-below"""
    st = np.arange(0, line.length + 0.01, 1.0)
    if st[-1] < line.length: st = np.append(st, line.length)
    P = np.array([line.interpolate(x).coords[0] for x in st])
    T = np.gradient(P, axis=0); T /= np.linalg.norm(T, axis=1)[:, None]; N = np.column_stack([-T[:, 1], T[:, 0]])
    zb = np.array([zf(x) for x in st])
    ring = [(-w / 2, -below), (w / 2, -below), (w / 2, h), (-w / 2, h)]
    verts, faces = [], []
    for i in range(len(st)):
        for (o, dz) in ring:
            q = P[i] + N[i] * o; verts.append((q[0] - ORIGIN[0], q[1] - ORIGIN[1], zb[i] + dz))
    for i in range(len(st) - 1):
        for k in range(4):
            a0, a1 = i * 4 + k, i * 4 + (k + 1) % 4
            faces.append((a0, a1, a1 + 4, a0 + 4))
    faces.append((0, 1, 2, 3)[::-1]); m = (len(st) - 1) * 4; faces.append((m, m + 1, m + 2, m + 3))
    me = bpy.data.meshes.new(name); me.from_pydata(verts, [], faces); me.materials.append(mat); me.update()
    ob = bpy.data.objects.new(name, me); bpy.context.collection.objects.link(ob); return ob

for _, d in decks.iterrows():
    line = d.geometry; prof = np.array(json.loads(d.profile)); L = line.length
    pz = lambda st: float(np.interp(st, np.arange(len(prof)), prof))
    poly = line.buffer(d.width_m / 2, cap_style="flat", join_style="round", quad_segs=4)
    V2, T = tri(poly, a.road_area, 1.5)
    if V2 is None: continue
    st = np.array([line.project(_P(x, y)) for x, y in V2])
    zp = np.interp(st, np.arange(len(prof)), prof)
    zd = zat(V2[:, 0], V2[:, 1])
    t = np.clip(np.minimum(st, L - st) / BLEND_M, 0, 1); t = t * t * (3 - 2 * t)
    zz = zd * (1 - t) + zp * t
    b = poly.bounds; tag = d.deck_id
    co = np.column_stack([V2 - ORIGIN, zz])
    me = bpy.data.meshes.new(f"1ROAD_{tag}"); me.from_pydata(co.tolist(), [], T.tolist())
    uv = me.uv_layers.new(name="UVMap")
    lv = np.empty(len(me.loops), dtype=int); me.loops.foreach_get("vertex_index", lv)
    u = (V2[:, 0] - ORIGIN[0]) / ASPHALT_TILE_M; v = (V2[:, 1] - ORIGIN[1]) / ASPHALT_TILE_M
    uv.data.foreach_set("uv", np.column_stack([u[lv], v[lv]]).ravel()); me.materials.append(asphalt_mat); me.update()
    ob = bpy.data.objects.new(me.name, me); bpy.context.collection.objects.link(ob)
    # structure only over the true span (+1 m onto the abutments)
    # structure wherever the deck floats >0.3 m above the (bridge-removed) ground, at least the OSM span
    sts = np.arange(0, L + 0.01, 0.5)
    gap = np.array([pz(x) for x in sts]) - zat(*np.array([line.interpolate(x).coords[0] for x in sts]).T)
    up = sts[gap > 0.3]
    s0 = max(min(d.span_start, up.min() if len(up) else d.span_start) - 1, 0)
    s1 = min(max(d.span_end, up.max() if len(up) else d.span_end) + 1, L)
    span = _sub(line, s0, s1)
    for at in (s0, s1):   # abutment walls closing the ends of the gap
        tip = _sub(line, max(at - 0.4, 0), min(at + 0.4, L))
        if tip.length < 0.2: continue
        nrm_line = shapely.affinity.rotate(tip, 90, origin=line.interpolate(at))
        nrm_line = shapely.affinity.scale(nrm_line, (d.width_m + 0.8) / max(nrm_line.length, 0.01), (d.width_m + 0.8) / max(nrm_line.length, 0.01), origin=line.interpolate(at))
        depth = pz(at) - float(np.min(zat(*np.array([line.interpolate(min(max(at + k, 0), L)).coords[0] for k in (-6, -3, 0, 3, 6)]).T))) + 1.5
        box_along(f"BRIDGE_{tag}_abut{int(at)}", nrm_line, lambda x, at=at: pz(at) - 1.2, 0.8, 0.0, max(depth, 0.5), concrete)
    box_along(f"BRIDGE_{tag}_slab", span, lambda x: pz(x + s0) - 0.05, d.width_m + 0.8, 0.0, 1.2, concrete)
    for side, sgn in (("L", 1), ("R", -1)):
        edge = span.simplify(0.3).offset_curve(sgn * (d.width_m / 2 + 0.2), join_style="mitre")
        if edge.geom_type == "MultiLineString": edge = shapely.ops.linemerge(edge)
        if edge.geom_type == "MultiLineString": edge = max(edge.geoms, key=lambda g: g.length)
        if edge.is_empty or edge.length < 2: continue
        box_along(f"1WALL_{tag}_{side}", edge, lambda x, e=edge: pz(line.project(e.interpolate(x))) , 0.4, 0.9, 0.05, concrete)
    stats["bridges"] = stats.get("bridges", 0) + 1

# ---------- lane markings (from 14_markings.py), draped on the road meshes by ray casting ----------
from mathutils.bvhtree import BVHTree
from mathutils import Vector
rv, rp = [], []
for ob in bpy.data.objects:
    if ob.type == "MESH" and ob.name.startswith("1ROAD"):
        off = len(rv); rv.extend(v.co[:] for v in ob.data.vertices); rp.extend([off + i for i in p.vertices] for p in ob.data.polygons)
bvh = BVHTree.FromPolygons(rv, rp) if rv else None
mk = gpd.read_file(WORK / "markings.gpkg", layer="lines")
mk = mk[mk.geometry.intersects(ext)]
mats = {"white": material("line_white", color=(0.85, 0.85, 0.82, 1)), "yellow": material("line_yellow", color=(0.85, 0.65, 0.12, 1))}
groups = {}
for _, m in mk.iterrows():
    line = m.geometry
    if m.dash:
        L = line.length; ivs = [(x, min(x + DASH_M, L)) for x in np.arange(2.0, L - 1, DASH_M + GAP_M)]
    else:
        ivs = [(0.0, line.length)]
    c = line.interpolate(0.5, normalized=True)
    i, j = int((c.x - minx) // C), int((c.y - miny) // C)
    key = (m.color, i, j)
    for s0, s1 in ivs:
        st = np.append(np.arange(s0, s1, 1.5), s1)
        if len(st) < 2: continue
        P = np.array([line.interpolate(x).coords[0] for x in st])
        T_ = np.gradient(P, axis=0); nn = np.linalg.norm(T_, axis=1); nn[nn == 0] = 1; T_ /= nn[:, None]
        N = np.column_stack([-T_[:, 1], T_[:, 0]]) * m.width / 2
        zg = zat(P[:, 0], P[:, 1])
        start = zg + (12.0 if m.surface != "ground" else 2.0)    # decks: cast from above the deck; ground: from below any deck
        left, right = [], []
        for k in range(len(st)):
            hit = bvh.ray_cast(Vector((P[k, 0] - ORIGIN[0], P[k, 1] - ORIGIN[1], start[k])), Vector((0, 0, -1)), 20.0) if bvh else (None,)
            zz = (hit[0].z if hit[0] is not None else zg[k]) + 0.03
            for arr, sg in ((left, 1), (right, -1)):
                q = P[k] + sg * N[k]; arr.append((q[0] - ORIGIN[0], q[1] - ORIGIN[1], zz))
        groups.setdefault(key, []).append((left, right))
for (color, i, j), strips in groups.items():
    verts, faces = [], []
    for left, right in strips:
        n = len(left); o = len(verts); verts += left + right
        faces += [(o + k, o + n + k, o + n + k + 1, o + k + 1) for k in range(n - 1)]
    me = bpy.data.meshes.new(f"LINES_{color}_c{i:02d}_{j:02d}"); me.from_pydata(verts, [], faces); me.materials.append(mats[color]); me.update()
    ob = bpy.data.objects.new(me.name, me); bpy.context.collection.objects.link(ob)
stats["marking_objs"] = len(groups)

# ---------- jersey barriers ----------
# one row of 3 m precast sections along each barrier line (work/barriers.gpkg:lines, from 11_barrier_lines.py)
prof = [(-0.30, 0), (0.30, 0), (0.30, 0.08), (0.10, 0.33), (0.075, 0.81), (-0.075, 0.81), (-0.10, 0.33), (-0.30, 0.08)]
lines = gpd.read_file(WORK / "barriers.gpkg", layer="lines")
bm = lines if a.ramps else lines[lines.kind == "town_line"]
bm = bm[bm.geometry.intersects(ext)]
wall_mat = material("jersey_concrete", color=(0.75, 0.74, 0.70, 1))
SEG = 3.0
for _, r in bm.iterrows():
    (x0, y0), (x1, y1) = r.geometry.coords[0], r.geometry.coords[-1]
    L = math.hypot(x1 - x0, y1 - y0); along = np.array([(x1 - x0) / L, (y1 - y0) / L]); nrm = np.array([-along[1], along[0]])
    n = max(1, math.ceil(L / SEG)); start = np.array([x0, y0]) + along * (L - n * SEG) / 2
    verts, faces = [], []
    for s in range(n):
        a0 = start + along * (s * SEG + 0.02); a1 = start + along * ((s + 1) * SEG - 0.02)
        base = len(verts)
        for end in (a0, a1):
            zg = float(zat(end[0], end[1])) - 0.05          # sink 5 cm so no gap on cambered roads
            for (t, h) in prof:
                q = end + nrm * t
                verts.append((q[0] - ORIGIN[0], q[1] - ORIGIN[1], zg + h))
        m = len(prof)
        for k in range(m):
            faces.append((base + k, base + (k + 1) % m, base + m + (k + 1) % m, base + m + k))
        faces.append(tuple(base + k for k in range(m))[::-1]); faces.append(tuple(base + m + k for k in range(m)))
    me = bpy.data.meshes.new(f"1WALL_{r.id}"); me.from_pydata(verts, [], faces); me.materials.append(wall_mat); me.update()
    ob = bpy.data.objects.new(f"1WALL_{r.id}", me); bpy.context.collection.objects.link(ob)

# ---------- invisible perimeter wall on the town line ----------
# keeps cars from driving across grass/lots out of town. Mark these objects not renderable in KsEditor.
ring = shapely.segmentize(max(getattr(town, "geoms", [town]), key=lambda g: g.area).exterior, 4.0).intersection(ext)
inv_mat = material("invisible_wall", color=(1, 0, 1, 1))
parts = [g for g in getattr(ring, "geoms", [ring]) if g.length > 0]
wn = 0
for g in parts:
    co = np.asarray(g.coords)
    for k0 in range(0, len(co) - 1, 4000):
        c = co[k0:k0 + 4001]
        zg = zat(c[:, 0], c[:, 1])
        verts = [(x - ORIGIN[0], y - ORIGIN[1], z - 2.0) for (x, y), z in zip(c, zg)] + \
                [(x - ORIGIN[0], y - ORIGIN[1], z + 6.0) for (x, y), z in zip(c, zg)]
        n = len(c)
        faces = [(i, i + 1, n + i + 1, n + i) for i in range(n - 1)]
        wn += 1
        me = bpy.data.meshes.new(f"1WALL_TOWNLINE_{wn:02d}"); me.from_pydata(verts, [], faces); me.materials.append(inv_mat); me.update()
        ob = bpy.data.objects.new(me.name, me); bpy.context.collection.objects.link(ob)
        ob.hide_render = True

# ---------- AC spawn / timing empties ----------
# start on Route 1 northbound near the middle of town; AC empties point along local -Y in Blender => rotate to heading
cl = gpd.read_file(WORK / "roads.gpkg", layer="centerlines_ground")   # ground pieces only (DEM is valid there)
r1 = cl[cl.is_route1 & ~cl.is_ramp & (cl.ROUTE_DIRE == "NB")]
r1 = r1 if len(r1) else cl
m1 = shapely.ops.linemerge(r1.union_all())
m1 = max(getattr(m1, "geoms", [m1]), key=lambda g: g.intersection(ext).length)
seg = m1.intersection(ext)
if seg.geom_type != "LineString": seg = max(getattr(seg, "geoms", [seg]), key=lambda g: g.length)
N_SPAWN = 12   # pit boxes / grid slots = max cars in a session

def empty(name, d, side=0.0, up=1.0):
    """AC wants spawn pivots Y-up, Z-forward. With the FBX export below (forward -Z, up Y), Blender +Z -> AC +Y and
    Blender -Y -> AC +Z, so the empty's local -Y must point along the direction of travel: yaw = pi - heading."""
    d = min(max(d, 0), seg.length - 2)
    p = seg.interpolate(d); q = seg.interpolate(d + 2)
    hd = math.atan2(q.x - p.x, q.y - p.y)                 # clockwise from north
    off = np.array([math.cos(hd), -math.sin(hd)]) * side  # +side = right of travel
    x, y = p.x + off[0], p.y + off[1]
    e = bpy.data.objects.new(name, None); bpy.context.collection.objects.link(e)
    e.empty_display_type = "ARROWS"
    e.location = (x - ORIGIN[0], y - ORIGIN[1], float(zat(x, y)) + up)
    e.rotation_euler = (0, 0, math.pi - hd)
# NB direction: make sure seg runs northwards
if seg.coords[-1][1] < seg.coords[0][1]: seg = shapely.reverse(seg)
mid = seg.length / 2
lanes_off = (-1.75, 1.75)   # two lanes, staggered grid
for k in range(N_SPAWN):
    empty(f"AC_START_{k}", mid - 8 * k, lanes_off[k % 2])
    empty(f"AC_PIT_{k}", mid - 8 * k - 120, lanes_off[k % 2])
empty("AC_HOTLAP_START_0", mid - 250)
empty("AC_TIME_0_L", mid + 30, -9); empty("AC_TIME_0_R", mid + 30, 9)
empty("AC_TIME_1_L", mid + 230, -9); empty("AC_TIME_1_R", mid + 230, 9)

OUT.mkdir(exist_ok=True)
blend = OUT / f"{a.name}.blend"; fbx = OUT / f"{a.name}.fbx"
bpy.ops.wm.save_as_mainfile(filepath=str(blend), compress=True)
bpy.ops.export_scene.fbx(filepath=str(fbx), use_selection=False, global_scale=a.fbx_scale, apply_unit_scale=True, apply_scale_options="FBX_SCALE_ALL",
                         axis_forward="-Z", axis_up="Y", path_mode="STRIP", embed_textures=False, mesh_smooth_type="FACE")
with open(OUT / f"{a.name}_origin.txt", "w") as f:
    f.write(f"EPSG:6348 origin of local coordinates: {ORIGIN[0]:.1f} {ORIGIN[1]:.1f}\n")
print("chunks", nx * ny, stats, "barriers", len(bm), "->", fbx)
