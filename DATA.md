# Data

Nothing downloaded is committed. Everything below goes in `data/raw/` and is
rebuilt into `data/derived/` by the scripts.

| File | Source | Used for |
|---|---|---|
| `california-latest.osm.pbf` | [Geofabrik](https://download.geofabrik.de/north-america/us/california.html), OpenStreetMap contributors, ODbL | road graph (`src/roads.py`), road shapes for figures (`src/geometry.py`) |
| `hawaii-latest.osm.pbf` | Geofabrik, ODbL | Waikoloa Village validation case |
| `tl_2020_06_tabblock20.zip`, `tl_2020_15_tabblock20.zip` | [Census TIGER/Line 2020 blocks](https://www2.census.gov/geo/tiger/TIGER2020/TABBLOCK20/) | block locations, population, housing units |
| `ca2020.pl.zip`, `hi2020.pl.zip` | [2020 Census PL 94-171 redistricting files](https://www2.census.gov/programs-surveys/decennial/2020/data/01-Redistricting_File--PL_94-171/) | occupied housing units per block (table H1, segment 2) |
| `tl_2020_06_place.zip`, `tl_2020_15_place.zip` | [Census TIGER/Line 2020 places](https://www2.census.gov/geo/tiger/TIGER2020/PLACE/) | town boundaries |
| `wrc_download_20260415.xlsx` | [Wildfire Risk to Communities](https://wildfirerisk.org/download/), USDA Forest Service, April 2026 | risk to homes percentile per place (town selection) |
| `cb_2020_us_state_500k.zip`, `cb_2020_us_county_500k.zip` | [Census cartographic boundaries](https://www2.census.gov/geo/tiger/GENZ2020/shp/) | map outlines only |
| `studies/` | published evacuation studies (see README) | validation numbers |

## Rebuild

```bash
python src/roads.py california      # about 10 minutes, writes a 3 GB GDAL index to data/tmp while running
python src/roads.py hawaii
python src/demand.py ca
python src/demand.py hi
python src/run_towns.py base         # base + single-closure runs, resumable
python src/run_towns.py sensitivity
python src/validate.py cases
python src/validate.py convergence
python src/geometry.py
python src/analyze.py
python src/figures.py
python src/clusters.py run           # neighbouring towns together, about an hour, resumable
python src/clusters.py solo          # each cluster town alone with the current code
python src/clusters.py table
```

The Census API now requires a key, so occupied housing comes from the bulk PL
file instead. The PL and TIGER housing counts are checked to agree block by
block (`src/demand.py`); the California totals (39,538,223 people, 13,475,623
occupied homes) match the published 2020 counts.

## Traps

- GDAL's OSM driver returns `osm_id` as a string. Closing a road by an integer
  id silently matches nothing; `src/common.py` casts it.
- `DataFrame.head` and `DataFrame.tail` are methods, so road arcs use
  `arcs["head"]`, never `arcs.head`.
- The 2020 Census counts Paradise (Butte County) after the 2018 Camp Fire:
  4,764 people instead of about 26,000.
- Avalon is on Catalina Island. Its roads never reach the mainland, so it is
  excluded rather than scored.
