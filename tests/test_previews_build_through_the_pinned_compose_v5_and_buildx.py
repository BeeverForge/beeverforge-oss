"""The worker image carries Docker Compose v5 and the buildx plugin, each pinned and checked against
its release's SHA-256 for both platforms, so a preview's `build:` builds through buildx (#753).

The worker copied compose v2.32.4, whose one binary carried about 60 known high and critical
findings, none fixed by any v2 release. Compose v5 removed its internal builder: `up --build`
hands the build to Docker Bake, which is the buildx plugin, so v5 alone would break every preview
that builds. These guards read the worker Dockerfile's instructions, never its comments; they
EXECUTE the build's own version check against a stand-in `docker`. The preview row's prerequisites
name a missing buildx (`tests/test_the_compose_row_runs_what_was_admitted.py`). The last test is opt-in: it runs a `build:` preview shape
through the built image named by `TEST_WORKER_IMAGE`, on this machine's daemon.
"""

from __future__ import annotations

import json
import os
import pathlib
import re
import shlex
import subprocess
import urllib.error
import urllib.request
import uuid

import pytest

from beeverforge.adapters.preview import compose

ROOT = pathlib.Path(__file__).resolve().parent.parent
WORKER = ROOT / "docker" / "worker.Dockerfile"
PLUGINS = "/usr/local/lib/docker/cli-plugins"
#: The official static download of each plugin, per platform, as `{plugin: {platform: url}}`.
DOWNLOADS = {
    "docker-compose": {
        "amd64": "https://github.com/docker/compose/releases/download/{compose}/docker-compose-linux-x86_64",
        "arm64": "https://github.com/docker/compose/releases/download/{compose}/docker-compose-linux-aarch64"},
    "docker-buildx": {
        "amd64": "https://github.com/docker/buildx/releases/download/{buildx}/buildx-{buildx}.linux-amd64",
        "arm64": "https://github.com/docker/buildx/releases/download/{buildx}/buildx-{buildx}.linux-arm64"},
}
CHECKSUMS = {"docker-compose": "https://github.com/docker/compose/releases/download/{compose}/checksums.txt",
             "docker-buildx": "https://github.com/docker/buildx/releases/download/{buildx}/checksums.txt"}


# ── reading the worker Dockerfile's instructions ─────────────────────────────────────────────────


def _instructions() -> list[str]:
    """One string per instruction: comment lines dropped, continuations joined."""
    out: list[str] = []
    current: str | None = None
    for raw in WORKER.read_text().splitlines():
        line = raw.strip()
        if line.startswith("#") or (not line and current is None):
            continue
        current = line if current is None else f"{current} {line}"
        if current.endswith("\\"):
            current = current[:-1].rstrip()
            continue
        out.append(current)
        current = None
    return out


def _global_args() -> dict[str, str]:
    """The `ARG NAME=default` lines before the first FROM: what every stage may redeclare."""
    found: dict[str, str] = {}
    for line in _instructions():
        if line.upper().startswith("FROM "):
            break
        if m := re.fullmatch(r"ARG\s+([A-Za-z_]\w*)=(\S+)", line):
            found[m.group(1)] = m.group(2)
    return found


def _stages() -> list[tuple[str, list[str]]]:
    """`(stage name or FROM reference, its instructions)`, in order."""
    stages: list[tuple[str, list[str]]] = []
    for line in _instructions():
        if m := re.fullmatch(r"FROM\s+(\S+)(?:\s+AS\s+(\S+))?", line, re.IGNORECASE):
            stages.append((m.group(2) or m.group(1), []))
        elif stages:
            stages[-1][1].append(line)
    return stages


def _resolve(text: str) -> str:
    for name, value in _global_args().items():
        text = text.replace(f"${{{name}}}", value)
    return text


def _adds(stage: list[str]) -> list[dict]:
    """Each `ADD` as `{checksum, src, dest}`, ARGs resolved."""
    out = []
    for line in stage:
        words = shlex.split(line)
        if words[0].upper() != "ADD":
            continue
        flags = dict(w[2:].split("=", 1) for w in words[1:] if w.startswith("--") and "=" in w)
        paths = [w for w in words[1:] if not w.startswith("--")]
        out.append({"checksum": flags.get("checksum", ""), "src": _resolve(paths[0]),
                    "dest": paths[-1]})
    return out


