"""Synthetic parents and their walk intents (milestone 5). No real person is in here.

    python -m stroller_buddy.synthetic                       # 2,000 parents, seed 42, from tomorrow
    python -m stroller_buddy.synthetic --parents 500 --seed 7 --start 2027-01-04

Why synthetic: the app's real input would be parents saying "I'd like to walk tomorrow
morning". We have no such users, so we generate them, but from real distributions:
  - where they live: babies under 2 per arrondissement (INSEE census 2023,
    staging.int_synthetic__home_weights, built by dbt from raw data)
  - the rest (baby age, languages, how far they walk, what they want) are stated
    guesses in PROFILE below, in one place, so the README can list them.

Privacy by design, even for fake people: a home is kept only as an H3 cell (resolution 8,
~0.7 km², ~460 m edge), never as a point. That is what the real app would store, so the
matching (milestone 6) is built against the data it would really have.

Same seed + same weights + same start date = the same rows, so tests and demos repeat.
Output: raw.synthetic_parents and raw.synthetic_walk_intents, replaced atomically
(the same replace_table as every other raw load, logged in raw._loads).
"""

from __future__ import annotations

import argparse
import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from stroller_buddy import db
from stroller_buddy.load.pg_copy import replace_table

H3_RESOLUTION = 8
WEIGHTS_TABLE = "staging.int_synthetic__home_weights"


@dataclass(frozen=True)
class Profile:
    """Guesses, not data. Each is a knob a reviewer can question."""

    baby_age_months: tuple[int, int] = (0, 23)  # INSEE band Y_LT2 = under 2, uniform inside
    other_languages: tuple[str, ...] = ("en", "ar", "es", "pt", "zh", "it", "ko")
    other_language_p: float = 0.35  # French for everyone, plus one more for 35%
    days: int = 3  # intents for the next 3 days (the weather forecast horizon)
    intent_p_per_day: float = 0.35
    slots: dict = None  # slot -> possible start hours
    max_walk_m: tuple[tuple[int, float], ...] = ((500, 0.3), (1000, 0.5), (1500, 0.2))
    wants_p: tuple[tuple[str, float], ...] = (  # each is a marts.places kind
        ("park", 0.6),
        ("playground", 0.5),
        ("cafe", 0.3),
        ("library", 0.15),
    )

    def __post_init__(self):
        if self.slots is None:
            object.__setattr__(self, "slots", {"morning": (9, 10, 11), "afternoon": (14, 15, 16)})


PROFILE = Profile()


def read_weights(conn) -> pd.DataFrame:
    """commune_code, babies_under_2, geom (shapely), sorted so the draw is reproducible."""
    import shapely

    rows = conn.execute(
        f"SELECT commune_code, babies_under_2, ST_AsBinary(geom) FROM {WEIGHTS_TABLE} "
        "ORDER BY commune_code"
    ).fetchall()
    if not rows:
        raise RuntimeError(f"{WEIGHTS_TABLE} is empty: run `transform build` first")
    return pd.DataFrame(
        {
            "commune_code": [r[0] for r in rows],
            "babies_under_2": [float(r[1]) for r in rows],
            "geom": [shapely.from_wkb(bytes(r[2])) for r in rows],
        }
    )


def random_points_in(polygon, n: int, rng: np.random.Generator) -> np.ndarray:
    """n uniform points inside a polygon (rejection sampling in its bounding box) -> (n, 2)."""
    import shapely

    xmin, ymin, xmax, ymax = polygon.bounds
    found = np.empty((0, 2))
    while len(found) < n:
        k = max(2 * (n - len(found)), 16)
        xy = np.column_stack([rng.uniform(xmin, xmax, k), rng.uniform(ymin, ymax, k)])
        found = np.vstack([found, xy[shapely.contains_xy(polygon, xy[:, 0], xy[:, 1])]])
    return found[:n]


