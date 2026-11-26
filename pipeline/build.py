#!/usr/bin/env python3
"""Build data/*.json for the Spain strategy map from the raw cache written by fetch.py.

    python3 pipeline/build.py [--cache raw] [--out data] [--preview /tmp/preview.png]

Needs numpy, pillow and shapely (pip install numpy pillow shapely).

Pipeline: IGN municipal boundaries (es-atlas) -> Lambert conformal conic projection (Canary Islands moved into an
inset) -> pointy-top hex grid (5 km circumradius, ~65 km2 per hex) -> each hex sampled on a ~75-point lattice for
land/sea/country, municipality, elevation (Terrarium DEM) and CORINE land cover -> municipal statistics (INE) are
spread over hexes in proportion to how much of each municipality falls in each hex.
"""
import argparse
import collections
import glob
import json
import math
import os
import re
import sys
import time
import unicodedata
import warnings

import numpy as np
import shapely
from PIL import Image
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Polygon
from shapely.strtree import STRtree

warnings.filterwarnings("ignore", category=RuntimeWarning)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
S = 5.0  # world units per km
R = 25.0  # hex circumradius in world units (= 5 km)
HEX_W = math.sqrt(3) * R
HEX_AREA_KM2 = 1.5 * math.sqrt(3) * (R / S) ** 2
PAD_KM = 45.0
CITY_MIN_POP = 20000
TERRAIN_Z = 8

# Province -> autonomous community (INE codes)
CCAA_PROVS = {
    "01": ["04", "11", "14", "18", "21", "23", "29", "41"], "02": ["22", "44", "50"], "03": ["33"], "04": ["07"],
    "05": ["35", "38"], "06": ["39"], "07": ["05", "09", "24", "34", "37", "40", "42", "47", "49"],
    "08": ["02", "13", "16", "19", "45"], "09": ["08", "17", "25", "43"], "10": ["03", "12", "46"],
    "11": ["06", "10"], "12": ["15", "27", "32", "36"], "13": ["28"], "14": ["30"], "15": ["31"],
    "16": ["01", "20", "48"], "17": ["26"], "18": ["51"], "19": ["52"],
}
PROV_CCAA = {p: c for c, ps in CCAA_PROVS.items() for p in ps}
CCAA_INFO = {  # short display name, border/banner colour
    "01": ("Andalucía", "#2e9e57"), "02": ("Aragón", "#26a69a"), "03": ("Asturias", "#1e63c4"),
    "04": ("Illes Balears", "#ab47bc"), "05": ("Canarias", "#f2c12e"), "06": ("Cantabria", "#e57373"),
    "07": ("Castilla y León", "#d4a017"), "08": ("Castilla-La Mancha", "#7b1fa2"), "09": ("Cataluña", "#f6d40e"),
    "10": ("C. Valenciana", "#ff7043"), "11": ("Extremadura", "#607d8b"), "12": ("Galicia", "#29b6d6"),
    "13": ("Madrid", "#e53935"), "14": ("Murcia", "#a0522d"), "15": ("Navarra", "#c62828"),
    "16": ("País Vasco", "#2e7d32"), "17": ("La Rioja", "#5e35b1"), "18": ("Ceuta", "#90a4ae"),
    "19": ("Melilla", "#4fc3f7"),
}
CCAA_FULL = {
    "01": "Andalucía", "02": "Aragón", "03": "Principado de Asturias", "04": "Illes Balears", "05": "Canarias",
    "06": "Cantabria", "07": "Castilla y León", "08": "Castilla-La Mancha", "09": "Cataluña / Catalunya",
    "10": "Comunitat Valenciana", "11": "Extremadura", "12": "Galicia", "13": "Comunidad de Madrid",
    "14": "Región de Murcia", "15": "Comunidad Foral de Navarra", "16": "País Vasco / Euskadi", "17": "La Rioja",
    "18": "Ceuta", "19": "Melilla",
}
# Seats of the autonomous governments (Canarias shares its capital between two cities)
REGIONAL_CAPITALS = {"41091", "50297", "33044", "07040", "38038", "35016", "39075", "47186", "45168", "08019",
                     "46250", "06083", "15078", "28079", "30030", "31201", "01059", "26089", "51001", "52001"}
PROVINCE_CAPITAL_NAMES = {
    "01": "Vitoria-Gasteiz", "02": "Albacete", "03": "Alicante", "04": "Almería", "05": "Ávila", "06": "Badajoz",
    "07": "Palma", "08": "Barcelona", "09": "Burgos", "10": "Cáceres", "11": "Cádiz", "12": "Castellón de la Plana",
    "13": "Ciudad Real", "14": "Córdoba", "15": "A Coruña", "16": "Cuenca", "17": "Girona", "18": "Granada",
    "19": "Guadalajara", "20": "Donostia", "21": "Huelva", "22": "Huesca", "23": "Jaén", "24": "León", "25": "Lleida",
    "26": "Logroño", "27": "Lugo", "28": "Madrid", "29": "Málaga", "30": "Murcia", "31": "Pamplona", "32": "Ourense",
    "33": "Oviedo", "34": "Palencia", "35": "Las Palmas de Gran Canaria", "36": "Pontevedra", "37": "Salamanca",
    "38": "Santa Cruz de Tenerife", "39": "Santander", "40": "Segovia", "41": "Sevilla", "42": "Soria",
    "43": "Tarragona", "44": "Teruel", "45": "Toledo", "46": "València", "47": "Valladolid", "48": "Bilbao",
    "49": "Zamora", "50": "Zaragoza", "51": "Ceuta", "52": "Melilla",
}

# CORINE Land Cover legend colours (exact RGB of the IGN WMS rendering) -> CLC code
CLC_RGB = {
    (230, 0, 77): 111, (255, 0, 0): 112, (204, 77, 242): 121, (204, 0, 0): 122, (230, 204, 204): 123,
    (230, 204, 230): 124, (166, 0, 204): 131, (166, 77, 0): 132, (255, 77, 255): 133, (255, 166, 255): 141,
    (255, 230, 255): 142, (255, 255, 168): 211, (255, 255, 0): 212, (230, 230, 0): 213, (230, 128, 0): 221,
    (242, 166, 77): 222, (230, 166, 0): 223, (230, 230, 77): 231, (255, 230, 166): 241, (255, 230, 77): 242,
    (230, 204, 77): 243, (242, 204, 166): 244, (128, 255, 0): 311, (0, 166, 0): 312, (77, 255, 0): 313,
    (204, 242, 77): 321, (166, 255, 128): 322, (166, 230, 77): 323, (166, 242, 0): 324, (230, 230, 230): 331,
    (204, 204, 204): 332, (204, 255, 204): 333, (0, 0, 0): 334, (166, 230, 204): 335, (166, 166, 255): 411,
    (77, 77, 255): 412, (204, 204, 255): 421, (230, 230, 255): 422, (166, 166, 230): 423, (0, 204, 242): 511,
    (128, 242, 230): 512, (0, 255, 166): 521, (166, 255, 230): 522, (230, 242, 255): 523,
}
# Land-cover groups used for hex terrain (CLC codes)
GROUPS = collections.OrderedDict([
    ("urban", [111, 112, 121, 122, 123, 124, 133, 141, 142]),
    ("mine", [131, 132]),
    ("cropland", [211, 241, 242, 243]),
    ("irrigated", [212, 213]),
    ("orchard", [222]),
    ("olive", [223]),
    ("vineyard", [221]),
    ("dehesa", [244]),
    ("grassland", [231, 321]),
    ("forest_broadleaf", [311]),
    ("forest_conifer", [312]),
    ("forest_mixed", [313]),
    ("scrub", [322, 323, 324]),
    ("sparse", [331, 333, 334]),
    ("rock", [332]),
    ("snow", [335]),
    ("wetland", [411, 412, 421, 422, 423]),
    ("water", [511, 512, 521, 522, 523]),
])
COVER_TABLE = [
    {"id": 0, "key": "none", "name": "None", "rule": "Water, foreign land, or no CORINE pixels in the hex."},
    {"id": 1, "key": "cropland", "name": "Farmland", "color": "#c8b35a", "clc": [211, 241, 242, 243],
     "rule": "Rain-fed arable land and mixed farming (CLC 211, 241-243) is the largest group."},
    {"id": 2, "key": "irrigated", "name": "Irrigated farmland", "color": "#8fbf45", "clc": [212, 213],
     "rule": "Permanently irrigated land and rice fields (CLC 212-213) is the largest group."},
    {"id": 3, "key": "orchard", "name": "Orchards & citrus", "color": "#a3b84a", "clc": [222],
     "rule": "Fruit trees and berry plantations, including citrus (CLC 222) is the largest group."},
    {"id": 4, "key": "olive", "name": "Olive groves", "color": "#9a9a3e", "clc": [223],
     "rule": "Olive groves (CLC 223) is the largest group."},
    {"id": 5, "key": "vineyard", "name": "Vineyards", "color": "#a86a4a", "clc": [221],
     "rule": "Vineyards (CLC 221) is the largest group."},
    {"id": 6, "key": "dehesa", "name": "Dehesa", "color": "#b3a65c", "clc": [244],
     "rule": "Agro-forestry, the oak wood-pasture of the south-west (CLC 244) is the largest group."},
    {"id": 7, "key": "grassland", "name": "Grassland & pasture", "color": "#74a84a", "clc": [231, 321],
     "rule": "Pastures and natural grassland (CLC 231, 321) is the largest group."},
    {"id": 8, "key": "forest_broadleaf", "name": "Broadleaf forest", "color": "#4a8a3a", "clc": [311],
     "rule": "Forest (CLC 311-313) is the largest group and broadleaf (311) the largest forest type."},
    {"id": 9, "key": "forest_conifer", "name": "Conifer forest", "color": "#2f6a3c", "clc": [312],
     "rule": "Forest is the largest group and conifer (312) the largest forest type."},
    {"id": 10, "key": "forest_mixed", "name": "Mixed forest", "color": "#3c7a3a", "clc": [313],
     "rule": "Forest is the largest group and mixed (313) the largest forest type."},
    {"id": 11, "key": "scrub", "name": "Scrubland", "color": "#8f9a5a", "clc": [322, 323, 324],
     "rule": "Heath, Mediterranean scrub (matorral) and woodland-shrub (CLC 322-324) is the largest group."},
    {"id": 12, "key": "sparse", "name": "Badlands", "color": "#d2bb84", "clc": [331, 333, 334],
     "rule": "Beaches, dunes, sparsely vegetated land and burnt areas (CLC 331, 333, 334) is the largest group."},
    {"id": 13, "key": "rock", "name": "Bare rock & lava", "color": "#9d968a", "clc": [332],
     "rule": "Bare rock, including lava fields (CLC 332) is the largest group."},
    {"id": 14, "key": "snow", "name": "Snow", "color": "#e9eef2", "clc": [335],
     "rule": "Glaciers and perpetual snow (CLC 335) is the largest group."},
    {"id": 15, "key": "wetland", "name": "Wetland & salt marsh", "color": "#6b9a7a", "clc": [411, 412, 421, 422, 423],
     "rule": "Marshes, peat bogs, salt marshes, salines and intertidal flats (CLC 4xx) is the largest group."},
    {"id": 16, "key": "urban", "name": "Urban", "color": "#9a8d8f", "clc": [111, 112, 121, 122, 123, 124, 133, 141, 142],
     "rule": "Artificial surfaces (CLC 111-142, without mines and dumps) cover at least 30% of the hex's land."},
]
COVER_ID = {c["key"]: c["id"] for c in COVER_TABLE}

SEA_LABELS = [
    ("Atlantic Ocean", -11.3, 40.6, "ocean"), ("Cantabrian Sea", -5.2, 44.25, "sea"),
    ("Mediterranean Sea", 2.6, 38.9, "sea"), ("Alboran Sea", -3.6, 36.05, "sea"),
    ("Gulf of Cádiz", -6.95, 36.72, "sea"), ("Balearic Sea", 1.6, 40.25, "sea"),
    ("Portugal", -8.1, 39.7, "country"), ("France", 0.6, 44.15, "country"), ("Andorra", 1.55, 42.56, "country"),
    ("Morocco", -4.6, 34.7, "country"), ("Algeria", 0.4, 35.25, "country"),
]


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def norm(s):
    s = unicodedata.normalize("NFKD", s.lower())
    return "".join(ch for ch in s if not unicodedata.combining(ch))


def num(s):
    s = s.strip().strip('"')
    if s in ("", "..", ".", "-", "_"):
        return None
    try:
        return float(s.replace(".", "").replace(",", "."))
    except ValueError:
        return None


ARTICLE = re.compile(r"^(.*), (A|O|As|Os|El|La|Los|Las|Els|Les|Lo|Es|Sa|Ses|Al|L'|S')$")


def pretty_name(name):
    """INE writes 'Coruña, A' and 'Hospitalet de Llobregat, L''; put the article in front."""
    parts = []
    for part in name.split("/"):
        m = ARTICLE.match(part.strip())
        if m:
            art = m.group(2)
            part = art + m.group(1) if art.endswith("'") else f"{art} {m.group(1)}"
        parts.append(part.strip())
    return "/".join(parts)


def short_name(name):
    return name.split("/")[0].strip()