def _versions() -> dict[str, str]:
    args = _global_args()
    return {"compose": args.get("COMPOSE_VERSION", ""), "buildx": args.get("BUILDX_VERSION", "")}


def _final() -> list[str]:
    return _stages()[-1][1]


def _the_version_check() -> str:
    """The RUN that follows the plugins' COPY in the final stage: the build's own check."""
    final = _final()
    copies = [i for i, line in enumerate(final)
              if line.startswith("COPY ") and line.endswith(f"{PLUGINS}/docker-buildx")]
    assert copies, f"the final stage copies no buildx plugin into {PLUGINS}"
    runs = [line for line in final[copies[-1] + 1:] if line.startswith("RUN ")]
    assert runs, "nothing runs after the buildx plugin is copied in"
    return runs[0][4:]


# ── the pins ─────────────────────────────────────────────────────────────────────────────────────


def test_compose_is_v5_and_both_plugins_are_pinned_releases():
    versions = _versions()
    assert re.fullmatch(r"v5\.\d+\.\d+", versions["compose"]), versions
    assert re.fullmatch(r"v0\.\d+\.\d+", versions["buildx"]), versions


def test_each_plugin_is_the_official_download_checked_against_a_pinned_sha256_on_both_platforms():
    stages = dict(_stages())
    assert "compose-plugin" in stages, "the worker has no compose-plugin stage"
    adds = {a["dest"]: a for a in _adds(stages["compose-plugin"])}
    for plugin, platforms in DOWNLOADS.items():
        for platform, url in platforms.items():
            dest = f"/{platform}/{plugin}"
            assert dest in adds, f"the compose-plugin stage does not fetch {dest}"
            assert adds[dest]["src"] == url.format(**_versions()), adds[dest]
            assert re.fullmatch(r"sha256:[0-9a-f]{64}", adds[dest]["checksum"]), (
                f"{dest} is not checked against a pinned SHA-256: {adds[dest]['checksum']!r}")


def test_the_final_stage_installs_its_own_platforms_plugins_where_the_client_looks():
    copies = [shlex.split(line) for line in _final() if line.startswith("COPY --from=compose-plugin")]
    got = {(words[-2], words[-1]) for words in copies}
    for plugin in DOWNLOADS:
        assert (f"/${{TARGETARCH}}/{plugin}", f"{PLUGINS}/{plugin}") in got, got
    assert "ARG TARGETARCH" in _final()


# ── the build's own check, executed ──────────────────────────────────────────────────────────────


