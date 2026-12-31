"""The sandbox image carries the security updates available when it is built.

Six things are read or executed here, none of them a prose claim:
  · the Dockerfiles' instructions upgrade the distribution's packages (a removal fails this);
  · pnpm is pinned at a release whose bundled packages carry the fixes;
  · `scripts/image_scan.py` turns a Trivy report into a verdict: a fixable CRITICAL, or a fixable
    HIGH not listed in `docker/accepted-findings.txt` WITH a reason, fails; an unfixed one does not;
  · `scripts/check_sandbox_image.py` asks the built image for each tool's version, every agent CLI
    the Dockerfiles install among them, and compares it with what they pin;
  · the scripts that load, scan and publish the image run as the release runs them, with stand-ins
    for the programs a test machine may lack;
  · `release.yml`, parsed: the scan passes on each published architecture before any job that can
    write anywhere starts, and what is published is what was scanned.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import os
import pathlib
import re
import subprocess
import sys

import pytest
import yaml
from packaging.version import Version

from tests import dockerfiles
from tests.test_the_images_bundle_no_tar_below_its_fix import _a_daemon_answers

ROOT = dockerfiles.ROOT


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _upgrades(path: pathlib.Path) -> bool:
    """An `apt-get upgrade` / `dist-upgrade` that runs after an `apt-get update`, in the last stage."""
    _, _, commands = dockerfiles.stage_runs(path)[-1]
    seen_update = False
    for words in commands:
        if words[:2] == ["apt-get", "update"]:
            seen_update = True
        if seen_update and words[0] == "apt-get" and ("upgrade" in words or "dist-upgrade" in words):
            return True
    return False


@pytest.mark.parametrize("image", ["sandbox", "base-python"])
def test_the_dockerfile_upgrades_the_distributions_packages(image):
    assert _upgrades(dockerfiles.DOCKER / f"{image}.Dockerfile"), (
        f"docker/{image}.Dockerfile no longer runs `apt-get upgrade` after `apt-get update`")


@pytest.mark.parametrize("image", ["sandbox", "base-python"])
def test_the_upgrade_check_fails_when_the_step_is_removed(image, tmp_path):
    text = (dockerfiles.DOCKER / f"{image}.Dockerfile").read_text()
    step = "apt-get upgrade -y --no-install-recommends"
    assert dockerfiles.instructions(text).count(step) == 1
    path = tmp_path / f"{image}.Dockerfile"
    path.write_text(text)
    assert _upgrades(path)
    path.write_text(text.replace(step, "true"))
    assert not _upgrades(path)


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
    listed = scan.parse_accepted("CVE-1 libfoo@1.0  because x\n")
    problems = scan.verdict(_report(_v("CVE-1", "CRITICAL")), listed)
    assert problems and "CVE-1" in problems[0]


def test_a_fixable_high_not_listed_fails_and_a_listed_one_with_a_reason_passes():
    scan = _load("image_scan")
    assert scan.verdict(_report(_v("CVE-2", "HIGH")), {})
    listed = scan.parse_accepted("CVE-2 libfoo@1.0  because x\n")
    assert scan.verdict(_report(_v("CVE-2", "HIGH")), listed) == []


def test_an_accepted_finding_holds_for_the_package_and_version_it_names():
    scan = _load("image_scan")
    for named in ("libbar@1.0", "libfoo@0.9"):
        listed = scan.parse_accepted(f"CVE-2 {named}  because x\n")
        assert scan.verdict(_report(_v("CVE-2", "HIGH")), listed), named


def test_a_finding_with_no_fix_or_a_lower_severity_does_not_fail():
    scan = _load("image_scan")
    report = _report(_v("CVE-3", "HIGH", fixed=None), _v("CVE-4", "MEDIUM"), _v("CVE-5", "CRITICAL", fixed=""))
    assert scan.verdict(report, {}) == []


def test_the_accepted_list_needs_a_reason_for_every_entry():
    scan = _load("image_scan")
    assert scan.parse_accepted("# c\n\nCVE-1 foo@1  because x\n") == {("CVE-1", "foo@1"): "because x"}
    for unreadable in ("CVE-1\n", "CVE-1 foo@1\n", "CVE-1  because x\n"):
        with pytest.raises(ValueError):
            scan.parse_accepted(unreadable)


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


@pytest.mark.parametrize("results", [{}, {"Results": None}, {"Results": []}])
def test_a_report_with_no_results_at_all_is_unknown_and_not_a_pass(tmp_path, results):
    """Trivy writes `Results: null` and exits 0 for an image it recognised nothing in (measured on one
    built FROM scratch). A clean report of the sandbox image still names what it read: its six
    entries, Debian's packages first, with no `Vulnerabilities` in them."""
    report = tmp_path / "r.json"
    command = [sys.executable, "-I", str(ROOT / "scripts" / "image_scan.py"), str(report)]
    report.write_text(json.dumps({"SchemaVersion": 2, **results}))
    run = subprocess.run(command, capture_output=True, text=True)
    assert run.returncode == 2 and "read nothing in the image" in run.stderr, run.stdout + run.stderr
    clean = [{"Target": "x (debian 13.8)", "Class": "os-pkgs", "Type": "debian"},
             {"Target": "Node.js", "Class": "lang-pkgs", "Type": "node-pkg"}]
    report.write_text(json.dumps({"SchemaVersion": 2, "Results": clean}))
    assert subprocess.run(command, capture_output=True).returncode == 0


