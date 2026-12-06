#!/usr/bin/env bash
# Run deterministic SSM tests against the selected native Home Assistant image.
set -euo pipefail

image=${1:?Usage: scripts/test_container.sh HOME_ASSISTANT_IMAGE}
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
dependencies=$(mktemp -d)
trap 'rm -rf -- "$dependencies"' EXIT
runner_user=$(id -u):$(id -g)

# Use the image's pinned runtime packages. Download only the test runner.
docker run --rm --user "$runner_user" --read-only --tmpfs /tmp \
  -e PIP_CACHE_DIR=/tmp/pip \
  --mount "type=bind,source=$dependencies,target=/testdeps" \
  --entrypoint python "$image" -m pip install --no-deps --target /testdeps \
  freezegun==1.5.5 pytest==9.0.3 pytest-asyncio==1.4.0 pytest-socket==0.8.1 \
  iniconfig==2.3.1 pluggy==1.7.0 pygments==2.21.0

docker run --rm --user "$runner_user" --network none --read-only --tmpfs /tmp \
  --mount "type=bind,source=$repo,target=/work,readonly" \
  --mount "type=bind,source=$dependencies,target=/testdeps,readonly" \
  -w /work -e PYTHONPATH=/testdeps:/work \
  --entrypoint python "$image" -m pytest -p no:cacheprovider
