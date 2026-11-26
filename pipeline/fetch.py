#!/usr/bin/env python3
"""Download every public source used by the Spain strategy map into a cache directory.

Usage:  python3 pipeline/fetch.py [--cache DIR] [--only geo terrain clc ine wikidata] [--ine-local DIR]

Everything here is public open data. INE tables come from INE's Tempus JSON API, one request at a time; only the
rows the build uses are kept. --ine-local points at a folder of full CSV exports ({table id}.csv) downloaded by
hand from INEbase, which are filtered instead. Each file is written once; re-running skips files that already
exist, so an interrupted run can simply be restarted.
"""
import argparse
import concurrent.futures as cf
import glob
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request

UA = "espciv-map-builder/1.0 (open-data hex map; python urllib)"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# --- source catalogue ------------------------------------------------------------------------------------------
ES_ATLAS = "https://unpkg.com/es-atlas@0.6.0/es/municipalities.json"
NE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
NE_FILES = ["ne_10m_admin_0_countries.geojson", "ne_10m_rivers_lake_centerlines.geojson",
            "ne_10m_rivers_europe.geojson"]
TERRARIUM = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
TERRAIN_Z = 8
# lon/lat boxes the hex grid covers (peninsula + Balearics + Ceuta/Melilla, and the Canary inset)
BOX_MAIN = (-10.4, 34.7, 5.4, 44.7)
BOX_CANARY = (-18.5, 27.4, -13.1, 29.7)
CLC_WMS = "https://servicios.idee.es/wms-inspire/ocupacion-suelo"
CLC_RES = 0.004  # degrees per pixel (~350-450 m)
CLC_CHUNK = 1000  # px per WMS request side
INE_API = "https://servicios.ine.es/wstempus/js/ES/"
INE_PAUSE = 4  # seconds between INE table downloads
API_PAUSE = 2.5  # seconds between the small filtered API requests
WIKIDATA = "https://query.wikidata.org/sparql"
GEONAMES_ES = "https://download.geonames.org/export/dump/ES.zip"


def log(*a):
    print(time.strftime("%H:%M:%S"), *a, flush=True)


def http_get(url, timeout=300, tries=2, headers=None):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as err:  # noqa: BLE001 - retried, then re-raised
            last = err
            time.sleep(2 + 3 * i)
    raise RuntimeError(f"GET {url} failed: {last}")


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode("utf-8"))
    os.replace(tmp, path)


def fetch(url, path, **kw):
    if os.path.exists(path):
        return path
    write(path, http_get(url, **kw))
    return path


_MUNI_VALUES = None


def _current_municipalities():
    """INE codes with a population in the latest Padrón year (merged or abolished municipalities make the API fail)."""
    path = os.path.join(ROOT, "raw", "ine", "padron_29005.csv")
    if not os.path.exists(path):
        return None
    latest, codes = {}, {}
    with open(path, encoding="utf-8-sig") as f:
        for line in f:
            m = re.match(r"^(\d{5}) [^;]*;Total;(\d{4});", line)
            if m:
                codes.setdefault(m.group(2), set()).add(m.group(1))
    if not codes:
        return None
    return codes[max(codes)]


def _muni_values():
    """All municipality values of INE variable 19 (Municipios): {province code: [(value id, INE code)]}."""
    global _MUNI_VALUES
    if _MUNI_VALUES is None:
        vals = json.loads(http_get(INE_API + "VALORES_VARIABLE/19", timeout=300))
        current = _current_municipalities()
        out = {}
        for v in vals:
            code = v.get("Codigo") or ""
            if current is not None and code not in current:
                continue
            if len(code) == 5 and code.isdigit() and not code.endswith("999"):  # xx999 are not municipalities
                out.setdefault(code[:2], []).append((v["Id"], code))
        _MUNI_VALUES = out
        time.sleep(INE_PAUSE)
    return _MUNI_VALUES


def _api_table(table, q):
    url = INE_API + f"DATOS_TABLA/{table}?" + urllib.parse.urlencode(q, doseq=True)
    data = json.loads(http_get(url, timeout=900))
    if isinstance(data, dict):  # {"status": "No puede mostrarse por restricciones de volumen"} and friends
        raise LookupError(data.get("status", "unexpected answer"))
    return data