# --- projection ----------------------------------------------------------------------------------------------
class LCC:
    """Lambert conformal conic on a sphere, km. Standard parallels 37/43 N, origin 40 N 3.5 W."""

    def __init__(self, lat1=37.0, lat2=43.0, lat0=40.0, lon0=-3.5, radius=6371.0088):
        p1, p2, p0 = map(math.radians, (lat1, lat2, lat0))
        self.n = math.log(math.cos(p1) / math.cos(p2)) / math.log(
            math.tan(math.pi / 4 + p2 / 2) / math.tan(math.pi / 4 + p1 / 2))
        self.F = math.cos(p1) * math.tan(math.pi / 4 + p1 / 2) ** self.n / self.n
        self.R = radius
        self.rho0 = radius * self.F / math.tan(math.pi / 4 + p0 / 2) ** self.n
        self.lon0 = math.radians(lon0)
        self.params = {"lat1": lat1, "lat2": lat2, "lat0": lat0, "lon0": lon0, "R": radius}

    def fwd(self, lon, lat):
        lon = np.radians(np.asarray(lon, dtype=float))
        lat = np.radians(np.asarray(lat, dtype=float))
        rho = self.R * self.F / np.tan(np.pi / 4 + lat / 2) ** self.n
        th = self.n * (lon - self.lon0)
        return rho * np.sin(th), self.rho0 - rho * np.cos(th)

    def inv(self, x, y):
        x = np.asarray(x, dtype=float)
        dy = self.rho0 - np.asarray(y, dtype=float)
        rho = np.sqrt(x * x + dy * dy)
        th = np.arctan2(x, dy)
        lat = 2 * np.arctan((self.R * self.F / rho) ** (1 / self.n)) - np.pi / 2
        lon = self.lon0 + th / self.n
        return np.degrees(lon), np.degrees(lat)


class MapProj:
    def __init__(self, lcc, xmin, ymax, shift, inset_km):
        self.lcc, self.xmin, self.ymax, self.shift, self.inset_km = lcc, xmin, ymax, shift, inset_km

    @staticmethod
    def is_canary_lonlat(lon, lat):
        return (np.asarray(lon) < -12.5) & (np.asarray(lat) < 30.5)

    def km(self, lon, lat):
        x, y = self.lcc.fwd(lon, lat)
        m = self.is_canary_lonlat(lon, lat)
        x = np.where(m, x + self.shift[0], x)
        y = np.where(m, y + self.shift[1], y)
        return x, y

    def world(self, lon, lat):
        x, y = self.km(lon, lat)
        return (x - self.xmin) * S, (self.ymax - y) * S

    def in_inset_world(self, X, Y):
        x0, y0, x1, y1 = self.inset_km
        x = np.asarray(X) / S + self.xmin
        y = self.ymax - np.asarray(Y) / S
        return (x >= x0) & (x <= x1) & (y >= y0) & (y <= y1)

    def lonlat(self, X, Y):
        x = np.asarray(X, dtype=float) / S + self.xmin
        y = self.ymax - np.asarray(Y, dtype=float) / S
        m = self.in_inset_world(X, Y)
        x = np.where(m, x - self.shift[0], x)
        y = np.where(m, y - self.shift[1], y)
        return self.lcc.inv(x, y)


# --- hex grid (pointy-top, odd rows shifted right) -------------------------------------------------------------
class Grid:
    def __init__(self, width, height):
        self.cols = int(math.ceil((width - HEX_W / 2) / HEX_W))
        self.rows = int(math.ceil((height - 2 * R) / (1.5 * R))) + 1
        self.n = self.cols * self.rows
        idx = np.arange(self.n)
        self.row = idx // self.cols
        self.col = idx % self.cols
        self.cx = (self.col + 0.5 * (self.row & 1)) * HEX_W + HEX_W / 2
        self.cy = self.row * 1.5 * R + R
        self.width = self.cols * HEX_W + HEX_W / 2
        self.height = (self.rows - 1) * 1.5 * R + 2 * R
        even = [(1, 0), (0, -1), (-1, -1), (-1, 0), (-1, 1), (0, 1)]
        odd = [(1, 0), (1, -1), (0, -1), (-1, 0), (0, 1), (1, 1)]
        nb = np.full((self.n, 6), -1, dtype=np.int64)
        for k in range(6):
            dc = np.where(self.row & 1, odd[k][0], even[k][0])
            dr = np.where(self.row & 1, odd[k][1], even[k][1])
            c, r = self.col + dc, self.row + dr
            ok = (c >= 0) & (c < self.cols) & (r >= 0) & (r < self.rows)
            nb[ok, k] = (r * self.cols + c)[ok]
        self.nb = nb

    def cell_at(self, X, Y):
        X = np.asarray(X, dtype=float) - HEX_W / 2
        Y = np.asarray(Y, dtype=float) - R
        q = (math.sqrt(3) / 3 * X - Y / 3) / R
        r = (2 / 3 * Y) / R
        # cube round
        x, z = q, r
        y = -x - z
        rx, ry, rz = np.round(x), np.round(y), np.round(z)
        dx, dy, dz = np.abs(rx - x), np.abs(ry - y), np.abs(rz - z)
        fx = (dx > dy) & (dx > dz)
        fz = ~fx & (dz >= dy)
        rx = np.where(fx, -ry - rz, rx)
        rz = np.where(fz, -rx - ry, rz)
        row = rz.astype(np.int64)
        col = (rx + (row - (row & 1)) / 2).astype(np.int64)
        ok = (col >= 0) & (col < self.cols) & (row >= 0) & (row < self.rows)
        return np.where(ok, row * self.cols + col, -1)


def hex_lattice(spacing):
    pts = []
    rng = int(R / spacing) + 2
    for j in range(-2 * rng, 2 * rng + 1):
        for i in range(-2 * rng, 2 * rng + 1):
            x = (i + 0.5 * (j & 1)) * spacing
            y = j * spacing * math.sqrt(3) / 2
            ax = abs(x)
            if ax <= HEX_W / 2 * 0.999 and abs(y) <= (R - ax / math.sqrt(3)) * 0.999:
                pts.append((x, y))
    return np.array(pts)


# --- topojson --------------------------------------------------------------------------------------------------
def topo_decode(topo):
    sx, sy = topo["transform"]["scale"]
    tx, ty = topo["transform"]["translate"]
    arcs = []
    for arc in topo["arcs"]:
        a = np.cumsum(np.array(arc, dtype=float), axis=0)
        arcs.append(np.c_[a[:, 0] * sx + tx, a[:, 1] * sy + ty])

    def ring(idxs):
        out = []
        for i in idxs:
            a = arcs[i] if i >= 0 else arcs[~i][::-1]
            out.append(a if not out else a[1:])
        return np.vstack(out)

    def poly(rings):
        rs = [ring(r) for r in rings]
        if len(rs[0]) < 4:
            return None
        return Polygon(rs[0], [h for h in rs[1:] if len(h) >= 4])

    def geom(g):
        if g["type"] == "Polygon":
            p = poly(g["arcs"])
            return shapely.make_valid(p) if p is not None else None
        if g["type"] == "MultiPolygon":
            ps = [p for p in (poly(rs) for rs in g["arcs"]) if p is not None]
            return shapely.make_valid(MultiPolygon(ps)) if ps else None
        return None

    out = {}
    for name, obj in topo["objects"].items():
        out[name] = [(g.get("id"), (g.get("properties") or {}).get("name"), geom(g)) for g in obj["geometries"]]
    return out


def polygonal(g):
    if g is None or g.is_empty:
        return None
    if g.geom_type in ("Polygon", "MultiPolygon"):
        return g
    polys = [p for p in getattr(g, "geoms", []) if p.geom_type in ("Polygon", "MultiPolygon")]
    return shapely.union_all(polys) if polys else None


# --- rasters ---------------------------------------------------------------------------------------------------
class Terrain:
    def __init__(self, folder):
        tiles = {}
        for f in glob.glob(os.path.join(folder, f"{TERRAIN_Z}_*_*.png")):
            _, x, y = os.path.basename(f)[:-4].split("_")
            a = np.asarray(Image.open(f).convert("RGB"), dtype=np.float32)
            tiles[(int(x), int(y))] = a[:, :, 0] * 256 + a[:, :, 1] + a[:, :, 2] / 256 - 32768
        xs = [k[0] for k in tiles]
        ys = [k[1] for k in tiles]
        self.x0, self.y0 = min(xs), min(ys)
        W, H = (max(xs) - self.x0 + 1) * 256, (max(ys) - self.y0 + 1) * 256
        self.m = np.full((H, W), np.nan, dtype=np.float32)
        for (x, y), a in tiles.items():
            self.m[(y - self.y0) * 256:(y - self.y0 + 1) * 256, (x - self.x0) * 256:(x - self.x0 + 1) * 256] = a

    def sample(self, lon, lat):
        n = 256 * 2 ** TERRAIN_Z
        lat_r = np.radians(np.clip(lat, -85, 85))
        px = (np.asarray(lon) + 180) / 360 * n - self.x0 * 256
        py = (1 - np.log(np.tan(lat_r) + 1 / np.cos(lat_r)) / np.pi) / 2 * n - self.y0 * 256
        ix = np.clip(px.astype(np.int64), 0, self.m.shape[1] - 1)
        iy = np.clip(py.astype(np.int64), 0, self.m.shape[0] - 1)
        return self.m[iy, ix]


class LandCover:
    def __init__(self, folder):
        meta = json.load(open(os.path.join(folder, "index.json")))
        self.res = meta["res"]
        lut = np.zeros(256 ** 3, dtype=np.int16)
        for (r, g, b), code in CLC_RGB.items():
            lut[(r << 16) | (g << 8) | b] = code
        self.mosaics = {}
        for region in ("main", "canary"):
            chunks = []
            for f in meta["files"]:
                if not f.startswith(region + "_"):
                    continue
                m = re.match(rf"{region}_(\d+)_(\d+)_(\d+)x(\d+)_(-?[\d.]+)_(-?[\d.]+)\.png", f)
                cx, cy, w, h = map(int, m.groups()[:4])
                a, top = float(m.group(5)), float(m.group(6))
                chunks.append((cx, cy, w, h, a, top, f))
            W = max(c[0] + c[2] for c in chunks)
            H = max(c[1] + c[3] for c in chunks)
            lon0 = min(c[4] for c in chunks if c[0] == 0)
            lat1 = max(c[5] for c in chunks if c[1] == 0)
            codes = np.zeros((H, W), dtype=np.int16)
            for cx, cy, w, h, _, _, f in chunks:
                im = np.asarray(Image.open(os.path.join(folder, f)).convert("RGBA"), dtype=np.int64)
                key = (im[:, :, 0] << 16) | (im[:, :, 1] << 8) | im[:, :, 2]
                c = lut[key]
                c[im[:, :, 3] < 128] = 0
                codes[cy:cy + h, cx:cx + w] = c
            self.mosaics[region] = (codes, lon0, lat1)

    def sample(self, lon, lat, canary_mask):
        out = np.zeros(len(lon), dtype=np.int16)
        for region, mask in (("main", ~canary_mask), ("canary", canary_mask)):
            codes, lon0, lat1 = self.mosaics[region]
            ix = ((lon[mask] - lon0) / self.res).astype(np.int64)
            iy = ((lat1 - lat[mask]) / self.res).astype(np.int64)
            ok = (ix >= 0) & (ix < codes.shape[1]) & (iy >= 0) & (iy < codes.shape[0])
            v = np.zeros(mask.sum(), dtype=np.int16)
            v[ok] = codes[iy[ok], ix[ok]]
            out[mask] = v
        return out


# --- INE parsing -----------------------------------------------------------------------------------------------
def read_csv(path):
    if not os.path.exists(path):
        log(f"  (missing {os.path.relpath(path, ROOT)})")
        return None, []
    with open(path, encoding="utf-8-sig") as f:
        lines = f.read().splitlines()
    if not lines or lines[0].lstrip().startswith("<"):
        log(f"  (unusable {os.path.relpath(path, ROOT)})")
        return None, []
    return lines[0].split(";"), [ln.split(";") for ln in lines[1:] if ln]


def code_of(field):
    m = re.match(r"^(\d{5}) (.*)$", field.strip())
    return (m.group(1), m.group(2)) if m else (None, None)


def point_of(field):
    """'CODE Name' with any code (tourist points use letter codes for some cities)."""
    m = re.match(r"^(\S+) (.*)$", field.strip())
    return (m.group(1), m.group(2)) if m else (None, None)


def load_padron(cache):
    _, rows = read_csv(os.path.join(cache, "ine", "padron_29005.csv"))
    pop, names = collections.defaultdict(dict), {}
    for f in rows:
        code, name = code_of(f[0])
        if not code or f[1] != "Total":
            continue
        v = num(f[3])
        if v is not None:
            pop[code][int(f[2])] = v
            names.setdefault(code, name)
    return pop, names


def load_jobs(cache):
    _, rows = read_csv(os.path.join(cache, "ine", "census_jobs_69992.csv"))
    jobs = collections.defaultdict(dict)
    year = None
    for f in rows:
        code, _ = code_of(f[0])
        if not code:
            continue
        act = f[2].strip()
        v = num(f[4])
        if v is None:
            continue
        year = int(f[3])
        if act == "Total CNAE":
            jobs[code]["total"] = v
        elif act == "No consta":
            jobs[code]["unknown"] = v
        elif re.match(r"^[A-U] ", act):
            jobs[code][act[0]] = v
    return jobs, year


def load_education(cache):
    edu = {}
    _, rows = read_csv(os.path.join(cache, "ine", "census_edu_66620.csv"))
    acc = collections.defaultdict(lambda: [0.0, 0.0])
    for f in rows:
        code, _ = code_of(f[0])
        if not code:
            continue
        age, level, v = f[2], f[3], num(f[5])
        m = re.match(r"^(?:De )?(\d+)", age)
        if v is None or not m or age.startswith("15 y más") or int(m.group(1)) < 25:
            continue
        if level == "Total":
            acc[code][1] += v
        elif level == "Educación superior":
            acc[code][0] += v
    for code, (hi, tot) in acc.items():
        if tot > 0:
            edu[code] = (hi / tot, "25+")
    _, rows = read_csv(os.path.join(cache, "ine", "census_edu_66623.csv"))
    acc = collections.defaultdict(lambda: [0.0, 0.0])
    for f in rows:
        code, _ = code_of(f[0])
        if not code or code in edu:
            continue
        level, v = f[2], num(f[4])
        if v is None:
            continue
        if level == "Total":
            acc[code][1] += v
        elif level == "Educación superior":
            acc[code][0] += v
    for code, (hi, tot) in acc.items():
        if tot > 0:
            edu[code] = (hi / tot, "15+")
    return edu


