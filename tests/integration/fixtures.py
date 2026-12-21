"""Small raw tables with the same columns as the real exports."""

from __future__ import annotations

import geopandas as gpd
from shapely.geometry import Point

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


def load(conn, table: str, frame) -> None:
    replace_table(
        conn, "raw", table, frame, source=f"fixture_{table}", snapshot="fixture", sha256=table
    )
