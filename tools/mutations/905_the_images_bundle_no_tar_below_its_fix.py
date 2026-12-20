"""#905: the images that carry Node carry no bundled `tar` below the release with the fix.

Run:  .venv/bin/python tools/mutate.py tools/mutations/905_the_images_bundle_no_tar_below_its_fix.py

The claims:

  1. each of the three images runs the replacement (rows 1-3), over the whole image (row 4) and
     after the last thing that brings a Node package in (row 5);
  2. the pin has the fix (row 6) and the download is checked against it (row 7);
  3. every copy below the pin is seen, whoever bundles it (row 8), is compared as a version and not
     as text (row 9) and is replaced whole (row 10);
  4. a copy that cannot be replaced is left as it is (row 11) and fails the build (rows 12-13);
  5. CI builds the base, worker and sandbox images and hands worker and sandbox to the opt-in test
     (rows 14-19).
"""

TEST = "tests/test_the_images_bundle_no_tar_below_its_fix.py"

BASE = "docker/base-python.Dockerfile"
SANDBOX = "docker/sandbox.Dockerfile"
WORKER = "docker/worker.Dockerfile"
SCRIPT = "docker/replace-bundled-tar.sh"
CI = ".github/workflows/ci.yml"

_RUN = "RUN sh /tmp/replace-bundled-tar.sh / && rm /tmp/replace-bundled-tar.sh\n"
_CLAUDE = "RUN npm install -g @anthropic-ai/claude-code@2.1.328\n"

MUTATIONS = [
    ("the base keeps what npm and pnpm bundle", BASE, _RUN, ""),
    ("the sandbox trusts whichever base it is built on", SANDBOX, _RUN,
     "# " + _RUN),
    ("the worker only says it replaces them", WORKER, _RUN,
     "RUN echo sh /tmp/replace-bundled-tar.sh /\n"),
    ("the worker looks under /usr/local alone, not at the toolbox", WORKER, _RUN,
     "RUN sh /tmp/replace-bundled-tar.sh /usr/local && rm /tmp/replace-bundled-tar.sh\n"),
    ("the base installs a Node package after the replacement", BASE, _RUN, _RUN + _CLAUDE),
    ("the pin is the release npm already bundles", SCRIPT,
     "TAR_VERSION=7.5.24\n", "TAR_VERSION=7.5.22\n"),
    ("the download is unpacked whatever its digest", SCRIPT,
     'if [ "$got" != "$TAR_SHA256" ]; then\n', "if false; then\n"),
    ("only npm's own copy is looked for", SCRIPT,
     "-path '*/node_modules/tar/package.json'", "-path '*/npm/node_modules/tar/package.json'"),
    ("versions are compared as text, where 7.10.0 sorts below 7.5.24", SCRIPT,
     "| sort -V | head -n 1)", "| sort | head -n 1)"),
    ("the new release is unpacked over the old one's files", SCRIPT,
     '    rm -rf "$copy"\n', ""),
    ("a copy of another major is replaced by 7.5.24", SCRIPT,
     'grep "^${TAR_VERSION%%.*}\\." "$work/old"', 'cat "$work/old"'),
    ("a copy that is left does not fail the build", SCRIPT,
     '  cat "$work/left" >&2\n  exit 1\n', '  cat "$work/left" >&2\n'),
    ("a version the script cannot read counts as fixed", SCRIPT,
     '      echo "unreadable ${manifest%/package.json}"\n', "      :\n"),
    ("CI builds no base image for the sandbox to come from", CI,
     "          docker build -t beeverforge-ci-base:local -f docker/base-python.Dockerfile .\n", ""),
    ("CI builds no worker image for the opt-in test", CI,
     "          docker build -t beeverforge-ci-worker:local --build-arg EMBED_MODEL=none "
     "-f docker/worker.Dockerfile .\n", ""),
    ("CI builds no sandbox image for the opt-in test", CI,
     "          docker build -t beeverforge-ci-sandbox:local --build-arg "
     "BEEVERFORGE_BASE_IMAGE=beeverforge-ci-base:local -f docker/sandbox.Dockerfile .\n", ""),
    ("CI builds the sandbox on a base other than the one built beside it", CI,
     "BEEVERFORGE_BASE_IMAGE=beeverforge-ci-base:local",
     "BEEVERFORGE_BASE_IMAGE=ghcr.io/beeverforge/beeverforge-base:main"),
    ("CI does not hand the worker image to the opt-in test", CI,
     "          TEST_WORKER_IMAGE: beeverforge-ci-worker:local\n", ""),
    ("CI does not hand the sandbox image to the opt-in test", CI,
     "          TEST_SANDBOX_IMAGE: beeverforge-ci-sandbox:local\n", ""),
]
