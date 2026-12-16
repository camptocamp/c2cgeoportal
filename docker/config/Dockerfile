FROM ubuntu:26.04 AS base-all
LABEL org.opencontainers.image.authors="Camptocamp <info@camptocamp.com>"
SHELL ["/bin/bash", "-o", "pipefail", "-cux"]

RUN --mount=type=cache,target=/var/lib/apt/lists \
    --mount=type=cache,target=/var/cache,sharing=locked \
    apt-get update \
    && apt-get upgrade --assume-yes \
    && apt-get install --assume-yes --no-install-recommends gettext-base python3-pip python3-venv python-is-python3 adduser libgdal-dev build-essential python3-dev \
    && python3 -m venv --system-site-packages /venv \
    # The Ubuntu 26.04 image ships Canonical's Pebble as an untracked Go binary (not
    # patchable by apt, https://bugs.launchpad.net/cloud-images/+bug/2153133), we don't use it
    && rm -rf /usr/bin/pebble /var/lib/pebble \
    && test ! -e /usr/bin/pebble

# The Python packages are installed in a dedicated virtual environment to not conflict with the
# ones provided by the distribution (e.g. python3-packaging cannot be uninstalled by pip because
# it has no RECORD file), `--system-site-packages` keeps the distribution ones available.
ENV PATH=/venv/bin:$PATH

# Used to convert the locked packages by poetry to pip requirements format
# We don't directly use `poetry install` because it force to use a virtual environment.
FROM base-all AS poetry

WORKDIR /tmp
COPY requirements.txt ./
RUN --mount=type=cache,target=/root/.cache \
    python3 -m pip install --disable-pip-version-check --requirement=requirements.txt

# Do the conversion
COPY poetry.lock pyproject.toml ./
RUN poetry export --output=requirements.txt

# Base, the biggest thing is to install the Python packages
FROM base-all AS runner

RUN --mount=type=cache,target=/var/lib/apt/lists \
    --mount=type=cache,target=/var/cache,sharing=locked \
    --mount=type=cache,target=/root/.cache \
    --mount=type=bind,from=poetry,source=/tmp,target=/poetry \
    python3 -m pip install \
    --use-deprecated=legacy-resolver \
    --disable-pip-version-check --no-deps --requirement=/poetry/requirements.txt \
    && apt-get update \
    && apt-get install --assume-yes --no-install-recommends binutils \
    && apt-get auto-remove --assume-yes binutils \
    && pip freeze > /requirements.txt \
    && adduser www-data root

# Remove the build dependencies (that pull libc6-dev and linux-libc-dev) from the published image,
# libgdal38 is the runtime library required by the compiled Fiona bindings
RUN --mount=type=cache,target=/var/lib/apt/lists \
    --mount=type=cache,target=/var/cache,sharing=locked \
    apt-get update \
    && apt-get purge --assume-yes --auto-remove \
        build-essential libgdal-dev python3-dev libpython3-dev \
        libc6-dev libc-dev-bin linux-libc-dev \
    && apt-get auto-remove --assume-yes \
    && apt-get install --assume-yes --no-install-recommends libgdal38 \
    && apt-get clean

ARG VERSION
ENV VERSION=$VERSION

COPY bin/ /usr/bin/
COPY haproxy/ /etc/haproxy/
COPY haproxy_dev/ /etc/haproxy_dev/

ENTRYPOINT [ "/usr/bin/entrypoint" ]
