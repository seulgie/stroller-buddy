-- Runs once, when the data volume is empty (docker compose down -v to start over).
-- Also run by `python -m stroller_buddy.db init`, so it must be safe to re-run.

CREATE EXTENSION IF NOT EXISTS postgis;
CREATE EXTENSION IF NOT EXISTS pgrouting;

-- Layers: raw = files as loaded, staging = cleaned and typed (dbt),
-- marts = what the API reads (dbt). Same idea as bronze / silver / gold in Hive.
CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS staging;
CREATE SCHEMA IF NOT EXISTS marts;

COMMENT ON SCHEMA raw IS 'Source files loaded as-is, one table per source file, plus load metadata';
COMMENT ON SCHEMA staging IS 'Cleaned, typed, deduplicated views of raw (built by dbt)';
COMMENT ON SCHEMA marts IS 'Tables read by the API and the map (built by dbt)';
