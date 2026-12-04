"""Street-name signs at every junction of two or more named streets (green MA-style blades on a post).
Output: work/signs.gpkg:signs (point at the curb corner, name_a, heading_a, name_b, heading_b)
        work/sign_atlas_<n>.png + work/sign_atlas.json (texture cell per street name)"""
import json, math, re, numpy as np, geopandas as gpd
from collections import defaultdict
from shapely.geometry import Point
from PIL import Image, ImageDraw, ImageFont
import matplotlib
from config import WORK

FONT = str(__import__("pathlib").Path(matplotlib.__file__).parent / "mpl-data/fonts/ttf/DejaVuSans-Bold.ttf")
ABBR = {"STREET": "St", "AVENUE": "Ave", "ROAD": "Rd", "DRIVE": "Dr", "TERRACE": "Ter", "PLACE": "Pl", "LANE": "Ln",
        "PARKWAY": "Pkwy", "HIGHWAY": "Hwy", "COURT": "Ct", "CIRCLE": "Cir", "BOULEVARD": "Blvd", "SQUARE": "Sq",
        "TURNPIKE": "Tpke", "EXTENSION": "Ext", "NORTH": "N", "SOUTH": "S", "EAST": "E", "WEST": "W"}
def pretty(n):
    w = str(n).split()
    return " ".join(ABBR.get(x, x.title()) if i == len(w) - 1 or x in ("NORTH", "SOUTH", "EAST", "WEST") else x.title()
                    for i, x in enumerate(w)).replace("Mc", "Mc")

cl = gpd.read_file(WORK / "roads.gpkg", layer="centerlines_ground")
cl = cl[cl.STREETNAME.notna() & ~cl.STREETNAME.str.startswith("RAMP") & (cl.RDTYPE != 1)]
road_all = gpd.read_file(WORK / "roads.gpkg", layer="road_area_all").geometry.iloc[0]
town = gpd.read_file(WORK / "boundary.gpkg", layer="town").geometry.iloc[0]

key = lambda p: (round(p[0], 1), round(p[1], 1))
ends = defaultdict(list)       # node -> [(street, outward bearing unit vector, width, rdtype)]
for _, r in cl.iterrows():
    g = r.geometry
    if g.length < 4: continue
    for at_start in (True, False):
        p = g.coords[0] if at_start else g.coords[-1]
        q = g.interpolate(min(6, g.length / 2)) if at_start else g.interpolate(max(g.length - 6, g.length / 2))
        v = np.array([q.x - p[0], q.y - p[1]]); v /= (np.linalg.norm(v) + 1e-9)
        ends[key(p)].append((r.STREETNAME, v, r.width_m, int(r.RDTYPE)))

rows = []
for node, arms in ends.items():
    names = {}
    for n, v, w, t in arms:
        if n not in names or t < names[n][2]: names[n] = (v, w, t)
    if len(names) < 2 or len(arms) < 3 and len(names) < 2: continue
    # the two most important streets at the junction
    (na, (va, wa, _)), (nb, (vb, wb, _)) = sorted(names.items(), key=lambda kv: kv[1][2])[:2]
    p0 = np.array(node)
    if not town.contains(Point(p0)): continue
    # corner position: try the four quadrants, keep the first that's off the pavement
    for sa, sb in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
        pos = p0 + sa * va * (wb / 2 + 1.6) + sb * vb * (wa / 2 + 1.6)
        if not road_all.contains(Point(pos)): break
    else:
        continue
    hd = lambda v: math.degrees(math.atan2(v[0], v[1])) % 360
    rows.append(dict(name_a=pretty(na), heading_a=round(hd(va), 1), name_b=pretty(nb), heading_b=round(hd(vb), 1), geometry=Point(pos)))
S = gpd.GeoDataFrame(rows, crs=cl.crs)
# one sign per junction cluster (dual carriageways / split nodes produce several within a few metres)
keep, seen = [], []
for i, r in S.iterrows():
    k = frozenset((r.name_a, r.name_b))
    if any(k == kk and r.geometry.distance(pp) < 25 for kk, pp in seen): continue
    seen.append((k, r.geometry)); keep.append(i)
S = S.loc[keep]
S.to_file(WORK / "signs.gpkg", layer="signs")

# texture atlas: 512 x 112 px per name, 8 x 36 cells per 4096 x 4032 atlas
names = sorted(set(S.name_a) | set(S.name_b))
CW, CH, COLS, ROWS = 512, 112, 8, 36
font = ImageFont.truetype(FONT, 70)
atlas, cells = [], {}
for i, n in enumerate(names):
    a, k = divmod(i, COLS * ROWS)
    if a >= len(atlas): atlas.append(Image.new("RGB", (CW * COLS, CH * ROWS), (0, 106, 77)))
    r_, c_ = divmod(k, COLS)
    cell = Image.new("RGB", (CW, CH), (0, 106, 77)); d = ImageDraw.Draw(cell)
    d.rounded_rectangle([4, 4, CW - 5, CH - 5], radius=10, outline=(255, 255, 255), width=5)
    size = 70
    while size > 30:
        f = ImageFont.truetype(FONT, size); w = d.textlength(n, font=f)
        if w < CW - 40: break
        size -= 4
    d.text((CW / 2, CH / 2 + 2), n, font=f, fill=(255, 255, 255), anchor="mm")
    atlas[a].paste(cell, (c_ * CW, r_ * CH))
    cells[n] = dict(atlas=a, u0=c_ * CW / (CW * COLS), v0=1 - (r_ + 1) * CH / (CH * ROWS),
                    u1=(c_ + 1) * CW / (CW * COLS), v1=1 - r_ * CH / (CH * ROWS))
for a, im in enumerate(atlas): im.save(WORK / f"sign_atlas_{a}.png")
(WORK / "sign_atlas.json").write_text(json.dumps(cells))
print(len(S), "signs,", len(names), "street names,", len(atlas), "atlas textures")
