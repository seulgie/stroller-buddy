"""Ingestion DAGs: one per refresh rhythm, each a chain of fetch -> load.

The DAGs only decide order, schedule, retries and timeouts. The work is done by the
same `python -m ...` commands you run by hand, in the pipeline environment
(/opt/sb-env), so a DAG run and a manual run behave the same way.

Data moves through files and the database, never through XCom.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import timedelta

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

# -s: ignore Airflow's user site (~/.local), see docker/airflow/Dockerfile
SB_PYTHON = os.environ.get("SB_PYTHON", "/opt/sb-env/bin/python -s")
SB_REPO = os.environ.get("SB_REPO", "/opt/stroller-buddy")
TZ = pendulum.timezone("Europe/Paris")
START = pendulum.datetime(2026, 12, 1, tz=TZ)

# Network steps may fail for reasons that go away (timeouts, 503): retry them.
# Loads are deterministic: a retry would fail for the same reason, so fail fast.
FETCH_RETRY = {"retries": 3, "retry_delay": timedelta(minutes=5), "retry_exponential_backoff": True}
NO_RETRY = {"retries": 0}


@dataclass(frozen=True)
class Feed:
    dag_id: str
    schedule: str
    fetch: tuple[str, ...]  # fetch_raw source names
    load: tuple[str, ...]  # load commands, e.g. "load.gtfs" or "load.raw paris_toilets"
    fetch_timeout: timedelta
    load_timeout: timedelta
    doc: str
    tags: tuple[str, ...] = field(default_factory=tuple)


FEEDS = (
    Feed(
        dag_id="sb_gtfs",
        schedule="0 8,13,17 * * *",  # IDFM refreshes the feed 3x/day
        fetch=("gtfs",),
        load=("load.gtfs",),
        fetch_timeout=timedelta(minutes=20),
        load_timeout=timedelta(minutes=20),
        doc="IDFM GTFS. Unchanged feeds are skipped (304, then sha256), so most runs are seconds.",
        tags=("transit",),
    ),
    Feed(
        dag_id="sb_weather",
        schedule="5 * * * *",  # hourly, a few minutes after the model run is published
        fetch=("weather_paris",),
        load=("load.weather",),
        fetch_timeout=timedelta(minutes=5),
        load_timeout=timedelta(minutes=5),
        doc="Open-Meteo hourly forecast, appended. The loader catches up missed snapshots.",
        tags=("weather",),
    ),
    Feed(
        dag_id="sb_osm_weekly",
        schedule="0 3 * * 1",  # Monday 03:00, quiet hour for Geofabrik and the laptop
        fetch=("osm_idf",),
        load=("load.osm",),
        fetch_timeout=timedelta(minutes=30),
        load_timeout=timedelta(minutes=60),
        doc="Geofabrik Ile-de-France extract -> osm2pgsql -> raw.osm_*.",
        tags=("osm",),
    ),
    Feed(
        dag_id="sb_reference_monthly",
        schedule="0 4 1 * *",  # these sources change a few times a year
        fetch=("paris_green_spaces", "paris_cool_islands", "paris_toilets", "insee_iris_pop"),
        load=(
            "load.raw paris_green_spaces",
            "load.raw paris_cool_islands",
            "load.raw paris_toilets",
            "load.raw insee_iris_pop",
        ),
        fetch_timeout=timedelta(minutes=15),
        load_timeout=timedelta(minutes=30),
        doc="Paris open data and INSEE. Each source is fetched then loaded on its own branch.",
        tags=("reference",),
    ),
)


def command(module_and_args: str) -> str:
    return f"{SB_PYTHON} -m stroller_buddy.{module_and_args}"


def build(feed: Feed) -> DAG:
    with DAG(
        dag_id=feed.dag_id,
        schedule=feed.schedule,
        start_date=START,
        catchup=False,  # missed runs are not replayed: the next fetch gets the latest data
        max_active_runs=1,  # two runs must never write the same snapshot or table
        dagrun_timeout=feed.fetch_timeout + feed.load_timeout + timedelta(minutes=10),
        doc_md=feed.doc,
        tags=("stroller_buddy", "ingest", *feed.tags),
    ) as dag:
        for source, load in zip(feed.fetch, feed.load, strict=True):
            fetch_task = BashOperator(
                task_id=f"fetch_{source}",
                bash_command=command(f"ingest.fetch_raw {source}"),
                cwd=SB_REPO,
                execution_timeout=feed.fetch_timeout,
                do_xcom_push=False,
                **FETCH_RETRY,
            )
            load_task = BashOperator(
                task_id=f"load_{source}",
                bash_command=command(load),
                cwd=SB_REPO,
                execution_timeout=feed.load_timeout,
                do_xcom_push=False,
                **NO_RETRY,
            )
            fetch_task >> load_task
    return dag


for _feed in FEEDS:
    globals()[_feed.dag_id] = build(_feed)