def _api_series(table, api):
    """Series of an INE table from the Tempus API. Tables too large for one answer are split by municipality:
    one probe finds which provinces the table covers, then their municipalities are requested in chunks."""
    q = {"tip": "AM"}
    if api.get("nult"):
        q["nult"] = api["nult"]
    if api.get("date"):
        q["date"] = api["date"]
    try:
        return _api_table(table, q)
    except LookupError as err:
        if not api.get("split"):
            raise
        log(f"  INE {table}: {err}; splitting by municipality")
    time.sleep(INE_PAUSE)
    mv = _muni_values()
    probe = dict(q, tv=[f"19:{vals[0][0]}" for vals in mv.values()])
    found = {m.get("Codigo", "")[:2] for srs in _api_table(table, probe) for m in srs.get("MetaData", [])
             if m.get("T3_Variable") == "Municipios"}
    skip = set(api.get("covered", lambda: set())())
    if found - skip != found:
        log(f"  INE {table}: provinces {','.join(sorted(found & skip))} already downloaded from another table")
    found -= skip
    out = []

    def chunk(vals):  # the server answers 500 to long filter lists: halve and retry
        time.sleep(API_PAUSE)
        try:
            out.extend(_api_table(table, dict(q, tv=[f"19:{i}" for i, _ in vals])))
        except (RuntimeError, LookupError) as err:
            if len(vals) == 1:  # a municipality this table does not have (e.g. created after the boundaries)
                log(f"  INE {table}: skipping municipality {vals[0][1]} ({err})")
                return
            chunk(vals[: len(vals) // 2])
            chunk(vals[len(vals) // 2:])

    for n, prov in enumerate(sorted(found)):
        vals = mv.get(prov, [])
        for k in range(0, len(vals), 40):
            chunk(vals[k:k + 40])
        if n % 10 == 9:
            log(f"  INE {table}: {n + 1}/{len(found)} provinces")
    log(f"  INE {table}: provinces {','.join(sorted(found))}, {len(out)} series")
    return out


def _covered_provinces(folder, family):
    """Provinces whose municipalities already appear in saved files of this ADRH family."""
    out = set()
    for f in glob.glob(os.path.join(folder, f"{family}_*.csv")):
        with open(f, encoding="utf-8-sig") as fh:
            for line in fh:
                m = re.match(r"^(\d{2})\d{3} ", line)
                if m:
                    out.add(m.group(1))
    return out


def _is_total(v):
    return v.startswith("Total") or bool(re.match(r"^\d+ y más años$", v))


def _ine_lines_from_api(table, api):
    """Rebuild the rows of INE's CSV export from the Tempus JSON API (servicios.ine.es/wstempus).

    The API is INE's documented interface for programs. Rows follow the CSV column order: geography ('NNNNN Name')
    padded to api['geo_cols'] columns, then the dimensions matched by the keywords in api['cols'], period, value.
    Series whose other dimensions are not totals are dropped; api['level'] keeps one geographic level.
    """
    data = _api_series(table, api)
    yield "API;" + str(table)
    geo_cols = api.get("geo_cols", 1)
    kws = api.get("cols", [])
    for srs in data:
        md = [m for m in srs.get("MetaData", []) if m.get("T3_Variable") != "Tipo de dato"]
        if api.get("geo"):
            geo = next((m for m in md if api["geo"].lower() in (m.get("T3_Variable") or "").lower()), None)
        else:
            geo = next((m for m in md if re.match(r"^\d{5}$", m.get("Codigo") or "")), None)
        if geo is None or (api.get("level") and geo.get("T3_Variable") != api["level"]):
            continue
        rest = [m for m in md if m is not geo]
        dims, used, ok = [], set(), True
        for kw in kws:
            m = next((m for m in rest if kw.lower() in (m.get("T3_Variable") or "").lower() and id(m) not in used), None)
            if m is None:
                ok = False
                break
            used.add(id(m))
            dims.append(m.get("Nombre", ""))
        if not ok or any(not _is_total(m.get("Nombre", "")) for m in rest if id(m) not in used):
            continue
        label = f"{geo['Codigo']} {geo.get('Nombre', '')}"
        head = [label] + [""] * (geo_cols - 1) + dims
        for d in srs.get("Data", []):
            v = d.get("Valor")
            if v is None:
                continue
            per = str(d.get("Anyo"))
            if api.get("monthly"):
                per += "M" + (d.get("Fecha") or "")[5:7]
            yield ";".join(head + [per, repr(float(v)).replace(".", ",")])


def ine_filtered(table, path, keep, local_dir=None, api=None, tries=3):
    """Write the header plus the rows of an INE table for which keep(fields) is true.

    Source, in order: a full local copy of the CSV export (local_dir/{id}.csv), else the Tempus JSON API.
    (INE's web firewall rejects scripted downloads of the CSV export, so programs use the API.)
    """
    if os.path.exists(path):
        return path
    local = os.path.join(local_dir, f"{table}.csv") if local_dir else None
    use_local = bool(local and os.path.exists(local))
    for attempt in range(tries):
        try:
            if use_local:
                lines = (ln.rstrip("\r\n") for ln in open(local, encoding="utf-8-sig", newline=""))
            else:
                lines = _ine_lines_from_api(table, api or {})
            out, header = [], None
            for line in lines:
                if header is None:
                    if line.lstrip().startswith("<") or ";" not in line:
                        raise RuntimeError("not a CSV")
                    header = line
                    out.append(line)
                    continue
                f = line.split(";")
                if keep(f):
                    out.append(line)
            write(path, "\n".join(out) + "\n")
            if not use_local:
                time.sleep(INE_PAUSE)  # one request at a time, with a pause
            return path
        except Exception as err:  # noqa: BLE001
            log(f"  INE {table} attempt {attempt + 1} failed: {err}")
            time.sleep(30 * (attempt + 1))
    log(f"  INE {table}: giving up")
    return None


# --- terrain tiles ---------------------------------------------------------------------------------------------
def tile_range(box, z):
    lon0, lat0, lon1, lat1 = box
    n = 2 ** z

    def tx(lon):
        return int(math.floor((lon + 180) / 360 * n))

    def ty(lat):
        r = math.radians(lat)
        return int(math.floor((1 - math.log(math.tan(r) + 1 / math.cos(r)) / math.pi) / 2 * n))

    return range(tx(lon0), tx(lon1) + 1), range(ty(lat1), ty(lat0) + 1)


def fetch_terrain(cache):
    jobs = []
    for box in (BOX_MAIN, BOX_CANARY):
        xs, ys = tile_range(box, TERRAIN_Z)
        for x in xs:
            for y in ys:
                p = os.path.join(cache, "terrain", f"{TERRAIN_Z}_{x}_{y}.png")
                jobs.append((TERRARIUM.format(z=TERRAIN_Z, x=x, y=y), p))
    with cf.ThreadPoolExecutor(8) as ex:
        list(ex.map(lambda j: fetch(*j), jobs))
    log(f"terrain: {len(jobs)} tiles")


# --- CORINE land cover (IGN/IDEE WMS, exact CLC legend colours) -------------------------------------------------
def fetch_clc(cache):
    jobs = []
    for name, box in (("main", (-9.6, 35.1, 4.6, 44.0)), ("canary", (-18.3, 27.5, -13.2, 29.5))):
        lon0, lat0, lon1, lat1 = box
        W = int(round((lon1 - lon0) / CLC_RES))
        H = int(round((lat1 - lat0) / CLC_RES))
        for cy in range(0, H, CLC_CHUNK):
            for cx in range(0, W, CLC_CHUNK):
                w = min(CLC_CHUNK, W - cx)
                h = min(CLC_CHUNK, H - cy)
                a = lon0 + cx * CLC_RES
                b = lon0 + (cx + w) * CLC_RES
                top = lat1 - cy * CLC_RES
                bot = lat1 - (cy + h) * CLC_RES
                q = {
                    "SERVICE": "WMS", "VERSION": "1.3.0", "REQUEST": "GetMap", "LAYERS": "LC.LandCoverSurfaces",
                    "STYLES": "", "CRS": "EPSG:4326", "BBOX": f"{bot},{a},{top},{b}", "WIDTH": w, "HEIGHT": h,
                    "FORMAT": "image/png", "TRANSPARENT": "TRUE",
                }
                p = os.path.join(cache, "clc", f"{name}_{cx}_{cy}_{w}x{h}_{a:.3f}_{top:.3f}.png")
                jobs.append((CLC_WMS + "?" + urllib.parse.urlencode(q), p))
    with cf.ThreadPoolExecutor(3) as ex:
        list(ex.map(lambda j: fetch(j[0], j[1], timeout=300), jobs))
    meta = {"res": CLC_RES, "files": [os.path.basename(p) for _, p in jobs]}
    write(os.path.join(cache, "clc", "index.json"), json.dumps(meta))
    log(f"clc: {len(jobs)} chunks")


# --- INE --------------------------------------------------------------------------------------------------------
def fetch_ine(cache, local_dir=None, only_adrh=None):
    d = os.path.join(cache, "ine")
    tasks = []
    A1 = {"nult": 1}
    # Official municipal population (Padrón), every year, both sexes
    tasks.append((29005, os.path.join(d, "padron_29005.csv"), lambda f: len(f) > 3 and f[1] == "Total", {}))
    # Census 2021+ (annual census): employed by NACE section, municipalities >= 500 inhabitants, latest year only
    tasks.append((69992, os.path.join(d, "census_jobs_69992.csv"),
                  lambda f: len(f) > 4 and f[1] == "Total" and f[3] == "2024", A1))
    # Census: education level by age group (>= 500 inh.) and (50-500 inh.)
    tasks.append((66620, os.path.join(d, "census_edu_66620.csv"),
                  lambda f: len(f) > 5 and f[1] == "Total" and f[4] == "2024", A1))
    tasks.append((66623, os.path.join(d, "census_edu_66623.csv"),
                  lambda f: len(f) > 3 and f[1] == "Total" and f[-2] == "2024", {"nult": 1, "cols": ["Sexo", "Nivel"]}))
    # Census: relation with economic activity (>= 500 inh.), (50-500 inh.)
    tasks.append((67078, os.path.join(d, "census_act_67078.csv"),
                  lambda f: len(f) > 5 and f[1] == "Total" and f[2] == "16 y más años" and f[4] == "2024", A1))
    tasks.append((67080, os.path.join(d, "census_act_67080.csv"),
                  lambda f: len(f) > 3 and f[1] == "Total" and f[-2] == "2024",
                  {"nult": 1, "cols": ["Sexo", "actividad"]}))
    # Regional accounts (GDP by province, current prices) and EPA labour force survey by province
    tasks.append((82284, os.path.join(d, "cre_gdp_82284.csv"), lambda f: True, {"nult": 3}))
    tasks.append((65349, os.path.join(d, "epa_rates_65349.csv"), lambda f: len(f) > 3 and f[0] == "Ambos sexos",
                  {"nult": 6}))
    tasks.append((65354, os.path.join(d, "epa_sector_65354.csv"), lambda f: True, {"nult": 6}))
    # Hotel occupancy survey: travellers and overnight stays by tourist point, calendar 2025
    tasks.append((2078, os.path.join(d, "eoh_points_2078.csv"), lambda f: len(f) > 4 and f[3].startswith("2025M"),
                  {"date": "20250101:20251231", "monthly": True, "cols": ["Concepto", "RESIDENCIA"], "geo": "PUNTOS"}))

    # Household income atlas (ADRH): one table per province for each indicator family; municipality rows only.
    tabs = json.loads(open(fetch(INE_API + "TABLAS_OPERACION/353", os.path.join(d, "adrh_tables.json")), "rb").read())
    fam = {
        "renta": ("Indicadores de renta media y mediana", {"Renta neta media por persona", "Renta neta media por hogar",
                                                           "Mediana de la renta por unidad de consumo"}),
        "demo": ("Indicadores demográficos", None),
        "gini": ("Índice de Gini y Distribución de la renta P80/P20", None),
    }
    if only_adrh:  # just these income-atlas families (lets a second, separate run share the work)
        tasks = []
        fam = {k: v for k, v in fam.items() if k in only_adrh}
    for key, (suffix, wanted) in fam.items():
        ids = [t["Id"] for t in tabs if t["Nombre"].endswith(suffix)]
        for tid in ids:
            def keep(f, wanted=wanted):
                return len(f) > 5 and f[1] == "" and f[2] == "" and f[4] in ("2024", "2023", "2015") and (
                    wanted is None or f[3] in wanted)
            tasks.append((tid, os.path.join(d, "adrh", f"{key}_{tid}.csv"), keep,
                          {"nult": 1, "geo_cols": 3, "level": "Municipios", "split": True, "cols": [""],
                           "covered": lambda key=key: _covered_provinces(os.path.join(d, "adrh"), key)}))

    # local copies first, so a slow or failing download never blocks them
    tasks.sort(key=lambda t: 0 if local_dir and os.path.exists(os.path.join(local_dir, f"{t[0]}.csv")) else 1)

    def run(t):
        tid, path, keep, api = t
        ine_filtered(tid, path, keep, local_dir, api)
        return tid

    with cf.ThreadPoolExecutor(1) as ex:
        for i, tid in enumerate(ex.map(run, tasks)):
            if i % 10 == 0:
                log(f"  ine {i + 1}/{len(tasks)}")
    log(f"ine: {len(tasks)} tables")


# --- Wikidata (resources and wonders) ----------------------------------------------------------------------------
SPARQL = {
    "unesco": """
SELECT ?item ?itemLabel ?itemLabelEn ?coord ?whs ?inscribed ?criteria WHERE {
  ?item wdt:P1435 wd:Q9259 ; wdt:P17 wd:Q29 .
  OPTIONAL { ?item wdt:P625 ?coord . }
  OPTIONAL { ?item wdt:P757 ?whs . }
  OPTIONAL { ?item p:P1435 ?st . ?st ps:P1435 wd:Q9259 . OPTIONAL { ?st pq:P580 ?inscribed . } }
  OPTIONAL { ?item rdfs:label ?itemLabelEn FILTER(LANG(?itemLabelEn) = "en") }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "es,en". }
}""",
    "power": """
SELECT ?item ?itemLabel ?type ?coord ?watts ?start ?end ?state ?operatorLabel WHERE {
  VALUES ?type { wd:Q134447 wd:Q15911738 wd:Q339353 wd:Q194356 wd:Q1003207 wd:Q2298412 wd:Q285927
                 wd:Q6558431 wd:Q900729 wd:Q200297 }
  ?item wdt:P31 ?type ; wdt:P17 wd:Q29 ; wdt:P625 ?coord .
  OPTIONAL { ?item p:P2109/psn:P2109/wikibase:quantityAmount ?watts . }
  OPTIONAL { ?item wdt:P571|wdt:P729 ?start . }
  OPTIONAL { ?item wdt:P576|wdt:P730 ?end . }
  OPTIONAL { ?item wdt:P5817 ?state . }
  OPTIONAL { ?item wdt:P137 ?operator . }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "es,en". }
}""",
    "airports": """
SELECT ?item ?itemLabel ?coord ?iata ?pax ?year WHERE {
  ?item wdt:P238 ?iata ; wdt:P17 wd:Q29 ; wdt:P625 ?coord .
  OPTIONAL { ?item p:P3872 ?ps . ?ps ps:P3872 ?pax . OPTIONAL { ?ps pq:P585 ?year . } }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "es,en". }
}""",
    "universities": """
SELECT ?item ?itemLabel ?coord ?students ?inception ?typeLabel WHERE {
  VALUES ?type { wd:Q3918 wd:Q875538 wd:Q23002054 wd:Q902104 }
  ?item wdt:P31 ?type ; wdt:P17 wd:Q29 ; wdt:P625 ?coord .
  OPTIONAL { ?item wdt:P2196 ?students . }
  OPTIONAL { ?item wdt:P571 ?inception . }
  FILTER NOT EXISTS { ?item wdt:P576 ?dissolved . }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "es,en". }
}""",
    "peaks": """
SELECT ?item ?itemLabel ?coord ?elev WHERE {
  VALUES ?kind { wd:Q8502 wd:Q8072 wd:Q169358 }
  ?item wdt:P31 ?kind ; wdt:P17 wd:Q29 ; wdt:P625 ?coord ; wdt:P2044 ?elev .
  FILTER(?elev > 2000)
  SERVICE wikibase:label { bd:serviceParam wikibase:language "es,en". }
}""",
}


QLEVER = "https://qlever.cs.uni-freiburg.de/api/wikidata"
QLEVER_PREFIXES = """PREFIX wd: <http://www.wikidata.org/entity/>
PREFIX wdt: <http://www.wikidata.org/prop/direct/>
PREFIX p: <http://www.wikidata.org/prop/>
PREFIX ps: <http://www.wikidata.org/prop/statement/>
PREFIX pq: <http://www.wikidata.org/prop/qualifier/>
PREFIX psn: <http://www.wikidata.org/prop/statement/value-normalized/>
PREFIX wikibase: <http://wikiba.se/ontology#>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
"""


def qlever_query(q):
    """WDQS query -> QLever: QLever has no label service, so ?xLabel variables become explicit rdfs:label joins."""
    labels = sorted(set(re.findall(r"\?(\w+)Label\b", q)) - {"item"} | ({"item"} if "?itemLabel" in q else set()))
    q = re.sub(r"\s*SERVICE wikibase:label \{[^}]*\}\s*", "\n", q)
    extra = "".join(
        f'  OPTIONAL {{ ?{v} rdfs:label ?{v}Label_es FILTER(LANG(?{v}Label_es) = "es") }}\n'
        f'  OPTIONAL {{ ?{v} rdfs:label ?{v}Label_en FILTER(LANG(?{v}Label_en) = "en") }}\n'
        f"  BIND(COALESCE(?{v}Label_es, ?{v}Label_en) AS ?{v}Label)\n" for v in labels)
    q = q[: q.rindex("}")] + extra + "}"
    return QLEVER_PREFIXES + q


def fetch_wikidata(cache, endpoint="wdqs"):
    """Resources from Wikidata. WDQS first; when it keeps throttling, the same query goes to QLever (University of
    Freiburg's public SPARQL endpoint over the same Wikidata dump)."""
    for name, q in SPARQL.items():
        p = os.path.join(cache, "wikidata", f"{name}.json")
        if os.path.exists(p):
            continue
        tries = [] if endpoint == "qlever" else [("wdqs", WIKIDATA, q)] * 2
        tries.append(("qlever", QLEVER, qlever_query(q)))
        for attempt, (ep, base, query) in enumerate(tries):
            url = base + "?" + urllib.parse.urlencode({"query": query, "format": "json"})
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/sparql-results+json"})
                with urllib.request.urlopen(req, timeout=180) as r:
                    data = r.read()
                json.loads(data)["results"]["bindings"]  # noqa: B018 - validate before saving
                write(p, data)
                log(f"wikidata {name}: ok ({ep})")
                break
            except Exception as err:  # noqa: BLE001 - resources are optional; WDQS may rate-limit hard
                log(f"wikidata {name}: {ep} attempt {attempt + 1} failed: {err}")
                if attempt + 1 < len(tries):
                    time.sleep(120 if tries[attempt + 1][0] == "wdqs" else 3)
        time.sleep(70 if endpoint != "qlever" else 3)  # WDQS sometimes allows only about one query per minute


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", default=os.path.join(ROOT, "raw"))
    ap.add_argument("--only", nargs="*", help="geo terrain clc ine wikidata")
    ap.add_argument("--ine-local", help="directory with full INE table CSVs ({id}.csv) to filter instead of downloading")
    ap.add_argument("--adrh", nargs="*", help="only these income-atlas families: renta demo gini")
    ap.add_argument("--wikidata-endpoint", choices=["wdqs", "qlever"], default="wdqs")
    a = ap.parse_args()
    cache = a.cache
    steps = a.only or ["geo", "terrain", "clc", "ine", "wikidata"]
    if "geo" in steps:
        fetch(ES_ATLAS, os.path.join(cache, "geo", "es_municipalities.topo.json"))
        for f in NE_FILES:
            fetch(NE + f, os.path.join(cache, "geo", f))
        # GeoNames populated places (CC BY 4.0): puts each city marker on its town, not the municipality centroid
        zp = fetch(GEONAMES_ES, os.path.join(cache, "geo", "geonames_ES.zip"))
        txt = os.path.join(cache, "geo", "geonames_ES.txt")
        if not os.path.exists(txt):
            import zipfile
            with zipfile.ZipFile(zp) as z:
                write(txt, z.read("ES.txt"))
        log("geo: ok")
    if "terrain" in steps:
        fetch_terrain(cache)
    if "clc" in steps:
        fetch_clc(cache)
    if "wikidata" in steps:
        fetch_wikidata(cache, a.wikidata_endpoint)
    if "ine" in steps:
        fetch_ine(cache, a.ine_local, a.adrh)
    log("done")


if __name__ == "__main__":
    sys.exit(main())
