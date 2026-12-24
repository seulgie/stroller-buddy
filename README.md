# Stroller Buddy

[![ci](https://github.com/seulgie/stroller-buddy/actions/workflows/ci.yml/badge.svg)](https://github.com/seulgie/stroller-buddy/actions/workflows/ci.yml)
[![platform](https://github.com/seulgie/stroller-buddy/actions/workflows/platform.yml/badge.svg)](https://github.com/seulgie/stroller-buddy/actions/workflows/platform.yml)

A geospatial data platform for parents with strollers in Paris, built on real open data
(OpenStreetMap, IDFM, Ville de Paris, INSEE, Open-Meteo) and synthetic people.

- **Places**: cafés, parks, playgrounds, libraries and toilets with a `stroller_score`,
  the facts behind it, and how much of it is known.
- **Routes**: a walk graph of Paris (353k edges, 9,400 km) where steps are expensive.
  Gare de l'Est → Buttes-Chaumont: **+148 m to avoid 7 flights of steps.**
- **Walk partners**: synthetic parents matched by time, baby age and wishes, with a
  meeting place that moves indoors when rain is likely.

A portfolio project, not a product. No real personal data.


## Architecture

```mermaid
flowchart LR
  SRC[OSM · IDFM GTFS · Ville de Paris<br/>INSEE · Open-Meteo] -->|Airflow| FILES[(data/raw<br/>immutable snapshots)]
  FILES --> RAW[(raw)] -->|dbt| STG[(staging)] -->|dbt build + test,<br/>then schema swap| MARTS[(marts)]
  STG -- home weights --> SYN[synthetic.py<br/>homes = H3 cells] --> RAW
  MARTS --> API[FastAPI<br/>/places /route /matches] --> MAP[MapLibre page]
```

PostgreSQL 17 + PostGIS + pgRouting, dbt, Airflow 3, FastAPI. Main model lineage:

```mermaid
flowchart LR
  osm[OSM nodes / ways / places]
  paris[Paris toilets / green spaces]
  gtfs[GTFS stops / routes / trips]
  insee[INSEE babies + arrondissements]
  weather[stg_weather__hourly]
  cand[int_places__candidates]
  steps[int_osm__steps]
  wways[int_walk__ways]
  segs[int_walk__segments]
  station[station_access]
  places[places]
  edges[walk_edges / walk_vertices]
  weights[int_synthetic__home_weights]
  syn[synthetic parents / intents]
  matches[walk_matches]

  osm --> cand
  osm --> steps
  osm --> wways
  paris --> cand
  gtfs --> station
  cand --> places
  steps --> places
  station --> places
  wways --> segs --> edges
  insee --> weights
  weights -.->|"synthetic.py"| syn
  syn --> matches
  places --> matches
  weather --> matches
```

Column-level lineage: `python -m stroller_buddy.transform docs generate`, then `docs serve`.

## Design decisions

- **Immutable raw data.** Each download is a snapshot folder with a manifest (sha256,
  ETag), written to a temp folder, validated, then renamed. Conditional GETs make an
  unchanged 150 MB GTFS feed cost 2 s. Everything downstream can be rebuilt from it.
- **All-or-nothing loads and releases.** Tables load as `<table>__new`, are audited, then
  swapped in one transaction. `transform release` builds all marts in `marts__build`,
  runs every dbt test, and only then swaps schemas. A failed test leaves the old marts live.
- **Unknown is never "no".** A missing OSM tag is `NULL`, not `false`. The score uses
  known facts only and reports `score_confidence`. Sorting uses
  `rank_score = 50 + (score − 50) × confidence`, so a 90 built on 45% of the facts no
  longer beats a solid 77. On the map, grey means unknown.
- **One graph, two costs.** Ways are cut at shared nodes, so vertex ids are OSM node ids
  and no topology step is needed. Steps cost 25× their length rather than being
  forbidden. A test fails the release if under 90% of vertices are connected.
- **Privacy by design, even for fake people.** Homes are drawn from INSEE baby counts
  and kept only as H3 res-8 cells (~0.7 km²). The marts and the API carry distances,
  never locations.
- **Filters first, then a score.** Matching applies hard filters (same slot, babies ≤ 4
  months apart, a shared wish, a place within both walking limits) before ranking.
  Routes are computed only for the match a user opens, not for ~6,500 pairs.
- **Checked on real data.** Half of Paris's "green spaces" turned out to be planters and
  verges, a few dataset ids were reused, 11 stations sat outside Paris. Each became a test.

## Data sources

| Source | Used for | Refresh |
|---|---|---|
| [OpenStreetMap](https://www.openstreetmap.org/copyright) (Geofabrik) | walk graph, steps, kerbs, cafés, playgrounds | weekly |
| [IDFM GTFS](https://data.iledefrance-mobilites.fr/) | stations and step-free access | 3× a day |
| [Ville de Paris](https://opendata.paris.fr/) | parks, cool islands, toilets, arrondissements | monthly |
| [INSEE census 2023](https://www.insee.fr/) | babies under 2 (synthetic homes) | monthly |
| [Open-Meteo](https://open-meteo.com/) | hourly rain probability | hourly |

## Run it

Windows + PowerShell + conda + Docker Desktop.

```powershell
.\scripts\setup_env.ps1; conda activate stroller-buddy
.\scripts\db_up.ps1                                  # PostGIS + pgRouting on :5433
python -m stroller_buddy.ingest.fetch_raw --all
python -m stroller_buddy.load.raw --all; python -m stroller_buddy.load.gtfs
python -m stroller_buddy.load.osm; python -m stroller_buddy.load.weather
python -m stroller_buddy.transform build --select +int_synthetic__home_weights
python -m stroller_buddy.synthetic                   # 2,000 parents, 3 days of intents
python -m stroller_buddy.transform release           # build + test + swap
uvicorn stroller_buddy.api:app                       # map at http://localhost:8000
```

Scheduled runs: `.\scripts\airflow_up.ps1` (Airflow at :8080, one DAG per source cadence,
`sb_transform` releases when a raw asset changes). Demo script: [docs/demo.md](docs/demo.md).

**Tests** (`pytest -q -m "not network"`, ~180, ~1 min): unit tests without network or
database; integration tests in a throwaway database with hand-built fixtures (e.g. the
stroller route must take the ramp, not the steps, on a drawn street); DAG and image checks in CI.

## Limits and next steps

- Score weights are guesses (entry 40, steps 25, station 20, changing table 15). Bambin,
  a café made for parents, ranks 20th in its area because its entry is "limited".
- Parks have no entrance data, so their scores rest on nearby steps and stations.
- Synthetic homes are per arrondissement; matching uses straight lines between H3 centres.
- **v1.1**: cloud deployment; metro legs inside routes; lift outages (IDFM PRIM);
  k-anonymity on the map; real GPS traces and map matching.
