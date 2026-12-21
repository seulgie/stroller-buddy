"""Integration tests run in a throwaway database, never in your real one.

The session fixture creates <SB_DB_NAME>_test, applies the init SQL, and points every
SB_DB_* consumer (loaders, dbt) at it through the environment. Raw tables are filled
with small fixtures, so dbt models can be built and tested end to end.
"""

from __future__ import annotations

import os
from dataclasses import replace

import psycopg
import pytest
from psycopg import sql

from stroller_buddy import db
from stroller_buddy.profiling import repo_root


@pytest.fixture(scope="session")
def test_db():
    base = db.settings()
    cfg = replace(base, name=f"{base.name}_test")

    with psycopg.connect(base.conninfo(), autocommit=True) as admin:
        admin.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(cfg.name))
        )
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(cfg.name)))
    with db.connect(cfg) as conn:
        db.apply_init_sql(conn, repo_root() / db.INIT_SQL)

    previous = os.environ.get("SB_DB_NAME")
    os.environ["SB_DB_NAME"] = cfg.name  # loaders and dbt now talk to the test database
    try:
        yield cfg
    finally:
        if previous is None:
            os.environ.pop("SB_DB_NAME", None)
        else:
            os.environ["SB_DB_NAME"] = previous


@pytest.fixture
def conn(test_db):
    """Read connection for assertions, in autocommit mode.

    Without autocommit, a SELECT leaves the connection "idle in transaction" holding a
    lock on the table it read, and the next dbt build waits forever to replace that
    table. Any long-lived reader (notebook, API) can cause the same wait.
    """
    with db.connect(test_db) as connection:
        connection.autocommit = True
        yield connection