def test_a_finding_that_stops_the_release_is_named_with_its_remedy(tmp_path):
    report = tmp_path / "r.json"
    report.write_text(json.dumps(_report(_v("CVE-8", "CRITICAL"), _v("CVE-9", "HIGH"))))
    run = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "image_scan.py"), str(report)],
                         capture_output=True, text=True, env={**os.environ, "GITHUB_ACTIONS": "true"})
    assert run.returncode == 1
    critical, = [ln for ln in run.stdout.splitlines() if ln.startswith("CRITICAL CVE-8")]
    high, = [ln for ln in run.stdout.splitlines() if ln.startswith("HIGH CVE-9")]
    assert "libfoo@1.0" in critical and "1.2.3" in critical and "accepted-findings" not in critical
    assert "libfoo@1.0" in high and "docker/accepted-findings.txt" in high and "reason" in high
    annotated = [ln for ln in run.stdout.splitlines() if ln.startswith("::error ")]
    assert [("CVE-8" in ln, "CVE-9" in ln) for ln in annotated] == [(True, False), (False, True)]


def _answers() -> dict[str, str]:
    """What each program prints in a good image, by the path the check starts it at."""
    check = _load("check_sandbox_image")
    pins = check.pins()
    answers = {"uv": f"uv {pins['uv']}", "pnpm": pins["pnpm"], "node": f"v{pins['node']}",
               "claude": f"{pins['claude']} (Claude Code)", "git": "git version 2.47.3",
               "gh": "gh version 2.80.0 (2026-01-01)"}
    answers.update({f"{check.TOOLBOX}/{name}": f"{name} {version}"
                    for name, version in check.toolbox_pins().items()})
    return answers


def _run_from(answers):
    return lambda command: (0, answers[command[0]]) if command[0] in answers else (127, "")


def test_the_sandbox_check_compares_each_tool_with_what_the_dockerfiles_pin():
    check = _load("check_sandbox_image")
    assert set(check.pins()) == {"uv", "pnpm", "node", "claude"}
    answers = _answers()
    assert check.check(_run_from(answers), toolbox=True) == []
    assert any("pnpm" in p for p in check.check(_run_from({**answers, "pnpm": "9.0.0"})))
    del answers["gh"]
    assert any("gh did not start" in p for p in check.check(_run_from(answers)))


def test_every_agent_cli_the_dockerfiles_install_is_started_in_the_sandbox_image():
    """The toolbox's CLIs are pinned by the worker Dockerfile's `HARNESS_*` arguments: the check reads
    them there, so one added tomorrow is started too."""
    check = _load("check_sandbox_image")
    text = dockerfiles.instructions((dockerfiles.DOCKER / "worker.Dockerfile").read_text())
    declared = {name.lower() for name in re.findall(r"^ARG HARNESS_(\w+)", text, re.MULTILINE)}
    assert declared >= {"claude", "codex", "kimi", "opencode"}
    assert set(check.toolbox_pins()) == declared
    for name in declared:
        answers = _answers()
        answers[f"{check.TOOLBOX}/{name}"] = "0.0.1"
        problem, = check.check(_run_from(answers), toolbox=True)
        assert name in problem and check.toolbox_pins()[name] in problem
        del answers[f"{check.TOOLBOX}/{name}"]
        problem, = check.check(_run_from(answers), toolbox=True)
        assert f"{name} did not start" in problem


