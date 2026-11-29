"""#754: the worker and sandbox images run one pinned, checksum-verified Node.js release, and no
distribution Node package, proven by breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/754_the_images_run_one_pinned_node.py

The guard reads the RUN instructions as the shell splits them and executes the script, so a
package or a script named in a comment or an `echo` satisfies none of it. The claims:

  1. the distribution's nodejs/npm come back into the worker or the base (rows 1-2), or only
     libnode/node-* do (row 3);
  2. a stage runs npm with no pinned Node installed first: the call is removed, echoed, moved after
     the first npm, or left only in a comment (rows 4-7);
  3. the toolbox goes back to a Node image of its own (row 8);
  4. the script stops checking the download, or checks it after unpacking (rows 9-10);
  5. the script pins two releases, or a digest nodejs.org does not publish (rows 11-12);
  6. an unknown architecture falls through to a default instead of being refused (row 13).
"""

TEST = "tests/test_the_images_run_one_pinned_node_and_no_distribution_node.py"

WORKER = "docker/worker.Dockerfile"
BASE = "docker/base-python.Dockerfile"
SCRIPT = "docker/install-node.sh"

_TOOLBOX_INSTALL = ("ca-certificates curl ripgrep \\\n    && rm -rf /var/lib/apt/lists/*\n"
                    "RUN sh /tmp/install-node.sh /usr/local && rm /tmp/install-node.sh\n")
_BASE_INSTALL = "RUN sh /tmp/install-node.sh /usr/local && rm /tmp/install-node.sh\n"

MUTATIONS = [
    ("TODAY'S DEFECT: the worker installs Debian's nodejs and npm again", WORKER,
     "--no-install-recommends gh \\\n", "--no-install-recommends gh nodejs npm \\\n"),
    ("TODAY'S DEFECT: the base installs Debian's nodejs and npm again", BASE,
     "      git curl ca-certificates make build-essential \\\n",
     "      git curl ca-certificates make build-essential nodejs npm \\\n"),
    ("only a libnode and a node-* module come back, with a version pinned", BASE,
     "      git curl ca-certificates make build-essential \\\n",
     "      git curl ca-certificates make build-essential libnode115=20.19.2 node-undici \\\n"),
    ("the base installs no Node before its npm", BASE, _BASE_INSTALL, ""),
    ("the base only echoes the install", BASE, _BASE_INSTALL,
     "RUN echo sh /tmp/install-node.sh /usr/local\n"),
    ("the base only names the install in a comment", BASE, _BASE_INSTALL,
     "# RUN sh /tmp/install-node.sh /usr/local\n"),
    ("the toolbox installs its Node after its first npm", WORKER, _TOOLBOX_INSTALL
     + "\nRUN npm install -g --prefix /toolbox/pkg \"$HARNESS_CLAUDE\" \"$HARNESS_CODEX\" "
     "\"$HARNESS_KIMI\"\n",
     "ca-certificates curl ripgrep \\\n    && rm -rf /var/lib/apt/lists/*\n"
     "\nRUN npm install -g --prefix /toolbox/pkg \"$HARNESS_CLAUDE\" \"$HARNESS_CODEX\" "
     "\"$HARNESS_KIMI\"\nRUN sh /tmp/install-node.sh /usr/local\n"),
    ("the toolbox is built FROM a Node image again", WORKER,
     "FROM debian:bookworm-slim AS toolbox\n", "FROM node:24-bookworm-slim AS toolbox\n"),
    ("the download is unpacked whatever its digest", SCRIPT,
     'if [ "$got" != "$pinned" ]; then\n', 'if false; then\n'),
    ("the digest is checked only after the tarball is unpacked", SCRIPT,
     'got=$(sha256sum "$work/$file" | cut -d\' \' -f1)\n',
     'mkdir -p "$prefix" && tar -xzf "$work/$file" -C "$prefix" --strip-components=1\n'
     'got=$(sha256sum "$work/$file" | cut -d\' \' -f1)\n'),
    ("the arm64 tarball is another release", SCRIPT,
     '"$NODE_SHA256_ARM64" "$(tarball arm64)"',
     '"$NODE_SHA256_ARM64" "node-v24.22.2-linux-arm64.tar.gz"'),
    ("the x64 pin is a digest nodejs.org does not publish", SCRIPT,
     "NODE_SHA256_X64=061ec3e3", "NODE_SHA256_X64=161ec3e3"),
    ("an architecture with no pin falls through to x64", SCRIPT,
     "  amd64|x86_64) platform=x64;", "  *) platform=x64;"),
]
