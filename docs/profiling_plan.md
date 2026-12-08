# Milestone 1 — profiling plan (sample: Paris 19e)

Goal: before writing any ingestion or dbt model, measure what each source really
contains. Every question below feeds one design decision. Findings go into
`docs/profiling_findings.md` (one short section per notebook) and back into the
design doc.

Sample area: Paris 19e arrondissement (INSEE 75119). Use the OSM boundary
(`ox.geocode_to_gdf("19e Arrondissement, Paris, France")`) as the clip polygon
for every source, so all notebooks look at the same area.

Raw data: `data/raw/<source>/fetched_at=.../` from `scripts/fetch_sample.ps1`.
Read the newest one with `raw_store.latest_snapshot(root, source)`, never a
hard-coded path.

## 01_lifts.ipynb — IDFM lift status

| Question | Decision it drives |
| --- | --- |
| Columns, types, row count. Does the JSON carry fields the CSV lacks? | Which resource the pipeline ingests |
| What CRS are the coordinates in? (design doc assumes EPSG:2154, check) | Whether staging needs a reprojection step |
| Which station identifier is there (zone de correspondance id? name?) | Join key to GTFS: direct id join vs name + distance match |
| Status values and their counts; what does "not working" look like? | `is_working` mapping, unknown handling |
| Is there a "last state change" timestamp, and how old is it? | Incremental load key, staleness rule |
| Lifts per station in the 19e | Realistic `lifts_total` range for tests |

## 02_gtfs_stations.ipynb — IDFM GTFS

| Question | Decision it drives |
| --- | --- |
| Files in the zip; is `pathways.txt` there and non-empty? | Pathways could describe step-free routes inside stations, richer than lifts alone |
| `stops.txt` `location_type` counts (0 stop, 1 station, 2 entrance...) in the 19e | Which level is `station_access.stop_id` |
| `wheelchair_boarding` distribution (empty / 0 / 1 / 2) per location_type and per mode (metro, RER, tram, bus) | How much we can trust GTFS accessibility vs lift status |
| `stop_id` format of parent stations vs the lift station id from 01 | Same as above: the join key |
| Entrances (`StopPlaceEntrance`): how many per station, do they have their own `wheelchair_boarding`? | Whether routing targets the station point or a step-free entrance |

## 03_osm_places.ipynb — cafés and other places (OSM via OSMnx)

| Question | Decision it drives |
| --- | --- |
| Number of `amenity=cafe` (nodes vs building polygons) | Geometry handling: polygons need a representative point |
| Fill rate of `wheelchair`, `entrance`, `step_count`, `door`, `changing_table`, `toilets:wheelchair`, `opening_hours` | Which features `stroller_score` can rely on, and how big the NULL = unknown bucket is |
| Value distribution of `wheelchair` (yes / limited / no / other) | Score mapping |
| Note: `entrance=*` normally sits on a separate door node on the building outline, not on the café node. How many cafés have an entrance node within a few metres? | Whether "step-free entry" can use entrance nodes at all |
| Same fill rates for toilets, parks (`leisure=park`) | Same |

## 04_walk_network.ipynb — pedestrian network (OSMnx)

| Question | Decision it drives |
| --- | --- |
| Nodes, edges, total length in the 19e (`network_type="walk"`) | Graph size, pgRouting performance budget |
| `highway` value counts; how many `steps` edges and their total length | How often the stair-free cost actually matters |
| Streets with `sidewalk=separate` vs separately mapped `footway=sidewalk` | Model choice: street centerlines vs sidewalk graph (risk of double counting) |
| Fill rate of `incline`, `surface`, `width`, `wheelchair` on edges | Which cost penalties are realistic |
| Where is `kerb` stored? (nodes: `barrier=kerb`, crossing nodes) and how many crossings have it | `walk_edges.kerb` is a node attribute in OSM: we need a node -> edge rule |
| Connected components: share of nodes outside the largest one, with and without steps | Island rate test in milestone 4 |

Note: OSMnx keeps only the tags listed in `ox.settings.useful_tags_way` /
`useful_tags_node`. Add `surface`, `incline`, `width`, `wheelchair`, `sidewalk`,
`footway`, `kerb`, `barrier`, `crossing` before building the graph, or the fill
rates will be zero for the wrong reason.

## Shared helper

`src/stroller_buddy/profiling.py::tag_fill_rate` computes fill rates for 03 and 04
the same way. Tests in `tests/unit/test_profiling.py`.
