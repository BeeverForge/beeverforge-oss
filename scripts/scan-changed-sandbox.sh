#!/bin/sh
# Scan the sandbox image CI built, when a pull request changes what goes into it or how it is scanned.
#
#   git diff --name-only --no-renames HEAD^1 HEAD > changed
#   git show HEAD^1:pyproject.toml > base.toml
#   sh scripts/scan-changed-sandbox.sh <image> <report directory> <directory for trivy> base.toml < changed
#
# A BAD PIN SHOWS ON ITS OWN PULL REQUEST, not first as a `main` that publishes no image. ONLY THERE:
# a flaw published this morning is in every image built today, and would hold up a change that has
# nothing to do with it. The release scans every image it publishes, whatever changed, a push to
# `main` included.
#
# `pyproject.toml` COUNTS, SINCE THE IMAGE INSTALLS WHAT IT NAMES, BUT NOT ITS VERSION LINE: the
# night's own pull requests change that line and nothing else in it, and a new flaw would stop the
# night there. The two files are parsed and compared without it.
#
# The toolbox's CLIs are not started here: CI's opt-in test does that.
set -eu

image=${1:?usage: scan-changed-sandbox.sh <image> <report directory> <directory for trivy> <base pyproject.toml>}
report=${2:?usage: scan-changed-sandbox.sh <image> <report directory> <directory for trivy> <base pyproject.toml>}
bin=${3:?usage: scan-changed-sandbox.sh <image> <report directory> <directory for trivy> <base pyproject.toml>}
base=${4:?usage: scan-changed-sandbox.sh <image> <report directory> <directory for trivy> <base pyproject.toml>}
scripts=$(dirname "$0")

# Exit 0 when the two differ in the version alone. One that cannot be read differs.
only_the_version_moved() {
  python3 -c '
import sys, tomllib
def read(path):
    with open(path, "rb") as file:
        document = tomllib.load(file)
    document["project"].pop("version", None)
    return document
try:
    same = read(sys.argv[1]) == read(sys.argv[2])
except (OSError, KeyError, ValueError):
    same = False
sys.exit(0 if same else 1)' "$base" "$scripts/../pyproject.toml"
}

changed=""
while IFS= read -r path; do
  case "$path" in
    docker/*|scripts/image_scan.py|scripts/scan_sandbox_image.py|scripts/check_sandbox_image.py|\
    scripts/install-trivy.sh|scripts/scan-changed-sandbox.sh) changed=${changed:-$path} ;;
    pyproject.toml) only_the_version_moved || changed=${changed:-$path} ;;
  esac
done
if [ "${GITHUB_EVENT_NAME:-}" != pull_request ]; then
  echo "not scanned: this is no pull request, and the release scans what it publishes"
  exit 0
fi
if [ -z "$changed" ]; then
  echo "not scanned: this pull request changes neither docker/, a dependency nor the scan"
  exit 0
fi
echo "scanning $image: this pull request changes $changed"
[ -x "$bin/trivy" ] || sh "$scripts/install-trivy.sh" "$bin"
PATH="$bin:$PATH" python3 "$scripts/scan_sandbox_image.py" "$image" "$report"
