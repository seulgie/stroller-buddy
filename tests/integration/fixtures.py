"""Small raw tables with the same columns as the real exports."""

from __future__ import annotations

import geopandas as gpd
from shapely.geometry import LineString, Point, Polygon

from stroller_buddy.load.pg_copy import replace_table


def paris_toilets() -> gpd.GeoDataFrame:
    rows = [
        # type, statut, adresse, arrondissement, horaire, acces_pmr, relais_bebe, lon, lat
        (
            "SANISETTE",
            "Ouvert",
            "PARC DES BUTTES CHAUMONT",
            75019,
            "6 h - 22 h",
            "Oui",
            "Oui",
            2.382,
            48.880,
        ),
        (
            "SANISETTE",
            "Ouvert",
            "PARC DES BUTTES CHAUMONT",
            75019,
            "6 h - 22 h",
            "Oui",
            "Oui",
            2.382,
            48.880,
        ),  # listed twice
        (
            "TOILETTES",
            "Ouvert",
            "PLACE DE LA BATAILLE DE STALINGRAD",
            75019,
            "24 h / 24",
            "Non",
            "Non",
            2.369,
            48.884,
        ),
        ("URINOIR", "Fermé", "RUE DE CRIMEE", 75019, None, " oui ", None, 2.377, 48.890),
        (
            "SANISETTE",
            "Ouvert",
            "AVENUE JEAN JAURES",
            75019,
            "24 h / 24",
            "Inconnu",
            "",
            2.373,
            48.882,
        ),
    ]
    return gpd.GeoDataFrame(
        {
            "type": [r[0] for r in rows],
            "statut": [r[1] for r in rows],
            "adresse": [r[2] for r in rows],
            "arrondissement": [r[3] for r in rows],
            "horaire": [r[4] for r in rows],
            "acces_pmr": [r[5] for r in rows],
            "relais_bebe": [r[6] for r in rows],
            "url_fiche_equipement": ["https://example.test"] * len(rows),
            "geo_point_2d": [{"lon": r[7], "lat": r[8]} for r in rows],
        },
        geometry=[Point(r[7], r[8]) for r in rows],
        crs=4326,
    )


def paris_green_spaces() -> gpd.GeoDataFrame:
    def square(lon, lat, d=0.002):
        return Polygon([(lon, lat), (lon + d, lat), (lon + d, lat + d), (lon, lat + d)])

    bowtie = Polygon([(2.38, 48.87), (2.385, 48.875), (2.385, 48.87), (2.38, 48.875)])
    return gpd.GeoDataFrame(
        {
            "nsq_espace_vert": [101.0, 102.0, 103.0, 104.0],
            "nom_ev": ["PARC DES BUTTES-CHAUMONT", "SQUARE DU PRE", "JARDIN INVALIDE", " "],
            "type_ev": ["Promenades ouvertes", "Promenades ouvertes", "Murs végétalisés", "Talus"],
            "categorie": ["Parc", "Square", "Jardin", "Talus"],
            "adresse_codepostal": [75019, 75019, 75019, 75019],
            "surface_totale_reelle": [247000.0, 5200.0, 800.0, 30.0],
            "presence_cloture": ["Oui", "Non", "Oui", None],
            "ouvert_ferme": ["Oui", "Oui", "Non", None],
        },
        # 104 is a line: no area, dropped by staging; 103 is a self-crossing polygon
        geometry=[
            square(2.381, 48.879),
            square(2.39, 48.885),
            bowtie,
            LineString([(2.38, 48.88), (2.381, 48.88)]),
        ],
        crs=4326,
    )


