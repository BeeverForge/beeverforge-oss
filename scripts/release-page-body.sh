#!/bin/sh
# A release's GitHub page: how to install THIS release, which images it published, and its notes.
#
#   WHEEL_PUBLISHED=true sh scripts/release-page-body.sh <tag>      (writes it to stdout)
#
# THE INSTALL LINE DEPENDS ON WHAT THE TAG IS (#531). A final release (`v0.5.0`) is installed by the
# one-line install, `curl -fsSL https://beeverforge.com/install.sh | sh`, because that resolves
# the latest final release. A candidate (a tag with a hyphen, `v0.5.0-rc.1`) is a pre-release, and
# nothing that resolves "the latest" ever reaches it, by design (docs/RELEASING.md): it is
# installed only by naming it. The page used to print the one-line install for every tag, so
# v0.5.0-rc.1's page told its testers to install v0.4.2, until the release manager corrected it by
# hand.
#
# THE WHEEL IS NAMED ONLY WHEN THIS RUN PUBLISHES IT. Publishing to PyPI is gated on the
# repository variable PYPI_TRUSTED_PUBLISHER, and the workflow passes the gate as WHEEL_PUBLISHED: a
# page promising a wheel the same run declined to publish would send its reader to a 404.
#
# A SCRIPT THE SUITE RUNS, for the reason `scripts/collect-release-assets.sh` gives: a `run:` or
# `body:` block in the workflow can only be executed by tagging.
# `tests/test_a_release_page_tells_how_to_install_what_it_is.py` runs it for both kinds of tag.

# THE NOTES COME LAST (#517): a final's section of CHANGELOG.md, a candidate's fragments as they
# stand, both written by `scripts/release_notes.py page <tag>`. See the end of this file.

# THE PROSE IS NOT WRAPPED: a release page renders a newline inside a paragraph as a line break.

set -eu

tag=${1:?usage: sh scripts/release-page-body.sh <tag>}
repo="https://github.com/BeeverForge/beeverforge-oss"
# shellcheck disable=SC2016  # the backticks are Markdown, not a command substitution
fence='```'

case "$tag" in
    v[0-9]*) ;;
    *) echo "release-page-body.sh: '$tag' is not a version tag (v<x.y.z>…)" >&2; exit 2 ;;
esac

case "$tag" in
    *-*)
        # the version this candidate leads to, `v0.5.0-rc.1` → `0.5.0`, which names its tracking issue
        final=${tag#v}
        final=${final%%-*}
        cat <<EOF
### Install this release candidate

**This is a pre-release, for testing.** The one-line install keeps installing the latest final release. To install this candidate, name it:

${fence}bash
curl -fsSL ${repo}/releases/download/${tag}/install.sh -o install.sh
sh install.sh --version ${tag}
${fence}

To upgrade an existing installation to it (every value in \`.env.compose\` is kept; only the pinned version moves):

${fence}bash
sh install.sh --version ${tag} --dir <the installation's directory> --force
${fence}

Going back to the last final release is the same command with its tag, and it is not rehearsed: take a backup of the installation first.

What to test, and where to report it: the tracking issue **Release ${final}** in [this repository's issues](${repo}/issues?q=is%3Aissue+in%3Atitle+%22Release+${final}%22).
EOF
        # PyPI's spelling of a candidate: `v0.5.0-rc.1` is published as `0.5.0rc1`
        wheel=$(printf '%s\n' "${tag#v}" | sed -n 's/^\([0-9][0-9.]*\)-rc\.\([0-9][0-9]*\)$/\1rc\2/p')
        if [ -n "$wheel" ] && [ "${WHEEL_PUBLISHED:-false}" = true ]; then
            # shellcheck disable=SC2016  # Markdown backticks, printed as they are
            printf '\nThe wheel: `pip install beeverforge==%s`.\n' "$wheel"
        fi
        ;;
    *)
        cat <<EOF
### Install

${fence}bash
curl -fsSL https://beeverforge.com/install.sh | sh
${fence}

Re-running the installer with \`--force\` is the upgrade path: every value in \`.env.compose\` is kept, credentials included, and only the pinned version moves.
EOF
        ;;
esac

cat <<EOF

Images published for this tag (\`linux/amd64\`, \`linux/arm64\`):

- \`ghcr.io/beeverforge/beeverforge-worker:${tag}\`
- \`ghcr.io/beeverforge/beeverforge-sandbox:${tag}\`
- \`ghcr.io/beeverforge/beeverforge-cli:${tag}\`
EOF

# THE PANEL THIS RELEASE WAS TESTED WITH (BeeverForge/beeverforge-panel#9, ADR-0059 D4). This
# release does not publish it: BeeverForge/beeverforge-panel's release does, and the compose file
# names it by digest. The suite pulls that digest and serves through it on every pull request and
# on `main` (`tests/test_the_panel_image_the_compose_file_pins_answers_in_front_of_the_core.py`),
# and a release is cut from a `main` whose CI is green, so the reference read here, from the very
# file this release attaches, is the one it was tested with. Read from the file, never written here:
# a second copy is the one that would go stale.
compose="$(dirname "$0")/../docker-compose.yml"
panel=$(sed -n 's#^[[:space:]]*image:[[:space:]]*\(ghcr\.io/beeverforge/beeverforge-panel:[^[:space:]]*\)[[:space:]]*$#\1#p' "$compose" | head -n 1)
if [ -n "$panel" ]; then
    cat <<EOF

The panel this release was tested with, which \`docker-compose.yml\` starts when \`.env.compose\` turns it on, published by [BeeverForge/beeverforge-panel](https://github.com/BeeverForge/beeverforge-panel):

- \`${panel}\`
EOF
else
    printf '\n%s\n' "This release's compose file names no panel image."
fi

cat <<EOF

Verify the assets below with \`sha256sum -c SHA256SUMS --ignore-missing\`.
EOF

# THE NOTES OF THIS RELEASE, UNDER HOW TO INSTALL IT (#517). A final's are its section of
# CHANGELOG.md, which its version pull request assembled from the fragments its pull requests
# carried; a candidate's are those fragments as they stand, so whoever tests it reads what changed.
# NEVER A REASON TO FAIL THE RUN: by this step the images are published under the tag, and a
# failed release job burns the version (docs/RELEASING.md, "When a release goes wrong"). So a page
# without its notes says so, and the release manager adds them by hand.
printf '\n'
python3 "$(dirname "$0")/release_notes.py" page "$tag" \
    || echo "The notes of this release could not be written here: the release manager adds them to this page by hand."