def test_the_toolbox_is_mounted_where_a_box_mounts_it():
    from beeverforge.adapters.sandbox.container import TOOLBOX_MOUNT
    assert _load("check_sandbox_image").TOOLBOX == TOOLBOX_MOUNT


@pytest.mark.slow
def test_every_tool_starts_in_the_built_sandbox_image():
    """On the REAL images, which CI's integration job builds and names on every pull request (held by
    `test_ci_builds_both_images_and_runs_the_opt_in_test_on_them`): the toolbox is the worker's."""
    from beeverforge.runtime import toolbox
    sandbox, worker = os.environ.get("TEST_SANDBOX_IMAGE"), os.environ.get("TEST_WORKER_IMAGE")
    if not sandbox or not worker:
        pytest.skip("set TEST_SANDBOX_IMAGE and TEST_WORKER_IMAGE to built images to start their tools")
    if not _a_daemon_answers():
        pytest.skip(f"no Docker daemon answers, so {sandbox} cannot be run")
    run = subprocess.run([sys.executable, "-I", str(ROOT / "scripts" / "check_sandbox_image.py"), sandbox,
                          "--toolbox", worker, "--toolbox-at", str(toolbox.SOURCE)],
                         capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr


# ── the scripts the release runs, with stand-ins for `trivy`, `docker` and `skopeo` ──────────────

def _stand_in(bin_dir: pathlib.Path, name: str, body: str) -> None:
    """An executable that writes its arguments to `calls`, one call a line, then runs `body`."""
    bin_dir.mkdir(exist_ok=True)
    path = bin_dir / name
    path.write_text(f'#!/bin/sh\necho "{name} $*" >> "{bin_dir.parent / "calls"}"\n{body}')
    path.chmod(0o755)


def _tools(tmp_path, *, trivy_json: str | None, versions: dict[str, str]) -> dict[str, str]:
    bin_dir = tmp_path / "bin"
    trivy = "exit 3\n"
    if trivy_json is not None:
        (tmp_path / "trivy-body.json").write_text(trivy_json)
        trivy = (f'while [ "$1" != "--output" ]; do shift; done\ncp "{tmp_path}/trivy-body.json" "$2"\n')
    _stand_in(bin_dir, "trivy", trivy)
    cases = "".join(f'  {tool}) echo "{out}";;\n' for tool, out in versions.items())
    _stand_in(bin_dir, "docker",
              '[ "$1" = run ] || exit 0\nwhile [ "$1" != "--entrypoint" ]; do shift; done\n'
              f'case "$2" in\n  true) ;;\n{cases}  *) exit 127;;\nesac\n')
    _stand_in(bin_dir, "skopeo", "exit 0\n")
    return {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}


def _release_scan(tmp_path, report_json, versions):
    """The layout script, which loads the image and hands it to `scan_sandbox_image.py`."""
    env = _tools(tmp_path, trivy_json=report_json, versions=versions)
    run = subprocess.run(["sh", str(ROOT / "scripts" / "scan-sandbox-layout.sh"), str(tmp_path / "layout"),
                          "localhost/toolbox:scan", str(tmp_path / "kept")],
                         capture_output=True, text=True, env=env)
    return run, tmp_path / "kept" / "sandbox-image-trivy.json"


def test_the_release_scan_passes_a_clean_image_and_keeps_the_report(tmp_path):
    run, kept = _release_scan(tmp_path, json.dumps(_report()), _answers())
    assert run.returncode == 0, run.stdout + run.stderr
    assert kept.is_file()
    calls = (tmp_path / "calls").read_text().splitlines()
    copied, = [c for c in calls if c.startswith("skopeo ")]
    assert f"oci:{tmp_path / 'layout'}" in copied, "it scans another image than the layout"
    scanned, = [c for c in calls if c.startswith("trivy ")]
    assert "--image-src docker" in scanned, "a registry's image of the same name could be scanned"
    assert scanned.split()[-1] in copied


def test_the_release_scan_fails_on_a_fixable_critical_and_still_keeps_the_report(tmp_path):
    run, kept = _release_scan(tmp_path, json.dumps(_report(_v("CVE-7", "CRITICAL"))), _answers())
    assert run.returncode == 1 and "CVE-7" in run.stdout
    assert "CVE-7" in kept.read_text()


@pytest.mark.parametrize("tool", ["gh", "codex"])
def test_the_release_scan_fails_when_a_tool_does_not_start_in_the_image(tmp_path, tool):
    versions = {path: said for path, said in _answers().items() if path.split("/")[-1] != tool}
    run, _ = _release_scan(tmp_path, json.dumps(_report()), versions)
    assert run.returncode == 1 and f"{tool} did not start" in run.stdout


def test_an_image_trivy_could_not_scan_is_not_a_pass(tmp_path):
    run, kept = _release_scan(tmp_path, None, _answers())
    assert run.returncode == 2 and not kept.exists()


def test_a_scanner_that_is_not_the_pinned_one_is_refused(tmp_path):
    # The machine's name and the digest tool are stand-ins too: a Mac runs this suite, without them.
    _stand_in(tmp_path / "bin", "uname", '[ "$1" = -s ] && echo Linux || echo x86_64\n')
    _stand_in(tmp_path / "bin", "sha256sum", 'echo "0000  $1"\n')
    _stand_in(tmp_path / "bin", "curl", 'while [ "$1" != "-o" ]; do shift; done\necho other > "$2"\n')
    run = subprocess.run(["sh", str(ROOT / "scripts" / "install-trivy.sh"), str(tmp_path / "out")],
                         capture_output=True, text=True,
                         env={**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"})
    assert run.returncode == 1 and "is not the pinned" in run.stderr
    assert not (tmp_path / "out" / "trivy").exists()


def test_the_scanner_is_refused_by_name_on_a_system_it_was_not_built_for(tmp_path):
    """A Mac's `uname -m` is one of the pinned architectures: the Linux program would be installed
    there, and reported as such."""
    _stand_in(tmp_path / "bin", "uname", '[ "$1" = -s ] && echo Darwin || echo arm64\n')
    _stand_in(tmp_path / "bin", "curl", "exit 0\n")
    run = subprocess.run(["sh", str(ROOT / "scripts" / "install-trivy.sh"), str(tmp_path / "out")],
                         capture_output=True, text=True,
                         env={**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}"})
    assert run.returncode == 1 and "Darwin" in run.stderr and "install Trivy" in run.stderr
    assert "curl" not in (tmp_path / "calls").read_text() and not (tmp_path / "out").exists()


def test_the_layouts_that_were_scanned_are_published_byte_for_byte_and_tagged_last(tmp_path):
    layouts = []
    for arch in ("amd64", "arm64"):
        layout = tmp_path / arch
        layout.mkdir()
        (layout / "index.json").write_text(json.dumps({"manifests": [{"digest": f"sha256:{arch}"}]}))
        layouts.append(str(layout))
    _stand_in(tmp_path / "bin", "skopeo", "exit 0\n")
    created = json.dumps({"containerimage.descriptor": {"digest": "sha256:whole"}})  # as buildx 0.39.1
    _stand_in(tmp_path / "bin", "docker", f"echo '{created}' > \"$5\"\n")
    output = tmp_path / "output"
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}",
           "TAGS": "reg/x:v1.2.3\nreg/x:1.2\n", "GITHUB_OUTPUT": str(output)}
    command = ["sh", str(ROOT / "scripts" / "publish-scanned-image.sh"), "reg/x", *layouts]
    run = subprocess.run(command, capture_output=True, text=True, env=env)
    assert run.returncode == 0, run.stderr
    calls = (tmp_path / "calls").read_text().splitlines()
    for call, arch in zip(calls[:2], ("amd64", "arm64"), strict=True):
        assert call.startswith("skopeo copy --all --preserve-digests ")
        assert call.endswith(f"oci:{tmp_path / arch} docker://reg/x@sha256:{arch}")
    assert calls[2].startswith("docker buildx imagetools create --metadata-file ")
    assert calls[2].endswith(" --tag reg/x:v1.2.3 --tag reg/x:1.2 reg/x@sha256:amd64 reg/x@sha256:arm64")
    assert output.read_text() == "digest=sha256:whole\n"

    _stand_in(tmp_path / "bin", "skopeo", "exit 1\n")
    (tmp_path / "calls").unlink()
    assert subprocess.run(command, capture_output=True, env=env).returncode != 0
    assert "imagetools" not in (tmp_path / "calls").read_text(), "a failed copy was tagged"

    (tmp_path / "calls").unlink()
    (tmp_path / "arm64" / "index.json").unlink()
    gone = subprocess.run(command, capture_output=True, text=True, env=env)
    assert gone.returncode == 1 and not (tmp_path / "calls").exists(), "one was copied all the same"
    assert f"no scanned image at {tmp_path / 'arm64'}" in gone.stderr
    assert "re-run all of its jobs" in gone.stderr


# ── the release workflow, parsed ─────────────────────────────────────────────────────────────────

SCAN = "sandbox_image"
ARCHITECTURES = {"amd64", "arm64"}


def _release() -> dict:
    return yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text())


def _needs(jobs: dict, name: str) -> set[str]:
    direct = jobs[name].get("needs") or []
    direct = [direct] if isinstance(direct, str) else direct
    return set(direct).union(*(_needs(jobs, n) for n in direct))


def _step(job: dict, words: str) -> dict | None:
    return next((s for s in job.get("steps", [])
                 if words in str(s.get("run", "")) or words in str(s.get("uses", ""))), None)


def _unscanned(workflow: dict) -> list[str]:
    """Every way this workflow could publish a sandbox image no scan passed, one line each."""
    jobs, problems = workflow["jobs"], []
    job = jobs.get(SCAN, {})
    scan = _step(job, "scripts/scan-sandbox-layout.sh")
    if scan is None:
        return [f"no step of `{SCAN}` scans the sandbox image"]
    if any(k in where for k in ("if", "continue-on-error") for where in (job, scan)):
        problems.append("the scan can be skipped or its failure ignored")
    if {row["arch"] for row in job["strategy"]["matrix"]["include"]} != ARCHITECTURES:
        problems.append("a published architecture is not scanned")
    if job.get("permissions") != {"contents": "read"}:
        problems.append("the job that runs the scanner can write")
    steps = job["steps"]
    if any((s.get("with") or {}).get("push") for s in steps):
        problems.append("the scan's job pushes")
    kept = [s for s in steps[steps.index(scan):] if s.get("if") == "always()"
            and "upload-artifact" in s.get("uses", "") and "scan-report" in s["with"]["path"]]
    if not kept:
        problems.append("the report is not kept when the scan fails")
    for name, other in jobs.items():
        writes = "write" in (other.get("permissions") or workflow["permissions"]).values()
        if writes and SCAN not in _needs(jobs, name):
            problems.append(f"`{name}` can publish before the scan")
        if writes and re.search(r"always\(\)|failure\(\)|cancelled\(\)", str(other.get("if", ""))):
            problems.append(f"`{name}` runs after a scan that failed")
    return problems


def test_the_release_scans_the_sandbox_image_before_anything_is_published():
    assert _unscanned(_release()) == []


def _without_the_scan(jobs):
    jobs[SCAN]["steps"].remove(_step(jobs[SCAN], "scan-sandbox-layout.sh"))


def _scan_after_the_publish(jobs):
    jobs["base_image"]["needs"] = "contract"
    jobs[SCAN]["needs"] = "images"


def _wheel_first(jobs):
    jobs["pypi"]["needs"] = "contract"


def _failure_ignored(jobs):
    _step(jobs[SCAN], "scan-sandbox-layout.sh")["continue-on-error"] = True


def _one_architecture(jobs):
    jobs[SCAN]["strategy"]["matrix"]["include"].pop()


def _report_only_on_a_pass(jobs):
    for step in jobs[SCAN]["steps"]:
        if step.get("if") == "always()":
            del step["if"]


@pytest.mark.parametrize("broken", [_without_the_scan, _scan_after_the_publish, _wheel_first,
                                    _failure_ignored, _one_architecture, _report_only_on_a_pass])
def test_the_workflow_check_fails_on(broken):
    workflow = copy.deepcopy(_release())
    assert _unscanned(workflow) == []
    broken(workflow["jobs"])
    assert _unscanned(workflow)


def test_the_published_sandbox_is_the_scanned_one_and_not_a_second_build():
    jobs = _release()["jobs"]
    built = _step(jobs[SCAN], "scan-sandbox-layout.sh")
    names = {s["with"]["name"]: s for s in jobs[SCAN]["steps"] if "upload-artifact" in s.get("uses", "")}
    handed, = [s for name, s in names.items() if name.startswith("scanned-images-")]
    steps = jobs[SCAN]["steps"]
    assert steps.index(handed) > steps.index(built) and "if" not in handed
    # as long as a tag's run can be started again, for one whose other architecture failed
    assert handed["with"]["retention-days"] == "${{ startsWith(github.ref, 'refs/tags/') && 30 || 3 }}"

    assert _step(jobs["base_image"], "build-push-action") is None
    rows = {row["image"]: row for row in jobs["images"]["strategy"]["matrix"]["include"]}
    assert {name for name, row in rows.items() if row.get("scanned")} == {"beeverforge-sandbox"}
    assert _step(jobs["images"], "build-push-action")["if"] == "${{ !matrix.scanned }}"
    for job, layout in (("base_image", "base"), ("images", "sandbox")):
        assert _step(jobs[job], "download-artifact")["with"]["pattern"] == "scanned-images-*"
        command = _step(jobs[job], "publish-scanned-image.sh")["run"].split()
        assert {f"scanned-images/scanned-images-{arch}/{layout}" for arch in ARCHITECTURES} <= set(command)


def _the_base_it_stands_on(job: dict) -> bool:
    """The sandbox is built on the base this same job built: the name the Dockerfile is given is
    mapped to that base's layout, by its digest. Without it BuildKit takes the one published last."""
    builds = {s["with"]["file"]: s for s in job["steps"] if "build-push-action" in s.get("uses", "")}
    base, sandbox = builds["docker/base-python.Dockerfile"], builds["docker/sandbox.Dockerfile"]
    layout = base["with"]["outputs"].partition("dest=")[2]
    name = sandbox["with"]["build-args"].strip().removeprefix("BEEVERFORGE_BASE_IMAGE=")
    given = sandbox["with"].get("build-contexts", "").strip()
    return given == f"{name}=oci-layout://{layout}@${{{{ steps.{base['id']}.outputs.digest }}}}"


def test_the_sandbox_stands_on_the_base_of_the_same_run():
    job = _release()["jobs"][SCAN]
    assert _the_base_it_stands_on(job)
    sandbox, = [s for s in job["steps"] if s.get("with", {}).get("file") == "docker/sandbox.Dockerfile"]
    given = sandbox["with"].pop("build-contexts")
    assert not _the_base_it_stands_on(job)
    sandbox["with"]["build-contexts"] = given.replace("beeverforge-base", "beeverforge-bose")
    assert not _the_base_it_stands_on(job)


def test_the_release_builds_the_sandbox_with_no_cached_layer():
    """A cached `apt-get upgrade` is yesterday's: the next build would not take today's fixes."""
    steps = _release()["jobs"][SCAN]["steps"]
    builds = {s["with"]["file"]: s["with"] for s in steps if "build-push-action" in s.get("uses", "")}
    for dockerfile in ("docker/base-python.Dockerfile", "docker/sandbox.Dockerfile"):
        assert builds[dockerfile]["no-cache"] is True and "cache-from" not in builds[dockerfile]
    assert builds["docker/base-python.Dockerfile"]["pull"] is True


# ── the pull requests that change the image ──────────────────────────────────────────────────────

def _scan_in_ci(tmp_path, changed: list[str], *, event="pull_request", found=(), before=None):
    """`before` is `pyproject.toml` as the base has it; the head's is this checkout's own."""
    base = tmp_path / "pyproject.base.toml"
    base.write_text((ROOT / "pyproject.toml").read_text() if before is None else before)
    env = _tools(tmp_path, trivy_json=json.dumps(_report(*found)), versions=_answers())
    env["GITHUB_EVENT_NAME"] = event
    run = subprocess.run(["sh", str(ROOT / "scripts" / "scan-changed-sandbox.sh"), "ci-sandbox:local",
                          str(tmp_path / "kept"), str(tmp_path / "bin"), str(base)],
                         input="".join(f"{path}\n" for path in changed),
                         capture_output=True, text=True, env=env)
    calls = tmp_path / "calls"
    return run, calls.is_file() and "trivy image" in calls.read_text()


@pytest.mark.parametrize("changed", [
    ["docker/sandbox.Dockerfile"], ["docs/README.md", "docker/accepted-findings.txt"],
    ["scripts/scan_sandbox_image.py"], ["scripts/image_scan.py"], ["scripts/install-trivy.sh"]])
def test_a_pull_request_that_changes_the_image_is_scanned_and_a_finding_fails_it(tmp_path, changed):
    run, scanned = _scan_in_ci(tmp_path, changed, found=[_v("CVE-7", "CRITICAL")])
    assert scanned and run.returncode == 1 and "CVE-7" in run.stdout, run.stdout + run.stderr
    assert "CVE-7" in (tmp_path / "kept" / "sandbox-image-trivy.json").read_text()


@pytest.mark.parametrize("changed, event", [
    (["beeverforge/api/app.py", "docs/docker/notes.md", "scripts/release_notes.py"], "pull_request"),
    ([], "pull_request"),
    (["docker/sandbox.Dockerfile"], "push")])
def test_a_new_flaw_holds_up_no_change_that_leaves_the_image_alone(tmp_path, changed, event):
    run, scanned = _scan_in_ci(tmp_path, changed, event=event, found=[_v("CVE-7", "CRITICAL")])
    assert run.returncode == 0 and not scanned and "not scanned: " in run.stdout


def _pyproject(*, version: bool = False, dependency: bool = False, comment: bool = False) -> str:
    """This checkout's `pyproject.toml` with those parts as an older base would have them."""
    text = (ROOT / "pyproject.toml").read_text()
    if version:
        text = re.sub(r'^version = ".*"$', 'version = "0.0.1"', text, count=1, flags=re.MULTILINE)
    if dependency:
        text = re.sub(r"^dependencies = \[", 'dependencies = [\n    "left-out==1",', text, count=1,
                      flags=re.MULTILINE)
    if comment:
        text += "\n# a note\n"
    assert (text != (ROOT / "pyproject.toml").read_text()) is (version or dependency or comment)
    return text


@pytest.mark.parametrize("before, scan", [
    ({"dependency": True}, True),
    ({"version": True, "dependency": True}, True),
    ({"version": True}, False),
    ({"version": True, "comment": True}, False)])
def test_a_changed_dependency_is_scanned_and_a_changed_version_line_is_not(tmp_path, before, scan):
    """The night's own pull requests change the version: a flaw published that day stops no night
    there, and a dependency that comes with one is still scanned."""
    run, scanned = _scan_in_ci(tmp_path, ["pyproject.toml"], found=[_v("CVE-7", "CRITICAL")],
                               before=_pyproject(**before))
    assert (scanned, run.returncode) == (scan, 1 if scan else 0), run.stdout + run.stderr


def test_a_base_pyproject_that_cannot_be_read_is_scanned(tmp_path):
    assert _scan_in_ci(tmp_path, ["pyproject.toml"], before="not toml [")[1]


def test_ci_hands_that_script_the_image_it_built_and_the_files_the_pull_request_changes():
    steps = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())["jobs"]["integration"]["steps"]
    built, scan = (next(i for i, s in enumerate(steps) if words in str(s.get("run", "")))
                   for words in ("docker/sandbox.Dockerfile", "scan-changed-sandbox.sh"))
    tests = next(i for i, s in enumerate(steps) if s.get("run") == "make test-integration")
    # after the tests and whatever they said: neither result hides the other
    assert built < tests < scan and "if" not in steps[tests]
    assert steps[scan]["if"] == "${{ !cancelled() }}" and "continue-on-error" not in steps[scan]
    diff, base, command = steps[scan]["run"].strip().splitlines()
    assert base == 'git show HEAD^1:pyproject.toml > "$RUNNER_TEMP/pyproject.base.toml"'
    assert '"$RUNNER_TEMP/pyproject.base.toml" <' in command
    assert diff == 'git diff --name-only --no-renames HEAD^1 HEAD > "$RUNNER_TEMP/changed"'
    assert command.endswith('< "$RUNNER_TEMP/changed"')
    checkout = next(s for s in steps if s.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["fetch-depth"] == 2, "without the base, HEAD^1 is not there to compare with"
    assert f"docker build -t {command.split()[2]} " in steps[built]["run"], "it scans another image"
    kept, = [s for s in steps if "scan-report" in str((s.get("with") or {}).get("path", ""))]
    assert kept["if"] == "always()"
