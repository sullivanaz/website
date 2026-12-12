#!/usr/bin/env bash
set -euo pipefail

# Unraid through 7.3 accepts Docker schema 2 but not single-image OCI manifests.
# Convert the tested image once, then publish identical bytes under every tag.
output="${RUNNER_TEMP:?}/gallery-v2"
skopeo copy --format v2s2 --dest-compress docker-daemon:gallery-test:latest "dir:$output"
# The Docker image ID can identify an index. Compare the actual config digests.
config=$(skopeo inspect --raw docker-daemon:gallery-test:latest | jq -er '.config.digest')
jq -e --arg id "$config" '
  .schemaVersion == 2 and
  .mediaType == "application/vnd.docker.distribution.manifest.v2+json" and
  .config.digest == $id
' "$output/manifest.json"
sha256sum "$output/manifest.json"
