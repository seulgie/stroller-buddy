"""Tests for the profiling helpers.

tag_fill_rate signature:
    def tag_fill_rate(
        df: pd.DataFrame, tags: Sequence[str], by: str | None = None
    ) -> pd.DataFrame

Contract:
- One row per tag (per group when `by` is given), in the order of `tags`.
- Columns: [by] + ["tag", "n_rows", "n_filled", "fill_rate"].
- "Filled" = not null AND not an empty / whitespace-only string.
- A tag that is not a column at all counts as 0 filled (no KeyError):
  OSMnx simply drops columns nobody filled.
- fill_rate = n_filled / n_rows, NaN when n_rows == 0.
- Groups are sorted by their value.
"""

import math

import numpy as np
import pandas as pd
import pytest

from stroller_buddy.profiling import tag_fill_rate


@pytest.fixture
def cafes():
    return pd.DataFrame(
        {
            "wheelchair": ["yes", None, "no", "", "limited"],
            "entrance": [None, None, "main", None, None],
            "kind": ["node", "node", "way", "way", "node"],
        }
    )


def test_basic_rates(cafes):
    out = tag_fill_rate(cafes, ["wheelchair", "entrance"])

    assert list(out.columns) == ["tag", "n_rows", "n_filled", "fill_rate"]
    assert list(out["tag"]) == ["wheelchair", "entrance"]
    assert list(out["n_rows"]) == [5, 5]
    assert list(out["n_filled"]) == [3, 1]  # "" is not filled
    assert out["fill_rate"].tolist() == pytest.approx([0.6, 0.2])


def test_whitespace_and_nan_are_missing():
    df = pd.DataFrame({"surface": ["  ", np.nan, "asphalt", pd.NA]})
    out = tag_fill_rate(df, ["surface"])
    assert out.loc[0, "n_filled"] == 1


def test_absent_column_counts_as_zero(cafes):
    out = tag_fill_rate(cafes, ["changing_table"])
    assert out.loc[0, "n_rows"] == 5
    assert out.loc[0, "n_filled"] == 0
    assert out.loc[0, "fill_rate"] == 0.0


def test_non_string_values_count_as_filled():
    df = pd.DataFrame({"step_count": [0, 3, None]})
    out = tag_fill_rate(df, ["step_count"])
    assert out.loc[0, "n_filled"] == 2  # 0 steps is a real answer, not missing


def test_group_by(cafes):
    out = tag_fill_rate(cafes, ["wheelchair"], by="kind")

    assert list(out.columns) == ["kind", "tag", "n_rows", "n_filled", "fill_rate"]
    assert list(out["kind"]) == ["node", "way"]
    assert list(out["n_rows"]) == [3, 2]
    assert list(out["n_filled"]) == [2, 1]


def test_empty_frame():
    out = tag_fill_rate(pd.DataFrame({"wheelchair": []}), ["wheelchair"])
    assert out.loc[0, "n_rows"] == 0
    assert math.isnan(out.loc[0, "fill_rate"])


def test_input_is_not_modified(cafes):
    before = cafes.copy()
    tag_fill_rate(cafes, ["wheelchair", "missing_tag"], by="kind")
    pd.testing.assert_frame_equal(cafes, before)


# --- notebook plumbing ---------------------------------------------------------


def test_repo_root_found_from_a_subfolder(tmp_path):
    from stroller_buddy.profiling import repo_root

    (tmp_path / "pyproject.toml").write_text("")
    sub = tmp_path / "notebooks" / "deep"
    sub.mkdir(parents=True)
    assert repo_root(sub) == tmp_path


def test_raw_file_explains_how_to_fetch(tmp_path):
    from stroller_buddy.profiling import raw_file

    with pytest.raises(FileNotFoundError, match="fetch_raw gtfs"):
        raw_file("gtfs", root=tmp_path)


def test_read_gtfs_table_keeps_ids_as_text(tmp_path):
    import zipfile

    from stroller_buddy.profiling import read_gtfs_table

    path = tmp_path / "feed.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("stops.txt", "stop_id,wheelchair_boarding\n0123,\nIDFM:1,1\n")
    stops = read_gtfs_table(path, "stops.txt")
    assert stops["stop_id"].tolist() == ["0123", "IDFM:1"]
    assert stops["wheelchair_boarding"].tolist() == ["", "1"]  # empty stays empty, not NaN


def test_configure_osmnx_keeps_accessibility_tags(tmp_path):
    pytest.importorskip("osmnx")
    from stroller_buddy.profiling import configure_osmnx

    ox = configure_osmnx(root=tmp_path)
    ox = configure_osmnx(root=tmp_path)  # idempotent: no duplicate tags

    assert ox.settings.cache_folder.startswith(str(tmp_path))
    for tag in ["incline", "surface", "sidewalk", "wheelchair"]:
        assert ox.settings.useful_tags_way.count(tag) == 1
    for tag in ["kerb", "barrier", "crossing"]:
        assert ox.settings.useful_tags_node.count(tag) == 1