def paris_cool_islands(conflict: bool = False) -> gpd.GeoDataFrame:
    """IF-001 comes as two polygons (same name and attributes): it must be merged.
    IF-003 is reused by two unrelated places (different names): they stay apart.

    With conflict=True, IF-001 gets a third part, same name but another heatwave rule:
    the build must fail.
    """
    days = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]
    rows = [
        ("IF-001", 101.0, "Parc des Buttes-Chaumont", "Parcs", "Oui", 0.6, (2.381, 48.879, 0.003)),
        ("IF-001", 101.0, "Parc des Buttes-Chaumont", "Parcs", "Oui", 0.2, (2.386, 48.879, 0.001)),
        ("IF-002", None, "Cour d'école oasis", "Cours Oasis", None, 0.1, (2.39, 48.885, 0.001)),
    ]
    rows += [
        (
            "IF-003",
            None,
            "Jardinières du boulevard",
            "Décorations",
            "Non",
            0.0,
            (2.395, 48.886, 0.001),
        ),
        ("IF-003", None, "Cour de l'Académie", "Jardinets", "Non", 0.3, (2.397, 48.886, 0.001)),
    ]
    if conflict:
        rows.append(
            (
                "IF-001",
                101.0,
                "Parc des Buttes-Chaumont",
                "Parcs",
                "Non",
                0.5,
                (2.388, 48.879, 0.001),
            )
        )

    def square(lon, lat, d):
        return Polygon([(lon, lat), (lon + d, lat), (lon + d, lat + d), (lon, lat + d)])

    frame = {
        "identifiant": [r[0] for r in rows],
        "nsq_espace_vert": [r[1] for r in rows],
        "nom": [r[2] for r in rows],
        "type": [r[3] for r in rows],
        "categorie": ["Parc" if r[3] == "Parcs" else "Autre" for r in rows],
        "statut_ouverture": ["Ouvert"] * len(rows),
        "ouvert_24h": ["Non"] * len(rows),
        "canicule_ouverture": [r[4] for r in rows],
        "ouverture_estivale_nocturne": ["Oui" if r[0] == "IF-001" else "Non" for r in rows],
        "horaires_periode": ["Toute l'année" if r[0] == "IF-001" else None for r in rows],
        "proportion_vegetation_haute": [r[5] for r in rows],
    }
    for day in days:
        frame[f"horaires_{day}"] = [
            "07:00 - 21:30" if r[0] == "IF-001" else ("08:30 - 18:00" if day == "samedi" else None)
            for r in rows
        ]
    return gpd.GeoDataFrame(frame, geometry=[square(*r[6]) for r in rows], crs=4326)


def load(conn, table: str, frame) -> None:
    replace_table(
        conn, "raw", table, frame, source=f"fixture_{table}", snapshot="fixture", sha256=table
    )


def load_osm(conn, cfg, tmp_path) -> None:
    """Real osm2pgsql import of the tiny extract used by the loader tests."""
    from datetime import UTC, datetime

    from stroller_buddy.ingest import raw_store
    from stroller_buddy.load import osm
    from tests.unit.test_load_osm import BBOX, TINY_MIN_ROWS, make_pbf

    pbf = tmp_path / "tiny.osm.pbf"
    make_pbf(pbf)
    raw_store.write_snapshot(
        tmp_path,
        "osm_idf",
        "tiny.osm.pbf",
        [pbf.read_bytes()],
        url="u",
        fetched_at=datetime(2026, 12, 21, tzinfo=UTC),
    )
    osm.load_latest(conn, tmp_path, cfg, bbox=BBOX, min_rows=TINY_MIN_ROWS, force=True)


def load_gtfs(conn, files: dict | None = None) -> None:
    import tempfile
    from pathlib import Path

    from stroller_buddy.load import gtfs
    from tests.unit.test_load_gtfs import FEED, make_zip

    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "feed.zip"
        path.write_bytes(make_zip(files or FEED))
        gtfs.load_feed(conn, path, snapshot="fixture", sha256="fixture_gtfs")


