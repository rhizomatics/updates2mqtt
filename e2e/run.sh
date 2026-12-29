#!/usr/bin/env bash
# End-to-end check: runs the Updates2MQTT image as its docs say, against a real broker, registry and Docker.
# Checks an image built from this checkout, or with VERSION set, that published release.
# OUT: folder for logs. It starts containers on the local Docker and removes none, so is best run on a throwaway machine.
set -euo pipefail
cd "$(dirname "$0")"
export OUT="${OUT:-$PWD/out}" VERSION="${VERSION:-}" IMAGE
VERSION="${VERSION#v}"
if [[ -n "$VERSION" ]]; then
  IMAGE="ghcr.io/rhizomatics/updates2mqtt:$VERSION"
  docker pull -q "$IMAGE"
else
  VERSION=$(sed -n 's/^version = "\(.*\)"/\1/p' ../pyproject.toml)
  IMAGE="updates2mqtt:e2e"
  docker build -q -t "$IMAGE" ..
fi
exec python3 -u check.py