def load_activity(cache):
    out = {}
    for fname, rel_col, val_col in (("census_act_67078.csv", 3, 5), ("census_act_67080.csv", 2, 4)):
        _, rows = read_csv(os.path.join(cache, "ine", fname))
        acc = collections.defaultdict(dict)
        for f in rows:
            code, _ = code_of(f[0])
            if not code or len(f) <= val_col:
                continue
            v = num(f[val_col])
            if v is not None:
                acc[code][f[rel_col]] = v
        for code, d in acc.items():
            if code in out:
                continue
            occ, par = d.get("Ocupado/a"), d.get("Parado/a")
            if occ is not None and par is not None and occ + par > 0:
                out[code] = {"unemployment": par / (occ + par), "activity": (occ + par) / d["Total"] if d.get("Total") else None}
    return out


def load_adrh(cache):
    """Household income atlas: latest year per indicator per municipality, plus the 2015 value."""
    data = collections.defaultdict(dict)
    years = {}
    for f in sorted(glob.glob(os.path.join(cache, "ine", "adrh", "*.csv"))):
        _, rows = read_csv(f)
        for r in rows:
            if len(r) < 6 or r[1] or r[2]:
                continue
            code, _ = code_of(r[0])
            if not code:
                continue
            ind, year, v = r[3], int(r[4]), num(r[5])
            if v is None:
                continue
            key = (ind, "base") if year == 2015 else (ind, "latest")
            prev = data[code].get(key)
            if key[1] == "base" or prev is None or prev[0] < year:
                data[code][key] = (year, v)
                if key[1] == "latest":
                    years[ind] = max(years.get(ind, 0), year)
    return data, years


def adrh_value(adrh, code, indicator, latest_year):
    v = adrh.get(code, {}).get((indicator, "latest"))
    if v and v[0] == latest_year:
        return v[1]
    return None


def load_province_table(path, value_col, filt):
    """Rows of INE tables keyed 'NN Name' (provinces) / 'NN NAME' (communities): returns {('P'|'C', code): {period: value}}."""
    _, rows = read_csv(path)
    out = collections.defaultdict(dict)
    for f in rows:
        if not filt(f):
            continue
        key = None
        for fld in f[:3]:
            m = re.match(r"^(\d{2}) (.+)$", fld.strip())
            if m:
                kind = "C" if m.group(2).upper() == m.group(2) else "P"
                key = (kind, m.group(1))
                break
            if fld.strip() == "Total Nacional":
                key = ("N", "00")
                break
        if key is None:
            continue
        v = num(f[value_col])
        if v is not None:
            out[key][f[value_col - 1]] = v
    return out


def province_value(table, prov, period):
    v = table.get(("P", prov), {}).get(period)
    if v is None and len(CCAA_PROVS[PROV_CCAA[prov]]) == 1:
        v = table.get(("C", PROV_CCAA[prov]), {}).get(period)
    return v


# --- wikidata --------------------------------------------------------------------------------------------------
def wd_rows(cache, name):
    p = os.path.join(cache, "wikidata", f"{name}.json")
    if not os.path.exists(p):
        log(f"  (missing wikidata/{name}.json)")
        return []
    try:
        d = json.load(open(p))
    except json.JSONDecodeError:
        return []
    out = []
    for b in d["results"]["bindings"]:
        out.append({k: v["value"] for k, v in b.items()})
    return out


def wd_point(s):
    m = re.match(r"Point\((-?[\d.eE+-]+) (-?[\d.eE+-]+)\)", s or "", re.I)
    return (float(m.group(1)), float(m.group(2))) if m else None


def qid(url):
    return url.rsplit("/", 1)[-1]


