"""Database connection settings and a health check.

Settings come from environment variables (or a .env file at the repo root),
never from code, so the same code runs locally, in Docker and later in the cloud.

    python -m stroller_buddy.db check   # versions, extensions, schemas
    python -m stroller_buddy.db init    # re-apply docker/db/init SQL (idempotent)
"""

from __future__ import annotations

import os
import sys
from collections.abc import Mapping, MutableMapping
from dataclasses import dataclass
from pathlib import Path

REQUIRED_EXTENSIONS = ("postgis", "pgrouting")
REQUIRED_SCHEMAS = ("raw", "staging", "marts")
REQUIRED_TABLES = ("raw._loads",)
INIT_SQL = Path("docker/db/init/20_stroller_buddy.sql")


@dataclass(frozen=True)
class DbSettings:
    host: str = "localhost"
    port: int = 5433
    name: str = "stroller_buddy"
    user: str = "sb"
    password: str = "sb_local_only"

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> DbSettings:
        env = os.environ if env is None else env
        return cls(
            host=env.get("SB_DB_HOST", cls.host),
            port=int(env.get("SB_DB_PORT", cls.port)),
            name=env.get("SB_DB_NAME", cls.name),
            user=env.get("SB_DB_USER", cls.user),
            password=env.get("SB_DB_PASSWORD", cls.password),
        )

    def conninfo(self) -> str:
        """libpq connection string for psycopg."""
        return (
            f"host={self.host} port={self.port} dbname={self.name} "
            f"user={self.user} password={self.password}"
        )

    def sqlalchemy_url(self) -> str:
        """URL for SQLAlchemy / GeoPandas.to_postgis (psycopg 3 driver)."""
        return (
            f"postgresql+psycopg://{self.user}:{self.password}@{self.host}:{self.port}/{self.name}"
        )

    def __repr__(self) -> str:  # never print the password
        return (
            f"DbSettings(host={self.host!r}, port={self.port}, "
            f"name={self.name!r}, user={self.user!r})"
        )


def load_dotenv(path: Path, environ: MutableMapping[str, str] | None = None) -> None:
    """Minimal .env reader: KEY=VALUE lines; real environment variables win."""
    environ = os.environ if environ is None else environ
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def settings() -> DbSettings:
    from stroller_buddy.profiling import repo_root

    try:
        load_dotenv(repo_root() / ".env")
    except FileNotFoundError:
        pass
    return DbSettings.from_env()


def connect(cfg: DbSettings | None = None):
    import psycopg

    return psycopg.connect((cfg or settings()).conninfo(), connect_timeout=5)


def check(conn) -> dict:
    """Facts about the database; raises if an extension or schema is missing."""
    with conn.cursor() as cur:
        # Catalog first: version functions only exist once the extensions are installed
        cur.execute("SELECT extname, extversion FROM pg_extension")
        extensions = dict(cur.fetchall())
        cur.execute("SELECT nspname FROM pg_namespace")
        schemas = {row[0] for row in cur.fetchall()}
        cur.execute("SELECT current_setting('server_version')")
        pg = cur.fetchone()[0]
        tables = set()
        for name in REQUIRED_TABLES:
            cur.execute("SELECT to_regclass(%s)", (name,))
            if cur.fetchone()[0] is not None:
                tables.add(name)

    missing = (
        [e for e in REQUIRED_EXTENSIONS if e not in extensions]
        + [s for s in REQUIRED_SCHEMAS if s not in schemas]
        + [t for t in REQUIRED_TABLES if t not in tables]
    )
    if missing:
        raise RuntimeError(
            f"database is missing: {missing} (run: python -m stroller_buddy.db init)"
        )
    return {
        "postgresql": pg,
        "postgis": extensions["postgis"],
        "pgrouting": extensions["pgrouting"],
    }


def apply_init_sql(conn, sql_path: Path) -> None:
    conn.execute(sql_path.read_text(encoding="utf-8"))
    conn.commit()


def main(argv: list[str] | None = None) -> int:
    from stroller_buddy.profiling import repo_root

    args = sys.argv[1:] if argv is None else argv
    command = args[0] if args else "check"
    cfg = settings()
    try:
        with connect(cfg) as conn:
            if command == "init":
                apply_init_sql(conn, repo_root() / INIT_SQL)
            facts = check(conn)
    except Exception as exc:
        print(f"[FAIL] {cfg!r}: {exc}", file=sys.stderr)
        return 1
    print(f"[ OK ] {cfg!r}")
    for key, value in facts.items():
        print(f"       {key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