def _check_with(tmp_path, *, compose_says: str, buildx_says: str | None) -> subprocess.CompletedProcess:
    """Run the Dockerfile's check under `sh`, with a `docker` that answers as told."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "docker"
    buildx = (f"echo {shlex.quote(buildx_says)}" if buildx_says is not None
              else "echo \"docker: 'buildx' is not a docker command.\" >&2; exit 1")
    fake.write_text("#!/bin/sh\n"
                    f'if [ "$1 $2" = "compose version" ]; then echo {shlex.quote(compose_says)}; exit 0; fi\n'
                    f'if [ "$1 $2" = "buildx version" ]; then {buildx}; exit 0; fi\n'
                    "exit 1\n")
    fake.chmod(0o755)
    versions = _versions()
    env = {"PATH": f"{bin_dir}:{os.environ.get('PATH', '')}",
           "COMPOSE_VERSION": versions["compose"], "BUILDX_VERSION": versions["buildx"],
           "TARGETARCH": "amd64"}
    return subprocess.run(["sh", "-c", _the_version_check()], env=env, capture_output=True,
                          text=True, timeout=30)


def _buildx_line(version: str) -> str:
    return f"github.com/docker/buildx {version} 0123456789abcdef0123456789abcdef01234567"


def test_the_build_passes_when_both_plugins_answer_the_pinned_versions(tmp_path):
    v = _versions()
    done = _check_with(tmp_path, compose_says=v["compose"].removeprefix("v"),
                       buildx_says=_buildx_line(v["buildx"]))
    assert done.returncode == 0, done.stderr


@pytest.mark.parametrize("compose_says, buildx_says, named", [
    ("2.32.4", "pinned", "docker compose"),
    ("pinned", _buildx_line("v0.17.1"), "docker buildx"),
    ("pinned", None, "docker buildx is not usable"),
], ids=["compose-v2", "another-buildx", "no-buildx"])
def test_the_build_fails_unless_both_plugins_answer_the_pinned_versions(
        tmp_path, compose_says, buildx_says, named):
    v = _versions()
    compose_says = v["compose"].removeprefix("v") if compose_says == "pinned" else compose_says
    buildx_says = _buildx_line(v["buildx"]) if buildx_says == "pinned" else buildx_says
    done = _check_with(tmp_path, compose_says=compose_says, buildx_says=buildx_says)
    assert done.returncode != 0, done.stdout
    assert named in done.stderr, done.stderr


@pytest.mark.network
def test_the_pinned_digests_are_the_ones_each_release_publishes():
    stages = dict(_stages())
    adds = {a["dest"]: a for a in _adds(stages["compose-plugin"])}
    for plugin, platforms in DOWNLOADS.items():
        url = CHECKSUMS[plugin].format(**_versions())
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                published = response.read().decode()
        except (urllib.error.URLError, OSError) as error:
            pytest.skip(f"{url} cannot be read from here ({error})")
        sums = {name.lstrip("*"): digest
                for digest, name in (ln.split() for ln in published.splitlines() if ln.strip())}
        for platform in platforms:
            add = adds[f"/{platform}/{plugin}"]
            name = add["src"].rsplit("/", 1)[-1]
            assert add["checksum"] == f"sha256:{sums.get(name)}", f"{name}: the release says {sums.get(name)}"


# ── the built image, opt-in ──────────────────────────────────────────────────────────────────────


def _a_daemon_answers() -> bool:
    try:
        daemon = subprocess.run(["docker", "version", "--format", "{{.Server.Version}}"],
                                capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return daemon.returncode == 0


@pytest.mark.slow
@pytest.mark.xdist_group("docker")
def test_a_preview_with_a_build_section_builds_and_starts_through_the_images_buildx(tmp_path):
    """`up -d --build` from inside the image, on this machine's daemon through its socket: the
    service is built (by buildx: compose v5 has no other builder), starts, and `ps --format json`
    is still the one-object-per-line form `_compose_rows` reads. No wall-clock wait: `up -d`
    returns once the container has started."""
    image = os.environ.get("TEST_WORKER_IMAGE")
    if not image:
        pytest.skip("set TEST_WORKER_IMAGE to a built worker image to build a preview through it")
    if not _a_daemon_answers():
        pytest.skip(f"no Docker daemon answers, so TEST_WORKER_IMAGE={image} cannot be run")
    socket = "/var/run/docker.sock"
    project = f"bf-buildx-{uuid.uuid4().hex[:10]}"
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "Dockerfile").write_text(
        'FROM busybox:latest\nRUN echo built > /built\nCMD ["sleep", "600"]\n')
    (tmp_path / "compose.yml").write_text("services:\n  app:\n    build: ./app\n")

    def docker_in_image(*args: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["docker", "run", "--rm", "--user", "0", "-v", f"{socket}:{socket}",
             "-v", f"{tmp_path}:/w:ro", "-e", "DOCKER_CONFIG=/tmp/docker-config",
             "--entrypoint", "docker", image, *args], capture_output=True, text=True, timeout=600)

    def in_image(*compose_args: str) -> subprocess.CompletedProcess:
        return docker_in_image("compose", "-p", project, "-f", "/w/compose.yml", *compose_args)

    versions = _versions()
    said = docker_in_image("compose", "version", "--short")
    assert f"v{said.stdout.strip()}" == versions["compose"], said.stdout + said.stderr
    said = docker_in_image("buildx", "version")
    assert said.returncode == 0 and f" {versions['buildx']} " in said.stdout, said.stdout + said.stderr

    try:
        up = in_image("up", "-d", "--build")
        if up.returncode and "busybox" in up.stderr and "pull" in up.stderr.lower():
            pytest.skip(f"busybox:latest cannot be pulled here: {up.stderr[-300:]}")
        assert up.returncode == 0, up.stdout + up.stderr
        ps = in_image("ps", "--format", "json")
        assert ps.returncode == 0, ps.stderr
        rows = compose._compose_rows(ps.stdout)
        assert [(r.get("Service"), r.get("State")) for r in rows] == [("app", "running")], ps.stdout
        built = subprocess.run(["docker", "image", "inspect", f"{project}-app"],
                               capture_output=True, text=True, timeout=60)
        assert built.returncode == 0 and json.loads(built.stdout), built.stderr
    finally:
        in_image("down", "-v", "--rmi", "local", "-t", "0")