# --- main build ------------------------------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=os.path.join(ROOT, "raw"))
    ap.add_argument("--out", default=os.path.join(ROOT, "data"))
    ap.add_argument("--preview", help="write a PNG preview of the terrain here")
    args = ap.parse_args()
    cache, out = args.cache, args.out
    os.makedirs(out, exist_ok=True)
    t0 = time.time()

    # ---- boundaries
    log("boundaries")
    topo = topo_decode(json.load(open(os.path.join(cache, "geo", "es_municipalities.topo.json"))))
    munis = [(i, n, polygonal(g)) for i, n, g in topo["municipalities"]]
    munis = [m for m in munis if m[2] is not None and m[0] and not m[0].startswith("54")]
    spain = polygonal(shapely.union_all([g for _, _, g in topo["border"]]))
    gib = [g for i, _, g in topo["provinces"] if i == "54"]
    if gib and gib[0] is not None:  # Gibraltar is not Spain
        spain = polygonal(spain.difference(gib[0].buffer(0.002)))
    prov_names = {i: n for i, n, _ in topo["provinces"] if i in PROV_CCAA}
    prov_geoms = [(i, g) for i, _, g in topo["provinces"] if i in PROV_CCAA and g is not None]
    # shared territories (condominios, code 53xxx) belong to the province that contains them
    MUNI_PROV = {}
    for i, _, g in munis:
        if i[:2] in PROV_CCAA:
            MUNI_PROV[i] = i[:2]
        else:
            pt = g.representative_point()
            MUNI_PROV[i] = next((p for p, pg in prov_geoms if pg.contains(pt)), None) or min(
                prov_geoms, key=lambda pg: pg[1].distance(pt))[0]
    log(f"  {len(munis)} municipalities")

    # ---- projection + canary inset
    lcc = LCC()
    canary = [g for i, _, g in munis if i[:2] in ("35", "38")]
    main_geoms = [g for i, _, g in munis if i[:2] not in ("35", "38")]

    def km_bounds(geoms):
        b = np.array([g.bounds for g in geoms])
        lon0, lat0, lon1, lat1 = b[:, 0].min(), b[:, 1].min(), b[:, 2].max(), b[:, 3].max()
        ll = np.array([[lon0, lat0], [lon0, lat1], [lon1, lat0], [lon1, lat1], [(lon0 + lon1) / 2, lat1],
                       [(lon0 + lon1) / 2, lat0]])
        x, y = lcc.fwd(ll[:, 0], ll[:, 1])
        return x.min(), y.min(), x.max(), y.max()

    mx0, my0, mx1, my1 = km_bounds(main_geoms)
    cx0, cy0, cx1, cy1 = km_bounds(canary)
    # Inset: the Canaries go into the open Atlantic south-west of Cape St Vincent, clear of Portugal and Morocco.
    INSET_RIGHT, INSET_BOTTOM = -335.0, my0 - 95.0
    shift = (INSET_RIGHT - cx1, INSET_BOTTOM - cy0)
    inset_km = (cx0 + shift[0] - 18, cy0 + shift[1] - 18, cx1 + shift[0] + 18, cy1 + shift[1] + 18)
    xmin = min(mx0 - PAD_KM, inset_km[0] - 12)
    xmax = mx1 + PAD_KM
    ymin = min(my0 - PAD_KM, inset_km[1] - 12)
    ymax = my1 + PAD_KM
    proj = MapProj(lcc, xmin, ymax, shift, inset_km)
    grid = Grid((xmax - xmin) * S, (ymax - ymin) * S)
    log(f"  grid {grid.cols}x{grid.rows} = {grid.n} cells; world {grid.width:.0f}x{grid.height:.0f}")

    # ---- lattice samples
    lat_off = hex_lattice(R / 4.6)
    NL = len(lat_off)
    SX = (grid.cx[:, None] + lat_off[None, :, 0]).ravel()
    SY = (grid.cy[:, None] + lat_off[None, :, 1]).ravel()
    s_lon, s_lat = proj.lonlat(SX, SY)
    s_inset = proj.in_inset_world(SX, SY)
    cell_inset = proj.in_inset_world(grid.cx, grid.cy)
    log(f"  {NL} samples per hex, {len(SX)} total")

    # ---- which municipality / country is under each sample
    log("point-in-polygon")
    s_muni = np.full(len(SX), -1, dtype=np.int64)
    pts = shapely.points(s_lon, s_lat)
    shapely.prepare(spain)
    in_spain = shapely.contains_xy(spain, s_lon, s_lat)
    tree = STRtree([g for _, _, g in munis])
    cand = np.nonzero(in_spain)[0]
    pi, gi = tree.query(pts[cand], predicate="within")
    s_muni[cand[pi]] = gi
    # samples just outside every municipality polygon but inside the outline (simplification slivers): nearest
    miss = cand[s_muni[cand] < 0]
    if len(miss):
        near = tree.nearest(pts[miss])
        s_muni[miss] = near
    countries = json.load(open(os.path.join(cache, "geo", "ne_10m_admin_0_countries.geojson")))
    foreign = []
    for ft in countries["features"]:
        iso = ft["properties"].get("ADM0_A3")
        if iso in ("ESP",):
            continue
        g = shapely.geometry.shape(ft["geometry"])
        g = shapely.clip_by_rect(g, -14.5, 32.0, 7.5, 46.0)
        if g.is_empty:
            continue
        foreign.append((iso, ft["properties"].get("NAME_EN") or ft["properties"].get("NAME"), shapely.make_valid(g)))
    rest = np.nonzero(~in_spain & ~s_inset)[0]
    s_country = np.full(len(SX), -1, dtype=np.int64)
    for k, (_, _, g) in enumerate(foreign):
        shapely.prepare(g)
        sub = rest[s_country[rest] < 0]
        hit = shapely.contains_xy(g, s_lon[sub], s_lat[sub])
        s_country[sub[hit]] = k
    del pts
    log(f"  {len(foreign)} foreign countries in view")

    # ---- per-cell land / owner / municipality
    log("cells")
    n = grid.n
    sm = s_muni.reshape(n, NL)
    sc = s_country.reshape(n, NL)
    n_spain = (sm >= 0).sum(1)
    n_foreign = (sc >= 0).sum(1)
    land = (n_spain + n_foreign) * 2 >= NL
    owner = np.full(n, -1, dtype=np.int64)  # 0 = Spain, k+1 = foreign[k]
    fcount = np.zeros((n, len(foreign)), dtype=np.int64)
    for k in range(len(foreign)):
        fcount[:, k] = (sc == k).sum(1)
    best_f = fcount.argmax(1)
    owner[land & (n_spain >= fcount.max(1))] = 0
    sel = land & (owner < 0)
    owner[sel] = best_f[sel] + 1
    muni_of_cell = np.full(n, -1, dtype=np.int64)
    muni_prov = np.array([int(MUNI_PROV[i]) for i, _, _ in munis])
    prov_cell = np.full(n, -1, dtype=np.int64)
    for c in np.nonzero(n_spain > 0)[0]:
        row = sm[c][sm[c] >= 0]
        vals, cnt = np.unique(row, return_counts=True)
        muni_of_cell[c] = vals[cnt.argmax()]
        pv, pc = np.unique(muni_prov[row], return_counts=True)
        prov_cell[c] = pv[pc.argmax()]

    # ---- terrain
    log("terrain")
    terr = Terrain(os.path.join(cache, "terrain"))
    s_elev = terr.sample(s_lon, s_lat).reshape(n, NL)
    land_s = (sm >= 0) | (sc >= 0)
    with np.errstate(invalid="ignore"):
        el_land = np.where(land_s, s_elev, np.nan)
        elev_mean = np.where(land, np.nanmean(np.where(land_s.any(1)[:, None], el_land, s_elev), axis=1),
                             np.nanmean(s_elev, axis=1))
        elev_std = np.where(land, np.nanstd(el_land, axis=1), 0)
        elev_max = np.where(land, np.nanmax(el_land, axis=1), np.nanmax(s_elev, axis=1))
    elev_mean = np.nan_to_num(elev_mean, nan=-1000.0)
    elev_max = np.nan_to_num(elev_max, nan=-1000.0)
    elev_std = np.nan_to_num(elev_std, nan=0.0)

    # ---- land cover
    log("land cover")
    lc = LandCover(os.path.join(cache, "clc"))
    s_clc = lc.sample(s_lon, s_lat, s_inset).reshape(n, NL)
    s_clc = np.where(sm >= 0, s_clc, 0)
    frac = {}
    clc_valid = (s_clc > 0).sum(1)
    for gname, codes in GROUPS.items():
        frac[gname] = np.where(clc_valid > 0, np.isin(s_clc, codes).sum(1) / np.maximum(clc_valid, 1), 0.0)

    # ---- water, lakes
    spain_land = land & (owner == 0)
    lake = spain_land & (frac["water"] >= 0.5)
    water = np.zeros(n, dtype=np.int64)
    water[~land] = 1
    water[lake] = 3
    is_land = water == 0
    near_land = np.zeros(n, dtype=bool)
    for k in range(6):
        nb = grid.nb[:, k]
        near_land |= (nb >= 0) & is_land[np.maximum(nb, 0)]
    water[(water == 1) & (near_land | (elev_mean > -200))] = 2

    # ---- relief
    relief = np.zeros(n, dtype=np.int64)
    relief[is_land & (elev_std >= 70)] = 1
    relief[is_land & ((elev_std >= 190) | (elev_mean >= 1700))] = 2
    relief[is_land & ((elev_mean >= 2250) | ((elev_max >= 2900) & (elev_std >= 250)))] = 3

    # ---- cover / biome
    cover = np.zeros(n, dtype=np.int64)
    forest = frac["forest_broadleaf"] + frac["forest_conifer"] + frac["forest_mixed"]
    comp = {
        "cropland": frac["cropland"], "irrigated": frac["irrigated"], "orchard": frac["orchard"],
        "olive": frac["olive"], "vineyard": frac["vineyard"], "dehesa": frac["dehesa"],
        "grassland": frac["grassland"], "forest": forest, "scrub": frac["scrub"],
        "sparse": frac["sparse"], "rock": frac["rock"], "snow": frac["snow"], "wetland": frac["wetland"],
    }
    keys = list(comp)
    stack = np.stack([comp[k] for k in keys], 1)
    best = stack.argmax(1)
    for i, k in enumerate(keys):
        sel = spain_land & (best == i) & (water == 0)
        if k == "forest":
            ft = np.stack([frac["forest_broadleaf"], frac["forest_conifer"], frac["forest_mixed"]], 1).argmax(1)
            for j, fk in enumerate(["forest_broadleaf", "forest_conifer", "forest_mixed"]):
                cover[sel & (ft == j)] = COVER_ID[fk]
        else:
            cover[sel] = COVER_ID[k]
    cover[spain_land & (water == 0) & (frac["urban"] >= 0.30)] = COVER_ID["urban"]
    cover[spain_land & (water == 0) & (clc_valid == 0)] = COVER_ID["scrub"]

    # ---- INE data
    log("statistics")
    pop, ine_names = load_padron(cache)
    years = sorted({y for d in pop.values() for y in d})
    YEAR = max(years) if years else None
    BASE = YEAR - 10 if YEAR else None
    jobs, jobs_year = load_jobs(cache)
    edu = load_education(cache)
    act = load_activity(cache)
    adrh, adrh_years = load_adrh(cache)
    log(f"  padrón {YEAR}, census jobs {jobs_year}, edu {len(edu)}, activity {len(act)}, adrh {len(adrh)} munis")

    muni_ids = [i for i, _, _ in munis]
    muni_index = {i: k for k, i in enumerate(muni_ids)}

    # ---- force a hex for populous places with no Spanish land nearby (Ceuta, Melilla)
    geon = load_geonames(cache)
    sl_idx = np.nonzero(spain_land & (water == 0))[0]
    for k, (mid, _, g) in enumerate(munis):
        p = pop.get(mid, {}).get(YEAR, 0)
        if p < 50000:
            continue
        lon, lat = geon[mid][:2] if mid in geon else g.representative_point().coords[0]
        X, Y = proj.world(lon, lat)
        d = np.sqrt((grid.cx[sl_idx] - X) ** 2 + (grid.cy[sl_idx] - Y) ** 2).min()
        if d < 1.5 * HEX_W:
            continue
        c = int(grid.cell_at(X, Y))
        if c < 0:
            continue
        land[c], owner[c], water[c] = True, 0, 0
        muni_of_cell[c], prov_cell[c] = k, int(MUNI_PROV[mid])
        cover[c] = COVER_ID["urban"]
        relief[c] = min(relief[c], 1)
        log(f"  forced hex {c} for {mid} {ine_names.get(mid)}")
    spain_land = land & (owner == 0) & (water == 0)
    spain_any = land & (owner == 0)

    # ---- allocation weights municipality -> hex (lattice samples on Spanish land hexes)
    log("allocation")
    samp_cell = np.repeat(np.arange(n), NL)
    valid = (s_muni >= 0) & spain_land[samp_cell]
    pair = s_muni[valid] * n + samp_cell[valid]
    uniq, cnt = np.unique(pair, return_counts=True)
    alloc_m = uniq // n
    alloc_c = uniq % n
    alloc_w = cnt.astype(float)
    tot_m = np.bincount(alloc_m, weights=alloc_w, minlength=len(munis))
    extra_m, extra_c = [], []
    land_idx = np.nonzero(spain_land)[0]
    for k, (mid, _, g) in enumerate(munis):
        if tot_m[k] > 0:
            continue
        lon, lat = geon[mid][:2] if mid in geon else g.representative_point().coords[0]
        X, Y = proj.world(lon, lat)
        c = int(grid.cell_at(X, Y))
        if c < 0 or not spain_land[c]:
            d = (grid.cx[land_idx] - X) ** 2 + (grid.cy[land_idx] - Y) ** 2
            c = int(land_idx[d.argmin()])
        extra_m.append(k)
        extra_c.append(c)
    alloc_m = np.r_[alloc_m, extra_m].astype(np.int64)
    alloc_c = np.r_[alloc_c, extra_c].astype(np.int64)
    alloc_w = np.r_[alloc_w, np.ones(len(extra_m))]
    tot_m = np.bincount(alloc_m, weights=alloc_w, minlength=len(munis))
    share = alloc_w / tot_m[alloc_m]

    # ---- municipal indicators
    def mvec(fn):
        v = np.full(len(munis), np.nan)
        for k, mid in enumerate(muni_ids):
            x = fn(mid)
            if x is not None:
                v[k] = x
        return v

    pop_now = mvec(lambda m: pop.get(m, {}).get(YEAR))
    pop_base = mvec(lambda m: pop.get(m, {}).get(BASE))
    missing_pop = sum(1 for m in pop if m not in muni_index and YEAR in pop[m])
    log(f"  municipalities with population but no polygon: {missing_pop}")
    ry = adrh_years.get("Renta neta media por persona")
    dy = adrh_years.get("Edad media de la población")
    gy = adrh_years.get("Índice de Gini")
    income = mvec(lambda m: adrh_value(adrh, m, "Renta neta media por persona", ry))
    income_hh = mvec(lambda m: adrh_value(adrh, m, "Renta neta media por hogar", ry))
    age = mvec(lambda m: adrh_value(adrh, m, "Edad media de la población", dy))
    over65 = mvec(lambda m: adrh_value(adrh, m, "Porcentaje de población de 65 y más años", dy))
    under18 = mvec(lambda m: adrh_value(adrh, m, "Porcentaje de población menor de 18 años", dy))
    spanish = mvec(lambda m: adrh_value(adrh, m, "Porcentaje de población española", dy))
    alone = mvec(lambda m: adrh_value(adrh, m, "Porcentaje de hogares unipersonales", dy))
    hhsize = mvec(lambda m: adrh_value(adrh, m, "Tamaño medio del hogar", dy))
    gini = mvec(lambda m: adrh_value(adrh, m, "Índice de Gini", gy))
    adrh_pop = mvec(lambda m: adrh_value(adrh, m, "Población", dy))
    unemp = mvec(lambda m: act.get(m, {}).get("unemployment"))
    degrees = mvec(lambda m: edu.get(m, (None,))[0])
    area_km2 = np.zeros(len(munis))
    # municipality area (km2) from the polygon on an equal-area approximation
    for k, (_, _, g) in enumerate(munis):
        lat_c = g.centroid.y
        area_km2[k] = g.area * (111.32 ** 2) * math.cos(math.radians(lat_c))

    # ---- per-hex aggregation
    def alloc_sum(v):
        w = np.nan_to_num(v[alloc_m]) * share
        return np.bincount(alloc_c, weights=w, minlength=n)

    pop_cell = alloc_sum(pop_now)
    land_area = HEX_AREA_KM2 * n_spain / NL
    land_area[land_area <= 0] = HEX_AREA_KM2

    def weighted(v, weights=pop_now):
        ok = ~np.isnan(v[alloc_m]) & ~np.isnan(weights[alloc_m])
        w = np.where(ok, weights[alloc_m] * share, 0)
        num_ = np.bincount(alloc_c, weights=np.where(ok, v[alloc_m], 0) * w, minlength=n)
        den = np.bincount(alloc_c, weights=w, minlength=n)
        with np.errstate(invalid="ignore", divide="ignore"):
            r = num_ / den
        r[den <= 0] = np.nan
        r[~spain_any] = np.nan
        return r

    density = np.where(spain_any, pop_cell / land_area, np.nan)
    both = ~np.isnan(pop_now) & ~np.isnan(pop_base) & (pop_base > 0)
    p_now_b = np.bincount(alloc_c, weights=np.where(both[alloc_m], pop_now[alloc_m], 0) * share, minlength=n)
    p_base_b = np.bincount(alloc_c, weights=np.where(both[alloc_m], pop_base[alloc_m], 0) * share, minlength=n)
    with np.errstate(invalid="ignore", divide="ignore"):
        growth = np.where(spain_any & (p_base_b > 0), p_now_b / p_base_b - 1, np.nan)

    lens_vals = {
        "density": density,
        "growth": growth,
        "age": weighted(age),
        "over65": weighted(over65 / 100),
        "foreign": weighted(1 - spanish / 100),
        "alone": weighted(alone / 100),
        "income": weighted(income),
        "gini": weighted(gini),
        "unemployment": weighted(unemp),
        "degrees": weighted(degrees),
        "elevation": np.where(spain_any, elev_mean, np.nan),
        "forest": np.where(spain_land, forest, np.nan),
        "farmland": np.where(spain_land, frac["cropland"] + frac["irrigated"] + frac["orchard"] + frac["olive"]
                             + frac["vineyard"] + frac["dehesa"], np.nan),
        "irrigated": np.where(spain_land, frac["irrigated"] + frac["orchard"], np.nan),
        "olive": np.where(spain_land, frac["olive"], np.nan),
        "vineyard": np.where(spain_land, frac["vineyard"], np.nan),
        "dehesa": np.where(spain_land, frac["dehesa"], np.nan),
        "developed": np.where(spain_land, frac["urban"], np.nan),
    }

    # ---- rivers
    log("rivers")
    rivers = build_rivers(cache, proj, grid)

    # ---- assemble world.json
    log("world.json")
    prov_ids = sorted(PROV_CCAA)
    prov_idx = {p: k for k, p in enumerate(prov_ids)}
    ccaa_ids = sorted(CCAA_PROVS)
    ccaa_idx = {c: k for k, c in enumerate(ccaa_ids)}
    cell_prov = np.full(n, -1, dtype=np.int64)
    cell_ccaa = np.full(n, -1, dtype=np.int64)
    for c in np.nonzero(spain_any & (prov_cell >= 0))[0]:
        p = f"{prov_cell[c]:02d}"
        cell_prov[c] = prov_idx[p]
        cell_ccaa[c] = ccaa_idx[PROV_CCAA[p]]
    cell_muni = np.where(spain_any, muni_of_cell, -1)
    country_list = [{"id": "ESP", "name": "Spain"}] + [{"id": iso, "name": nm} for iso, nm, _ in foreign]
    cell_country = np.where(land, owner, -1)
    cell_country[cell_inset & (cell_country > 0)] = -1
    water[cell_inset & (cell_country < 0) & (water == 0)] = 2

    labels = []
    for text, lon, lat, kind in SEA_LABELS:
        X, Y = proj.world(lon, lat)
        labels.append({"text": text, "x": round(float(X), 1), "y": round(float(Y), 1), "kind": kind})
    ix0, iy0, ix1, iy1 = inset_km
    inset = {"name": "Canarias", "box": [round((ix0 - xmin) * S, 1), round((ymax - iy1) * S, 1),
                                        round((ix1 - xmin) * S, 1), round((ymax - iy0) * S, 1)]}

    world = {
        "version": 1,
        "title": "España",
        "grid": {"radius": R, "cols": grid.cols, "rows": grid.rows, "layout": "pointy-odd-r"},
        "width": round(grid.width, 1), "height": round(grid.height, 1),
        "km_per_unit": 1 / S, "hex_area_km2": round(HEX_AREA_KM2, 2),
        "projection": {"type": "lcc", **lcc.params, "xmin_km": xmin, "ymax_km": ymax, "units_per_km": S,
                       "canary_shift_km": [round(shift[0], 3), round(shift[1], 3)]},
        "inset": inset,
        "water": water.tolist(),
        "country": cell_country.tolist(),
        "muni": cell_muni.tolist(),
        "prov": cell_prov.tolist(),
        "ccaa": cell_ccaa.tolist(),
        "elev": np.round(elev_mean).astype(int).tolist(),
        "relief": relief.tolist(),
        "cover": cover.tolist(),
        "tables": {"water": WATER_TABLE, "relief": RELIEF_TABLE, "cover": COVER_TABLE},
        "countries": country_list,
        "provinces": [{"id": p, "name": prov_names.get(p, p), "ccaa": PROV_CCAA[p]} for p in prov_ids],
        "communities": [{"id": c, "name": CCAA_INFO[c][0], "full": CCAA_FULL[c], "color": CCAA_INFO[c][1]}
                        for c in ccaa_ids],
        "munis": [{"id": mid, "name": pretty_name(ine_names.get(mid, nm or mid))} for mid, nm, _ in munis],
        "rivers": rivers,
        "labels": labels,
    }
    dump(os.path.join(out, "world.json"), world)

    # ---- cities, provinces, communities, nation
    log("cities")
    ctx = dict(munis=munis, muni_ids=muni_ids, muni_index=muni_index, pop=pop, YEAR=YEAR, BASE=BASE, jobs=jobs,
               jobs_year=jobs_year, edu=edu, act=act, adrh=adrh, adrh_years=adrh_years, geon=geon,
               ine_names=ine_names, proj=proj, grid=grid, spain_land=spain_land, cell_muni=cell_muni,
               income=income, income_hh=income_hh, age=age, over65=over65, spanish=spanish, gini=gini,
               adrh_pop=adrh_pop, unemp=unemp, degrees=degrees, area_km2=area_km2, pop_now=pop_now,
               prov_names=prov_names, cell_prov=cell_prov, prov_ids=prov_ids, cell_ccaa=cell_ccaa,
               ccaa_ids=ccaa_ids, density=density, cache=cache, frac=frac,
               frac_extra=lambda codes: np.where(clc_valid > 0, np.isin(s_clc, codes).sum(1) / np.maximum(clc_valid, 1), 0.0))
    cities, regions, nation = build_people(ctx)
    dump(os.path.join(out, "cities.json"), cities)
    dump(os.path.join(out, "provinces.json"), regions["provinces"])
    dump(os.path.join(out, "communities.json"), regions["communities"])
    dump(os.path.join(out, "nation.json"), nation)

    # ---- lenses
    lenses = build_lenses(lens_vals, ctx)
    dump(os.path.join(out, "lenses.json"), lenses)

    # ---- resources
    log("resources")
    resources = build_resources(ctx, frac, spain_land, cover, relief, elev_mean, elev_max)
    dump(os.path.join(out, "resources.json"), resources)
    dump(os.path.join(out, "sources.json"), SOURCES)

    if args.preview:
        preview(args.preview, grid, water, cover, relief, cell_country, cell_ccaa, world)
    log(f"done in {time.time() - t0:.0f}s")


