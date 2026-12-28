"""Run with tools/mutate.py from 3fa4c123^."""

TEST = "tests/test_both_node_archives_include_the_security_fixes.py"
SCRIPT = "docker/install-node.sh"
MUTATIONS = [
    ("Revert to the previous Node release", SCRIPT, "NODE_VERSION=v24.24.0",
     "NODE_VERSION=v24.22.3"),
    ("Print only x64 archives", SCRIPT, "$(tarball arm64)", "$(tarball x64)"),
    ("Give both architectures the same digest", SCRIPT,
     '"$NODE_SHA256_ARM64" "$(tarball arm64)"', '"$NODE_SHA256_X64" "$(tarball arm64)"'),
]
