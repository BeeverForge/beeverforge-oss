"""The sandbox image carries the security updates available when it is built (BOSS-140).

Four things are read or executed here, none of them a prose claim:
  · the Dockerfiles' instructions upgrade the distribution's packages (a removal fails this);
  · pnpm is pinned at a release whose bundled packages carry the fixes;
  · `scripts/image_scan.py` turns a Trivy report into a verdict: a fixable CRITICAL, or a fixable
    HIGH not listed in `docker/accepted-findings.txt` WITH a reason, fails; an unfixed one does not;
  · `scripts/check_sandbox_image.py` asks the built image for each tool's version and compares it
    with what the Dockerfiles pin.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys

import pytest
from packaging.version import Version

from tests import dockerfiles

ROOT = dockerfiles.ROOT


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _upgrades(image: str) -> bool:
    """An `apt-get upgrade` / `dist-upgrade` that runs after an `apt-get update`, in the image's last stage."""
    _, _, commands = dockerfiles.stage_runs(dockerfiles.DOCKER / f"{image}.Dockerfile")[-1]
    seen_update = False
    for words in commands:
        if words[:2] == ["apt-get", "update"]:
            seen_update = True
        if seen_update and words[0] == "apt-get" and ("upgrade" in words or "dist-upgrade" in words):
            return True
    return False


@pytest.mark.parametrize("image", ["sandbox", "base-python"])
def test_the_dockerfile_upgrades_the_distributions_packages(image):
    assert _upgrades(image), f"docker/{image}.Dockerfile no longer runs `apt-get upgrade` after `apt-get update`"


def test_the_upgrade_check_fails_when_the_step_is_removed(tmp_path):
    text = (dockerfiles.DOCKER / "sandbox.Dockerfile").read_text()
    assert "apt-get upgrade -y" in text
    path = tmp_path / "without-upgrade.Dockerfile"
    path.write_text(text.replace("apt-get upgrade -y", "true"))
    _, _, commands = dockerfiles.stage_runs(path)[-1]
    assert not any(w[0] == "apt-get" and "upgrade" in w for w in commands)


def test_the_python_packages_are_upgraded_to_a_floor_with_the_fixes():
    text = dockerfiles.instructions((dockerfiles.DOCKER / "sandbox.Dockerfile").read_text())
    for package in ("setuptools", "certifi", "urllib3", "msgpack"):
        assert re.search(rf"{package}>=\d", text), f"{package} has no floor in sandbox.Dockerfile"


def test_pnpm_is_pinned_at_a_release_with_the_fixed_bundled_packages():
    text = (dockerfiles.DOCKER / "base-python.Dockerfile").read_text()
    pinned = re.search(r"pnpm@(\d+\.\d+\.\d+)", dockerfiles.instructions(text))
    assert pinned and Version(pinned.group(1)) >= Version("10.34.11")


def _report(*vulns):
    return {"Results": [{"Target": "x", "Vulnerabilities": list(vulns)}]}


def _v(id_, severity, fixed="1.2.3", pkg="libfoo"):
    v = {"VulnerabilityID": id_, "Severity": severity, "PkgName": pkg, "InstalledVersion": "1.0"}
    if fixed:
        v["FixedVersion"] = fixed
    return v


def test_a_fixable_critical_fails_even_if_it_is_listed():
    scan = _load("image_scan")
    problems = scan.verdict(_report(_v("CVE-1", "CRITICAL")), {"CVE-1": "reason"})
    assert problems and "CVE-1" in problems[0]


def test_a_fixable_high_not_listed_fails_and_a_listed_one_with_a_reason_passes():
    scan = _load("image_scan")
    assert scan.verdict(_report(_v("CVE-2", "HIGH")), {})
    assert scan.verdict(_report(_v("CVE-2", "HIGH")), {"CVE-2": "reason"}) == []


def test_a_finding_with_no_fix_or_a_lower_severity_does_not_fail():
    scan = _load("image_scan")
    report = _report(_v("CVE-3", "HIGH", fixed=None), _v("CVE-4", "MEDIUM"), _v("CVE-5", "CRITICAL", fixed=""))
    assert scan.verdict(report, {}) == []


def test_the_accepted_list_needs_a_reason_for_every_entry():
    scan = _load("image_scan")
    assert scan.parse_accepted("# c\n\nCVE-1  because x\n") == {"CVE-1": "because x"}
    with pytest.raises(ValueError):
        scan.parse_accepted("CVE-1\n")


def test_the_repositorys_accepted_list_parses():
    scan = _load("image_scan")
    scan.parse_accepted((ROOT / "docker" / "accepted-findings.txt").read_text())