def transit_feed() -> dict:
    """Two Paris stations and one outside Paris, for station_access.

    Jaures: metro platforms not accessible, tram platform accessible.
    Rosa Parks: RER accessible, bus one accessible + one unknown.
    Versailles: outside the area, must not appear.
    """
    stops = [
        # stop_id, name, lat, lon, location_type, parent, wheelchair_boarding
        ("IDFM:71940", "Jaurès", 48.882, 2.371, 1, "", 0),
        ("P_M1", "Jaurès", 48.8821, 2.3711, 0, "IDFM:71940", 2),
        ("P_M2", "Jaurès", 48.8822, 2.3712, 0, "IDFM:71940", 2),
        ("P_T1", "Jaurès", 48.8823, 2.3713, 0, "IDFM:71940", 1),
        ("E1", "Jaurès sortie 1", 48.8819, 2.3709, 2, "IDFM:71940", 0),
        ("IDFM:73798", "Rosa Parks", 48.896, 2.374, 1, "", 0),
        ("P_R", "Rosa Parks", 48.8961, 2.3741, 0, "IDFM:73798", 1),
        ("P_B1", "Rosa Parks", 48.8962, 2.3742, 0, "IDFM:73798", 1),
        ("P_B2", "Rosa Parks", 48.8963, 2.3743, 0, "IDFM:73798", ""),
        ("IDFM:99999", "Versailles", 48.80, 2.13, 1, "", 0),
        ("P_V", "Versailles", 48.8001, 2.1301, 0, "IDFM:99999", 1),
        # edge case: platform inside the area, station point just outside it
        ("IDFM:88888", "Bord", 48.9305, 2.40, 1, "", 0),
        ("P_E", "Bord", 48.9295, 2.40, 0, "IDFM:88888", 1),
    ]
    routes = [("M7B", "7B", 1), ("T3B", "T3b", 0), ("RERE", "E", 2), ("B60", "60", 3)]
    serving = {
        "P_M1": "M7B",
        "P_M2": "M7B",
        "P_T1": "T3B",
        "P_R": "RERE",
        "P_B1": "B60",
        "P_B2": "B60",
        "P_V": "RERE",
    }
    head = "stop_id,stop_name,stop_lat,stop_lon,location_type,parent_station,wheelchair_boarding\n"
    return {
        "stops.txt": head + "".join(",".join(map(str, row)) + "\n" for row in stops),
        "routes.txt": "route_id,route_short_name,route_type\n"
        + "".join(f"{r},{n},{t}\n" for r, n, t in routes),
        "trips.txt": "route_id,service_id,trip_id\n"
        + "".join(f"{r},s,T_{r}\n" for r, _, _ in routes),
        "stop_times.txt": "trip_id,arrival_time,departure_time,stop_id,stop_sequence\n"
        + "".join(
            f"T_{route},08:00:00,08:00:00,{stop},{i}\n"
            for i, (stop, route) in enumerate(serving.items())
        ),
    }


def load_weather(conn, tmp_path) -> None:
    """Two hourly fetches: the second one changes the forecast for the same hours."""
    import json
    from datetime import UTC, datetime, timedelta

    from stroller_buddy.ingest import raw_store
    from stroller_buddy.load import weather
    from tests.unit.test_load_weather import open_meteo

    t0 = datetime(2026, 12, 21, 8, tzinfo=UTC)
    for hours, temp in ((0, 5.0), (1, 9.0)):
        raw_store.write_snapshot(
            tmp_path,
            "weather_paris",
            "w.json",
            [json.dumps(open_meteo(temp=temp)).encode()],
            url="u",
            fetched_at=t0 + timedelta(hours=hours),
        )
    weather.load_new_snapshots(conn, tmp_path)


def insee_iris_pop():
    """Long-format rows like the real file: totals plus splits that must be filtered out."""
    import pandas as pd

    base = {
        "time_period": "2023-01-01",
        "freq": "A",
        "triris": "ZZZZZZ",
        "large_district": "ZZZZZZ",
        "typ_iris": "H",
        "lab_iris": "1",
        "sex": "_T",
        "immi": "_T",
        "nationality_type": "_T",
        "har": "_T",
        "rp_measure": "POP",
        "obs_status": "A",
    }
    rows = [
        # Paris 19e: two IRIS and the commune total
        {"geo": "751197501", "geo_object": "IRIS", "age": "Y_LT2", "obs_value": 40.5},
        {"geo": "751197502", "geo_object": "IRIS", "age": "Y_LT2", "obs_value": 59.5},
        {"geo": "75119", "geo_object": "COM", "age": "Y_LT2", "obs_value": 100.0},
        # must be ignored: other age, split by sex, other city
        {"geo": "751197501", "geo_object": "IRIS", "age": "Y2T5", "obs_value": 80.0},
        {"geo": "751197501", "geo_object": "IRIS", "age": "Y_LT2", "obs_value": 20.0, "sex": "F"},
        {"geo": "010010000", "geo_object": "IRIS", "age": "Y_LT2", "obs_value": 7.0},
    ]
    return pd.DataFrame([{**base, **row} for row in rows])


# --- places / stroller_score -------------------------------------------------------------
#
# Three cafés ~100-200 m from Jaurès (step-free by tram in transit_feed), so the station
# feature is 1.0 for all of them and each café differs in one thing:
#   A  wheelchair=yes, no steps nearby, no changing table nearby -> 85/85 known -> 100
#   B  wheelchair=no, steps 13 m away (1 way)                     -> (0 + 0.75*25 + 20)/85 -> 46
#   C  no wheelchair tag, Paris toilet with relais_bebe 20 m away -> (25 + 20 + 15)/60 -> 100
# plus an OSM toilet 1 m from the Paris toilet (same toilet: dropped) and one far away (kept).

PLACES_BBOX = (2.36, 48.87, 2.40, 48.89)


