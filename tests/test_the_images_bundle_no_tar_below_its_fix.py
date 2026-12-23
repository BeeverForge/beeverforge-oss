"""No image that carries Node carries a bundled `tar` with a flaw a release npm can use fixes (#905).

npm and pnpm ship a copy of node-tar inside their own packages. The worker and the sandbox carried
7.5.22 (npm's) and the sandbox 7.4.3 besides (pnpm's), and an image scan failed on both: a HIGH
finding, CVE-2026-140242, fixed in 7.5.24. MEASURED 2026-12-19: no npm release bundles a fixed one.

So `docker/replace-bundled-tar.sh` puts the registry's 7.5.24 in place of each old copy, checked
against a pinned SHA-256, and fails the build when a copy below it is left. These EXECUTE it, over a
folder laid out as the images are and a registry that is a folder too, and read the Dockerfiles'
instructions for where it runs: after everything that brings a Node package in.

The last test is opt-in: it runs the BUILT images, named by `TEST_WORKER_IMAGE` and
`TEST_SANDBOX_IMAGE`, and packs and installs with the replaced copies.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import pathlib
import re
import shlex
import shutil
import subprocess
import tarfile
import urllib.error
import urllib.request

import pytest
import yaml
from packaging.version import Version

from tests import dockerfiles

ROOT = dockerfiles.ROOT
SCRIPT = ROOT / "docker" / "replace-bundled-tar.sh"
CI = ROOT / ".github" / "workflows" / "ci.yml"

#: Where CVE-2026-140242 is fixed (GHSA-ph3c-p786-j4rp: `>= 7.0.0, < 7.5.24` is vulnerable).
FIXED_IN = Version("7.5.24")
#: The images that carry Node: the base, the one built FROM it, and the worker.
IMAGES = ("base-python", "sandbox", "worker")
_PACKAGE_MANAGERS = {"npm", "npx", "pnpm", "yarn"}


def _pin(name: str) -> str:
    found = re.findall(rf"^{name}=(\S+)$", SCRIPT.read_text(encoding="utf-8"), re.MULTILINE)
    assert len(found) == 1, f"{SCRIPT.name} sets {name} {len(found)} times"
    return found[0]


# ── the Dockerfiles ──────────────────────────────────────────────────────────────────────────────


def _last_stage(name: str) -> list[str]:
    """The instructions of the stage that ships, in order."""
    steps = dockerfiles._logical_lines((dockerfiles.DOCKER / f"{name}.Dockerfile").read_text())
    last = max(i for i, step in enumerate(steps) if step.upper().startswith("FROM "))
    return steps[last + 1:]


def _commands(step: str) -> list[list[str]]:
    word, _, body = step.partition(" ")
    return dockerfiles.shell_commands(body) if word.upper() == "RUN" else []


@pytest.mark.parametrize("name", IMAGES)
def test_each_image_replaces_the_old_copies_after_everything_that_brings_one(name):
    steps = _last_stage(name)
    runs = [i for i, step in enumerate(steps)
            if ["sh", "/tmp/replace-bundled-tar.sh", "/"] in _commands(step)]
    assert runs, f"{name}.Dockerfile never runs docker/replace-bundled-tar.sh over its whole image"
    brings = [i for i, step in enumerate(steps)
              if step.upper().startswith("COPY --FROM=")
              or any(words[0] in _PACKAGE_MANAGERS for words in _commands(step))]
    late = [steps[i][:90] for i in brings if i > runs[-1]]
    assert not late, f"{name}.Dockerfile replaces the bundled tar, and only then runs {late}"


def _option(argv: list[str], flag: str) -> str | None:
    for at, word in enumerate(argv):
        if word == flag and at + 1 < len(argv):
            return argv[at + 1]
        if word.startswith(flag + "="):
            return word.split("=", 1)[1]
    return None


def test_ci_builds_both_images_and_runs_the_opt_in_test_on_them():
    """Criterion 4: CI builds the worker and the sandbox on every pull request and hands them to
    `make test-integration` as TEST_WORKER_IMAGE and TEST_SANDBOX_IMAGE, so the opt-in test does
    not skip there. Read from the parsed workflow, never from its comments."""
    jobs = yaml.safe_load(CI.read_text(encoding="utf-8"))["jobs"]
    steps = next(job["steps"] for job in jobs.values()
                 if any(step.get("run") == "make test-integration" for step in job.get("steps", [])))
    at = next(i for i, step in enumerate(steps) if step.get("run") == "make test-integration")
    env = steps[at].get("env", {})
    worker, sandbox = env.get("TEST_WORKER_IMAGE"), env.get("TEST_SANDBOX_IMAGE")
    assert worker and sandbox, (
        "the integration job does not hand the built images to the opt-in tests: "
        f"TEST_WORKER_IMAGE and TEST_SANDBOX_IMAGE are {worker!r} and {sandbox!r}")

    builds: dict[str, list[str]] = {}
    for step in steps[:at]:
        for line in str(step.get("run", "")).splitlines():
            words = shlex.split(line)
            if words[:2] == ["docker", "build"]:
                builds[_option(words, "-f") or ""] = words
    for dockerfile, tag in (("docker/base-python.Dockerfile", None),
                            ("docker/worker.Dockerfile", worker),
                            ("docker/sandbox.Dockerfile", sandbox)):
        assert dockerfile in builds, (
            f"the integration job builds no {dockerfile} before `make test-integration`: "
            f"it builds {sorted(builds)}")
        if tag is not None:
            assert _option(builds[dockerfile], "-t") == tag, builds[dockerfile]
    base = _option(builds["docker/base-python.Dockerfile"], "-t")
    assert base and f"BEEVERFORGE_BASE_IMAGE={base}" in builds["docker/sandbox.Dockerfile"], (
        "the sandbox is not built on the base built beside it: "
        f"{builds['docker/sandbox.Dockerfile']}")


# ── the script ───────────────────────────────────────────────────────────────────────────────────


def _copy(root: pathlib.Path, holder: str, version: str, manifest: str | None = None) -> pathlib.Path:
    """A `node_modules/tar` of `version` under `root/holder`, with a file only that release has."""
    copy = root / holder / "node_modules" / "tar"
    copy.mkdir(parents=True)
    (copy / "package.json").write_text(
        manifest or json.dumps({"name": "tar", "version": version}, indent=2))
    (copy / f"only-in-{version}.js").write_text("")
    return copy


def _version(copy: pathlib.Path) -> str:
    return json.loads((copy / "package.json").read_text())["version"]


def _registry(folder: pathlib.Path) -> tuple[str, str]:
    """`(its URL, the SHA-256 of the tarball it serves)`: the pinned release's name and layout, and
    other bytes than the real one's."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as tar:
        body = json.dumps({"name": "tar", "version": _pin("TAR_VERSION")}, indent=2).encode()
        info = tarfile.TarInfo("package/package.json")
        info.size = len(body)
        tar.addfile(info, io.BytesIO(body))
    served = folder / "tar" / "-" / f"tar-{_pin('TAR_VERSION')}.tgz"
    served.parent.mkdir(parents=True)
    served.write_bytes(buffer.getvalue())
    return folder.as_uri(), hashlib.sha256(buffer.getvalue()).hexdigest()


