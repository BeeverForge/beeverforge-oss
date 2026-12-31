#!/bin/sh
# Publish an image from the OCI layouts that were scanned, one per architecture, byte for byte.
#
#   TAGS="<repository>:v1.2.3
#   <repository>:1.2" sh scripts/publish-scanned-image.sh <repository> <layout directory>...
#
# NOT A SECOND BUILD: it would run `apt-get upgrade` again and publish an image nobody scanned. Each
# layout is copied under its own digest, its SBOM and provenance with it, and the tags are written
# last, over all of them: a copy that fails leaves no tag. Under GitHub Actions the digest of the
# whole image is the step's output `digest`.
set -eu

repository=${1:?usage: TAGS=... publish-scanned-image.sh <repository> <layout directory>...}
shift
[ "$#" -gt 0 ] || { echo "publish-scanned-image.sh: no layout to publish" >&2; exit 2; }
[ -n "${TAGS:-}" ] || { echo "publish-scanned-image.sh: TAGS names no tag to publish" >&2; exit 2; }

# ALL OF THEM BEFORE THE FIRST COPY: a layout that is not here was handed on by a run too long ago.
for layout in "$@"; do
  [ -f "$layout/index.json" ] || {
    echo "publish-scanned-image.sh: there is no scanned image at $layout. The run keeps what it" \
         "scanned for some days only (release.yml, retention-days): re-run all of its jobs, not" \
         "the failed ones alone" >&2
    exit 1
  }
done

sources=""
for layout in "$@"; do
  digest=$(python3 -c '
import json, sys
[image] = json.load(open(sys.argv[1] + "/index.json"))["manifests"]
print(image["digest"])' "$layout")
  skopeo copy --all --preserve-digests "oci:$layout" "docker://$repository@$digest"
  sources="$sources $repository@$digest"
done

tags=""
for tag in $TAGS; do tags="$tags --tag $tag"; done
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
# shellcheck disable=SC2086  # one word per reference: none holds a space
docker buildx imagetools create --metadata-file "$work/created.json" $tags $sources
# FROM WHAT WAS PUSHED, and not by asking the registry what a tag holds: another run may have moved it
digest=$(python3 -c '
import json, sys
print(json.load(open(sys.argv[1]))["containerimage.descriptor"]["digest"])' "$work/created.json")
echo "published $repository@$digest as$tags"
if [ -n "${GITHUB_OUTPUT:-}" ]; then echo "digest=$digest" >> "$GITHUB_OUTPUT"; fi