def places_pbf(path) -> None:
    import osmium
    from osmium.osm.mutable import Node, Way

    nodes = {
        101: (2.3720, 48.8825, {"amenity": "cafe", "name": "Café A", "wheelchair": "yes"}),
        102: (2.3730, 48.8830, {"amenity": "cafe", "name": "Café B", "wheelchair": "no"}),
        103: (2.3700, 48.8815, {"amenity": "cafe", "name": "Café C"}),
        104: (2.37021, 48.88161, {"amenity": "toilets"}),  # = the Paris toilet
        105: (2.3750, 48.8840, {"amenity": "toilets", "wheelchair": "yes"}),
        301: (2.3731, 48.8831, {}),
        302: (2.3733, 48.8831, {}),
    }
    with osmium.SimpleWriter(str(path)) as writer:
        for nid, (x, y, tags) in sorted(nodes.items()):
            writer.add_node(Node(id=nid, location=(x, y), tags=tags, version=1))
        writer.add_way(Way(id=201, nodes=[301, 302], tags={"highway": "steps"}, version=1))


def places_toilets() -> gpd.GeoDataFrame:
    return gpd.GeoDataFrame(
        {
            "type": ["SANISETTE"],
            "statut": ["Ouvert"],
            "adresse": ["AVENUE JEAN JAURES"],
            "arrondissement": [75019],
            "horaire": ["6 h - 22 h"],
            "acces_pmr": ["Oui"],
            "relais_bebe": ["Oui"],
            "url_fiche_equipement": ["https://example.test"],
            "geo_point_2d": [{"lon": 2.3702, "lat": 48.8816}],
        },
        geometry=[Point(2.3702, 48.8816)],
        crs=4326,
    )


def load_places_world(conn, cfg, tmp_path) -> None:
    """Everything marts.places reads: OSM, Paris toilets and parks, GTFS stations."""
    from datetime import UTC, datetime

    from stroller_buddy.ingest import raw_store
    from stroller_buddy.load import osm

    pbf = tmp_path / "places.osm.pbf"
    places_pbf(pbf)
    raw_store.write_snapshot(
        tmp_path,
        "osm_idf",
        "places.osm.pbf",
        [pbf.read_bytes()],
        url="u",
        fetched_at=datetime(2026, 12, 21, 12, tzinfo=UTC),
    )
    osm.load_latest(
        conn,
        tmp_path,
        cfg,
        bbox=PLACES_BBOX,
        force=True,
        min_rows={"osm_ways": 1, "osm_nodes": 0, "osm_places": 1},
    )
    load(conn, "paris_toilets", places_toilets())
    load(conn, "paris_green_spaces", paris_green_spaces())
    load_gtfs(conn, transit_feed())


# --- walk graph -------------------------------------------------------------------------
#
#   41 ──────────────┐            steps 1005: 14 -> 41 (~56 m, 20 steps)
#   │ steps          42           ramp  1006: 14 -> 42 -> 41 (~156 m)
#   11 ── 12 ── 13 ── 14          north sidewalk 1002 (footway=sidewalk)
#    ·     │crossing                street 1001 (sidewalk=separate): dropped
#   21 ── 22 ── 23                south sidewalk 1003
#   12 kerb=lowered, 22 kerb=raised; 13 -> 51 footway foot=no: dropped
# Expected edges: 11-12, 12-14, 21-22, 22-23, 12-22, 14-41 (steps), 14-41 (ramp).

WALK_BBOX = (2.37, 48.875, 2.39, 48.885)


def walk_pbf(path) -> None:
    import osmium
    from osmium.osm.mutable import Node, Way

    nodes = {
        1: (2.3800, 48.8800, {}),
        2: (2.3810, 48.8800, {}),
        3: (2.3820, 48.8800, {}),
        11: (2.3800, 48.8801, {}),
        12: (2.3810, 48.8801, {"barrier": "kerb", "kerb": "lowered"}),
        13: (2.3820, 48.8801, {}),
        14: (2.3830, 48.8801, {}),
        21: (2.3800, 48.8799, {}),
        22: (2.3810, 48.8799, {"barrier": "kerb", "kerb": "raised"}),
        23: (2.3820, 48.8799, {}),
        31: (2.3810, 48.88, {"highway": "crossing", "crossing": "marked"}),
        41: (2.3830, 48.8806, {}),
        42: (2.3840, 48.8803, {}),
        51: (2.3820, 48.8803, {}),
    }
    ways = {
        1001: ([1, 2, 3], {"highway": "residential", "sidewalk": "separate"}),
        1002: ([11, 12, 13, 14], {"highway": "footway", "footway": "sidewalk"}),
        1003: ([21, 22, 23], {"highway": "footway", "footway": "sidewalk"}),
        1004: ([12, 31, 22], {"highway": "footway", "footway": "crossing"}),
        1005: ([14, 41], {"highway": "steps", "step_count": "20"}),
        1006: ([14, 42, 41], {"highway": "footway", "surface": "asphalt"}),
        1007: ([13, 51], {"highway": "footway", "foot": "no"}),
    }
    with osmium.SimpleWriter(str(path)) as writer:
        for nid, (x, y, tags) in sorted(nodes.items()):
            writer.add_node(Node(id=nid, location=(x, y), tags=tags, version=1))
        for wid, (refs, tags) in sorted(ways.items()):
            writer.add_way(Way(id=wid, nodes=refs, tags=tags, version=1))


