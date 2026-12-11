"""A re-run of `beeverforge init --force` keeps every value the file it replaces already holds.

THE DEFECT, MEASURED BEFORE IT WAS FIXED. The README and the installer both say the upgrade is to
re-run the installer with `--force`, and that "your answers survive it". On 2026-09-27, `install.sh`
from `main` installed v0.2.1 into an isolated directory. Three credentials were then filled in, a
published port moved and a row added, and the installer was re-run with `--version v0.3.0 --force`.
Afterwards `BEEVERFORGE_BOT_TOKEN`, `CLAUDE_CODE_OAUTH_TOKEN` and `BEEVERFORGE_PANEL_TOKEN` were
empty, `PANEL_PORT` was back at 8787 and the added row was gone. No copy was left, and the stack
restarts without them. `init --force` wrote the answers' file over the one that held them.

These tests hold what a regression would cost:

  1. a row the person filled keeps its value, and a row only the old file had is kept too;
  2. a row the person left empty takes what this run generates or discovers;
  3. the pinned version is never carried, because the installer pins the release it installs;
  4. what was kept is named, and a value never reaches the terminal;
  5. a file that exists and cannot be read is refused, never written over;
  6. a first run, with no file to keep from, is unchanged;
  7. the work directory the file ends with is the one that is made (review of #366);
  8. the to-do list drops a sentence only when every row it names was kept (review of #366);
  9. a value this file once wrote and no longer does is today's after the re-run, and the same
     value set anywhere else, or any other value set there, is kept (BeeverForge/beeverforge-panel#9).
"""

from __future__ import annotations

import re

import pytest
from typer.testing import CliRunner

from beeverforge.cli import app
from beeverforge.onboarding.deployment import (
    CORE_CONTAINER,
    Answers,
    carry_over,
    render,
    still_to_do,
)

#: The installer's own answers (`install.sh` states the runtime; the rest is what an unattended
#: install passes after `--`).
_FLAGS = ["--runtime", "compose",
          "--forge", "github", "--tracker", "github", "--harness", "claude_code",
          "--github-auth", "token", "--claude-auth", "subscription", "--channel", "panel"]

_BOT = "ghp_UPGRADEMARKERbot000000000000000000000"
_CLAUDE = "sk-ant-oat01-UPGRADEMARKERclaude"
_PANEL = "UPGRADEMARKERpanel"


@pytest.fixture(autouse=True)
def _no_login_on_this_machine(monkeypatch, tmp_path):
    """No forge login of whoever runs the suite is read into a test file, and the job workspace is
    this test's own."""
    monkeypatch.setattr("beeverforge.credentials.discover_forge_token", lambda kind: None)
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))


