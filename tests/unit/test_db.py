import pytest

from stroller_buddy import db


def test_defaults_match_docker_compose():
    cfg = db.DbSettings.from_env({})
    assert (cfg.host, cfg.port, cfg.name, cfg.user) == ("localhost", 5433, "stroller_buddy", "sb")


def test_env_overrides_and_port_is_int():
    cfg = db.DbSettings.from_env({"SB_DB_HOST": "db", "SB_DB_PORT": "5432", "SB_DB_PASSWORD": "x"})
    assert cfg.host == "db"
    assert cfg.port == 5432
    assert "password=x" in cfg.conninfo()
    assert cfg.sqlalchemy_url() == "postgresql+psycopg://sb:x@db:5432/stroller_buddy"


def test_repr_hides_password():
    cfg = db.DbSettings.from_env({"SB_DB_PASSWORD": "secret123"})
    assert "secret123" not in repr(cfg)


def test_dotenv_does_not_override_real_env(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nSB_DB_NAME=from_file\nSB_DB_USER='quoted'\nnot a line\n")
    environ = {"SB_DB_NAME": "from_env"}

    db.load_dotenv(env_file, environ)

    assert environ == {"SB_DB_NAME": "from_env", "SB_DB_USER": "quoted"}


def test_init_sql_is_safe_to_rerun():
    # The same file runs on first container start and on `db init`,
    # so every CREATE must be "IF NOT EXISTS".
    from stroller_buddy.profiling import repo_root

    sql = (repo_root() / db.INIT_SQL).read_text()
    for statement in filter(None, (s.strip() for s in sql.split(";"))):
        body = "\n".join(line for line in statement.splitlines() if not line.startswith("--"))
        if body.startswith("CREATE"):
            assert "IF NOT EXISTS" in body, body


# --- integration: needs the database (pytest -m db) ---------------------------


@pytest.mark.db
def test_database_has_extensions_and_schemas():
    with db.connect() as conn:
        facts = db.check(conn)
    assert facts["pgrouting"].startswith("3.")
