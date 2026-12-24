"""Read-only HTTP API over the marts (milestone 6). Three endpoints, GeoJSON out.

    uvicorn stroller_buddy.api:app --reload          # then http://localhost:8000/docs

    GET /places?bbox=2.37,48.87,2.39,48.89&category=cafe&min_score=60
    GET /route?start=2.3590,48.8768&end=2.3810,48.8790
    GET /matches?intent_id=12        (or ?day=2026-12-23&slot=morning for the best of a slot)

Design notes:
  - Every request opens its own short connection in autocommit mode. A connection left
    "idle in transaction" holds a lock on the tables it read, and `transform release`
    would then wait to swap the marts (it gives up after lock_timeout; see transform.py).
  - The API only reads marts.*, the published layer. It never sees raw, staging or homes:
    walk_matches holds distances, not locations.
  - Inputs are typed and range-checked by FastAPI; values reach SQL only as parameters.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, HTTPException, Query
from fastapi.responses import FileResponse

from stroller_buddy import db, routing

WEB = Path(__file__).parent / "web"
PARIS = (2.20, 48.80, 2.50, 48.93)  # same envelope as the dbt macro paris_envelope
MAX_PLACES = 2000
Category = Literal["cafe", "library", "park", "playground", "toilet"]

app = FastAPI(
    title="Stroller Buddy",
    description="Stroller-friendly places, routes that avoid steps, and walk partners in Paris.",
    version="1.0.0",
)


def get_conn() -> Iterator:
    with db.connect() as conn:
        conn.autocommit = True
        yield conn


Conn = Annotated[object, Depends(get_conn)]


def parse_point(text: str) -> tuple[float, float]:
    try:
        lon, lat = (float(v) for v in text.split(","))
    except ValueError:
        raise HTTPException(422, f"expected lon,lat, got {text!r}") from None
    if not (PARIS[0] <= lon <= PARIS[2] and PARIS[1] <= lat <= PARIS[3]):
        raise HTTPException(422, f"{text} is outside Paris")
    return lon, lat


def parse_bbox(text: str) -> tuple[float, float, float, float]:
    try:
        xmin, ymin, xmax, ymax = (float(v) for v in text.split(","))
    except ValueError:
        raise HTTPException(422, "bbox must be minlon,minlat,maxlon,maxlat") from None
    if xmin >= xmax or ymin >= ymax:
        raise HTTPException(422, "bbox min must be below max")
    return xmin, ymin, xmax, ymax


def feature_collection(rows, columns) -> dict:
    """Rows whose last column is GeoJSON text -> a FeatureCollection."""
    features = []
    for row in rows:
        *props, geometry = row
        features.append(
            {
                "type": "Feature",
                "geometry": json.loads(geometry) if geometry else None,
                "properties": dict(zip(columns, props, strict=True)),
            }
        )
    return {"type": "FeatureCollection", "features": features}


@app.get("/", include_in_schema=False)
def map_page() -> FileResponse:
    """The demo map (one HTML file, MapLibre). It only calls the endpoints below."""
    return FileResponse(WEB / "index.html")


@app.get("/health")
def health(conn: Conn) -> dict:
    """Liveness, when the marts were last released, and which days have walk matches."""
    built_at = conn.execute("SELECT max(built_at) FROM marts.places").fetchone()[0]
    days = conn.execute("SELECT DISTINCT day FROM marts.walk_matches ORDER BY 1").fetchall()
    return {"status": "ok", "marts_built_at": built_at, "match_days": [d[0] for d in days]}


@app.get("/places")
def places(
    conn: Conn,
    bbox: Annotated[str, Query(description="minlon,minlat,maxlon,maxlat")],
    category: Category | None = None,
    min_score: Annotated[int, Query(ge=0, le=100)] = 0,
) -> dict:
    """Places in a box, best rank_score first (the score weighted by its confidence)."""
    xmin, ymin, xmax, ymax = parse_bbox(bbox)
    columns = [
        "place_id",
        "name",
        "category",
        "stroller_score",
        "score_confidence",
        "rank_score",
        "score_reasons",
        "opening_hours",
    ]
    rows = conn.execute(
        """
        SELECT place_id, name, category, stroller_score, score_confidence::float, rank_score,
               score_reasons, opening_hours, ST_AsGeoJSON(geom, 6)
        FROM marts.places
        WHERE geom && ST_MakeEnvelope(%(xmin)s, %(ymin)s, %(xmax)s, %(ymax)s, 4326)
          AND (%(category)s::text IS NULL OR category = %(category)s)
          AND (%(min_score)s = 0 OR stroller_score >= %(min_score)s)
        ORDER BY rank_score DESC, place_id
        LIMIT %(limit)s
        """,
        {
            "xmin": xmin,
            "ymin": ymin,
            "xmax": xmax,
            "ymax": ymax,
            "category": category,
            "min_score": min_score,
            "limit": MAX_PLACES,
        },
    ).fetchall()
    return feature_collection(rows, columns)


@app.get("/route")
def route(conn: Conn, start: str, end: str) -> dict:
    """Shortest and stroller walks between two points, with what the detour buys."""
    try:
        result = routing.compare(conn, parse_point(start), parse_point(end))
    except routing.NoRoute as exc:
        raise HTTPException(404, str(exc)) from None

    features = [
        {
            "type": "Feature",
            "geometry": r.geojson,
            "properties": {
                "cost": r.cost,
                "length_m": round(r.length_m),
                "steps": r.steps_edges,
                "raised_kerbs": r.raised_kerbs,
            },
        }
        for r in (result.shortest, result.stroller)
    ]
    return {
        "summary": result.summary(),
        "routes": {"type": "FeatureCollection", "features": features},
    }


MATCH_COLUMNS = [
    "match_id",
    "intent_a",
    "intent_b",
    "day",
    "slot",
    "meet_at",
    "home_distance_m",
    "age_gap_months",
    "shared_wants",
    "shared_other_languages",
    "rain_prob_pct",
    "weather_known",
    "rain_switch",
    "place_id",
    "place_name",
    "place_category",
    "place_stroller_score",
    "place_rank_score",
    "walk_a_m",
    "walk_b_m",
    "match_score",
]


@app.get("/matches")
def matches(
    conn: Conn,
    intent_id: int | None = None,
    day: date | None = None,
    slot: Literal["morning", "afternoon"] | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 5,
) -> dict:
    """Walk partners for one intent, or the best matches of a day/slot. Point = meeting place."""
    if intent_id is None and day is None:
        raise HTTPException(422, "give intent_id, or day (and optionally slot)")
    select = ", ".join(f"m.{c}" for c in MATCH_COLUMNS)
    rows = conn.execute(
        f"""
        SELECT {select}, ST_AsGeoJSON(p.geom, 6)
        FROM marts.walk_matches AS m
        JOIN marts.places AS p USING (place_id)
        WHERE (%(intent)s::int IS NULL OR %(intent)s IN (m.intent_a, m.intent_b))
          AND (%(day)s::date IS NULL OR m.day = %(day)s)
          AND (%(slot)s::text IS NULL OR m.slot = %(slot)s)
        ORDER BY m.match_score DESC, m.match_id
        LIMIT %(limit)s
        """,
        {"intent": intent_id, "day": day, "slot": slot, "limit": limit},
    ).fetchall()
    return feature_collection(rows, MATCH_COLUMNS)
