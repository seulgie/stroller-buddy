"""Check that the pipeline environment is the one we think it is.

    $SB_PYTHON -m stroller_buddy.envcheck      (inside the Airflow image)

Fails if packages come from outside the interpreter's own prefix (e.g. Airflow's
~/.local user site) or if osm2pgsql is missing.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path


def foreign_packages(modules=("psycopg", "pandas", "geopandas", "requests")) -> dict[str, str]:
    """Modules imported from outside sys.prefix -> their file."""
    prefix = Path(sys.prefix).resolve()
    foreign = {}
    for name in modules:
        module = __import__(name)
        path = Path(module.__file__).resolve()
        if prefix not in path.parents:
            foreign[name] = str(path)
    return foreign


def main() -> int:
    print(f"python   {sys.executable} ({sys.version.split()[0]})")
    print(f"user site on sys.path: {any('.local' in p for p in sys.path)}")

    foreign = foreign_packages()
    for name, path in foreign.items():
        print(f"[FAIL] {name} imported from outside the env: {path}", file=sys.stderr)

    exe = shutil.which("osm2pgsql")
    if exe is None:
        print("[FAIL] osm2pgsql not on PATH", file=sys.stderr)
    else:
        version = subprocess.run([exe, "--version"], capture_output=True, text=True)
        first = (version.stdout or version.stderr).splitlines()[0]
        print(f"osm2pgsql {first}")

    if foreign or exe is None:
        return 1
    print("[ OK ] pipeline environment")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
