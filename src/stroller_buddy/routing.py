"""Shortest walk vs stroller walk between two points, on marts.walk_edges (pgRouting).

    python -m stroller_buddy.routing --demo
    python -m stroller_buddy.routing 2.3590,48.8768 2.3810,48.8790

Both routes run on the same graph with a different cost: length_m (shortest) and
stroller_cost (steps x25, rough surfaces, raised kerbs). The comparison is the product:
"walk N m more, avoid M steps".

Speed: pgr_dijkstra loads the edges it is given into memory on every call. Giving it
only the edges in a box around the two points (plus a margin for detours) turns a
350k-edge load into a few thousand. If no route is found in the box (a detour wider
than the margin), the whole graph is used.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass

from stroller_buddy import db

# Gare de l'Est -> Parc des Buttes-Chaumont (rue Botzaris entrance): the design-doc demo
DEMO = ((2.3590, 48.8768), (2.3810, 48.8790))
MARGIN_M = 1500
COSTS = {"shortest": "length_m", "stroller": "stroller_cost"}


class NoRoute(Exception):
    """The two points are in parts of the graph that do not connect."""


@dataclass(frozen=True)
class Route:
    cost: str
    length_m: float
    steps_edges: int
    steps_count: int  # sum of step_count where OSM has it
    raised_kerbs: int
    geojson: dict


@dataclass(frozen=True)
class Comparison:
    shortest: Route
    stroller: Route

    @property
    def extra_m(self) -> float:
        return self.stroller.length_m - self.shortest.length_m

    @property
    def steps_avoided(self) -> int:
        return self.shortest.steps_edges - self.stroller.steps_edges

    def summary(self) -> dict:
        return {
            "shortest_m": round(self.shortest.length_m),
            "stroller_m": round(self.stroller.length_m),
            "extra_m": round(self.extra_m),
            "steps_avoided": self.steps_avoided,
            "steps_on_stroller_route": self.stroller.steps_edges,
            "raised_kerbs_avoided": self.shortest.raised_kerbs - self.stroller.raised_kerbs,
        }


def snap(conn, lon: float, lat: float) -> tuple[int, float]:
    """Nearest graph vertex to a WGS84 point -> (vertex_id, distance in metres)."""
    row = conn.execute(
        """
        WITH p AS (SELECT ST_Transform(ST_SetSRID(ST_MakePoint(%s, %s), 4326), 2154) AS g)
        SELECT v.vertex_id, ST_Distance(v.geom, p.g)
        FROM marts.walk_vertices AS v, p
        ORDER BY v.geom <-> p.g
        LIMIT 1
        """,
        (lon, lat),
    ).fetchone()
    if row is None:
        raise NoRoute("the walk graph is empty")
    return row[0], row[1]


def _edges_sql(cost_column: str, box: tuple[float, float, float, float] | None) -> str:
    """The edges query pgr_dijkstra runs. Numbers only come from our own code (floats)."""
    where = ""
    if box is not None:
        xmin, ymin, xmax, ymax = (float(v) for v in box)
        where = f" WHERE geom && ST_MakeEnvelope({xmin}, {ymin}, {xmax}, {ymax}, 2154)"
    return (
        f"SELECT edge_id AS id, source, target, {cost_column} AS cost, "
        f"{cost_column} AS reverse_cost FROM marts.walk_edges{where}"
    )


def _box(conn, a: int, b: int, margin_m: float) -> tuple[float, float, float, float]:
    return conn.execute(
        """
        SELECT ST_XMin(e), ST_YMin(e), ST_XMax(e), ST_YMax(e)
        FROM (SELECT ST_Expand(ST_Extent(geom), %s) AS e
              FROM marts.walk_vertices WHERE vertex_id IN (%s, %s)) AS x
        """,
        (margin_m, a, b),
    ).fetchone()


def route(conn, source: int, target: int, cost: str, margin_m: float = MARGIN_M) -> Route:
    column = COSTS[cost]
    if source == target:
        empty = {"type": "LineString", "coordinates": []}
        return Route(cost, 0.0, 0, 0, 0, empty)

    for box in (_box(conn, source, target, margin_m), None):  # box first, whole graph second
        row = conn.execute(
            """
            WITH path AS (
                SELECT * FROM pgr_dijkstra(%s, %s::bigint, %s::bigint, directed => false)
            )
            SELECT count(*),
                   coalesce(sum(e.length_m), 0),
                   count(*) FILTER (WHERE e.has_steps),
                   coalesce(sum(e.step_count) FILTER (WHERE e.has_steps), 0),
                   count(*) FILTER (WHERE e.kerb = 'raised'),
                   ST_AsGeoJSON(ST_Transform(ST_LineMerge(ST_Collect(e.geom ORDER BY p.seq)), 4326))
            FROM path AS p
            JOIN marts.walk_edges AS e ON e.edge_id = p.edge
            """,
            (_edges_sql(column, box), source, target),
        ).fetchone()
        if row[0] > 0:
            return Route(cost, row[1], row[2], int(row[3]), row[4], json.loads(row[5]))
    raise NoRoute(f"no path between vertices {source} and {target}")


def compare(conn, start: tuple[float, float], end: tuple[float, float]) -> Comparison:
    source, _ = snap(conn, *start)
    target, _ = snap(conn, *end)
    return Comparison(
        shortest=route(conn, source, target, "shortest"),
        stroller=route(conn, source, target, "stroller"),
    )


def _point(text: str) -> tuple[float, float]:
    lon, lat = (float(v) for v in text.split(","))
    return lon, lat


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("start", nargs="?", type=_point, help="lon,lat")
    parser.add_argument("end", nargs="?", type=_point, help="lon,lat")
    parser.add_argument("--demo", action="store_true", help="Gare de l'Est -> Buttes-Chaumont")
    parser.add_argument("--geojson", action="store_true", help="print both routes as GeoJSON")
    args = parser.parse_args(argv)

    start, end = DEMO if args.demo else (args.start, args.end)
    if start is None or end is None:
        parser.error("give two points (lon,lat lon,lat) or --demo")

    with db.connect() as conn:
        try:
            result = compare(conn, start, end)
        except NoRoute as exc:
            print(f"[FAIL] {exc}", file=sys.stderr)
            return 1

    print(json.dumps(result.summary(), indent=2))
    if args.geojson:
        features = [
            {
                "type": "Feature",
                "properties": {k: v for k, v in asdict(r).items() if k != "geojson"},
                "geometry": r.geojson,
            }
            for r in (result.shortest, result.stroller)
        ]
        print(json.dumps({"type": "FeatureCollection", "features": features}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