def test_the_scan_command_reads_a_report_and_exits_nonzero_on_a_finding(tmp_path):
    report = tmp_path / "r.json"
    report.write_text(json.dumps(_report(_v("CVE-9", "CRITICAL"))))
    accepted = tmp_path / "a.txt"
    accepted.write_text("")
    run = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "image_scan.py"), str(report),
                          "--accepted", str(accepted)], capture_output=True, text=True)
    assert run.returncode == 1 and "CVE-9" in run.stdout + run.stderr
    report.write_text("not json")
    run = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "image_scan.py"), str(report),
                          "--accepted", str(accepted)], capture_output=True, text=True)
    assert run.returncode == 2  # an unreadable report is unknown, never a pass


def test_the_sandbox_check_compares_each_tool_with_what_the_dockerfiles_pin():
    check = _load("check_sandbox_image")
    pins = check.pins()
    assert pins["uv"] and pins["pnpm"] and pins["node"] and pins["claude"]
    answers = {"uv": f"uv {pins['uv']}", "pnpm": pins["pnpm"], "node": f"v{pins['node']}",
               "claude": f"{pins['claude']} (Claude Code)", "git": "git version 2.47.3",
               "gh": "gh version 2.80.0 (2026-01-01)"}
    assert check.check(lambda tool: (0, answers[tool])) == []
    answers["pnpm"] = "9.0.0"
    assert any("pnpm" in p for p in check.check(lambda tool: (0, answers[tool])))
    assert any("gh" in p for p in check.check(lambda tool: (127, "") if tool == "gh" else (0, answers[tool])))


def _stub_tools(tmp_path, *, trivy_json: str | None, versions: dict[str, str]):
    """Executables named `trivy` and `docker` on a PATH of their own: the two programs this
    sandbox cannot run, standing where the real ones are; everything else is the real scripts."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    trivy = bin_dir / "trivy"
    if trivy_json is None:
        trivy.write_text("#!/bin/sh\nexit 3\n")
    else:
        body = tmp_path / "trivy-body.json"
        body.write_text(trivy_json)
        trivy.write_text(f'#!/bin/sh\nwhile [ "$1" != "--output" ]; do shift; done\ncp {body} "$2"\n')
    docker = bin_dir / "docker"
    cases = "".join(f'  {tool}) echo "{out}";;\n' for tool, out in versions.items())
    docker.write_text('#!/bin/sh\n# docker run --rm --entrypoint TOOL IMAGE ARGS\ncase "$4" in\n'
                      + cases + "  *) exit 127;;\nesac\n")
    for tool in (trivy, docker):
        tool.chmod(0o755)
    return bin_dir


def _answers():
    check = _load("check_sandbox_image")
    pins = check.pins()
    return {"uv": f"uv {pins['uv']}", "pnpm": pins["pnpm"], "node": f"v{pins['node']}",
            "claude": f"{pins['claude']} (Claude Code)", "git": "git version 2.47.3",
            "gh": "gh version 2.80.0 (2026-01-01)"}


def _release_scan(tmp_path, report_json, versions):
    import os
    bin_dir = _stub_tools(tmp_path, trivy_json=report_json, versions=versions)
    out = tmp_path / "kept"
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    run = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "scan_sandbox_image.py"),
                          "ghcr.io/x/sandbox:v1", str(out)], capture_output=True, text=True, env=env)
    return run, out / "sandbox-image-trivy.json"


def test_the_release_scan_passes_a_clean_image_and_keeps_the_report(tmp_path):
    run, kept = _release_scan(tmp_path, json.dumps(_report()), _answers())
    assert run.returncode == 0, run.stdout + run.stderr
    assert kept.is_file()


def test_the_release_scan_fails_on_a_fixable_critical_and_still_keeps_the_report(tmp_path):
    run, kept = _release_scan(tmp_path, json.dumps(_report(_v("CVE-7", "CRITICAL"))), _answers())
    assert run.returncode == 1 and "CVE-7" in run.stdout
    assert "CVE-7" in kept.read_text()


def test_the_release_scan_fails_when_a_tool_does_not_start_in_the_image(tmp_path):
    versions = _answers()
    del versions["gh"]
    run, _ = _release_scan(tmp_path, json.dumps(_report()), versions)
    assert run.returncode == 1 and "gh did not start" in run.stdout


def test_an_image_trivy_could_not_scan_is_not_a_pass(tmp_path):
    run, kept = _release_scan(tmp_path, None, _answers())
    assert run.returncode == 2 and not kept.exists()
