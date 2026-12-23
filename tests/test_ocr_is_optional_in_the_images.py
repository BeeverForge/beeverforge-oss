"""OCR is a build option of the worker image, on by default, and the sandbox carries none.

The worker image installed `tesseract-ocr`, its Portuguese and English packs and `poppler-utils`
unconditionally, so every deployment shipped them whether or not it ever read a scanned PDF. The
guard executes the real OCR `RUN` block under `sh` with a recording `apt-get` stub, so a package
named in a comment or an `echo` satisfies nothing, and it reads the compose file, the release
workflow and the example environment to prove the option reaches a deployment, plus every other
Dockerfile to prove none of them carries OCR.
"""

from __future__ import annotations

import pathlib
import re
import subprocess

import yaml

from tests import dockerfiles

ROOT = pathlib.Path(__file__).resolve().parents[1]
WORKER = ROOT / "docker" / "worker.Dockerfile"
COMPOSE = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
EXAMPLE = ROOT / ".env.compose.example"
RELEASE = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text())

OCR_PACKAGES = {"tesseract-ocr", "tesseract-ocr-por", "tesseract-ocr-eng", "poppler-utils"}


def _run_scripts(text: str) -> list[str]:
    """Every `RUN` instruction as one shell line, continuations joined."""
    out: list[str] = []
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if lines[i].startswith("RUN "):
            body = [lines[i][4:]]
            while body[-1].rstrip().endswith("\\"):
                i += 1
                body.append(lines[i])
            out.append(" ".join(b.strip().removesuffix("\\") for b in body))
        i += 1
    return out


def _ocr_script() -> str:
    blocks = [script for script in _run_scripts(WORKER.read_text())
              if any(package in script for package in OCR_PACKAGES)]
    assert len(blocks) == 1, f"expected one OCR RUN block, found {len(blocks)}"
    return blocks[0]


def _run_ocr(tmp_path: pathlib.Path, value: str | None) -> tuple[subprocess.CompletedProcess, str]:
    """Run the OCR block with a recording `apt-get`; answer the run and what it was asked to
    install, one word per line."""
    binaries = tmp_path / "bin"
    binaries.mkdir()
    log = tmp_path / "apt.log"
    apt = binaries / "apt-get"
    apt.write_text('#!/bin/sh\nprintf \'%s\\n\' "$*" >> "$APT_LOG"\nexit 0\n')
    apt.chmod(0o755)
    script = _ocr_script().replace("/var/lib/apt/lists", str(tmp_path / "apt-lists"))
    env = {"PATH": f"{binaries}:/usr/bin:/bin", "APT_LOG": str(log)}
    if value is not None:
        env["OCR"] = value
    done = subprocess.run(["sh", "-c", script], capture_output=True, text=True, env=env,
                          timeout=30)
    recorded = log.read_text() if log.exists() else ""
    return done, recorded


def _installed(recorded: str) -> set[str]:
    packages: set[str] = set()
    for line in recorded.splitlines():
        words = line.split()
        if "install" in words:
            packages.update(w for w in words[words.index("install") + 1:]
                            if not w.startswith("-"))
    return packages


def test_a_build_that_sets_nothing_keeps_ocr_as_today():
    defaults = dockerfiles.arg_defaults(WORKER.read_text())
    assert defaults.get("OCR") == "true", (
        "the worker image must take an OCR build argument defaulting to true, so an installation "
        "that sets nothing reads scanned PDFs as it did before")


def test_the_ocr_block_installs_exactly_the_ocr_packages_when_enabled(tmp_path):
    done, recorded = _run_ocr(tmp_path, "true")

    assert done.returncode == 0, f"{done.stdout}\n{done.stderr}"
    assert _installed(recorded) == OCR_PACKAGES, _installed(recorded)


def test_without_ocr_no_ocr_package_is_installed(tmp_path):
    done, recorded = _run_ocr(tmp_path, "false")

    assert done.returncode == 0, f"{done.stdout}\n{done.stderr}"
    assert _installed(recorded) == set(), _installed(recorded)


def test_an_unknown_ocr_value_is_refused_not_silently_skipped(tmp_path):
    done, recorded = _run_ocr(tmp_path, "maybe")

    assert done.returncode != 0, "an OCR value that is neither true nor false was accepted"
    assert "OCR" in done.stderr and "maybe" in done.stderr, done.stderr
    assert _installed(recorded) == set(), _installed(recorded)


def test_no_other_instruction_installs_an_ocr_package():
    blocks = [script for script in _run_scripts(WORKER.read_text())
              if any(re.search(rf"(?<![\w-]){re.escape(package)}(?![\w-])", script)
                     for package in OCR_PACKAGES)]
    assert len(blocks) == 1, (
        f"{len(blocks)} RUN instructions name an OCR package — every one must be inside the "
        "OCR build argument's block")


def test_no_other_image_installs_an_ocr_package():
    offenders: dict[str, set[str]] = {}
    for dockerfile in sorted((ROOT / "docker").glob("*.Dockerfile")):
        if dockerfile == WORKER:
            continue
        # By name, whatever version is pinned after it: `tesseract-ocr=5.3.0-1` is OCR too.
        found = {package for _, _, commands in dockerfiles.stage_runs(dockerfile)
                 for package in dockerfiles.apt_installs(commands) & OCR_PACKAGES}
        if found:
            offenders[dockerfile.name] = found
    assert not offenders, (
        "only the worker image takes OCR as a build option; these Dockerfiles install an OCR "
        f"package: {offenders}")


def test_the_release_builds_the_published_worker_image_with_ocr_on():
    rows = RELEASE["jobs"]["images"]["strategy"]["matrix"]["include"]
    worker = next(row for row in rows if row["image"] == "beeverforge-worker")
    args: dict[str, str] = {}
    for line in (worker.get("build_args") or "").splitlines():
        if line.strip():
            key, _, value = line.partition("=")
            args[key.strip()] = value.strip()
    assert args.get("OCR", "true") == "true", (
        "the release builds beeverforge-worker with another OCR value; the published image must "
        "keep the worker Dockerfile's default true")


def test_the_deployment_can_switch_ocr_from_the_env_file():
    taking_it: list[str] = []
    for name, service in COMPOSE["services"].items():
        build = service.get("build")
        if not isinstance(build, dict):
            continue
        text = (ROOT / build["dockerfile"]).read_text()
        if "OCR" not in dockerfiles.arg_defaults(text):
            continue
        taking_it.append(name)
        args = build.get("args") or {}
        assert args.get("OCR") == "${OCR:-true}", (
            f"the `{name}` service builds from {build['dockerfile']}, which takes OCR, and does "
            f"not forward it from .env.compose with its default true")

    assert {"worker", "core"} <= set(taking_it), taking_it
    assert re.search(r"^OCR=true$", EXAMPLE.read_text(), re.MULTILINE), (
        ".env.compose.example must offer the OCR build row with its default true, so a compose "
        "build from a copied example keeps OCR as before")