WATER_TABLE = [
    {"id": 0, "name": "Land", "rule": "At least half of the hex's ~75 sample points fall inside Spain's municipal "
                                      "boundaries (IGN) or another country (Natural Earth 1:10m)."},
    {"id": 1, "name": "Ocean", "color": "#1b4266", "rule": "Sea deeper than 200 m and not next to land."},
    {"id": 2, "name": "Coast", "color": "#2d6d97", "rule": "Sea next to a land hex, or shallower than 200 m (mean of the DEM samples)."},
    {"id": 3, "name": "Lake", "color": "#3a80b0", "rule": "Spanish land hex where CORINE water courses and water bodies (511, 512) cover half the land: mostly reservoirs (embalses)."},
]
RELIEF_TABLE = [
    {"id": 0, "name": "Flat", "rule": "Elevation standard deviation inside the hex under 70 m (the high Meseta is flat)."},
    {"id": 1, "name": "Hills", "rule": "Elevation standard deviation of at least 70 m."},
    {"id": 2, "name": "Mountains", "rule": "Standard deviation of at least 190 m, or mean elevation of at least 1,700 m."},
    {"id": 3, "name": "Peaks", "rule": "Mean elevation of at least 2,250 m, or a summit sample of 2,900 m or more in rugged terrain (Pyrenees, Sierra Nevada, Teide)."},
]


def dump(path, obj):
    def clean(o):
        if isinstance(o, float):
            if math.isnan(o) or math.isinf(o):
                return None
            return o
        if isinstance(o, dict):
            return {k: clean(v) for k, v in o.items()}
        if isinstance(o, (list, tuple)):
            return [clean(v) for v in o]
        if isinstance(o, (np.integer,)):
            return int(o)
        if isinstance(o, (np.floating,)):
            return clean(float(o))
        return o

    with open(path, "w", encoding="utf-8") as f:
        json.dump(clean(obj), f, ensure_ascii=False, separators=(",", ":"))
    log(f"  wrote {os.path.relpath(path, ROOT)} ({os.path.getsize(path) / 1e6:.2f} MB)")


def load_geonames(cache):
    """INE municipality code -> (lon, lat, population, name) of its main populated place."""
    path = os.path.join(cache, "geo", "geonames_ES.txt")
    rank = {"PPLC": 6, "PPLA": 5, "PPLA2": 4, "PPLA3": 3, "PPLA4": 2, "PPL": 1}
    best = {}
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as f:
        for line in f:
            p = line.rstrip("\n").split("\t")
            if len(p) < 15 or p[6] != "P" or not re.match(r"^\d{5}$", p[12]):
                continue
            code, fc = p[12], p[7]
            popn = int(p[14] or 0)
            key = (popn, rank.get(fc, 0))
            if code not in best or key > best[code][0]:
                best[code] = (key, float(p[5]), float(p[4]), popn, p[1])
    return {k: (v[1], v[2], v[3], v[4]) for k, v in best.items()}


def build_rivers(cache, proj, grid):
    out = []
    seen = set()
    for fname in ("ne_10m_rivers_lake_centerlines.geojson", "ne_10m_rivers_europe.geojson"):
        p = os.path.join(cache, "geo", fname)
        if not os.path.exists(p):
            continue
        d = json.load(open(p))
        for ft in d["features"]:
            pr = ft["properties"]
            if pr.get("featurecla", "").lower().startswith("lake"):
                continue
            g = shapely.geometry.shape(ft["geometry"])
            g = shapely.clip_by_rect(g, -10.0, 35.0, 4.5, 44.2)
            if g.is_empty:
                continue
            name = pr.get("name") or pr.get("name_es") or ""
            name = {"Zncara": "Záncara", "Mio": "Miño"}.get(name, name)  # Natural Earth lost the accents
            rank = pr.get("scalerank", 9)
            lines = list(g.geoms) if isinstance(g, MultiLineString) else [g] if isinstance(g, LineString) else []
            for ln in lines:
                c = np.array(ln.coords)
                if len(c) < 2:
                    continue
                X, Y = proj.world(c[:, 0], c[:, 1])
                ln2 = LineString(np.c_[X, Y]).simplify(1.5)
                key = (round(ln2.coords[0][0]), round(ln2.coords[0][1]), round(ln2.length))
                if key in seen or ln2.length < 40:
                    continue
                seen.add(key)
                pts = [round(v, 1) for xy in ln2.coords for v in xy]
                out.append({"name": name, "rank": rank, "pts": pts})
    return out


YIELDS = [
    {"key": "food", "emoji": "🌾", "label": "Food", "color": "#7fbf3f", "unit": "workers", "sections": ["A"],
     "description": "Employed residents working in agriculture, livestock, forestry and fishing (CNAE section A), "
                    "counted where they live (INE annual Population Census)."},
    {"key": "production", "emoji": "⚙️", "label": "Production", "color": "#d9823b", "unit": "workers",
     "sections": ["B", "C", "D", "E", "F"],
     "description": "Employed residents in mining, manufacturing, energy & water supply and construction "
                    "(CNAE sections B-F), counted where they live (INE annual Population Census)."},
    {"key": "gold", "emoji": "💰", "label": "Gold", "color": "#f2c94c", "unit": "eur", "sections": [],
     "description": "Total net household income per year: mean net income per person × residents, from tax "
                    "records (INE Household Income Distribution Atlas, ADRH). Spain publishes no GDP below the "
                    "province, so Gold is income where people live, not output where they work. Province and "
                    "national panels show GDP separately."},
    {"key": "science", "emoji": "🔬", "label": "Science", "color": "#5fa8e0", "unit": "workers",
     "sections": ["J", "M"],
     "description": "Employed residents in information & communications and professional, scientific & technical "
                    "activities (CNAE sections J and M), counted where they live (INE annual Population Census)."},
    {"key": "culture", "emoji": "🎭", "label": "Culture", "color": "#c06cd6", "unit": "workers", "sections": ["R"],
     "description": "Employed residents in arts, entertainment & recreation (CNAE section R), counted where they "
                    "live (INE annual Population Census)."},
]
SECTIONS = {
    "A": "Agriculture, forestry & fishing", "B": "Mining & quarrying", "C": "Manufacturing",
    "D": "Electricity & gas supply", "E": "Water supply & waste", "F": "Construction",
    "G": "Wholesale & retail trade", "H": "Transport & storage", "I": "Hospitality (hotels & restaurants)",
    "J": "Information & communications", "K": "Finance & insurance", "L": "Real estate",
    "M": "Professional, scientific & technical", "N": "Administrative & support services",
    "O": "Public administration & defence", "P": "Education", "Q": "Health & social work",
    "R": "Arts, entertainment & recreation", "S": "Other services", "T": "Households as employers",
    "U": "Extraterritorial organisations",
}


def yields_of(jobs_row, gold):
    y = {}
    for Y in YIELDS:
        if Y["key"] == "gold":
            y["gold"] = gold
        else:
            vals = [jobs_row.get(s) for s in Y["sections"]]
            y[Y["key"]] = sum(v for v in vals if v is not None) if jobs_row else None
    return y


