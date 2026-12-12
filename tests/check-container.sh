#!/usr/bin/env bash
set -euo pipefail
docker run --rm --network none -v "$PWD/tests:/tests:ro" gallery-test python -m unittest discover -s /tests -v
docker run --rm --network none --user 1000:1000 -v "$PWD/tests:/tests:ro" gallery-test python /tests/test_service.py -v
