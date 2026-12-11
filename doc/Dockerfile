# hadolint ignore=DL3006
FROM camptocamp/geomapfish-tools AS base

# Used to convert the locked packages by poetry to pip requirements format
# We don't directly use `poetry install` because it force to use a virtual environment.
FROM base AS poetry

# Install Poetry
WORKDIR /tmp
COPY requirements.txt ./
RUN --mount=type=cache,target=/root/.cache \
    python3 -m pip install --disable-pip-version-check --requirement=requirements.txt

# Do the conversion
COPY poetry.lock pyproject.toml ./
RUN poetry export --output=requirements.txt

# Base, the biggest thing is to install the Python packages
FROM base

# Fail on error on pipe, see: https://github.com/hadolint/hadolint/wiki/DL4006.
# Treat unset variables as an error when substituting.
# Print commands and their arguments as they are executed.
SHELL ["/bin/bash", "-o", "pipefail", "-cux"]

RUN --mount=type=cache,target=/var/lib/apt/lists \
    --mount=type=cache,target=/var/cache,sharing=locked \
    apt-get update \
    && apt-get install --assume-yes --no-install-recommends nodejs

# The build dependencies (that pull libc6-dev and its linux-libc-dev dependency) are installed and
# removed in the same layer to compile psycopg2 and keep the published image free of them
RUN --mount=type=cache,target=/var/lib/apt/lists \
    --mount=type=cache,target=/var/cache,sharing=locked \
    --mount=type=cache,target=/root/.cache \
    --mount=type=bind,from=poetry,source=/tmp,target=/poetry \
    apt-get update \
    && apt-get install --assume-yes --no-install-recommends gcc libpq-dev python3-dev \
    && python3 -m pip install --disable-pip-version-check --no-deps --requirement=/poetry/requirements.txt \
    && apt-get purge --assume-yes --auto-remove \
        gcc libpq-dev python3-dev libpython3-dev libc6-dev libc-dev-bin linux-libc-dev \
    && apt-get auto-remove --assume-yes \
    && apt-get clean

COPY package.json package-lock.json /doc/
RUN --mount=type=cache,target=/var/cache,sharing=locked \
    --mount=type=cache,target=/root/.cache \
    cd /doc && npm install

COPY . /doc
WORKDIR /doc

ARG MAJOR_VERSION
ARG MAIN_BRANCH


RUN ./import_ngeo_config.py \
    --type Configuration /ngeo_configuration.rst \
    --type APIConfig /ngeo_api_configuration.rst \
    node_modules/ngeo/dist/typedoc.json /ngeo_other_configuration.rst \
    && mv integrator/ngeo_config_ref.rst / \
    && mkdir --parent _build/html \
    && sphinx-build -W -b html -d _build/doctrees . _build/html
