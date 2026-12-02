"""The worker and sandbox images run one pinned, checksum-verified Node.js release, and carry none
of the distribution's Node packages (#754).

The worker installed Debian's `nodejs` and `npm` from apt, and the sandbox's base did the same.
`npm` alone pulls several hundred `node-*` modules and `libnode*` with it, and a vulnerability scan
of either image reported many HIGH findings in those packages, one of them CRITICAL (the
distribution's undici), most with no fixed version published. Nothing in the images needs them:
the npm-installed CLIs need A Node, not Debian's. The toolbox stage, meanwhile, took its Node from
a floating `node:20-slim`, a second Node of another version.

So every stage that runs Node installs it from `docker/install-node.sh`, which pins ONE release of
nodejs.org's and refuses a tarball whose SHA-256 is not the one it pins. The guards below read the
RUN instructions as the shell splits them (`tests/dockerfiles.py::stage_runs`), so a package or a
script named in a comment or an `echo` satisfies none of them, and they EXECUTE the script.

The last test is opt-in: it runs the BUILT images, named by `TEST_WORKER_IMAGE` and
`TEST_SANDBOX_IMAGE`, and asks each Node consumer for its version. It skips without them or
without a Docker daemon.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import shutil
import subprocess
import tarfile
import urllib.error
import urllib.request

import pytest

from tests import claude_cli_output as cli
from tests import dockerfiles

ROOT = dockerfiles.ROOT
SCRIPT = ROOT / "docker" / "install-node.sh"

#: The images this issue is about, and the one the sandbox is built FROM.
NODE_IMAGES = ("worker", "base-python", "sandbox")
#: What the sandbox inherits its Node from: the image `base-python.Dockerfile` builds.
BASE_IMAGE_NAME = "beeverforge-base"


def _is_distribution_node(package: str) -> bool:
    return package in {"nodejs", "npm"} or package.startswith(("libnode", "node-"))


def _runs_node(words: list[str]) -> bool:
    return words[0] in {"node", "npm", "npx"} or any(
        re.search(r"\bcommand -v (node|npm|npx)\b", w) for w in words)


def _installs_the_pinned_node(words: list[str]) -> bool:
    """`sh <…>/install-node.sh <prefix>`, executed — not echoed, not printed."""
    if words[0].endswith("/install-node.sh"):
        return len(words) > 1 and not words[1].startswith("-")
    return (words[0] in {"sh", "/bin/sh"} and len(words) > 2
            and words[1].endswith("install-node.sh") and not words[2].startswith("-"))


def _script(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    if not shutil.which("sha256sum") or not shutil.which("curl"):
        pytest.skip("this executes docker/install-node.sh, which needs sha256sum and curl")
    return subprocess.run(["sh", str(SCRIPT), *args], capture_output=True, text=True, timeout=60,
                          env={**os.environ, **(env or {})})


def _pins() -> dict[str, str]:
    """`{tarball name: SHA-256}`, as the script itself prints them."""
    printed = _script("--print")
    assert printed.returncode == 0, printed.stderr
    lines = printed.stdout.splitlines()
    pins = dict(reversed(re.fullmatch(r"([0-9a-f]{64})  (\S+)", ln).groups()) for ln in lines)
    assert len(pins) == len(lines) == 2, printed.stdout
    return pins


def _pinned_version() -> str:
    versions = {re.fullmatch(r"node-(v\d+\.\d+\.\d+)-linux-(x64|arm64)\.tar\.gz", name).group(1)
                for name in _pins()}
    assert len(versions) == 1, f"the script pins more than one Node release: {sorted(versions)}"
    return versions.pop()


# ── the Dockerfiles ──────────────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("name", NODE_IMAGES)
def test_no_stage_installs_the_distributions_node(name):
    for ref, stage, commands in dockerfiles.stage_runs(dockerfiles.DOCKER / f"{name}.Dockerfile"):
        found = sorted(p for p in dockerfiles.apt_installs(commands) if _is_distribution_node(p))
        assert not found, (
            f"{name}.Dockerfile stage `{stage or ref}` installs the distribution's {found}; Node "
            f"comes from docker/install-node.sh")


@pytest.mark.parametrize("name", NODE_IMAGES)
def test_every_stage_that_runs_node_installs_the_pinned_release_first(name):
    for ref, stage, commands in dockerfiles.stage_runs(dockerfiles.DOCKER / f"{name}.Dockerfile"):
        assert not ref.startswith("node:"), (
            f"{name}.Dockerfile stage `{stage or ref}` is built FROM {ref}, a Node of its own "
            f"beside the pinned one")
        uses = [i for i, words in enumerate(commands) if _runs_node(words)]
        if not uses:
            continue
        if dockerfiles.compose_image_name(ref) == BASE_IMAGE_NAME:
            continue  # it inherits the base's Node, which this same test holds for base-python
        installs = [i for i, words in enumerate(commands) if _installs_the_pinned_node(words)]
        assert installs and min(installs) < min(uses), (
            f"{name}.Dockerfile stage `{stage or ref}` runs `{' '.join(commands[min(uses)][:3])}` "
            f"without installing the pinned Node first")


def test_the_sandbox_takes_its_node_from_the_base_image():
    assert dockerfiles.compose_image_name(dockerfiles.base_of("sandbox")) == BASE_IMAGE_NAME


# ── the script ───────────────────────────────────────────────────────────────────────────────────


def test_the_script_pins_one_release_for_both_platforms():
    pins = _pins()
    version = _pinned_version()
    assert set(pins) == {f"node-{version}-linux-{a}.tar.gz" for a in ("x64", "arm64")}


def test_a_tarball_that_is_not_the_pinned_one_is_refused_and_nothing_is_installed(tmp_path):
    """The download is checked before a byte of it is unpacked. A tarball that IS a working Node
    layout, so only the checksum can stop it."""
    version = _pinned_version()
    dist = tmp_path / "dist" / version
    dist.mkdir(parents=True)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        node = f"#!/bin/sh\necho {version}\n".encode()
        info = tarfile.TarInfo(f"node-{version}-linux-x64/bin/node")
        info.size, info.mode = len(node), 0o755
        tar.addfile(info, io.BytesIO(node))
    planted = buffer.getvalue()
    (dist / f"node-{version}-linux-x64.tar.gz").write_bytes(planted)
    prefix = tmp_path / "prefix"

    done = _script(str(prefix), env={"NODE_DIST": (tmp_path / "dist").as_uri(),
                                     "TARGETARCH": "amd64"})

    assert done.returncode != 0, done.stdout
    assert "SHA-256" in done.stderr and hashlib.sha256(planted).hexdigest() in done.stderr, (
        done.stderr)
    assert not (prefix / "bin" / "node").exists(), "the refused tarball was unpacked anyway"


def test_an_architecture_with_no_pin_is_refused_by_name(tmp_path):
    done = _script(str(tmp_path / "prefix"), env={"TARGETARCH": "riscv64"})
    assert done.returncode != 0
    assert "riscv64" in done.stderr, done.stderr


@pytest.mark.network
def test_the_pins_are_the_ones_nodejs_org_publishes():
    version = _pinned_version()
    url = f"https://nodejs.org/dist/{version}/SHASUMS256.txt"
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            published = response.read().decode()
    except (urllib.error.URLError, OSError) as error:
        pytest.skip(f"nodejs.org cannot be read from here ({error})")
    lines = set(published.splitlines())
    for name, digest in _pins().items():
        assert f"{digest}  {name}" in lines, f"{name}: nodejs.org publishes another SHA-256"


# ── the built images, opt-in ─────────────────────────────────────────────────────────────────────

#: What a `TEST_*_IMAGE` image must answer: `(label, shell command, what its output must hold)`.
#: `{v}` is the pinned version. Every Node consumer the image carries, and OCR beside them.
WORKER_ASKS = (
    ("node", "node --version", "{v}"),
    ("npm", "npm --version", ""),
    ("npx", "npx --version", ""),
    ("the preflight claude", "claude --version", cli.PINNED),
    ("the toolbox's node", "/opt/beeverforge-toolbox/runtime/bin/node --version", "{v}"),
    ("the toolbox's claude", "/opt/beeverforge-toolbox/claude --version", cli.PINNED),
    ("the toolbox's codex", "/opt/beeverforge-toolbox/codex --version", "0.146.0"),
    ("the toolbox's kimi", "/opt/beeverforge-toolbox/kimi --version", "0.31.1"),
    ("the toolbox's opencode", "/opt/beeverforge-toolbox/opencode --version", "1.18.13"),
    ("tesseract", "tesseract --list-langs 2>&1", "por"),
    ("pdftoppm", "pdftoppm -v 2>&1", "pdftoppm"),
    ("gh", "gh --version", "gh version"),
)
SANDBOX_ASKS = (
    ("node", "node --version", "{v}"),
    ("npm", "npm --version", ""),
    ("npx", "npx --version", ""),
    ("pnpm", "pnpm --version", "10.14.0"),
    ("yarn", "yarn --version", "1.22.22"),
    ("claude", "claude --version", cli.PINNED),
    ("the toolchain record", "cat /etc/beeverforge-toolchain", "node={v}"),
)
#: `dpkg-query` over every installed package, one name per line.
_PACKAGES = "dpkg-query -W -f '${Package}\\n'"
#: The toolbox is baked at `-src` and copied to `/opt/beeverforge-toolbox` on first boot; its
#: wrappers name the second path absolutely, so the check links one to the other.
_TOOLBOX_LINK = ("[ -e /opt/beeverforge-toolbox ] || "
                 "ln -s /opt/beeverforge-toolbox-src /opt/beeverforge-toolbox")


def _a_daemon_answers() -> bool:
    try:
        daemon = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"],
                                capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return daemon.returncode == 0


def _in(image: str, script: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "--user", "0", "-e", "HOME=/tmp",
         "--entrypoint", "sh", image, "-c", script],
        capture_output=True, text=True, timeout=300)


@pytest.mark.slow
@pytest.mark.xdist_group("docker")
@pytest.mark.parametrize("variable, asks", [("TEST_WORKER_IMAGE", WORKER_ASKS),
                                            ("TEST_SANDBOX_IMAGE", SANDBOX_ASKS)],
                         ids=["worker", "sandbox"])
def test_the_built_image_runs_every_node_consumer_on_the_pinned_node(variable, asks):
    image = os.environ.get(variable)
    if not image:
        pytest.skip(f"set {variable} to a built image to run its Node consumers")
    if not _a_daemon_answers():
        pytest.skip(f"no Docker daemon answers, so {variable}={image} cannot be run")
    packages = _in(image, _PACKAGES)
    assert packages.returncode == 0, packages.stderr
    carried = sorted(p for p in packages.stdout.split() if _is_distribution_node(p))
    assert not carried, f"{image} carries the distribution's {carried}"

    version = _pinned_version()

    failures = []
    for label, command, expected in asks:
        ran = _in(image, f"{_TOOLBOX_LINK} && {command}")
        want = expected.format(v=version)
        if ran.returncode != 0 or want not in ran.stdout:
            failures.append(f"{label}: `{command}` exited {ran.returncode}, said "
                            f"{(ran.stdout + ran.stderr).strip()[-300:]!r}, wanted {want!r}")
    assert not failures, f"{image}:\n" + "\n".join(failures)
