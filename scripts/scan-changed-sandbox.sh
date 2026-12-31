#!/bin/sh
# Scan the sandbox image CI built, when a pull request changes what goes into it or how it is scanned.
#
#   git diff --name-only --no-renames HEAD^1 HEAD > changed
#   sh scripts/scan-changed-sandbox.sh <image> <report directory> <directory for trivy> < changed
#
# A BAD PIN SHOWS ON ITS OWN PULL REQUEST, not first as a `main` that publishes no image. ONLY THERE:
# a flaw published this morning is in every image built today, and would hold up a change that has
# nothing to do with it. The release scans every image it publishes, whatever changed, a push to
# `main` included. The toolbox's CLIs are not started here: CI's opt-in test does that.
set -eu

image=${1:?usage: scan-changed-sandbox.sh <image> <report directory> <directory for trivy>}
report=${2:?usage: scan-changed-sandbox.sh <image> <report directory> <directory for trivy>}
bin=${3:?usage: scan-changed-sandbox.sh <image> <report directory> <directory for trivy>}
scripts=$(dirname "$0")

changed=""
while IFS= read -r path; do
  case "$path" in
    docker/*|scripts/image_scan.py|scripts/scan_sandbox_image.py|scripts/check_sandbox_image.py|\
    scripts/install-trivy.sh|scripts/scan-changed-sandbox.sh) changed=${changed:-$path} ;;
  esac
done
if [ "${GITHUB_EVENT_NAME:-}" != pull_request ]; then
  echo "not scanned: this is no pull request, and the release scans what it publishes"
  exit 0
fi
if [ -z "$changed" ]; then
  echo "not scanned: this pull request changes neither docker/ nor the scan"
  exit 0
fi
echo "scanning $image: this pull request changes $changed"
[ -x "$bin/trivy" ] || sh "$scripts/install-trivy.sh" "$bin"
PATH="$bin:$PATH" python3 "$scripts/scan_sandbox_image.py" "$image" "$report"
