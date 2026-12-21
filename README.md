[![ci](https://github.com/seulgie/stroller-buddy/actions/workflows/ci.yml/badge.svg)](https://github.com/seulgie/stroller-buddy/actions/workflows/ci.yml)
[![platform](https://github.com/seulgie/stroller-buddy/actions/workflows/platform.yml/badge.svg)](https://github.com/seulgie/stroller-buddy/actions/workflows/platform.yml)

# Stroller Buddy

Step-free mobility data platform for Paris, built from real open data
(IDFM, Ville de Paris, OpenStreetMap, INSEE) and synthetic people data.

> Prototype and data-design showcase, not a product. No real personal data.

## Why

Pushing a stroller in Paris means stairs, raised kerbs and metro lifts that may
or may not work today. This project turns open data into answers to three
questions:

1. **Where can I go?** A map of cafés, parks, toilets and stations, each with a
   `stroller_score` (0-100) and the reasons behind it
2. **How do I get there without stairs?** A stair-free route on the OSM
   pedestrian network, compared with the shortest path
3. **Who could walk with me?** Matching walk intents by time, distance, baby age
   and language (synthetic parents only)

## Stack (planned)

Python · PostGIS · pgRouting · H3 · dbt · Airflow · Docker Compose · GitHub Actions

## Quick start (Windows, PowerShell)

```powershell
.\scripts\setup_env.ps1        # create or update the conda env, run tests
conda activate stroller-buddy
.\scripts\fetch_sample.ps1     # download raw snapshots into data/raw/
```

## Status

- [O] Milestone 1: data profiling on a sample area (Paris 19e)
- [O] Milestone 2: raw ingestion + Airflow DAG
- [ ] Milestone 3: dbt staging/marts and `stroller_score`
- [ ] Milestone 4: pedestrian graph and stair-free routing
- [ ] Milestones 5-9: synthetic data, matching API, map, cloud deploy, write-up
