# Base for the build and runtime stages, normally the pinned python-base stage below. The weekly
# rebuild in image-scan.yml overrides it with a newer digest of the same tag, once that digest has
# been out for its cooldown, to pick up fixes without waiting for a release.
ARG BASE_IMAGE=python-base

# Pinned base image and tool versions, kept here in one place and updated by Dependabot, which moves
# the base image digest as well as the tags, after its own cooldown. The base is uv's image, which is
# the official python image with uv added, rather than that image itself: Dependabot keeps its digest
# current, where for python it offers the next Python minor tag instead. Keep its tag: without it
# Dependabot follows `latest`, which is only the uv binary, with no shell, apt or Python. The tool
# stages are only copied from, never built. Docker tools come from their release images rather than
# apt, which lags upstream releases.
FROM ghcr.io/astral-sh/uv:python3.15-trixie-slim@sha256:864fec3566dc96fed76c6cc5aeb3b7d4f508f857b9ab976f418afcc502baafcf AS python-base
FROM docker:29.10.2-cli AS docker-cli
FROM docker/buildx-bin:0.39.1 AS docker-buildx
FROM docker/compose-bin:v5.8.1 AS docker-compose


FROM ${BASE_IMAGE} AS builder

# Build stage: the build backend stays here, only the finished venv is copied to the runtime image.
# Use the base image's Python, so the venv works unchanged in the runtime stage
ENV UV_COMPILE_BYTECODE=1 \
    UV_NO_DEV=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv

WORKDIR /app

# pyproject.toml brings the project's [tool.uv] settings, including its exclude-newer cooldown, and
# --locked fails the build if uv.lock wasn't resolved with them. There's no user-level uv config here
ADD uv.lock /app/uv.lock
ADD pyproject.toml /app/pyproject.toml
RUN uv sync --locked --extra signatures --no-install-project --no-editable --no-cache

ADD src /app/src
ADD README.md /app/README.md
RUN uv sync --locked --extra signatures --no-editable --no-cache


FROM ${BASE_IMAGE}

# uv comes with the base image but is only needed to build the venv. Removed so it can't be run and its
# advisories aren't in the image scan; its bytes stay in the base layer, so the image is no smaller
RUN rm -f /usr/local/bin/uv /usr/local/bin/uvx && \
  apt-get -y update && apt-get -y upgrade && \
  apt-get -y install git ca-certificates && \
  rm -rf /var/lib/apt/lists/*

COPY --from=docker-cli /usr/local/bin/docker /usr/local/bin/docker
COPY --from=docker-buildx /buildx /usr/libexec/docker/cli-plugins/docker-buildx
COPY --from=docker-compose /docker-compose /usr/libexec/docker/cli-plugins/docker-compose
RUN docker --version && docker buildx version && docker compose version

WORKDIR /app

COPY --from=builder /app/.venv /app/.venv
ADD scripts/healthcheck.sh /app
RUN chmod ug+x /app/healthcheck.sh
ADD common_packages.yaml /app
# writable by whichever user the container is run as, with the sticky bit so only a file's owner can replace it
RUN mkdir /app/.cache && chmod 1777 /app/.cache

ENV PATH="/app/.venv/bin:$PATH"
# where Sigstore's public keys are saved, as a user set for the container may have no home directory
ENV XDG_DATA_HOME=/app/.cache XDG_CACHE_HOME=/app/.cache
# Use explicit path and python executable rather than `uv run` to get proper signal handling
ENTRYPOINT ["python", "-m", "updates2mqtt"]