def build_people(ctx):
    munis, muni_ids, pop, YEAR, BASE = ctx["munis"], ctx["muni_ids"], ctx["pop"], ctx["YEAR"], ctx["BASE"]
    jobs, adrh, geon, proj, grid = ctx["jobs"], ctx["adrh"], ctx["geon"], ctx["proj"], ctx["grid"]
    spain_land, cell_muni = ctx["spain_land"], ctx["cell_muni"]
    income = ctx["income"]
    adrh_pop = ctx["adrh_pop"]
    ry = ctx["adrh_years"].get("Renta neta media por persona")
    series_years = [y for y in range(BASE, YEAR + 1)]
    nights, _ = eoh_by_municipality(ctx["cache"], ctx["ine_names"], pop, YEAR)

    # cells per municipality (footprint)
    foot = collections.defaultdict(list)
    for c in np.nonzero(spain_land)[0]:
        if cell_muni[c] >= 0:
            foot[int(cell_muni[c])].append(int(c))
    land_idx = np.nonzero(spain_land)[0]

    # gold per municipality = mean net income per person x the ADRH population of the same year
    gold = {}
    for k, mid in enumerate(muni_ids):
        if not np.isnan(income[k]):
            p = adrh_pop[k] if not np.isnan(adrh_pop[k]) else pop.get(mid, {}).get(ry)
            if p:
                gold[mid] = income[k] * p

    capitals = {}
    for prov, cname in PROVINCE_CAPITAL_NAMES.items():
        cands = [m for m in muni_ids if m[:2] == prov]
        best = None
        for m in cands:
            parts = [norm(x.strip()) for x in pretty_name(ctx["ine_names"].get(m, "")).split("/")]
            if any(x == norm(cname) or x.startswith(norm(cname)) for x in parts):
                if best is None or pop.get(m, {}).get(YEAR, 0) > pop.get(best, {}).get(YEAR, 0):
                    best = m
        if best:
            capitals[best] = prov

    cities = []
    for k, mid in enumerate(muni_ids):
        p = pop.get(mid, {}).get(YEAR)
        if not p or (p < CITY_MIN_POP and mid not in capitals):
            continue
        name = pretty_name(ctx["ine_names"].get(mid, mid))
        if mid in geon:
            lon, lat = geon[mid][:2]
        else:
            lon, lat = munis[k][2].representative_point().coords[0]
        X, Y = proj.world(lon, lat)
        X, Y = float(X), float(Y)
        c = int(grid.cell_at(X, Y))
        if c < 0 or not spain_land[c]:
            cand = foot.get(k) or land_idx.tolist()
            cand = np.array(cand)
            d = (grid.cx[cand] - X) ** 2 + (grid.cy[cand] - Y) ** 2
            c = int(cand[d.argmin()])
        j = jobs.get(mid)
        prov = mid[:2]
        cap = "national" if mid == "28079" else "regional" if mid in REGIONAL_CAPITALS else (
            "provincial" if mid in capitals else None)
        a = ctx["act"].get(mid, {})
        e = ctx["edu"].get(mid)
        city = {
            "id": mid, "name": short_name(name), "full": name, "province": prov, "ccaa": PROV_CCAA[prov],
            "capital": cap, "x": round(X, 1), "y": round(Y, 1), "cell": c,
            "population": int(p),
            "pop_series": {str(y): int(pop[mid][y]) for y in series_years if y in pop.get(mid, {})},
            "growth": (p / pop[mid][BASE] - 1) if pop.get(mid, {}).get(BASE) else None,
            "growth_years": [BASE, YEAR],
            "area_km2": round(float(ctx["area_km2"][k]), 1),
            "yields": yields_of(j, gold.get(mid)),
            "jobs": {s: int(j[s]) for s in SECTIONS if j and j.get(s) is not None} if j else None,
            "employed": int(j["total"]) if j and j.get("total") else None,
            "income": nan_none(income[k]),
            "income_household": nan_none(ctx["income_hh"][k]),
            "age": nan_none(ctx["age"][k]),
            "over65": pct_none(ctx["over65"][k]),
            "foreign": None if np.isnan(ctx["spanish"][k]) else 1 - ctx["spanish"][k] / 100,
            "gini": nan_none(ctx["gini"][k]),
            "unemployment": a.get("unemployment"),
            "degrees": e[0] if e else None,
            "footprint": foot.get(k, [c])[:400],
            "hotel_nights": int(nights[mid]) if mid in nights else None,
        }
        cities.append(city)
    cities.sort(key=lambda c: -c["population"])

    # ranks among cities
    rank_keys = ["population", "growth", "income", "food", "production", "gold", "science", "culture"]
    for key in rank_keys:
        getv = (lambda c, key=key: c["yields"].get(key)) if key in ("food", "production", "gold", "science",
                                                                     "culture") else (lambda c, key=key: c.get(key))
        vals = sorted([(getv(c), c["id"]) for c in cities if getv(c) is not None], reverse=True)
        pos = {cid: i + 1 for i, (_, cid) in enumerate(vals)}
        for c in cities:
            c.setdefault("ranks", {})[key] = pos.get(c["id"])
    for c in cities:
        c["ranks"]["of"] = len(cities)
    # peers: closest cities by population (log) and job mix
    mix_keys = list(SECTIONS)
    vecs = []
    for c in cities:
        tot = (c["employed"] or 0) or 1
        v = [math.log10(max(c["population"], 1))] + [((c["jobs"] or {}).get(s, 0) / tot) * 8 for s in mix_keys]
        vecs.append(v)
    V = np.array(vecs)
    for i, c in enumerate(cities):
        d = ((V - V[i]) ** 2).sum(1)
        d[i] = np.inf
        c["peers"] = [cities[j]["id"] for j in np.argsort(d)[:5]]

    # ---- aggregates by province, community, nation
    cache = ctx["cache"]
    gdp_t = load_province_table(os.path.join(cache, "ine", "cre_gdp_82284.csv"), 3, lambda f: f[1] == "Valor")
    epa_r = load_province_table(os.path.join(cache, "ine", "epa_rates_65349.csv"), 4,
                                lambda f: f[2].startswith("Tasa de paro"))
    epa_s = load_province_table(os.path.join(cache, "ine", "epa_sector_65354.csv"), 3, lambda f: True)
    gdp_years = sorted({int(p) for d in gdp_t.values() for p in d if re.match(r"^\d{4}$", p)
                        and d.get(p) is not None})
    gdp_prov_year = max(int(p) for p, v in gdp_t.get(("P", "02"), {}).items()) if gdp_t.get(("P", "02")) else None
    quarters = sorted({p for d in epa_r.values() for p in d}, reverse=True)[:4]
    epa_sector_rows = collections.defaultdict(dict)
    _, rows = read_csv(os.path.join(cache, "ine", "epa_sector_65354.csv"))
    for f in rows:
        m = re.match(r"^(\d{2}) (.+)$", f[0].strip())
        key = ("N", "00") if f[0].strip() == "Total Nacional" else (("C" if m and m.group(2).isupper() else "P"),
                                                                    m.group(1)) if m else None
        if key and f[2] in quarters:
            v = num(f[3])
            if v is not None:
                epa_sector_rows[key].setdefault(f[1], []).append(v)

    def epa_sectors(key):
        d = epa_sector_rows.get(key)
        if not d:
            return None
        return {k: round(sum(v) / len(v) * 1000) for k, v in d.items()}

    def agg(member):  # member(k, mid) -> bool
        o = {"population": 0, "pop_base": 0, "jobs": collections.Counter(), "employed": 0, "gold": 0.0,
             "inc_w": 0.0, "inc_p": 0.0, "age_w": 0.0, "age_p": 0.0, "munis": 0, "area": 0.0,
             "unemp_n": 0.0, "unemp_d": 0.0, "over65_w": 0.0, "for_w": 0.0, "deg_w": 0.0, "deg_p": 0.0,
             "series": collections.Counter()}
        for k, mid in enumerate(muni_ids):
            if not member(k, mid):
                continue
            o["munis"] += 1
            o["area"] += ctx["area_km2"][k]
            pp = pop.get(mid, {})
            p = pp.get(YEAR, 0)
            o["population"] += p
            for y in series_years:
                if y in pp:
                    o["series"][y] += pp[y]
            if pp.get(BASE):
                o["pop_base"] += pp[BASE]
            j = jobs.get(mid)
            if j:
                for s in SECTIONS:
                    o["jobs"][s] += j.get(s, 0) or 0
                o["employed"] += j.get("total", 0) or 0
            if mid in gold:
                o["gold"] += gold[mid]
            if not np.isnan(income[k]) and p:
                o["inc_w"] += income[k] * p
                o["inc_p"] += p
            if not np.isnan(ctx["age"][k]) and p:
                o["age_w"] += ctx["age"][k] * p
                o["over65_w"] += (ctx["over65"][k] / 100) * p
                o["for_w"] += (1 - ctx["spanish"][k] / 100) * p
                o["age_p"] += p
            a = ctx["act"].get(mid)
            if a and p:
                o["unemp_n"] += a["unemployment"] * p
                o["unemp_d"] += p
            e = ctx["edu"].get(mid)
            if e and p:
                o["deg_w"] += e[0] * p
                o["deg_p"] += p
        jr = dict(o["jobs"])
        jr["total"] = o["employed"]
        return {
            "population": int(o["population"]),
            "pop_series": {str(y): int(v) for y, v in sorted(o["series"].items())},
            "growth": o["population"] / o["pop_base"] - 1 if o["pop_base"] else None,
            "growth_years": [BASE, YEAR],
            "municipalities": o["munis"],
            "area_km2": round(o["area"]),
            "density": o["population"] / o["area"] if o["area"] else None,
            "yields": yields_of(jr, o["gold"] or None),
            "jobs": {s: int(v) for s, v in o["jobs"].items()},
            "employed": int(o["employed"]),
            "income": o["inc_w"] / o["inc_p"] if o["inc_p"] else None,
            "age": o["age_w"] / o["age_p"] if o["age_p"] else None,
            "over65": o["over65_w"] / o["age_p"] if o["age_p"] else None,
            "foreign": o["for_w"] / o["age_p"] if o["age_p"] else None,
            "unemployment_census": o["unemp_n"] / o["unemp_d"] if o["unemp_d"] else None,
            "degrees": o["deg_w"] / o["deg_p"] if o["deg_p"] else None,
        }

    def epa_unemp(key):
        d = epa_r.get(key, {})
        vals = [d[q] for q in quarters if q in d]
        return sum(vals) / len(vals) / 100 if vals else None

    provinces = []
    for p in ctx["prov_ids"]:
        a = agg(lambda k, mid, p=p: mid[:2] == p)
        gdp = province_value(gdp_t, p, str(gdp_prov_year)) if gdp_prov_year else None
        key = ("P", p) if ("P", p) in epa_r else ("C", PROV_CCAA[p])
        a.update({
            "id": p, "name": ctx["prov_names"].get(p, p), "ccaa": PROV_CCAA[p],
            "gdp": gdp * 1000 if gdp else None, "gdp_year": gdp_prov_year,
            "gdp_per_capita": (gdp * 1000 / a["population"]) if gdp and a["population"] else None,
            "unemployment": epa_unemp(key),
            "epa_sectors": epa_sectors(key),
            "capital": next((c for c, pv in capitals.items() if pv == p), None),
            "cells": int((ctx["cell_prov"] == ctx["prov_ids"].index(p)).sum()),
        })
        provinces.append(a)
    communities = []
    for c in ctx["ccaa_ids"]:
        provs = CCAA_PROVS[c]
        a = agg(lambda k, mid, provs=provs: mid[:2] in provs)
        gdp = gdp_t.get(("C", c), {}).get(str(gdp_prov_year))
        if gdp is None and len(provs) == 1:
            gdp = province_value(gdp_t, provs[0], str(gdp_prov_year))
        a.update({
            "id": c, "name": CCAA_INFO[c][0], "full": CCAA_FULL[c], "color": CCAA_INFO[c][1], "provinces": provs,
            "gdp": gdp * 1000 if gdp else None, "gdp_year": gdp_prov_year,
            "gdp_per_capita": (gdp * 1000 / a["population"]) if gdp and a["population"] else None,
            "unemployment": epa_unemp(("C", c)) if ("C", c) in epa_r else epa_unemp(("P", provs[0])),
            "epa_sectors": epa_sectors(("C", c)) or epa_sectors(("P", provs[0])),
            "capital": next((m for m in REGIONAL_CAPITALS if m[:2] in provs), None),
        })
        communities.append(a)
    for key in ("population", "gdp", "gdp_per_capita", "income", "growth", "unemployment"):
        for coll in (provinces, communities):
            vals = sorted([(x[key], x["id"]) for x in coll if x.get(key) is not None], reverse=True)
            pos = {i: r + 1 for r, (_, i) in enumerate(vals)}
            for x in coll:
                x.setdefault("ranks", {})[key] = pos.get(x["id"])
                x["ranks"]["of"] = len(coll)
    for key in ("food", "production", "gold", "science", "culture"):
        for coll in (provinces, communities):
            vals = sorted([(x["yields"][key], x["id"]) for x in coll if x["yields"].get(key) is not None],
                          reverse=True)
            pos = {i: r + 1 for r, (_, i) in enumerate(vals)}
            for x in coll:
                x["ranks"][key] = pos.get(x["id"])

    nat = agg(lambda k, mid: True)
    ngdp = gdp_t.get(("N", "00"), {})
    latest_gdp_year = max((int(p) for p, v in ngdp.items() if v is not None), default=None)
    nat.update({
        "gdp": ngdp.get(str(latest_gdp_year), 0) * 1000 if latest_gdp_year else None, "gdp_year": latest_gdp_year,
        "unemployment": epa_unemp(("N", "00")), "epa_sectors": epa_sectors(("N", "00")),
    })
    nat["gdp_per_capita"] = nat["gdp"] / nat["population"] if nat.get("gdp") else None
    nation = {
        "name": "España", "year": YEAR, "padron_year": YEAR, "census_year": ctx["jobs_year"], "adrh_year": ry,
        "gdp_year": latest_gdp_year, "gdp_province_year": gdp_prov_year,
        "epa_quarters": sorted(quarters),
        "nation": nat, "yields": YIELDS, "sections": SECTIONS, "city_min_pop": CITY_MIN_POP,
        "epa_sector_names": {"Agricultura": "Agriculture", "Industria": "Industry", "Construcción": "Construction",
                             "Servicios": "Services"},
    }
    return cities, {"provinces": provinces, "communities": communities}, nation


def load_eoh_nights(cache):
    """Hotel overnight stays per INE tourist point (a municipality code) summed over the months of 2025."""
    _, rows = read_csv(os.path.join(cache, "ine", "eoh_points_2078.csv"))
    by = collections.defaultdict(lambda: collections.Counter())
    names = {}
    for f in rows:
        if len(f) < 5 or not f[1].startswith("Pernoct"):
            continue
        code, nm = point_of(f[0])
        v = num(f[-1])
        if code and v is not None:
            by[code][f[2]] += v
            names[code] = nm
    out = {}
    for code, d in by.items():
        tot = d.get("Total")
        out[code] = tot if tot is not None else sum(v for k, v in d.items() if not k.startswith("Total"))
    return out, names


def eoh_by_municipality(cache, ine_names, pop, year):
    """Tourist points are municipalities; most carry the INE code, a few big cities a letter code (Madrid 'G2'),
    which are matched by name to the most populous municipality of that name."""
    raw, names = load_eoh_nights(cache)
    by_name = {}
    for code, nm in ine_names.items():
        key = norm(short_name(pretty_name(nm)))
        if key not in by_name or pop.get(code, {}).get(year, 0) > pop.get(by_name[key], {}).get(year, 0):
            by_name[key] = code
    out, nm_out = {}, {}
    for code, v in raw.items():
        mid = code if re.match(r"^\d{5}$", code) else by_name.get(norm(short_name(pretty_name(names[code]))))
        if mid:
            out[mid] = out.get(mid, 0) + v
            nm_out[mid] = names[code]
    return out, nm_out


def nan_none(v):
    return None if v is None or (isinstance(v, float) and math.isnan(v)) else float(v)


def pct_none(v):
    v = nan_none(v)
    return None if v is None else v / 100


LENS_DEFS = [
    # id, group, name, emoji, unit, format, scale, higher_is, ramp, source, description
    ("density", "people", "Population", "👥", "residents / km²", "int", "log", "neutral",
     ["#1b1035", "#4b2377", "#9a3b8a", "#e0645e", "#f9b24a", "#fff3a8"], "ine_padron",
     "Residents per km² of land. Each municipality's population (Padrón continuo, 1 January {padron}) is spread "
     "over its hexes in proportion to how much of the municipality each hex covers."),
    ("growth", "people", "Growth", "📈", "population change {base}-{padron}", "pct_signed", "diverging", "neutral",
     ["#7a1f1f", "#c0533b", "#e8a07a", "#f2ece0", "#86b6d8", "#3b78b5", "#1c3f7a"], "ine_padron",
     "Change in registered population between 1 January {base} and 1 January {padron}, summed over the "
     "municipalities in each hex (Padrón). Red is decline: the depopulating interior, la España vaciada."),
    ("age", "people", "Average age", "🎂", "years", "years", "linear", "neutral",
     ["#00224e", "#35456c", "#666970", "#948e77", "#c8b866", "#fee838"], "ine_adrh",
     "Mean age of residents (INE ADRH demographic indicators, {adrh_demo}), population-weighted over a hex's "
     "municipalities."),
    ("over65", "people", "Aged 65+", "👵", "share of residents aged 65 and over", "pct", "linear", "neutral",
     ["#0d1a2b", "#21406b", "#4e6fa3", "#9b8fb8", "#e3a7a1", "#fde2c8"], "ine_adrh",
     "Share of residents aged 65 or more (INE ADRH, {adrh_demo})."),
    ("foreign", "people", "Foreign nationals", "🌍", "share of residents without Spanish nationality", "pct",
     "linear", "neutral", ["#0b0405", "#382a54", "#395d9c", "#3497a9", "#60ceac", "#def5e5"], "ine_adrh",
     "Share of residents who do not hold Spanish nationality: 100% minus the ADRH 'Spanish population' share "
     "({adrh_demo}). Naturalised citizens count as Spanish."),
    ("alone", "people", "Living alone", "🏠", "share of households with one person", "pct", "linear", "neutral",
     ["#1c1a05", "#45410f", "#76701d", "#a8a033", "#d4ce62", "#f8f6c4"], "ine_adrh",
     "Share of households made of a single person (INE ADRH, {adrh_demo})."),
    ("income", "prosperity", "Income", "💶", "net income per person, € / year", "eur", "linear", "good",
     ["#3a1c0b", "#7a4413", "#b8781f", "#e3b23c", "#f6e27f", "#fffbe0"], "ine_adrh",
     "Mean net income per person, from personal income tax and benefits records (INE Household Income "
     "Distribution Atlas, income year {adrh_income}), population-weighted over a hex's municipalities. Very small "
     "municipalities are not published and are left blank."),
    ("gini", "prosperity", "Inequality", "⚖️", "Gini index of income per consumption unit", "float", "linear", "bad",
     ["#03051a", "#4c1d4b", "#a11a5b", "#e83f3f", "#f69c73", "#faebdd"], "ine_adrh",
     "Gini index of equivalised income (0 = everyone earns the same, 100 = one person earns everything), INE "
     "ADRH {adrh_gini}."),
    ("unemployment", "prosperity", "Unemployment", "📉", "unemployed / labour force (16+)", "pct", "linear", "bad",
     ["#1a0505", "#4a0f0f", "#80201a", "#b8452b", "#e07b54", "#f9c9a8"], "ine_census",
     "Unemployed residents ÷ (employed + unemployed), people aged 16+, INE annual Population Census {census} "
     "(registers-based). Municipalities under 50 inhabitants are not published. The labour force survey (EPA) "
     "rate used in province panels is measured differently and is usually higher."),
    ("degrees", "knowledge", "Degrees", "🎓", "adults with higher education", "pct", "linear", "good",
     ["#08203e", "#0f4c81", "#2a7fc1", "#5fa8e0", "#a6d1f2", "#eaf5ff"], "ine_census",
     "Share of adults whose highest completed level is higher education (university or advanced vocational "
     "training, CINE 5-8), INE annual Population Census {census}. Adults 25+ in municipalities of 500+ "
     "inhabitants; 15+ in municipalities of 50-500 (the only breakdown published)."),
    ("elevation", "land", "Elevation", "⛰️", "mean elevation, m", "int", "linear", "neutral",
     ["#1d3b2a", "#4f7a3a", "#a8a05a", "#c98f4a", "#a5654a", "#f4f1ee"], "terrain",
     "Mean elevation of the hex's land samples (Terrarium DEM tiles, ~600 m pixels). Spain's interior Meseta "
     "sits 600-800 m above the sea."),
    ("forest", "land", "Forest", "🌲", "share of land", "pct", "linear", "neutral",
     ["#0b1f0f", "#14401c", "#1f6b2b", "#3a9443", "#7fc07a", "#d5efcd"], "clc",
     "Share of the hex's land covered by broadleaf, conifer or mixed forest (CORINE Land Cover 311-313)."),
    ("farmland", "land", "Farmland", "🚜", "share of land", "pct", "linear", "neutral",
     ["#141d05", "#2f4510", "#557019", "#84a02a", "#b8cf55", "#eef7b8"], "clc",
     "Share of the hex's land under crops, orchards, olives, vines, mixed farming or dehesa (CORINE 211-244, "
     "pastures excluded)."),
    ("irrigated", "land", "Irrigation", "💧", "share of land", "pct", "linear", "neutral",
     ["#06141f", "#0d3350", "#165a7d", "#2c86a4", "#6cb9c6", "#d4f1ee"], "clc",
     "Share of the hex's land that is permanently irrigated cropland, rice paddies or fruit and citrus orchards "
     "(CORINE 212, 213, 222): the huertas and vegas."),
    ("olive", "land", "Olive groves", "🫒", "share of land", "pct", "linear", "neutral",
     ["#14140a", "#33351a", "#585c26", "#828a30", "#adb94a", "#e4ee9e"], "clc",
     "Share of the hex's land planted with olive trees (CORINE 223). Spain grows about half the world's olive oil."),
    ("vineyard", "land", "Vineyards", "🍇", "share of land", "pct", "linear", "neutral",
     ["#160912", "#3b1430", "#64204f", "#913a6b", "#c46a8d", "#f2c6d3"], "clc",
     "Share of the hex's land under vines (CORINE 221). La Mancha is the largest single vineyard area on Earth."),
    ("dehesa", "land", "Dehesa", "🌳", "share of land", "pct", "linear", "neutral",
     ["#16120a", "#3b3016", "#655222", "#957a35", "#c4a95a", "#f1e2a6"], "clc",
     "Share of the hex's land in agro-forestry (CORINE 244): in Spain this is the dehesa, open holm- and cork-oak "
     "pasture grazed by cattle, sheep and Iberian pigs."),
    ("developed", "land", "Built-up", "🏙️", "share of land", "pct", "linear", "neutral",
     ["#121218", "#2c2c3c", "#4b4b66", "#727294", "#a3a3c2", "#e2e2f0"], "clc",
     "Share of the hex's land that is built up: urban fabric, industry, transport, ports, airports, construction "
     "sites and urban green (CORINE 111-142)."),
]
LENS_GROUPS = [{"id": "people", "name": "People"}, {"id": "prosperity", "name": "Prosperity"},
               {"id": "knowledge", "name": "Knowledge"}, {"id": "land", "name": "Land"}]


