#!/bin/sh
# Scan the sandbox image the release is about to publish, from the OCI layout it will publish.
#
#   sh scripts/scan-sandbox-layout.sh <layout directory> <toolbox image> <report directory>
#
# The layout holds one architecture's image, the one this machine runs. It is loaded into the Docker
# daemon as it is, never built again, so what is scanned here is what
# `scripts/publish-scanned-image.sh` publishes. `scripts/scan_sandbox_image.py` says what stops it.
set -eu

layout=${1:?usage: scan-sandbox-layout.sh <layout> <toolbox image> <report directory>}
toolbox=${2:?usage: scan-sandbox-layout.sh <layout> <toolbox image> <report directory>}
report=${3:?usage: scan-sandbox-layout.sh <layout> <toolbox image> <report directory>}
image=localhost/beeverforge-sandbox:under-scan

command -v skopeo >/dev/null 2>&1 || {
  echo "scan-sandbox-layout.sh: skopeo is not installed; it loads the image (apt-get install skopeo)" >&2
  exit 2
}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# A FILE AND NOT `docker-daemon:`, whose old client a current daemon refuses.
skopeo copy "oci:$layout" "docker-archive:$work/image.tar:$image"
docker load --input "$work/image.tar"
rm -f "$work/image.tar"
python3 "$(dirname "$0")/scan_sandbox_image.py" "$image" "$report" "$toolbox"
