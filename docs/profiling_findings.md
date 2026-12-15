# Milestone 1 — profiling findings (sample: Paris 19e)

Snapshots: GTFS 2026-12-02, Paris open data and INSEE 2026-12-10, OSM (Overpass) 2026-12-15.
Details and numbers live in `notebooks/02-04`. This page keeps only what changes the design.

## Sources: status after profiling

| Source | Status | Main use |
| --- | --- | --- |
| IDFM GTFS | OK, 149 MB zip, `stop_times` 12.3 M rows | stations, platform accessibility by mode |
| OSM Île-de-France (Geofabrik PBF) | OK, 341 MB | walk graph, cafés, playgrounds, public lifts |
| Paris green spaces | OK | parks (main source) |
| Paris toilets (sanisettes) | OK, has `acces_pmr`, `relais_bebe` | toilets and changing tables (main source) |
| Paris cool islands | OK | heatwave recommendations |
| INSEE IRIS population 2023 | OK, Parquet | synthetic parent sampling weights |
| IDFM lift status | **Dropped for the MVP** | public export is header-only; data moved behind a PRIM token |

Lift feed header (kept for later): `ZdcId; ZdCXEpsg2154; ZdCYEpsg2154; liftId; liftReason;
liftStatus; LiftPrivateId; liftSituation; liftDirection; liftStateUpdate; ZdcName; ZdcCentroid`.
Coordinates are EPSG:2154 and lifts are grouped by station zone (`ZdcId`).

## Key findings

**Transit (02)**
- `wheelchair_boarding` is meaningful on platforms only: always 0 on the 71 stations and 73 entrances.
- Every metro platform in the 19e is "not accessible" (53/53). Tram 20/20 yes, RER E (Rosa Parks) yes,
  bus 168 yes / 4 no / 39 unknown.
- `pathways.txt` in the 19e holds walkways only: no lifts, stairs or escalators.
- `stop_times.txt` is 1 GB: stream it and filter early.

**Places (03)**
- Cafés: 98, almost all points. `wheelchair` is known for 35% (14 yes, 9 limited, 11 no).
  `entrance`, `door`, `step_count` are never set on cafés, and nearby entrance nodes carry no
  wheelchair info either.
- Toilets: OSM is well tagged, but Paris sanisettes have the exact fields we need.
- Parks: Paris green spaces are richer than OSM (category, area, fencing, open status).

**Walk network (04)**
- Sidewalks are separate ways (`footway` = 82% of 251 km). Streets tagged `sidewalk*=separate`
  must be dropped, as OSMnx does, or walks are counted twice.
- Steps: 515 edges, 3.7 km; direction known for 88%, `step_count` for 62%.
- 18 `highway=elevator` edges: lift locations without PRIM, status unknown.
- `surface` is 68–100% filled; `incline` (outside steps), `width`, `wheelchair` are too sparse.
- Kerbs are node tags (1,985 nodes, mostly lowered); only 25% of crossing nodes carry `kerb=*`.
- Largest component: 96.7% of nodes, 92.9% without steps (part of it is boundary clipping).

## Design changes from the one-page design

| Area | Before | After profiling |
| --- | --- | --- |
| Lift status | 3 loads/day, history table | Dropped. Incremental-load practice moves to GTFS snapshots (skip unchanged by sha256/ETag) and hourly weather |
| `marts.station_access` | GTFS station + lift counts | Accessibility per station **and mode**, derived from platforms; `lifts_*` columns removed |
| Metro in routing | Only stations with working lifts | Not step-free in the 19e; stair-free routes use tram, bus, RER E |
| `marts.places.step_free_entry` | From `wheelchair` / `entrance` tags | From `wheelchair` only; NULL = unknown for ~65% of cafés |
| `stroller_score` | 0–100 + reasons | Unknown is neutral, not negative; add `score_confidence` (share of known features) |
| Toilets / parks | OSM | Paris open data as main source, OSM fills gaps (dedup by distance) |
| `marts.walk_edges.kerb` | Way attribute | Node tag moved onto touching edges by a rule |
| `stroller_cost` | Steps, kerb, incline, surface | Steps (scaled by `step_count`), surface, kerbs; incline needs a DEM (later) |
| Graph extent | 19e | Buffer wider than the sample area, then test island rate |