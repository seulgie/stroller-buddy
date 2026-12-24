# Stroller Buddy

[![ci](https://github.com/seulgie/stroller-buddy/actions/workflows/ci.yml/badge.svg)](https://github.com/seulgie/stroller-buddy/actions/workflows/ci.yml)
[![platform](https://github.com/seulgie/stroller-buddy/actions/workflows/platform.yml/badge.svg)](https://github.com/seulgie/stroller-buddy/actions/workflows/platform.yml)

A geospatial data platform for parents with strollers in Paris, built from real open data
(OpenStreetMap, IDFM, Ville de Paris, INSEE, Open-Meteo) and synthetic people.

1. **Places**: cafés, parks, playgrounds, libraries and toilets with a `stroller_score`
   (0-100), the facts behind it, and how much of it is actually known.
2. **Routes**: a pedestrian graph of Paris (353k edges, 9,400 km) where steps are
   expensive, compared with the shortest walk. Gare de l'Est → Buttes-Chaumont:
   **+148 m to avoid 7 flights of steps.**
3. **Walk partners**: synthetic parents who want to walk at the same time, matched by
   distance, baby age and wishes, with a meeting place that switches indoors if rain
   is likely.

A portfolio project and a data-design showcase, not a product. No real personal data.

<!-- demo GIF: record with docs/demo.md, save as docs/demo.gif, then uncomment
![demo](docs/demo.gif)
-->

## Architecture

```mermaid
flowchart LR
  subgraph sources [Open data]
    OSM[OSM Île-de-France<br/>Geofabrik PBF]
    GTFS[IDFM GTFS]
    PARIS[Ville de Paris<br/>green spaces, cool islands,<br/>toilets, arrondissements]
    INSEE[INSEE census<br/>babies under 2 by IRIS]
    METEO[Open-Meteo<br/>hourly forecast]
  end

  subgraph ingest [Ingestion · Airflow]
    RAWFILES[(data/raw<br/>immutable snapshots<br/>+ manifest)]
  end

  subgraph pg [PostgreSQL · PostGIS · pgRouting]
    RAW[(raw)]
    STG[(staging<br/>dbt)]
    MARTS[(marts<br/>dbt, released by swap)]
  end

  SYN[synthetic.py<br/>parents + walk intents<br/>homes = H3 cells]
  API[FastAPI<br/>/places /route /matches]
  MAP[MapLibre page]

  OSM & GTFS & PARIS & INSEE & METEO --> RAWFILES --> RAW
  RAW --> STG --> MARTS
  STG -- home weights --> SYN --> RAW
  MARTS --> API --> MAP
```

Model lineage (staging → intermediate → marts), as dbt sees it:

```mermaid
flowchart LR
  osm_nodes[stg_osm__nodes] & osm_ways[stg_osm__ways] --> steps[int_osm__steps]
  osm_places[stg_osm__places] & toilets[stg_paris__toilets] & green[stg_paris__green_spaces] --> cand[int_places__candidates]
  gtfs[stg_gtfs__stops / routes / trips] --> plat[int_gtfs__platform_routes] --> station[station_access]
  cand & steps & station --> feat[int_places__features] --> places[places]
  osm_ways --> wways[int_walk__ways] --> segs[int_walk__segments] --> edges[walk_edges] & verts[walk_vertices]
  osm_nodes --> edges
  insee[stg_insee__iris_babies] & arr[stg_paris__arrondissements] --> weights[int_synthetic__home_weights]
  parents[stg_synthetic__parents] & intents[stg_synthetic__walk_intents] & weather[stg_weather__hourly] --> matches[walk_matches]
  places --> mplaces[int_matching__places] --> matches
  weights -. synthetic.py, outside dbt .-> parents
```

The full, column-level version: `python -m stroller_buddy.transform docs generate` then
`python -m stroller_buddy.transform docs serve --port 8081`.

## Design decisions (the "why")

**Raw data is immutable.** Every download is a snapshot folder with a manifest (sha256,
ETag, Last-Modified), written to a temp folder, validated, then renamed. Conditional GETs
make unchanged sources cost nothing (GTFS, 150 MB: 2 s when unchanged). Anything
downstream can be rebuilt from `data/raw`.

**Loads are all-or-nothing.** Each raw table is written as `<table>__new`, audited (row
counts, geometry types), then swapped in one transaction; the GTFS feed swaps all its
tables together. A half-loaded table never exists.

**The marts are released, not overwritten.** `transform release` builds every model into
`marts__build`, runs all dbt tests, and only then swaps schemas in one transaction (with
a lock timeout, so a reader holding a lock delays the release instead of freezing it). A
failed test leaves yesterday's marts live and keeps the broken build for inspection.

**Unknown is never "no".** OSM tags are often missing. A missing `wheelchair` tag is
`NULL`, not `false`; `stroller_score` is a weighted mean of the *known* features only,
and `score_confidence` says how much was known. For sorting, `rank_score =
50 + (score − 50) × confidence` pulls thin evidence toward 50: a 90 built on 45% of the
facts (ranks 68) no longer beats a solid 77 (ranks 73). On the map, grey means "unknown".

**One routing graph, two costs.** Ways are cut at nodes shared by two walkable ways, so
vertex ids are OSM node ids and no topology step is needed. All "can a stroller go here"
rules live in one model (`int_walk__ways`). Steps cost 25× their length instead of being
forbidden, so a route still exists when steps cannot be avoided. A dbt test fails the
release if less than 90% of vertices are in one connected component.

**Privacy by design, even for fake people.** Synthetic homes are drawn from INSEE counts
of babies per arrondissement, then kept only as H3 resolution-8 cells (~0.7 km²): the
exact point is dropped right after the cell is computed. `walk_matches` and the API
carry distances, never locations.

**Filters first, then a score.** Matching applies hard filters (same day and slot,
starts ≤ 1 h apart, babies ≤ 4 months apart, a shared wish, a place within both walking
limits), then ranks what is left. Walking routes are computed only for the match a user
opens (~1 s each), not for the ~6,500 candidate pairs.

**Checked on real data, not just tests.** Some rules came from looking at the real
output: half of Paris's "green spaces" are planters, green walls and ring-road verges
(now excluded from parks); a few cool-island ids are reused for unrelated places; 11
stations fell outside the Paris envelope through their parent station. Each became a test.

## Data sources

| Source | What for | Refresh |
|---|---|---|
| [OpenStreetMap](https://www.openstreetmap.org/copyright) (Geofabrik Île-de-France) | walk graph, steps, kerbs, cafés, playgrounds, libraries | weekly |
| [IDFM GTFS](https://data.iledefrance-mobilites.fr/) | stations and their step-free access | 3× a day |
| [Ville de Paris open data](https://opendata.paris.fr/) | parks, cool islands, public toilets, arrondissements | monthly |
| [INSEE census 2023](https://www.insee.fr/) | babies under 2 per IRIS (synthetic homes) | monthly |
| [Open-Meteo](https://open-meteo.com/) | hourly rain probability (indoor switch) | hourly |

## Run it

Windows + PowerShell + conda + Docker Desktop.

```powershell
.\scripts\setup_env.ps1                            # conda env + tests
conda activate stroller-buddy
.\scripts\db_up.ps1                                # PostGIS + pgRouting (port 5433)
python -m stroller_buddy.ingest.fetch_raw --all    # raw snapshots into data/raw
python -m stroller_buddy.load.raw --all
python -m stroller_buddy.load.gtfs
python -m stroller_buddy.load.osm
python -m stroller_buddy.load.weather
python -m stroller_buddy.transform build --select +int_synthetic__home_weights
python -m stroller_buddy.synthetic                 # 2,000 parents, intents for 3 days
python -m stroller_buddy.transform release         # build + test + swap the marts
uvicorn stroller_buddy.api:app                     # map at http://localhost:8000
```

Scheduled runs: `.\scripts\airflow_up.ps1` starts Airflow 3 (http://localhost:8080) with
one DAG per source cadence and `sb_transform`, which releases the marts whenever a raw
asset changes. The pipeline runs in its own environment inside the image. A 2-minute demo
script is in [docs/demo.md](docs/demo.md).

## Tests

- **Unit** (no network, no database): fetchers, validators, loaders' parsing, API inputs.
- **Database**: a throwaway `stroller_buddy_test` database, small hand-built fixtures
  (a tiny OSM extract made with pyosmium, a tiny GTFS feed, synthetic parents in two
  known H3 cells), and dbt builds against them. Example: the stroller route must take
  the ramp, not the steps, on a hand-drawn street.
- **Platform**: DAG integrity, the Airflow image builds, the pipeline env is isolated.

`pytest -q -m "not network"` runs everything except live downloads (~180 tests, ~1 min).

## Limits

- **Score weights are guesses.** Entry 40, steps nearby 25, step-free station 20,
  changing table 15. Example of the cost: *Bambin*, a café made for parents with a
  changing table, ranks 20th of its area because its entry is "limited". Weights should
  come from asking parents.
- **Parks have no entrance data.** Their score relies on nearby steps and stations only
  (confidence ~0.46).
- **Synthetic people.** Homes per arrondissement, not per IRIS; ages, languages, walking
  distances and wishes are stated guesses (`synthetic.Profile`).
- **Straight-line distances** in matching, between H3 cell centres: a few hundred metres
  of error is built in.
- **No lift status.** Real-time lift outages (IDFM PRIM) need an API key and were left out.

## Next (v1.1 and later)

- Cloud deployment (managed Postgres, scheduled container jobs, object storage for raw).
- Metro legs inside routes (walk → step-free station → walk).
- k-anonymity on the map: show an area's demand only when enough parents are in it.
- Real walking traces (GPS) and map matching, to learn where strollers actually go.
- Lift outages from PRIM, to drop stations whose lift is down today.

## Layout

```
src/stroller_buddy/ingest/   raw snapshots: fetchers, validators, manifests
src/stroller_buddy/load/     raw → PostgreSQL loaders (COPY, osm2pgsql flex, GTFS)
src/stroller_buddy/          transform (dbt + release), synthetic, routing, api, db
src/stroller_buddy/web/      the map page
dbt/                         staging → intermediate → marts, tests, macros
dags/                        Airflow DAGs
docker/                      database init SQL, Airflow image
notebooks/  docs/            profiling notebooks, findings, demo script
tests/                       unit, integration (database), dags
```