def load_walk_world(conn, cfg, tmp_path) -> None:
    from datetime import UTC, datetime

    from stroller_buddy.ingest import raw_store
    from stroller_buddy.load import osm

    pbf = tmp_path / "walk.osm.pbf"
    walk_pbf(pbf)
    raw_store.write_snapshot(
        tmp_path,
        "osm_idf",
        "walk.osm.pbf",
        [pbf.read_bytes()],
        url="u",
        fetched_at=datetime(2026, 12, 21, 13, tzinfo=UTC),
    )
    osm.load_latest(
        conn,
        tmp_path,
        cfg,
        bbox=WALK_BBOX,
        force=True,
        min_rows={"osm_ways": 1, "osm_nodes": 1, "osm_places": 0},
    )


# --- synthetic parents --------------------------------------------------------------------
#
# Two arrondissements as squares, 19e and 20e, with 100 and 300 babies: the 20e should get
# ~3/4 of the parents.

ARR_SQUARES = {"75119": (2.375, 48.875, 2.395, 48.890), "75120": (2.395, 48.855, 2.410, 48.875)}


def paris_arrondissements() -> gpd.GeoDataFrame:
    from shapely.geometry import box

    codes = sorted(ARR_SQUARES)
    return gpd.GeoDataFrame(
        {
            "c_ar": [int(c[-2:]) for c in codes],
            "c_arinsee": [float(c) for c in codes],  # the export stores numbers as floats
            "l_ar": [f"{c[-2:]}ème Ardt" for c in codes],
        },
        geometry=[box(*ARR_SQUARES[c]) for c in codes],
        crs=4326,
    )


def insee_two_arrondissements():
    """insee_iris_pop with a 20e (300 babies) next to the 19e (100)."""
    import pandas as pd

    frame = insee_iris_pop()
    extra = frame[frame["geo"].isin(["751197501", "75119"])].copy()
    extra["geo"] = extra["geo"].str.replace("75119", "75120")
    extra["obs_value"] = 300.0
    return pd.concat([frame, extra], ignore_index=True)


def load_synthetic_inputs(conn) -> None:
    load(conn, "paris_arrondissements", paris_arrondissements())
    load(conn, "insee_iris_pop", insee_two_arrondissements())


def synthetic_rows():
    """Two hand-written parents and three intents, shaped like stroller_buddy.synthetic output."""
    import pandas as pd

    parents = pd.DataFrame(
        {
            "parent_id": [1, 2],
            "commune_code": ["75119", "75119"],
            "home_h3": ["881fb46603fffff", "881fb4661dfffff"],  # two neighbouring 19e cells
            "cell_lon": [2.381901, 2.389547],
            "cell_lat": [48.876935, 48.882581],
            "baby_age_months": [9, 11],
            "languages": [["fr", "ko"], ["fr"]],
        }
    )
    intents = pd.DataFrame(
        {
            "intent_id": [1, 2, 3],
            "parent_id": [1, 2, 2],
            "day": pd.to_datetime(["2027-01-04", "2027-01-04", "2027-01-05"]).date,
            "slot": ["morning", "morning", "afternoon"],
            "start_hour": [10, 10, 15],
            "max_walk_m": [1000, 1500, 500],
            "wants": [["park"], ["park", "cafe"], ["playground"]],
        }
    )
    return parents, intents


def load_synthetic_world(conn) -> None:
    """Everything the synthetic models read, without running the generator."""
    parents, intents = synthetic_rows()
    load(conn, "paris_arrondissements", paris_arrondissements())
    load(conn, "synthetic_parents", parents)
    load(conn, "synthetic_walk_intents", intents)
