"""The Node installer must offer both Linux architectures the same patched release."""

import re
import subprocess

from packaging.version import Version

from tests import dockerfiles


def test_both_node_archives_include_the_december_2026_security_fixes():
    script = dockerfiles.DOCKER / "install-node.sh"
    lines = subprocess.check_output(["sh", str(script), "--print"], text=True).splitlines()
    assert len(lines) == 2
    pins = {}
    for line in lines:
        match = re.fullmatch(r"([a-f0-9]{64})  node-v(\d+\.\d+\.\d+)-linux-(arm64|x64)\.tar\.gz", line)
        assert match, line
        digest, version, arch = match.groups()
        pins[arch] = (Version(version), digest)
    assert set(pins) == {"arm64", "x64"}
    assert pins["arm64"][0] == pins["x64"][0] >= Version("24.24.0")
    assert pins["arm64"][1] != pins["x64"][1]
