"""A release's page tells how to install THAT release (#531).

MEASURED. On 2026-10-05 the page of v0.5.0-rc.1, the first release candidate, printed the one-line
install, `curl -fsSL https://beeverforge.com/install.sh | sh`. That line resolves the latest
FINAL release, and a candidate never is one (docs/RELEASING.md), so the page told its testers to
install v0.4.2. The release manager corrected it by hand.

The page's top is now written by `scripts/release-page-body.sh <tag>`, which the workflow runs and
this file runs for both kinds of tag:

  a final       the one-line install, and the upgrade by `--force`
  a candidate   its own installer with `--version`, the upgrade, the way back, and the wheel's
                exact version when this run publishes it — and NOT the one-line install
  every tag     the three images published under it, and the panel's image it was tested with
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "release-page-body.sh"
ONE_LINE = "curl -fsSL https://beeverforge.com/install.sh | sh"
ASSETS = "https://github.com/BeeverForge/beeverforge-oss/releases/download"


def _page(tag: str, *, wheel_published: bool = True) -> str:
    env = {**os.environ, "WHEEL_PUBLISHED": "true" if wheel_published else "false"}
    done = subprocess.run(["sh", str(SCRIPT), tag], capture_output=True, text=True, check=True,
                          env=env)
    return done.stdout


@pytest.mark.parametrize("tag, wheel", [("v0.5.0-rc.1", "0.5.0rc1"), ("v0.6.0-rc.12", "0.6.0rc12")])
def test_a_candidates_page_installs_the_candidate_by_name(tag, wheel):
    page = _page(tag)
    assert f"curl -fsSL {ASSETS}/{tag}/install.sh -o install.sh" in page, page
    assert f"sh install.sh --version {tag}\n" in page, page
    assert f"sh install.sh --version {tag} --dir <the installation's directory> --force" in page
    assert f"pip install beeverforge=={wheel}" in page, page
    assert "pre-release" in page and "not rehearsed" in page, page
    version = tag[1:].split("-", 1)[0]
    assert f"the tracking issue **Release {version}**" in page, page
    assert f"%22Release+{version}%22" in page, "the link does not search for its tracking issue"
    assert ONE_LINE not in page, "a candidate's page tells its testers to install the last final"


def test_the_wheel_is_named_only_when_this_run_publishes_it():
    assert "pip install" not in _page("v0.5.0-rc.1", wheel_published=False)


def test_a_final_page_installs_with_the_one_line_install():
    page = _page("v0.5.0")
    assert ONE_LINE + "\n" in page, page
    assert "--force" in page, "the upgrade path is not on the page"
    assert "pre-release" not in page and "--version" not in page, page


@pytest.mark.parametrize("tag", ["v0.5.0-rc.1", "v0.5.0"])
def test_every_page_names_the_images_published_under_its_tag(tag):
    page = _page(tag)
    for image in ("worker", "sandbox", "cli"):
        assert f"`ghcr.io/beeverforge/beeverforge-{image}:{tag}`" in page, page
    assert "sha256sum -c SHA256SUMS --ignore-missing" in page


def _panel_image() -> str:
    services = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    return services["front-end"]["image"]


@pytest.mark.parametrize("tag", ["v0.5.0-rc.1", "v0.5.0"])
def test_every_page_names_the_panel_it_was_tested_with(tag):
    """BeeverForge/beeverforge-panel#9: a core release says which panel tag and digest it was
    tested with. That is the reference its own compose file pins, which the suite pulls and serves
    through (ADR-0059 D4)."""
    page = _page(tag)
    assert f"- `{_panel_image()}`\n" in page, page
    assert "The panel this release was tested with" in page, page


def test_the_panel_on_the_page_is_read_from_the_compose_file_it_ships(tmp_path):
    """A COPY OF THE REFERENCE IN THE SCRIPT WOULD PASS THE TEST ABOVE UNTIL THE DIGEST MOVED. So
    the script runs beside a compose file that pins another digest, and the page must follow it."""
    (tmp_path / "scripts").mkdir()
    script = tmp_path / "scripts" / SCRIPT.name
    script.write_text(SCRIPT.read_text())
    another = _panel_image().rsplit("@sha256:", 1)[0] + "@sha256:" + "a1" * 32
    compose = (ROOT / "docker-compose.yml").read_text().replace(_panel_image(), another)
    assert another in compose
    (tmp_path / "docker-compose.yml").write_text(compose)

    done = subprocess.run(["sh", str(script), "v0.5.0"], capture_output=True, text=True,
                          env={**os.environ, "WHEEL_PUBLISHED": "false"})

    assert f"- `{another}`\n" in done.stdout, done.stdout
    assert _panel_image() not in done.stdout


def _paragraphs(block: str) -> list[list[str]]:
    """The paragraphs of some prose, each as its lines. A blank line ends one, and so does a line
    that opens an item (`- `): Markdown starts a new item there, and the release page with it."""
    found: list[list[str]] = []
    for chunk in block.split("\n\n"):
        lines = [line.strip() for line in chunk.strip().splitlines() if line.strip()]
        while lines:
            if lines[0].startswith(("#", "- ")):
                lines = lines[1:]
                continue
            run = [lines[0]]
            for line in lines[1:]:
                if line.startswith(("#", "- ")):
                    break
                run.append(line)
            found.append(run)
            lines = lines[len(run):]
    return found


def test_a_paragraph_on_the_page_is_one_line():
    """A release page renders a newline inside a paragraph as a line break.

    THE NEXT ITEM IS NOT THE PARAGRAPH ABOVE IT. A note of two paragraphs (`changes/589.fix.md`)
    renders as an item with its second paragraph indented beneath it, and the next note's item
    follows on the next line — where Markdown starts a new item. Read up to the blank line, the
    second paragraph and the next item were one paragraph "wrapped over lines", so every pull
    request carrying a note that sorts after #589 failed here, and `main` passed only because no
    note did."""
    for tag in ("v0.5.0-rc.1", "v0.5.0"):
        for block in _page(tag).split("```")[::2]:          # the prose, between the fences
            for lines in _paragraphs(block):
                assert len(lines) == 1, f"{tag}: a paragraph wrapped over lines: {lines}"


def test_a_paragraph_is_read_up_to_the_item_that_follows_it_and_no_further():
    """Both halves, so the reading cannot pass by reading nothing: the item after a note's second
    paragraph starts its own, and a sentence wrapped over two lines is still one paragraph."""
    page = ("- **A** first (#589).\n\n  The second paragraph of the same note.\n"
            "- **B** the next note (#602).\n\nA sentence wrapped\nover two lines.\n")

    assert _paragraphs(page) == [["The second paragraph of the same note."],
                                 ["A sentence wrapped", "over two lines."]]


def test_something_that_is_not_a_version_tag_is_refused():
    done = subprocess.run(["sh", str(SCRIPT), "main"], capture_output=True, text=True)
    assert done.returncode == 2 and "is not a version tag" in done.stderr


def test_the_workflow_writes_the_page_with_the_script_and_publishes_it():
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "release.yml").read_text())
    steps = workflow["jobs"]["release"]["steps"]
    [write] = [s for s in steps if "release-page-body.sh" in str(s.get("run", ""))]
    assert write["env"]["TAG"] == "${{ github.ref_name }}"
    assert write["env"]["WHEEL_PUBLISHED"] == "${{ vars.PYPI_TRUSTED_PUBLISHER == 'true' }}"
    pypi = workflow["jobs"]["pypi"]["if"]
    assert "vars.PYPI_TRUSTED_PUBLISHER == 'true'" in pypi, "the page's gate is not the publish's"
    assert write["run"].strip() == 'sh scripts/release-page-body.sh "$TAG" > release-page.md'
    [publish] = [s for s in steps if str(s.get("uses", "")).startswith("softprops/action-gh-release")]
    assert publish["with"]["body_path"] == "release-page.md"
    assert "body" not in publish["with"], "a second, inline page that the script does not write"
    assert steps.index(write) < steps.index(publish)
