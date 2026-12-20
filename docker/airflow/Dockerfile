# Airflow + the Stroller Buddy pipeline environment.
# Build from the repo root: docker compose build
FROM apache/airflow:3.3.2-python3.12

USER root
RUN apt-get update \
 && apt-get install -y --no-install-recommends curl bzip2 ca-certificates \
 && rm -rf /var/lib/apt/lists/*
RUN curl -Ls https://micro.mamba.pm/api/micromamba/linux-64/latest \
    | tar -xj -C /usr/local bin/micromamba

# 1. Pipeline env: a separate interpreter, never on Airflow's import path
COPY docker/airflow/pipeline-env.yml /tmp/pipeline-env.yml
RUN micromamba create -y -p /opt/sb-env -f /tmp/pipeline-env.yml \
 && micromamba clean -a -y \
 && chown -R airflow: /opt/sb-env

# 2. The package, editable: docker-compose mounts the repo over /opt/stroller-buddy,
#    so code changes run without rebuilding the image
COPY pyproject.toml README.md /opt/stroller-buddy/
COPY src /opt/stroller-buddy/src
RUN /opt/sb-env/bin/pip install --no-deps --no-cache-dir -e /opt/stroller-buddy \
 && chown -R airflow: /opt/stroller-buddy

USER airflow
# Appended, not prepended: `python` stays Airflow's, osm2pgsql is found in sb-env.
# `-s` matters: Airflow installs its packages in ~/.local (Python's "user site"), which
# every Python 3.12 of this user puts BEFORE its own site-packages. Without -s, sb-env
# would import Airflow's psycopg instead of its own.
ENV PATH="${PATH}:/opt/sb-env/bin" \
    SB_PYTHON="/opt/sb-env/bin/python -s" \
    SB_REPO=/opt/stroller-buddy
