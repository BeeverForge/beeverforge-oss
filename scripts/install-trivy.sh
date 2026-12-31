#!/bin/sh
# The pinned Trivy, the scanner of the release's sandbox image, put in a directory.
#
#   sh scripts/install-trivy.sh <directory>
#
# A PINNED SHA-256 AND NO THIRD-PARTY ACTION: the scan decides whether a release is published, so
# the scanner is the one written below or none. Bumping it is three lines, the version and its two
# digests, from https://github.com/aquasecurity/trivy/releases/download/v<version>/trivy_<version>_checksums.txt.
set -eu

TRIVY_VERSION=0.76.2
TRIVY_SHA256_AMD64=bc0fc726e017b8927a62b2d3531d7a84ee01769daf5c99ed866dced54089fdbf
TRIVY_SHA256_ARM64=ab9d51f86e6a5fb936f605faff6b593ac51bc378fff4d3e8b9d58358b9c367c3

into=${1:?usage: install-trivy.sh <directory>}
system=$(uname -s)
if [ "$system" != Linux ]; then
  echo "install-trivy.sh: this is Trivy's Linux program, and this machine runs $system: install Trivy $TRIVY_VERSION as https://trivy.dev says, or run this on Linux" >&2
  exit 1
fi
case "$(uname -m)" in
  x86_64|amd64) platform=64bit; pinned=$TRIVY_SHA256_AMD64 ;;
  aarch64|arm64) platform=ARM64; pinned=$TRIVY_SHA256_ARM64 ;;
  *) echo "install-trivy.sh: Trivy is pinned for amd64 and arm64, not for '$(uname -m)'" >&2; exit 1 ;;
esac

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
url=https://github.com/aquasecurity/trivy/releases/download/v$TRIVY_VERSION/trivy_${TRIVY_VERSION}_Linux-$platform.tar.gz
curl -fsSL --retry 3 -o "$work/trivy.tar.gz" "$url"
got=$(sha256sum "$work/trivy.tar.gz" | cut -d' ' -f1)
if [ "$got" != "$pinned" ]; then
  echo "install-trivy.sh: $url is not the pinned Trivy: its SHA-256 is $got, the pin is $pinned" >&2
  exit 1
fi
mkdir -p "$into"
tar -xzf "$work/trivy.tar.gz" -C "$into" trivy
echo "Trivy $TRIVY_VERSION (SHA-256 $pinned) installed in $into"