def build_lenses(vals, ctx):
    fmt = {"padron": ctx["YEAR"], "base": ctx["BASE"], "census": ctx["jobs_year"],
           "adrh_income": ctx["adrh_years"].get("Renta neta media por persona"),
           "adrh_demo": ctx["adrh_years"].get("Edad media de la población"),
           "adrh_gini": ctx["adrh_years"].get("Índice de Gini")}
    lenses = []
    for (lid, group, name, emoji, unit, fm, scale, hi, ramp, src, desc) in LENS_DEFS:
        v = vals.get(lid)
        if v is None or np.all(np.isnan(v)):
            log(f"  lens {lid}: no data, skipped")
            continue
        finite = v[~np.isnan(v)]
        if scale == "log":
            pos = finite[finite > 0]
            lo, hi_ = np.percentile(pos, 2), np.percentile(pos, 98)
        elif scale == "diverging":
            m = np.percentile(np.abs(finite), 96)
            lo, hi_ = -m, m
        else:
            lo, hi_ = np.percentile(finite, 2), np.percentile(finite, 98)
        if fm in ("pct", "pct_signed"):
            rnd = 4
        elif fm in ("eur", "int"):
            rnd = 0
        else:
            rnd = 2
        out_vals = [None if np.isnan(x) else (round(float(x), rnd) if rnd else int(round(float(x)))) for x in v]
        try:
            d = desc.format(**fmt)
            u = unit.format(**fmt)
        except (KeyError, IndexError):
            d, u = desc, unit
        lenses.append({
            "id": lid, "group": group, "name": name, "emoji": emoji, "unit": u, "format": fm, "scale": scale,
            "higher_is": hi, "ramp": ramp, "source": src,
            "description": d + " Colours span the 2nd-98th percentile of hexes; values beyond are drawn at the end colours.",
            "domain": [float(lo), float(hi_)], "values": out_vals,
        })
        log(f"  lens {lid}: domain {lo:.3g}..{hi_:.3g}, {len(finite)} hexes")
    return {"vintage": f"Padrón {fmt['padron']}, Census {fmt['census']}, ADRH {fmt['adrh_income']}",
            "groups": LENS_GROUPS, "lenses": lenses}


RES_TYPES = [
    {"id": "wonder", "name": "World Heritage Site", "category": "wonder", "emoji": "🏛️", "color": "#f2d16b",
     "unit": "year inscribed", "source": "wikidata",
     "description": "UNESCO World Heritage Sites in Spain (Wikidata items with heritage designation 'World Heritage "
                    "Site'), one marker per site; serial sites are placed at their main listed coordinate."},
    {"id": "nuclear", "name": "Nuclear plant", "category": "energy", "emoji": "☢️", "color": "#e8d44d", "unit": "MW",
     "source": "wikidata", "description": "Nuclear power stations in service (no past closure date on Wikidata). Value: nominal power of the plant."},
    {"id": "hydro", "name": "Hydroelectric plant", "category": "energy", "emoji": "💧", "color": "#3fa7d6", "unit": "MW",
     "source": "wikidata", "description": "Hydroelectric and pumped-storage stations of at least 200 MW on Wikidata (capacity as normalised by Wikidata)."},
    {"id": "solar", "name": "Solar plant", "category": "energy", "emoji": "☀️", "color": "#f5a623", "unit": "MW",
     "source": "wikidata", "description": "Photovoltaic and solar-thermal power stations of at least 100 MW on Wikidata."},
    {"id": "wind", "name": "Wind farm", "category": "energy", "emoji": "🌬️", "color": "#b8d8e8", "unit": "MW",
     "source": "wikidata", "description": "Wind farms of at least 50 MW on Wikidata."},
    {"id": "thermal", "name": "Gas power plant", "category": "energy", "emoji": "🏭", "color": "#9a8a7a", "unit": "MW",
     "source": "wikidata", "description": "Combined-cycle gas power stations of at least 400 MW on Wikidata. Coal plants are left out: Spain closed nearly all of them by 2023, and Wikidata often lacks the closure dates."},
    {"id": "airport", "name": "Airport", "category": "transport", "emoji": "✈️", "color": "#d0d7e2", "unit": "passengers/yr",
     "source": "wikidata", "description": "Airports with at least 1 million passengers in the latest year recorded on Wikidata."},
    {"id": "university", "name": "University", "category": "knowledge", "emoji": "🎓", "color": "#8fb7ff", "unit": "students",
     "source": "wikidata", "description": "Public universities, and private ones with at least 10,000 students, on Wikidata; one marker per institution at its listed coordinate (the main campus or rectorate). Student numbers where Wikidata has them."},
    {"id": "peak", "name": "Summit", "category": "nature", "emoji": "🏔️", "color": "#eef3f7", "unit": "m",
     "source": "wikidata", "description": "Mountains above 2,800 m on Wikidata, keeping the highest within ~15 km."},
    {"id": "tourism", "name": "Tourist hotspot", "category": "economy", "emoji": "🏖️", "color": "#ff8a65",
     "unit": "hotel nights/yr", "source": "ine_eoh",
     "description": "INE tourist points with the most hotel overnight stays in {eoh} (Hotel Occupancy Survey), top 40."},
    {"id": "wine", "name": "Wine country", "category": "land", "emoji": "🍷", "color": "#a33b5c", "unit": "% vines",
     "source": "clc", "description": "Hexes where vineyards cover at least 30% of the land (CORINE 221); one marker per "
                                     "cluster, at the hex with the highest share within ~25 km."},
    {"id": "olive", "name": "Olive oil", "category": "land", "emoji": "🫒", "color": "#9aa63a", "unit": "% olives",
     "source": "clc", "description": "Hexes where olive groves cover at least 50% of the land (CORINE 223); one marker "
                                     "per cluster within ~25 km."},
    {"id": "citrus", "name": "Orchards & citrus", "category": "land", "emoji": "🍊", "color": "#f39c34",
     "unit": "% orchards", "source": "clc",
     "description": "Hexes where fruit and citrus orchards cover at least 30% of the land (CORINE 222); one marker per cluster."},
    {"id": "rice", "name": "Rice paddies", "category": "land", "emoji": "🌾", "color": "#d8e8a0", "unit": "% rice",
     "source": "clc", "description": "Hexes where rice fields cover at least 20% of the land (CORINE 213): the Albufera, "
                                     "the Ebro delta, the Guadalquivir marshes."},
    {"id": "quarry", "name": "Mines & quarries", "category": "mineral", "emoji": "⛏️", "color": "#8a6a5a",
     "unit": "% extraction", "source": "clc",
     "description": "Hexes where mineral extraction sites cover at least 4% of the land (CORINE 131): open-pit mines "
                    "and quarries such as Riotinto, Aznalcóllar or the Almería marble quarries."},
]