def _run(script: pathlib.Path, root: pathlib.Path, registry: str) -> subprocess.CompletedProcess:
    if not shutil.which("sha256sum") or not shutil.which("curl"):
        pytest.skip("this executes docker/replace-bundled-tar.sh, which needs sha256sum and curl")
    return subprocess.run(["sh", str(script), str(root)], capture_output=True, text=True,
                          timeout=60, env={**os.environ, "NPM_CONFIG_REGISTRY": registry})


@pytest.fixture
def pinned_here(tmp_path):
    """`(the script with the folder registry's tarball as its pin, that registry)`. Only the digest
    differs from the script that ships: the real tarball is not in this repository."""
    url, digest = _registry(tmp_path / "registry")
    script = tmp_path / "replace-bundled-tar.sh"
    script.write_text(SCRIPT.read_text(encoding="utf-8").replace(_pin("TAR_SHA256"), digest))
    return script, url


def test_the_pinned_release_has_the_fix():
    assert Version(_pin("TAR_VERSION")) >= FIXED_IN


def test_every_old_copy_is_replaced_whole_and_no_other_is_touched(tmp_path, pinned_here):
    script, registry = pinned_here
    root = tmp_path / "image"
    old = [_copy(root, "usr/local/lib/node_modules/npm", "7.5.22"),
           _copy(root, "usr/local/lib/node_modules/pnpm/dist", "7.4.3"),
           _copy(root, "opt/a toolbox/lib", "7.5.3")]
    kept = [_copy(root, "opt/same", "7.5.24"), _copy(root, "opt/later", "7.10.0"),
            _copy(root, "opt/next", "8.0.2")]

    done = _run(script, root, registry)

    assert done.returncode == 0, done.stderr
    assert [_version(copy) for copy in old] == [_pin("TAR_VERSION")] * 3
    assert [sorted(p.name for p in copy.iterdir()) for copy in old] == [["package.json"]] * 3, (
        "a file of the old release is left beside the new one's")
    assert [_version(copy) for copy in kept] == ["7.5.24", "7.10.0", "8.0.2"]
    assert all(len(list(copy.iterdir())) == 2 for copy in kept)