def make_parents(weights: pd.DataFrame, n: int, rng: np.random.Generator, p=PROFILE):
    import h3

    share = weights["babies_under_2"].to_numpy()
    counts = rng.multinomial(n, share / share.sum())

    rows = []
    for (_, area), count in zip(weights.iterrows(), counts, strict=True):
        for lon, lat in random_points_in(area["geom"], int(count), rng):
            cell = h3.latlng_to_cell(lat, lon, H3_RESOLUTION)  # the point itself is dropped
            cell_lat, cell_lon = h3.cell_to_latlng(cell)  # Postgres has no H3: ship the centre
            rows.append(
                {
                    "commune_code": area["commune_code"],
                    "home_h3": cell,
                    "cell_lon": round(cell_lon, 6),
                    "cell_lat": round(cell_lat, 6),
                }
            )

    frame = pd.DataFrame(rows)
    frame.insert(0, "parent_id", np.arange(1, len(frame) + 1))
    lo, hi = p.baby_age_months
    frame["baby_age_months"] = rng.integers(lo, hi + 1, len(frame))
    extra = rng.random(len(frame)) < p.other_language_p
    other = rng.choice(p.other_languages, len(frame))
    frame["languages"] = [["fr", o] if e else ["fr"] for e, o in zip(extra, other, strict=True)]
    return frame


def make_intents(parents: pd.DataFrame, start: date, rng: np.random.Generator, p=PROFILE):
    walk_values = np.array([m for m, _ in p.max_walk_m])
    walk_p = np.array([w for _, w in p.max_walk_m])
    slots = list(p.slots)

    rows = []
    for parent_id in parents["parent_id"]:
        for d in range(p.days):
            if rng.random() >= p.intent_p_per_day:
                continue
            slot = slots[rng.integers(len(slots))]
            wants = [kind for kind, q in p.wants_p if rng.random() < q] or ["park"]
            rows.append(
                {
                    "parent_id": int(parent_id),
                    "day": start + timedelta(days=d),
                    "slot": slot,
                    "start_hour": int(rng.choice(p.slots[slot])),
                    "max_walk_m": int(rng.choice(walk_values, p=walk_p)),
                    "wants": wants,
                }
            )
    frame = pd.DataFrame(rows)
    frame.insert(0, "intent_id", np.arange(1, len(frame) + 1))
    return frame


def generate(conn, n: int, seed: int, start: date) -> tuple[pd.DataFrame, pd.DataFrame]:
    rng = np.random.default_rng(seed)
    parents = make_parents(read_weights(conn), n, rng)
    return parents, make_intents(parents, start, rng)


def publish(conn, parents: pd.DataFrame, intents: pd.DataFrame, *, seed: int, start: date):
    run = f"seed={seed},n={len(parents)},start={start.isoformat()}"
    digest = hashlib.sha256(
        (parents.to_json() + intents.to_json(date_format="iso")).encode()
    ).hexdigest()
    with conn.transaction():  # both tables or neither
        replace_table(
            conn,
            "raw",
            "synthetic_parents",
            parents,
            source="synthetic",
            snapshot=run,
            sha256=digest,
        )
        replace_table(
            conn,
            "raw",
            "synthetic_walk_intents",
            intents,
            source="synthetic",
            snapshot=run,
            sha256=digest,
        )


def tomorrow_in_paris() -> date:
    return datetime.now(ZoneInfo("Europe/Paris")).date() + timedelta(days=1)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--parents", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--start",
        type=date.fromisoformat,
        default=None,
        help="first intent day (default: tomorrow, Paris time)",
    )
    args = parser.parse_args(argv)
    start = args.start or tomorrow_in_paris()

    with db.connect() as conn:
        parents, intents = generate(conn, args.parents, args.seed, start)
        publish(conn, parents, intents, seed=args.seed, start=start)

    per_area = parents.groupby("commune_code").size()
    print(
        f"[ OK ] {len(parents):,} parents in {len(per_area)} arrondissements, "
        f"{parents['home_h3'].nunique():,} H3 cells"
    )
    last = start + timedelta(days=PROFILE.days - 1)
    print(f"[ OK ] {len(intents):,} walk intents, {start} .. {last}")
    print(f"       by slot: {json.dumps(intents.groupby('slot').size().to_dict())}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