def build_resources(ctx, frac, spain_land, cover, relief, elev_mean, elev_max):
    proj, grid = ctx["proj"], ctx["grid"]
    items = []

    def place(lon, lat):
        X, Y = proj.world(lon, lat)
        X, Y = float(X), float(Y)
        c = int(grid.cell_at(X, Y))
        return X, Y, c

    def add(t, name, lon, lat, value, detail, extra=None, require_land=True):
        X, Y, c = place(lon, lat)
        if c < 0 or (require_land and not spain_land[c]):
            # coastal or offshore point: snap to the nearest Spanish land hex within 2 hexes
            cand = np.nonzero(spain_land)[0]
            d = (grid.cx[cand] - X) ** 2 + (grid.cy[cand] - Y) ** 2
            if d.min() > (2.2 * HEX_W) ** 2:
                return
            c = int(cand[d.argmin()])
        name = (name or "").strip()
        name = name[:1].upper() + name[1:]  # Wikidata's Spanish labels are often lower-case ("presa de ...")
        it = {"type": t, "name": name, "x": round(X, 1), "y": round(Y, 1), "cell": c, "value": value, "detail": detail}
        if extra:
            it.update(extra)
        it["province"] = ctx["prov_ids"][ctx["cell_prov"][c]] if ctx["cell_prov"][c] >= 0 else None
        items.append(it)

    cache = ctx["cache"]
    # wonders
    seen = {}
    for r in wd_rows(cache, "unesco"):  # one marker per Wikidata item (serial sites list their main components)
        pt = wd_point(r.get("coord"))
        q = qid(r["item"])
        if not pt or not (-19 < pt[0] < 5 and 27 < pt[1] < 44.5) or re.match(r"^Q\d+$", r.get("itemLabel", "")):
            continue
        whs = r.get("whs", "")
        if not re.match(r"^\d+(bis|ter|quater|rev)?$", whs):  # the site itself, not one of its components
            continue
        yr = int(r["inscribed"][:4]) if r.get("inscribed") else None
        base = re.match(r"^\d+", whs).group(0)
        cur = seen.get(base)
        if cur is None or (yr and not cur[3]) or (whs == base and cur[5] != base):
            seen[base] = (r.get("itemLabel"), r.get("itemLabelEn") or r.get("itemLabel"), pt, yr, base, whs, q)
    before = len(items)
    used = set()
    for base, (name, en, pt, yr, _, _, q) in sorted(seen.items(), key=lambda kv: (kv[1][3] is None, kv[1][3] or 0)):
        add("wonder", name[0].upper() + name[1:], pt[0], pt[1], yr, f"Inscribed {yr}" if yr else "World Heritage Site",
            {"wikidata": q, "name_en": en, "whs": base})
    log(f"  wonders: {len(items) - before} from {len(seen)} items")
    # power plants (capacity normalised to watts by Wikidata; closure dates in the future still count)
    kinds = {"Q134447": "nuclear", "Q15911738": "hydro", "Q339353": "hydro", "Q194356": "wind", "Q1003207": "solar",
             "Q2298412": "solar", "Q285927": "solar", "Q6558431": "thermal", "Q900729": "thermal", "Q200297": "thermal"}
    gone = {"Q11639308", "Q30108381", "Q56556915", "Q19860854", "Q75505084"}  # decommissioned, cancelled, demolished...
    today = time.strftime("%Y-%m-%d")
    best = {}
    for r in wd_rows(cache, "power"):
        q = qid(r["item"])
        kind = kinds.get(qid(r["type"]))
        if not kind or (r.get("end") and r["end"][:10] <= today) or (r.get("state") and qid(r["state"]) in gone):
            continue
        try:
            mw = float(r["watts"]) / 1e6 if r.get("watts") else None
        except ValueError:
            mw = None
        prev = best.get(q)
        if prev is None or (mw or 0) > (prev["mw"] or 0):
            best[q] = {"q": q, "kind": kind, "t": qid(r["type"]), "name": r.get("itemLabel"), "pt": wd_point(r.get("coord")), "mw": mw,
                       "start": (r.get("start") or "")[:4], "end": (r.get("end") or "")[:4], "op": r.get("operatorLabel")}
    kept = []  # one marker per site: same-kind plants within ~4 km (units, phases) collapse into the biggest
    for b in sorted(best.values(), key=lambda b: -(b["mw"] or 0)):
        if b["pt"] and any(k["kind"] == b["kind"] and abs(k["pt"][0] - b["pt"][0]) < 0.05 and abs(k["pt"][1] - b["pt"][1]) < 0.035
                           for k in kept):
            continue
        kept.append(b)
    for b in kept:
        kind, mw = b["kind"], b["mw"] or 0
        if not b["pt"] or re.match(r"^Q\d+$", b["name"] or ""):
            continue
        # Spain closed nearly all its coal plants by 2023 but Wikidata often lacks the dates: keep gas only
        if kind == "thermal" and not (b["t"] == "Q900729" or re.search(r"ciclo combinado|combined", b["name"], re.I)):
            continue
        need = {"nuclear": 1, "hydro": 200, "solar": 100, "wind": 50, "thermal": 400}[kind]
        if mw < need or mw > 8000:
            continue
        detail = ", ".join(x for x in [f"since {b['start']}" if b["start"] else "",
                                       f"closure planned {b['end']}" if b["end"] else "", b["op"] or ""] if x)
        add(kind, b["name"], b["pt"][0], b["pt"][1], round(mw), detail or None, {"wikidata": b["q"]})
    # airports
    ap = {}
    for r in wd_rows(cache, "airports"):
        q = qid(r["item"])
        pax = float(r["pax"]) if r.get("pax") else None
        yr = int(r["year"][:4]) if r.get("year") else 0
        cur = ap.get(q)
        if cur is None or (yr, pax or 0) > (cur["yr"], cur["pax"] or 0):
            ap[q] = {"name": r.get("itemLabel"), "pt": wd_point(r.get("coord")), "iata": r.get("iata"), "pax": pax, "yr": yr}
    for q, a in ap.items():
        if a["pax"] and a["pax"] >= 1e6 and a["pt"]:
            add("airport", a["name"], a["pt"][0], a["pt"][1], int(a["pax"]),
                f"{a['iata']} · {a['yr']}" if a["yr"] else a["iata"], {"wikidata": q})
    # universities: public ones and any with 10,000+ students (Wikidata lists many small schools)
    un = {}
    for r in wd_rows(cache, "universities"):
        q = qid(r["item"])
        name = r.get("itemLabel", "")
        pt = wd_point(r.get("coord"))
        if not pt or not re.match(r"^(Universi|Mondragon)", name):
            continue
        d = un.setdefault(q, {"name": name, "pt": pt, "students": None, "public": False, "year": None})
        try:
            st = float(r["students"]) if r.get("students") else None
        except ValueError:
            st = None
        if st and (d["students"] or 0) < st:
            d["students"] = st
        d["public"] |= "públic" in (r.get("typeLabel") or "") or "public" in (r.get("typeLabel") or "")
        yr = (r.get("inception") or "")[:4]
        if yr.isdigit():
            d["year"] = min(int(yr), d["year"] or 9999)
    for q, d in un.items():
        if not (d["public"] or (d["students"] or 0) >= 10000):
            continue
        bits = [f"founded {d['year']}" if d["year"] else "", f"{int(d['students']):,} students" if d["students"] else "",
                "public" if d["public"] else "private"]
        add("university", d["name"], d["pt"][0], d["pt"][1], int(d["students"]) if d["students"] else None,
            " · ".join(b for b in bits if b), {"wikidata": q})
    # peaks: highest within ~15 km
    peaks = []
    for r in wd_rows(cache, "peaks"):
        pt = wd_point(r.get("coord"))
        try:
            e = float(r["elev"])
        except (KeyError, ValueError):
            continue
        if pt and r.get("itemLabel") and 2800 <= e < 4000:
            peaks.append((e, r["itemLabel"], pt, qid(r["item"])))
    peaks.sort(reverse=True)
    kept = []
    for e, nm, pt, q in peaks:
        if any(abs(pt[0] - k[2][0]) < 0.18 and abs(pt[1] - k[2][1]) < 0.14 for k in kept):
            continue
        kept.append((e, nm, pt, q))
        add("peak", nm, pt[0], pt[1], int(e), f"{int(e):,} m", {"wikidata": q})
    # tourism (INE EOH)
    nights, tnames = eoh_by_municipality(cache, ctx["ine_names"], ctx["pop"], ctx["YEAR"])
    geon = ctx["geon"]
    for code, v in sorted(nights.items(), key=lambda kv: -kv[1])[:40]:
        if code in geon:
            lon, lat = geon[code][:2]
            add("tourism", short_name(pretty_name(tnames[code])), lon, lat, int(v), "hotel nights in 2025",
                {"muni": code})
    # land-cover resources: cluster maxima
    cell_lonlat = None

    def clusters(t, share, thresh, radius_hex=3.0):
        idx = np.nonzero(spain_land & (share >= thresh))[0]
        order = idx[np.argsort(-share[idx])]
        taken = []
        for c in order:
            if any((grid.cx[c] - grid.cx[t2]) ** 2 + (grid.cy[c] - grid.cy[t2]) ** 2 < (radius_hex * HEX_W) ** 2
                   for t2 in taken):
                continue
            taken.append(c)
        for c in taken:
            X, Y = float(grid.cx[c]), float(grid.cy[c])
            muni = ctx["cell_muni"][c]
            nm = pretty_name(ctx["ine_names"].get(ctx["muni_ids"][muni], "")) if muni >= 0 else ""
            items.append({"type": t, "name": short_name(nm) or t, "x": round(X, 1), "y": round(Y, 1), "cell": int(c),
                          "value": round(float(share[c]) * 100), "detail": f"{share[c] * 100:.0f}% of the hex",
                          "province": ctx["prov_ids"][ctx["cell_prov"][c]] if ctx["cell_prov"][c] >= 0 else None})

    rice = clc_share(ctx, [213])
    clusters("wine", frac["vineyard"], 0.30)
    clusters("olive", frac["olive"], 0.50)
    clusters("citrus", frac["orchard"], 0.30)
    clusters("rice", rice, 0.20, 2.0)
    clusters("quarry", frac["mine"], 0.04, 2.5)
    types = []
    for t in RES_TYPES:
        t = dict(t)
        t["description"] = t["description"].replace("{eoh}", "2025")
        t["count"] = sum(1 for i in items if i["type"] == t["id"])
        if t["count"]:
            types.append(t)
    log("  resources: " + ", ".join(f"{t['id']} {t['count']}" for t in types))
    return {"types": types, "items": items}


def clc_share(ctx, codes):
    return ctx["frac_extra"](codes)


SOURCES = [
    {"id": "ine_padron", "title": "Official population figures of Spanish municipalities (Padrón municipal)",
     "publisher": "Instituto Nacional de Estadística (INE)", "homepage": "https://www.ine.es/dyngs/INEbase/operacion.htm?c=Estadistica_C&cid=1254736177011",
     "license": "INE terms of use: free reuse with attribution", "table": "29005",
     "used_for": ["City size", "Population lens", "Growth lens", "Population trend"],
     "description": "Registered residents of every municipality on 1 January of each year, 1996 onward."},
    {"id": "ine_census", "title": "Annual Population Census (Censo de Población)",
     "publisher": "INE", "homepage": "https://www.ine.es/dyngs/INEbase/operacion.htm?c=Estadistica_C&cid=1254736176992",
     "license": "INE terms of use: free reuse with attribution", "table": "69992, 66620, 66623, 67078, 67080",
     "used_for": ["City yields (Food, Production, Science, Culture)", "Jobs by sector", "Unemployment lens", "Degrees lens"],
     "description": "Register-based census: employed residents by CNAE section, education level and relation with "
                    "economic activity for municipalities of 50+ inhabitants."},
    {"id": "ine_adrh", "title": "Household Income Distribution Atlas (Atlas de Distribución de Renta de los Hogares)",
     "publisher": "INE", "homepage": "https://www.ine.es/dyngs/INEbase/operacion.htm?c=Estadistica_C&cid=1254736177088",
     "license": "INE terms of use: free reuse with attribution", "table": "ADRH, 3 tables x 54 provinces",
     "used_for": ["Gold yield", "Income, Inequality, Age, 65+, Foreign nationals, Living alone lenses"],
     "description": "Experimental statistics joining tax records (AEAT and the foral treasuries of Navarre and the "
                    "Basque Country) with the Padrón: mean and median income, Gini, and demographic indicators "
                    "for every municipality with enough taxpayers."},
    {"id": "ine_cre", "title": "Spanish Regional Accounts (Contabilidad Regional de España)",
     "publisher": "INE", "homepage": "https://www.ine.es/dyngs/INEbase/operacion.htm?c=Estadistica_C&cid=1254736167628",
     "license": "INE terms of use: free reuse with attribution", "table": "82284",
     "used_for": ["GDP in province, community and national panels"],
     "description": "Gross domestic product at current market prices by province and autonomous community."},
    {"id": "ine_epa", "title": "Labour Force Survey (Encuesta de Población Activa, EPA)",
     "publisher": "INE", "homepage": "https://www.ine.es/dyngs/INEbase/operacion.htm?c=Estadistica_C&cid=1254736176918",
     "license": "INE terms of use: free reuse with attribution", "table": "65349, 65354",
     "used_for": ["Unemployment rate and employment by sector in province panels"],
     "description": "Quarterly survey; the panels average the latest four quarters."},
    {"id": "ine_eoh", "title": "Hotel Occupancy Survey (Encuesta de Ocupación Hotelera)",
     "publisher": "INE", "homepage": "https://www.ine.es/dyngs/INEbase/operacion.htm?c=Estadistica_C&cid=1254736177015",
     "license": "INE terms of use: free reuse with attribution", "table": "2078",
     "used_for": ["Tourist hotspot resources"], "description": "Hotel overnight stays by tourist point, summed over the year."},
    {"id": "ign_boundaries", "title": "Municipal, provincial and regional boundaries (via es-atlas)",
     "publisher": "Instituto Geográfico Nacional (IGN) / CNIG; TopoJSON by Martín González (es-atlas)",
     "homepage": "https://github.com/martgnz/es-atlas", "license": "CC BY 4.0 (IGN data, scne.es); es-atlas MIT",
     "used_for": ["Spain's land hexes", "Municipality, province and community of every hex"],
     "description": "IGN National Reference Geographic Equipment boundaries, simplified and quantised to TopoJSON."},
    {"id": "clc", "title": "CORINE Land Cover (Ocupación del suelo de España)",
     "publisher": "IGN / Copernicus Land Monitoring Service, served by IDEE",
     "homepage": "https://servicios.idee.es/wms-inspire/ocupacion-suelo", "license": "Free and open (Copernicus data policy; IGN CC BY 4.0)",
     "used_for": ["Hex terrain type", "Land lenses", "Land resources"],
     "description": "44-class land cover mapped from the WMS rendering, whose legend colours are exact CLC classes, "
                    "sampled at about 0.004° (~400 m)."},
    {"id": "terrain", "title": "Terrarium elevation tiles (Mapzen / AWS Open Data Terrain Tiles)",
     "publisher": "Mapzen, Amazon Web Services; sources include SRTM, GMTED2010, ETOPO1 and EU-DEM",
     "homepage": "https://registry.opendata.aws/terrain-tiles/", "license": "Open data; see the attribution list of the tiles",
     "used_for": ["Hills, mountains and peaks", "Coast vs ocean", "Elevation lens"],
     "description": "Zoom-8 tiles (~600 m pixels) including bathymetry."},
    {"id": "natural_earth", "title": "Natural Earth 1:10m countries and rivers",
     "publisher": "Natural Earth", "homepage": "https://www.naturalearthdata.com/", "license": "Public domain",
     "used_for": ["Portugal, France, Andorra, Morocco and Algeria", "Rivers"], "description": "Admin-0 countries, river centerlines and the Europe supplement."},
    {"id": "geonames", "title": "GeoNames populated places (Spain)", "publisher": "GeoNames",
     "homepage": "https://www.geonames.org/", "license": "CC BY 4.0",
     "used_for": ["Where each city marker sits"], "description": "The most populous populated place of each municipality."},
    {"id": "wikidata", "title": "Wikidata", "publisher": "Wikimedia Foundation and contributors",
     "homepage": "https://www.wikidata.org/", "license": "CC0",
     "used_for": ["World Heritage Sites", "Power plants", "Airports", "Universities", "Summits"],
     "description": "SPARQL queries over Spain (Q29); completeness depends on the volunteers who edit Wikidata."},
]


def preview(path, grid, water, cover, relief, country, ccaa, world):
    colors = {c["id"]: c.get("color", "#000000") for c in COVER_TABLE}
    W, H = int(grid.width / 6), int(grid.height / 6)
    img = Image.new("RGB", (W, H), (20, 40, 70))
    px = img.load()
    wc = {1: (27, 66, 102), 2: (45, 109, 151), 3: (58, 128, 176)}
    for i in range(grid.n):
        x, y = int(grid.cx[i] / 6), int(grid.cy[i] / 6)
        if water[i] in wc:
            col = wc[water[i]]
        elif country[i] > 0:
            col = (110, 104, 90)
        else:
            h = colors.get(int(cover[i]), "#ff00ff").lstrip("#")
            col = tuple(int(h[k:k + 2], 16) for k in (0, 2, 4))
            if relief[i] >= 2:
                col = tuple(max(0, v - 60) for v in col)
            elif relief[i] == 1:
                col = tuple(max(0, v - 25) for v in col)
        for dx in range(-3, 4):
            for dy in range(-3, 4):
                if 0 <= x + dx < W and 0 <= y + dy < H:
                    px[x + dx, y + dy] = col
    img.save(path)
    log(f"  preview {path}")


if __name__ == "__main__":
    sys.exit(main())
