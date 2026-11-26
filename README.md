# España — Spain as a strategy-game map

The real Spain drawn like a 4X strategy map, in the spirit of [usaciv](https://karpathy.ai/usaciv/): hex terrain,
cities with yields, coloured borders for the autonomous communities, lenses and resources, all from public data.

**Live: https://jdt77.github.io/espana-strategy-map/**

## Run it

It is a static site. Serve the folder over HTTP (ES modules and `fetch` do not work from `file://`):

```sh
python3 -m http.server 8000
# open http://localhost:8000
```

Controls: drag to pan, scroll or pinch to zoom, click a city banner, a region or a resource. `L` lenses, `1`–`6`
quick lenses, `R` resources, `/` search, `0` whole country, `M` minimap, `?` help, `Esc` close.
The view is kept in the URL hash, so links reopen the same place, lens and selection.

## What is on the map

| Layer | What it shows | Source |
|---|---|---|
| Hexes | ~65 km² each (5 km centre to corner), Lambert conformal conic; Canary Islands in an inset | IGN boundaries via [es-atlas](https://github.com/martgnz/es-atlas) |
| Terrain | Farmland, irrigated land, olive groves, vineyards, dehesa, forests, scrub, badlands… | CORINE Land Cover (IGN/IDEE WMS) |
| Relief | Hills / mountains / peaks from the elevation spread inside each hex | Terrarium DEM tiles (AWS Open Data) |
| Cities | The municipalities with 20,000+ residents and every provincial capital | INE Padrón, GeoNames for the town position |
| Yields | 🌾 Food (agriculture workers), ⚙️ Production (mining, manufacturing, energy, construction), 💰 Gold (total net household income), 🔬 Science (ICT + professional & scientific), 🎭 Culture (arts & recreation) | INE annual Population Census, INE ADRH |
| Lenses | Population, growth since 2015, average age, 65+, foreign nationals, living alone, income, inequality, unemployment, degrees, elevation, forest, farmland, irrigation, olive groves, vineyards, dehesa, built-up | INE, CORINE, DEM |
| Resources | World Heritage Sites, power plants, airports, universities, summits, hotel hotspots, wine, olive oil, citrus, rice, mines | Wikidata, INE hotel survey, CORINE |
| Panels | Province and community GDP (Regional Accounts) and EPA unemployment & jobs by sector | INE |

The Almanac (top right) documents every rule and number.

## Rebuild the data

```sh
python3 -m venv .venv && .venv/bin/pip install numpy pillow shapely
.venv/bin/python pipeline/fetch.py      # downloads into ./raw (a few hundred MB of requests, polite and resumable)
.venv/bin/python pipeline/build.py      # writes ./data/*.json in a few seconds
.venv/bin/python pipeline/check.py      # sanity checks on the result
```

`fetch.py` skips files it already has, so an interrupted run can simply be restarted. INE tables are taken from the
Tempus JSON API (`servicios.ine.es/wstempus`), one request at a time; tables too large for one answer (the income
atlas) are split by municipality, which takes the better part of an hour. Wikidata's query service may throttle to
about one query a minute; failed queries are simply missing from the map until a later run fetches them.
`build.py --preview out.png` also writes a quick image of the hex terrain.

## Layout

```
index.html, css/, js/        the app (no dependencies, no build step)
  js/render.js               tiled terrain renderer, borders, glyphs, labels, banners
  js/ui.js                   panels, lenses, search, almanac, minimap
data/                        generated JSON (world, cities, provinces, communities, nation, lenses, resources, sources)
pipeline/fetch.py, build.py  the data pipeline
raw/                         download cache (not needed to run the site)
```