def test_a_download_that_is_not_the_pinned_one_is_refused_and_nothing_is_replaced(tmp_path):
    url, digest = _registry(tmp_path / "registry")
    copy = _copy(tmp_path / "image", "npm", "7.5.22")

    done = _run(SCRIPT, tmp_path / "image", url)

    assert done.returncode != 0, done.stdout
    assert "SHA-256" in done.stderr and digest in done.stderr, done.stderr
    assert _version(copy) == "7.5.22"


@pytest.mark.parametrize("version, manifest", [
    ("6.2.1", None),
    ("7.5.22", '{"name":"tar","version":"7.5.22"}'),
    ("7.5.24-rc.1", None),
], ids=["another major", "a manifest on one line", "a pre-release"])
def test_a_copy_it_cannot_replace_fails_the_build_and_is_named(
        tmp_path, pinned_here, version, manifest):
    """7.5.24 does not stand in for another major, and a version the script cannot read is not a
    version it may call fixed."""
    script, registry = pinned_here
    copy = _copy(tmp_path / "image", "opt/left", version, manifest)

    done = _run(script, tmp_path / "image", registry)

    assert done.returncode != 0, done.stdout
    assert str(copy) in done.stderr, done.stderr
    assert _version(copy) == version


def test_with_no_old_copy_it_downloads_nothing(tmp_path):
    """The day npm bundles a fixed one, the step is a check, and needs no registry."""
    _copy(tmp_path / "image", "npm", "7.5.24")
    done = _run(SCRIPT, tmp_path / "image", (tmp_path / "no-registry").as_uri())
    assert done.returncode == 0, done.stderr


@pytest.mark.network
def test_the_pin_is_the_tarball_the_registry_publishes():
    url = f"https://registry.npmjs.org/tar/-/tar-{_pin('TAR_VERSION')}.tgz"
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            published = response.read()
    except (urllib.error.URLError, OSError) as error:
        pytest.skip(f"the npm registry cannot be read from here ({error})")
    assert hashlib.sha256(published).hexdigest() == _pin("TAR_SHA256")


# ── the built images, opt-in ─────────────────────────────────────────────────────────────────────

_PACK = ("mkdir -p /tmp/p /tmp/q && cd /tmp/p && echo '{\"name\":\"p\",\"version\":\"1.0.0\"}' "
         "> package.json && npm pack --silent && cd /tmp/q && echo '{}' > package.json && ")
_INSTALLED = " /tmp/p/p-1.0.0.tgz && test -f node_modules/p/package.json"
_NODE_GYP = "node /usr/local/lib/node_modules/{}/node_modules/node-gyp/bin/node-gyp.js install"
WORKER_ASKS = (("npm pack and npm install", _PACK + "npm install" + _INSTALLED, "none"),
               ("npm's node-gyp install", _NODE_GYP.format("npm"), "bridge"))
SANDBOX_ASKS = (*WORKER_ASKS,
                ("npm pack and pnpm add", _PACK + "pnpm add" + _INSTALLED, "none"),
                ("pnpm's node-gyp install", _NODE_GYP.format("pnpm/dist"), "bridge"))


def _in(image: str, script: str, network: str = "none") -> subprocess.CompletedProcess:
    return subprocess.run(
        ["docker", "run", "--rm", "--network", network, "--user", "0", "-e", "HOME=/tmp",
         "--entrypoint", "sh", image, "-c", script],
        capture_output=True, text=True, timeout=300)


def _a_daemon_answers() -> bool:
    try:
        daemon = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"],
                                capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return daemon.returncode == 0


@pytest.mark.slow
@pytest.mark.xdist_group("docker")
@pytest.mark.parametrize("variable, asks", [("TEST_WORKER_IMAGE", WORKER_ASKS),
                                            ("TEST_SANDBOX_IMAGE", SANDBOX_ASKS)],
                         ids=["worker", "sandbox"])
def test_the_built_image_packs_and_installs_with_the_replaced_copies(variable, asks):
    """`node-gyp install` unpacks the headers it downloads from nodejs.org, so it has a network."""
    image = os.environ.get(variable)
    if not image:
        pytest.skip(f"set {variable} to a built image to pack and install in it")
    if not _a_daemon_answers():
        pytest.skip(f"no Docker daemon answers, so {variable}={image} cannot be run")
    # The script that ships, with no network: it passes only where there is nothing to replace.
    left = _in(image, "set -- /\n" + SCRIPT.read_text(encoding="utf-8"))
    assert left.returncode == 0, f"{image}: {left.stderr}"
    failures = [f"{label}: exited {ran.returncode}, said {(ran.stdout + ran.stderr)[-400:]!r}"
                for label, command, network in asks
                if (ran := _in(image, command, network)).returncode != 0]
    assert not failures, f"{image}:\n" + "\n".join(failures)
