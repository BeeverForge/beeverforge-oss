#!/bin/sh
# No `node_modules/tar` below the pinned release is left in an image that carries Node (#905).
#
#   sh docker/replace-bundled-tar.sh <root>     every copy under <root>, which is `/` in an image
#
# WHY A SCRIPT AND NOT A NEWER NPM. npm and pnpm BUNDLE their `tar`: it is part of their own
# tarballs, so no install option moves it. MEASURED 2026-12-19: the newest npm releases (11.21.3,
# in Node 24.24.0, and 12.2.3) bundle tar 7.5.22, which has CVE-2026-140242, fixed in 7.5.24. The
# first pnpm 10 with the fixed one was 10.34.10. So each old copy is replaced by the registry's
# 7.5.24, which asks for the same dependencies as 7.5.22. (This said that 10.34.10 stops reading
# `${NPM_TOKEN}` in a project's own `.npmrc`. MEASURED 2026-12-31: 10.34.3 did, so the 10.34.5 the
# images carried before 10.34.11 already ignored it.)
#
# NOT TAR 8, where the other known flaws are fixed: its API is another one, and npm, pacote and
# node-gyp still ask for `tar@^7`. With it `npm pack`, `npm install` and `node-gyp install` fail.
# THE TAR 8 FOLLOW-UP IS TRACKED ON #770 (comment 7874654194, 2026-12-19): when npm and node-gyp
# release a version that takes `tar@^8`, move this pin, or remove this script if the npm the images
# install already bundles tar 8.0.2 or later.
#
# RUN IT AFTER THE LAST `npm install` OF AN IMAGE. It fails the build when a copy below the pin is
# left: one of another major, which 7.5.24 cannot stand in for, or one whose version it cannot
# read. With no old copy it downloads nothing, so the day npm bundles a fixed one this is a check.
#
# The download is checked against the SHA-256 below before a byte of it is unpacked, as
# `docker/install-node.sh` does, so a registry of your own (`NPM_CONFIG_REGISTRY`, npm's own
# variable) need not be trusted. Bumping it is two lines: the version, and the digest of
# https://registry.npmjs.org/tar/-/tar-<version>.tgz. Replacing a copy removes what is nested in it,
# a `node_modules` of its own included: check that the new version asks for nothing the old did not.
set -eu

TAR_VERSION=7.5.24
TAR_SHA256=c6720e7bb10839d1bc01261741b12ec0e5f46d16f15f5e5691ce6bae561d85f6

root=${1:?usage: replace-bundled-tar.sh <root>}

# `<version> <directory>` for each copy under $root below the pin, `unreadable` for a version that
# is not three numbers. `-xdev` keeps it out of /proc and /sys.
below_the_pin() {
  find "$root" -xdev -type f -path '*/node_modules/tar/package.json' | while IFS= read -r manifest; do
    version=$(sed -n 's/^ *"version": *"\([0-9]*\.[0-9]*\.[0-9]*\)".*/\1/p' "$manifest" | head -n 1)
    if [ -z "$version" ]; then
      echo "unreadable ${manifest%/package.json}"
    elif [ "$version" != "$TAR_VERSION" ] && \
         [ "$(printf '%s\n' "$version" "$TAR_VERSION" | sort -V | head -n 1)" = "$version" ]; then
      echo "$version ${manifest%/package.json}"
    fi
  done
}

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

below_the_pin > "$work/old"
grep "^${TAR_VERSION%%.*}\." "$work/old" > "$work/replaceable" || true
if [ -s "$work/replaceable" ]; then
  url="${NPM_CONFIG_REGISTRY:-https://registry.npmjs.org}"
  url="${url%/}/tar/-/tar-$TAR_VERSION.tgz"
  curl -fsSL --retry 3 -o "$work/tar.tgz" "$url"
  got=$(sha256sum "$work/tar.tgz" | cut -d' ' -f1)
  if [ "$got" != "$TAR_SHA256" ]; then
    echo "replace-bundled-tar.sh: $url is not the pinned tar: its SHA-256 is $got, the pin is $TAR_SHA256" >&2
    exit 1
  fi
  while read -r version copy; do
    rm -rf "$copy"
    mkdir -p "$copy"
    tar -xzf "$work/tar.tgz" -C "$copy" --strip-components=1 --no-same-owner
    echo "$copy: tar $version replaced by $TAR_VERSION (SHA-256 $TAR_SHA256)"
  done < "$work/replaceable"
fi

below_the_pin > "$work/left"
if [ -s "$work/left" ]; then
  echo "replace-bundled-tar.sh: tar below $TAR_VERSION is left under $root (its version, then where):" >&2
  cat "$work/left" >&2
  exit 1
fi
echo "no node_modules/tar below $TAR_VERSION under $root"
