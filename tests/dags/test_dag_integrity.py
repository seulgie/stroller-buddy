"""DAG integrity: the DAGs load, match the design, and call commands that exist.

Needs Airflow, so it is skipped in the conda dev env and runs in the Airflow image
(and in CI, milestone 2 commit 8): pytest tests/dags
"""

import re
import sys
from pathlib import Path

import pytest

pytest.importorskip("airflow")

REPO = Path(__file__).resolve().parents[2]
DAGS = REPO / "dags"
sys.path.insert(0, str(REPO / "src"))  # the Airflow env does not install the package

EXPECTED = {
    "sb_gtfs": ("0 8,13,17 * * *", ["gtfs"]),
    "sb_weather": ("5 * * * *", ["weather_paris"]),
    "sb_osm_weekly": ("0 3 * * 1", ["osm_idf"]),
    "sb_reference_monthly": (
        "0 4 1 * *",
        [
            "paris_green_spaces",
            "paris_cool_islands",
            "paris_toilets",
            "paris_arrondissements",
            "insee_iris_pop",
        ],
    ),
}


@pytest.fixture(scope="module")
def dagbag():
    try:
        from airflow.dag_processing.dagbag import DagBag
    except ImportError:  # Airflow < 3.2
        from airflow.models.dagbag import DagBag
    return DagBag(dag_folder=str(DAGS))


def test_no_import_errors(dagbag):
    assert dagbag.import_errors == {}


def test_exactly_the_designed_dags(dagbag):
    assert set(dagbag.dags) == set(EXPECTED) | {"sb_transform"}


@pytest.mark.parametrize("dag_id", sorted(EXPECTED))
def test_schedule_and_run_policy(dagbag, dag_id):
    dag = dagbag.dags[dag_id]
    assert dag.schedule == EXPECTED[dag_id][0]
    assert str(dag.timetable.timezone) in ("Europe/Paris", "Timezone('Europe/Paris')")
    assert dag.catchup is False
    assert dag.max_active_runs == 1
    assert dag.dagrun_timeout is not None


@pytest.mark.parametrize("dag_id", sorted(EXPECTED))
def test_every_source_is_fetched_then_loaded(dagbag, dag_id):
    dag = dagbag.dags[dag_id]
    for source in EXPECTED[dag_id][1]:
        fetch = dag.get_task(f"fetch_{source}")
        load = dag.get_task(f"load_{source}")
        assert [t.task_id for t in fetch.downstream_list] == [load.task_id]
        assert load.downstream_list == []


@pytest.mark.parametrize("dag_id", [*sorted(EXPECTED), "sb_transform"])
def test_only_network_steps_retry(dagbag, dag_id):
    for task in dagbag.dags[dag_id].tasks:
        expected = 3 if task.task_id.startswith("fetch_") else 0
        assert task.retries == expected, task.task_id
        assert task.execution_timeout is not None, task.task_id
        assert task.do_xcom_push is False, task.task_id


def _modules(dagbag):
    for dag in dagbag.dags.values():
        for task in dag.tasks:
            match = re.search(r"-m (stroller_buddy\.[\w.]+)(.*)$", task.bash_command)
            assert match, task.bash_command
            yield task, match.group(1), match.group(2).split()


def test_commands_point_to_real_modules(dagbag):
    for task, module, _ in _modules(dagbag):
        path = REPO / "src" / Path(*module.split(".")).with_suffix(".py")
        assert path.exists(), f"{task.task_id}: {module} has no file {path}"


def test_fetch_sources_exist(dagbag):
    from stroller_buddy.ingest.fetch_raw import SOURCES

    for task, module, args in _modules(dagbag):
        if module.endswith("fetch_raw"):
            assert args and all(a in SOURCES for a in args), task.task_id
            assert all(SOURCES[a].enabled for a in args), f"{task.task_id}: disabled source"


def test_dag_files_do_not_import_the_pipeline():
    # The scheduler parses DAG files constantly: they must stay light and must not need
    # the pipeline's dependencies (geopandas, osm2pgsql...), which live in /opt/sb-env.
    for path in DAGS.glob("*.py"):
        assert "import stroller_buddy" not in path.read_text(), path.name
        assert "from stroller_buddy" not in path.read_text(), path.name


def test_pipeline_python_ignores_the_user_site(dagbag):
    # Without -s, /opt/sb-env/bin/python imports Airflow's packages from ~/.local first
    for dag in dagbag.dags.values():
        for task in dag.tasks:
            assert re.search(r"python -s -m stroller_buddy", task.bash_command), task.bash_command


def test_every_load_publishes_its_raw_asset(dagbag):
    for dag_id, (_, sources) in EXPECTED.items():
        dag = dagbag.dags[dag_id]
        for source in sources:
            outlets = dag.get_task(f"load_{source}").outlets
            assert [a.name for a in outlets] == [f"raw.{source}"], dag_id


def _asset_names(condition) -> set[str]:
    """Names of every Asset in an AssetAny / AssetAll tree."""
    if hasattr(condition, "objects"):
        return set().union(*(_asset_names(o) for o in condition.objects))
    return {condition.name}


def test_transform_runs_when_any_raw_source_changes(dagbag):
    from airflow.sdk import AssetAny

    dag = dagbag.dags["sb_transform"]
    assert isinstance(dag.schedule, AssetAny)  # any one change, not all of them
    all_sources = {s for _, sources in EXPECTED.values() for s in sources}
    assert _asset_names(dag.schedule) == {f"raw.{s}" for s in all_sources}
    assert dag.max_active_runs == 1
    assert [t.task_id for t in dag.tasks] == ["release"]
    assert "transform release" in dag.get_task("release").bash_command
