#!/bin/sh
# The ONE Node.js release every image that runs Node carries (#754).
#
#   sh docker/install-node.sh <prefix>     unpack the pinned release under <prefix> (bin/node, …)
#   sh docker/install-node.sh --print      the pins, in SHASUMS256.txt's own format
#
# WHY NOT THE DISTRIBUTION'S. The worker and the sandbox's base installed Debian's `nodejs` and
# `npm`; `npm` alone pulls `libnode*` and several hundred `node-*` modules, and a scan of either
# image reported many HIGH findings in those packages and one CRITICAL (the distribution's
# undici), most with no fixed version published. Nothing in the images needs Debian's Node: the
# CLIs installed with npm need A Node, and one pinned release serves every one of them. The
# toolbox's Node came from a floating `node:20-slim`, a second Node of another version; it now
# comes from here too.
#
# WHY A PINNED SHA-256 AND NOT ONLY HTTPS. The tarball is checked against the digest written
# below, taken from nodejs.org's SHASUMS256.txt for this release, before a byte of it is
# unpacked; `tests/test_the_images_run_one_pinned_node_and_no_distribution_node.py` checks these
# lines against the published file. So `NODE_DIST` may name a mirror of your own (a network that
# cannot reach nodejs.org) without trusting it: a mirror serving another file is refused.
#
# Bumping Node is three lines: the version and its two digests, from
# https://nodejs.org/dist/<version>/SHASUMS256.txt.
set -eu

NODE_VERSION=v24.22.3
NODE_SHA256_X64=061ec3e3062115705b56b51fa9cc330ab50d34b6969387d4e4b1a50c6809acc2
NODE_SHA256_ARM64=261af2af250dfd7e9f25cf151d1b2713a0adf8f10a9ad116c4947f68627affe8

tarball() { printf 'node-%s-linux-%s.tar.gz' "$NODE_VERSION" "$1"; }

if [ "${1:-}" = "--print" ]; then
  printf '%s  %s\n' "$NODE_SHA256_ARM64" "$(tarball arm64)" "$NODE_SHA256_X64" "$(tarball x64)"
  exit 0
fi
prefix=${1:?usage: install-node.sh <prefix> | --print}

# TARGETARCH is what BuildKit names the platform being built; `uname -m` answers the same inside
# an emulated build, and is the fallback outside one.
arch=${TARGETARCH:-$(uname -m)}
case "$arch" in
  amd64|x86_64) platform=x64; pinned=$NODE_SHA256_X64 ;;
  arm64|aarch64) platform=arm64; pinned=$NODE_SHA256_ARM64 ;;
  *) echo "install-node.sh: Node.js $NODE_VERSION is pinned for amd64 and arm64, not for '$arch'" >&2
     exit 1 ;;
esac

dist=${NODE_DIST:-https://nodejs.org/dist}
file=$(tarball "$platform")
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

curl -fsSL --retry 3 -o "$work/$file" "$dist/$NODE_VERSION/$file"
got=$(sha256sum "$work/$file" | cut -d' ' -f1)
if [ "$got" != "$pinned" ]; then
  echo "install-node.sh: $dist/$NODE_VERSION/$file is not the pinned Node.js release: its SHA-256 is $got, the pin is $pinned" >&2
  exit 1
fi

mkdir -p "$prefix"
tar -xzf "$work/$file" -C "$prefix" --strip-components=1 --no-same-owner \
  --exclude="node-$NODE_VERSION-linux-$platform/CHANGELOG.md" \
  --exclude="node-$NODE_VERSION-linux-$platform/README.md" \
  --exclude="node-$NODE_VERSION-linux-$platform/LICENSE"
mkdir -p "$prefix/share/doc/nodejs"
tar -xzf "$work/$file" -O "node-$NODE_VERSION-linux-$platform/LICENSE" > "$prefix/share/doc/nodejs/LICENSE"

installed=$("$prefix/bin/node" --version)
if [ "$installed" != "$NODE_VERSION" ]; then
  echo "install-node.sh: $prefix/bin/node answers $installed, not the pinned $NODE_VERSION" >&2
  exit 1
fi
echo "Node.js $installed (SHA-256 $pinned) installed under $prefix"