def _rows(text: str) -> dict[str, str]:
    return dict(re.findall(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", text, re.MULTILINE))


def _the_file_a_person_has(dest) -> None:
    """What an install's `.env.compose` looks like once somebody has used it: the file the answers
    produced, with the credentials filled in, a port moved, a row added and the installer's pin."""
    text = render(Answers(runtime="compose", forge="github", tracker="github",
                          harness="claude_code", github_auth="token",
                          claude_auth="subscription", channel="panel",
                          panel_exposed=True)).text
    text = (text.replace("BEEVERFORGE_BOT_TOKEN=\n", f"BEEVERFORGE_BOT_TOKEN={_BOT}\n")
                .replace("CLAUDE_CODE_OAUTH_TOKEN=\n", f"CLAUDE_CODE_OAUTH_TOKEN={_CLAUDE}\n")
                .replace("PANEL_PORT=8787\n", "PANEL_PORT=8899\n"))
    text = re.sub(r"^BEEVERFORGE_PANEL_TOKEN=.*$", f"BEEVERFORGE_PANEL_TOKEN={_PANEL}", text,
                  flags=re.MULTILINE)
    text += "BEEVERFORGE_MAX_CONCURRENT_JOBS=2\nBEEVERFORGE_VERSION=v0.3.0\n"
    dest.write_text(text)
    dest.chmod(0o600)


# ── 1-4. the upgrade, through the command the installer runs ────────────────────────────────────

def test_an_upgrade_keeps_every_value_the_file_holds(tmp_path):
    dest = tmp_path / ".env.compose"
    _the_file_a_person_has(dest)

    result = CliRunner().invoke(app, ["init", *_FLAGS, "--panel-exposed", "--out", str(dest),
                                      "--force"])

    assert result.exit_code == 0, result.output
    rows = _rows(dest.read_text())
    assert rows["BEEVERFORGE_BOT_TOKEN"] == _BOT, "the forge credential was emptied"
    assert rows["CLAUDE_CODE_OAUTH_TOKEN"] == _CLAUDE, "the harness credential was emptied"
    assert rows["BEEVERFORGE_PANEL_TOKEN"] == _PANEL, (
        "the panel's token was regenerated, locking out everyone who holds the old one")
    assert rows["PANEL_PORT"] == "8899", "a port the person moved went back to the default"
    assert rows["BEEVERFORGE_MAX_CONCURRENT_JOBS"] == "2", "a row the person added was dropped"
    assert "BEEVERFORGE_VERSION" not in rows, (
        "the old pin was carried over, and the installer only writes one when there is none")
    assert (dest.stat().st_mode & 0o777) == 0o600


# ── 9. a default the platform has since changed ──────────────────────────────────────────────────

def test_an_upgrade_rewrites_the_cores_old_container_name_and_keeps_the_rest(tmp_path):
    """THE CORE'S CONTAINER WAS `beeverforge-panel`, and every compose `.env.compose` says so in
    BEEVERFORGE_PANEL_CONTAINER, because `init` wrote it there. The core's service is `core` now
    and its container `beeverforge-core` (BeeverForge/beeverforge-panel#9). Carried as the
    person's value, the old name would have the worker join a container that no longer exists to
    every preview's network, and no preview could be opened, while nothing else looked wrong."""
    dest = tmp_path / ".env.compose"
    _the_file_a_person_has(dest)
    text = re.sub(r"^BEEVERFORGE_PANEL_CONTAINER=.*$", "BEEVERFORGE_PANEL_CONTAINER=beeverforge-panel",
                  dest.read_text(), flags=re.MULTILINE)
    assert "\nBEEVERFORGE_PANEL_CONTAINER=beeverforge-panel\n" in text
    dest.write_text(text)

    result = CliRunner().invoke(app, ["init", *_FLAGS, "--panel-exposed", "--out", str(dest),
                                      "--force"])

    assert result.exit_code == 0, result.output
    rows = _rows(dest.read_text())
    assert rows["BEEVERFORGE_PANEL_CONTAINER"] == CORE_CONTAINER == "beeverforge-core"
    assert rows["BEEVERFORGE_BOT_TOKEN"] == _BOT and rows["PANEL_PORT"] == "8899", (
        "rewriting one former default took a value the person set with it")
    kept = next((line for line in result.output.splitlines()
                 if "kept from the file it replaced" in line), "")
    assert "BEEVERFORGE_PANEL_CONTAINER" not in kept, "the old default is said to be kept"


@pytest.mark.parametrize("held, after", [
    ("beeverforge-panel", CORE_CONTAINER),
    ('"beeverforge-panel"', CORE_CONTAINER),
    ("beeverforge-panel  ", CORE_CONTAINER),
    ("edge-core", "edge-core"),
], ids=["the old default", "quoted", "with trailing spaces", "a name somebody chose"])
def test_only_the_old_default_is_rewritten_never_a_choice(held, after):
    """Compose reads `"x"` and `x  ` as `x`, so those are the old default too. A name somebody
    gave the core's container is theirs, and is carried as every value is."""
    rendered = f"BEEVERFORGE_PANEL_CONTAINER={CORE_CONTAINER}\nPANEL_PORT=8787\n"

    out, kept = carry_over(f"BEEVERFORGE_PANEL_CONTAINER={held}\nPANEL_PORT=8899\n", rendered)

    assert _rows(out)["BEEVERFORGE_PANEL_CONTAINER"] == after
    assert _rows(out)["PANEL_PORT"] == "8899"
    assert ("BEEVERFORGE_PANEL_CONTAINER" in kept) is (after != CORE_CONTAINER)


def test_the_same_value_in_another_row_is_carried():
    """The rule is a row's and a value's together: `beeverforge-panel` is also the name of the new
    panel's repository and image, and nobody's platform name or added row is touched for it."""
    previous = "BEEVERFORGE_PLATFORM_NAME=beeverforge-panel\nMY_OWN_ROW=beeverforge-panel\n"

    out, kept = carry_over(previous, "BEEVERFORGE_PLATFORM_NAME=BeeverForge\n")

    assert _rows(out)["BEEVERFORGE_PLATFORM_NAME"] == "beeverforge-panel"
    assert _rows(out)["MY_OWN_ROW"] == "beeverforge-panel"
    assert set(kept) == {"BEEVERFORGE_PLATFORM_NAME", "MY_OWN_ROW"}


def test_what_was_kept_is_named_and_never_shown(tmp_path):
    dest = tmp_path / ".env.compose"
    _the_file_a_person_has(dest)

    out = CliRunner().invoke(app, ["init", *_FLAGS, "--panel-exposed", "--out", str(dest),
                                   "--force"]).output

    kept = next((line for line in out.splitlines() if "kept from the file it replaced" in line),
                "")
    for name in ("BEEVERFORGE_BOT_TOKEN", "CLAUDE_CODE_OAUTH_TOKEN", "BEEVERFORGE_PANEL_TOKEN",
                 "PANEL_PORT", "BEEVERFORGE_MAX_CONCURRENT_JOBS"):
        assert name in kept, f"{name} was kept and the output does not say so: {out}"
    for value in (_BOT, _CLAUDE, _PANEL):
        assert value not in out, "a kept secret was echoed to the terminal"
    assert "fill BEEVERFORGE_BOT_TOKEN" not in out, (
        "the to-do list still asks for a credential the file already holds")


def test_a_row_left_empty_takes_what_this_run_generates(tmp_path):
    """Rotation, and a first answer: the person empties a line, or never filled it, and the run
    fills it now, which is also how a token is rotated."""
    dest = tmp_path / ".env.compose"
    dest.write_text("BEEVERFORGE_PANEL_TOKEN=\nBEEVERFORGE_BOT_TOKEN=mine\n")
    dest.chmod(0o600)

    result = CliRunner().invoke(app, ["init", *_FLAGS, "--panel-exposed", "--out", str(dest),
                                      "--force"])

    assert result.exit_code == 0, result.output
    rows = _rows(dest.read_text())
    assert len(rows["BEEVERFORGE_PANEL_TOKEN"]) >= 16, "an emptied token was not generated again"
    assert rows["BEEVERFORGE_BOT_TOKEN"] == "mine"


# ── 5. a file that cannot be read ───────────────────────────────────────────────────────────────

def test_a_file_that_cannot_be_read_is_not_written_over(tmp_path):
    dest = tmp_path / ".env.compose"
    dest.write_text(f"BEEVERFORGE_BOT_TOKEN={_BOT}\n")
    dest.chmod(0o000)
    try:
        if dest.stat().st_mode & 0o400 or _readable(dest):
            pytest.skip("this user reads a 0000 file (root), so the refusal cannot be provoked")
        result = CliRunner().invoke(app, ["init", *_FLAGS, "--panel-local", "--out", str(dest),
                                          "--force"])
    finally:
        dest.chmod(0o600)

    assert result.exit_code == 2, result.output
    assert "could not read" in result.output and "Nothing was changed" in result.output
    assert dest.read_text() == f"BEEVERFORGE_BOT_TOKEN={_BOT}\n"


def test_a_file_that_is_not_text_is_not_written_over(tmp_path):
    """The same refusal through a door no user can read past, so it holds when the suite runs as
    root, where the permission test above stands down (review of #366)."""
    dest = tmp_path / ".env.compose"
    dest.write_bytes(b"BEEVERFORGE_BOT_TOKEN=" + _BOT.encode() + b"\nBINARY=\xff\xfe\n")

    result = CliRunner().invoke(app, ["init", *_FLAGS, "--panel-local", "--out", str(dest),
                                      "--force"])

    assert result.exit_code == 2, result.output
    assert "could not read" in result.output and "Nothing was changed" in result.output
    assert dest.read_bytes().endswith(b"BINARY=\xff\xfe\n")


def _readable(path) -> bool:
    try:
        path.read_bytes()
    except OSError:
        return False
    return True


# ── 6. a first run ──────────────────────────────────────────────────────────────────────────────

def test_a_first_run_has_nothing_to_keep(tmp_path):
    dest = tmp_path / ".env.compose"

    result = CliRunner().invoke(app, ["init", *_FLAGS, "--panel-local", "--out", str(dest)])

    assert result.exit_code == 0, result.output
    assert "Kept from the file this one replaced" not in dest.read_text()
    assert "kept from the file it replaced" not in result.output


# ── 7. the work directory the file ends with is the one that is made ────────────────────────────

def test_a_kept_work_directory_is_made_like_any_other(tmp_path, monkeypatch):
    """A previous file's work directory is kept, so it is made, or the file names a bind source
    nothing created and Docker makes it as root (review of #366)."""
    monkeypatch.delenv("BEEVERFORGE_WORK_DIR")
    theirs = tmp_path / "a-work-directory-that-is-gone"
    dest = tmp_path / ".env.compose"
    dest.write_text(f"BEEVERFORGE_WORK_DIR={theirs}\n")
    dest.chmod(0o600)

    result = CliRunner().invoke(app, ["init", *_FLAGS, "--panel-local", "--out", str(dest),
                                      "--force"])

    assert result.exit_code == 0, result.output
    assert _rows(dest.read_text())["BEEVERFORGE_WORK_DIR"] == str(theirs)
    assert theirs.is_dir(), "the file names a work directory nothing made"


def test_a_kept_work_directory_compose_cannot_bind_is_refused(tmp_path, monkeypatch):
    monkeypatch.delenv("BEEVERFORGE_WORK_DIR")
    dest = tmp_path / ".env.compose"
    dest.write_text("BEEVERFORGE_WORK_DIR=~/work\n")
    dest.chmod(0o600)

    result = CliRunner().invoke(app, ["init", *_FLAGS, "--panel-local", "--out", str(dest),
                                      "--force"])

    assert result.exit_code == 2, result.output
    assert "BEEVERFORGE_WORK_DIR" in result.output and "Nothing was changed" in result.output
    assert dest.read_text() == "BEEVERFORGE_WORK_DIR=~/work\n"


@pytest.mark.parametrize("declared", ["~/work", "work/here", "~", "/srv/~/work"])
def test_a_declared_work_directory_compose_cannot_bind_is_refused_before_anything_is_written(
        tmp_path, monkeypatch, declared):
    """#366 checked the work directory an upgrade KEEPS; the one the caller DECLARES was written as
    it came, so `BEEVERFORGE_WORK_DIR=~/work beeverforge init` put `~/work` in the file and compose
    — which expands no tilde in a bind source — made a directory called `~` and mounted an empty
    box (#367). Refused by name, whether the file exists or not, and never expanded into a path
    the caller did not write."""
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", declared)
    dest = tmp_path / ".env.compose"

    fresh = CliRunner().invoke(app, ["init", *_FLAGS, "--panel-local", "--out", str(dest)])

    assert fresh.exit_code == 2, fresh.output
    assert f"BEEVERFORGE_WORK_DIR={declared}" in fresh.output and "absolute" in fresh.output
    assert not dest.exists(), "the file was written with a work directory compose cannot bind"
    assert not (tmp_path / "~").exists() and not (tmp_path / "work").exists()

    dest.write_text("BEEVERFORGE_WORK_DIR=/somewhere/fine\n")
    dest.chmod(0o600)
    forced = CliRunner().invoke(app, ["init", *_FLAGS, "--panel-local", "--out", str(dest),
                                      "--force"])

    assert forced.exit_code == 2, forced.output
    assert dest.read_text() == "BEEVERFORGE_WORK_DIR=/somewhere/fine\n"


def test_a_declared_work_directory_is_the_one_written(tmp_path):
    """The installer declares the directory it resolved and mounts; the file must name that one,
    not an older one, or the directory made and the directory written part ways."""
    dest = tmp_path / ".env.compose"
    dest.write_text(f"BEEVERFORGE_WORK_DIR={tmp_path / 'an-older-one'}\n")
    dest.chmod(0o600)

    result = CliRunner().invoke(app, ["init", *_FLAGS, "--panel-local", "--out", str(dest),
                                      "--force"])

    assert result.exit_code == 0, result.output
    assert _rows(dest.read_text())["BEEVERFORGE_WORK_DIR"] == str(tmp_path / "work")
    kept = next((line for line in result.output.splitlines() if "kept from" in line), "")
    assert "BEEVERFORGE_WORK_DIR" not in kept


# ── 8. the to-do list ───────────────────────────────────────────────────────────────────────────

def test_a_sentence_is_done_only_when_every_row_it_names_was_kept():
    remaining = [
        "fill SLACK_BOT_TOKEN, SLACK_APP_TOKEN, SLACK_SIGNING_SECRET — the channel add-on reads them",
        "fill BEEVERFORGE_BOT_TOKEN — a classic token, and NEVER `workflow`",
        "create the GitHub App and INSTALL it (two separate pages)",
        "BEEVERFORGE_BOT_TOKEN was taken from your `gh` login, so the factory commits as you",
        "fill CLAUDE_CODE_OAUTH_TOKEN — run `claude setup-token`",
    ]

    left = still_to_do(remaining, ["SLACK_BOT_TOKEN", "NEVER", "INSTALL",
                                   "CLAUDE_CODE_OAUTH_TOKEN"])

    assert left == remaining[:4], left
    assert still_to_do(remaining, ["BEEVERFORGE_BOT_TOKEN"]) == [
        remaining[0], remaining[2], remaining[4]]


def test_a_kept_row_named_like_a_word_leaves_the_forge_token_on_the_list(tmp_path):
    """Measured on review: with `NEVER=…` in the previous file the list showed only the Claude
    token, while `BEEVERFORGE_BOT_TOKEN=` was still empty in the file."""
    dest = tmp_path / ".env.compose"
    dest.write_text("NEVER=some-value-of-mine\n")
    dest.chmod(0o600)

    out = CliRunner().invoke(app, ["init", *_FLAGS, "--panel-local", "--out", str(dest),
                                   "--force"]).output

    assert "fill BEEVERFORGE_BOT_TOKEN" in out, out


# ── the rule, on its own ────────────────────────────────────────────────────────────────────────

def test_the_rule_row_by_row():
    previous = ("# a comment of the person's\n"
                "A=old\n"
                "B=\n"
                "C=first\n"
                "C=second\n"
                "EXTRA=mine\n"
                "EMPTY_EXTRA=\n"
                "BEEVERFORGE_VERSION=v0.1.0\n")
    rendered = "# this run's comment\nA=\nB=generated\nC=default\nD=new\n"

    text, kept = carry_over(previous, rendered)

    rows = _rows(text)
    assert rows == {"A": "old", "B": "generated", "C": "second", "D": "new", "EXTRA": "mine"}
    assert text.startswith("# this run's comment\n"), "the comments are this run's"
    assert "# a comment of the person's" not in text
    assert kept == ["A", "C", "EXTRA"]


def test_a_value_is_carried_byte_for_byte():
    """Trailing spaces are part of what compose read; a line's end and indentation are not, and
    `export NAME=` is compose's own spelling of `NAME=` (review of #366)."""
    previous = ("BEEVERFORGE_BOT_TOKEN=ghp_mine   \r\n"
                "  PANEL_PORT=8899\r\n"
                "export JIRA_API_TOKEN=a=b+c/d#e\n")
    rendered = "BEEVERFORGE_BOT_TOKEN=\nPANEL_PORT=8787\n"

    text, kept = carry_over(previous, rendered)

    assert "BEEVERFORGE_BOT_TOKEN=ghp_mine   \n" in text
    assert "PANEL_PORT=8899\n" in text
    assert "JIRA_API_TOKEN=a=b+c/d#e\n" in text
    assert "\r" not in text
    assert kept == ["BEEVERFORGE_BOT_TOKEN", "PANEL_PORT", "JIRA_API_TOKEN"]
