"""Run dbt with the project's settings.

    python -m stroller_buddy.transform build                 # everything
    python -m stroller_buddy.transform build --select staging
    python -m stroller_buddy.transform source freshness

Why a wrapper instead of calling `dbt` directly:
- it loads .env first, so dbt sees the same SB_DB_* values as the Python loaders;
- --project-dir / --profiles-dir are always right, whatever folder you run it from;
- the DAG calls it exactly like the other `python -m stroller_buddy...` commands.
"""

from __future__ import annotations

import sys

from stroller_buddy import db
from stroller_buddy.profiling import repo_root


def dbt_args(argv: list[str]) -> list[str]:
    root = repo_root()
    project = str(root / "dbt")
    # dbt reads its flags after the subcommand: build --project-dir ... --select ...
    if not argv:
        argv = ["build"]
    return [*argv, "--project-dir", project, "--profiles-dir", project]


def run(argv: list[str]) -> bool:
    try:
        from dbt.cli.main import dbtRunner
    except ModuleNotFoundError as exc:
        raise ModuleNotFoundError(
            "dbt is not installed in this environment: run .\\scripts\\setup_env.ps1"
        ) from exc

    try:
        db.load_dotenv(repo_root() / ".env")
    except FileNotFoundError:
        pass
    result = dbtRunner().invoke(dbt_args(argv))
    return bool(result.success)


def main(argv: list[str] | None = None) -> int:
    return 0 if run(sys.argv[1:] if argv is None else argv) else 1


if __name__ == "__main__":
    raise SystemExit(main())
