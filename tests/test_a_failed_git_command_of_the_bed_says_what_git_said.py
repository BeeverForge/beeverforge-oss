"""A git command of the shared repositories that fails once in CI may never fail again, so its
error has to carry git's own words: the exit code alone explains nothing."""

from __future__ import annotations

import subprocess

import pytest

from tests import the_git_bed

git_bed = the_git_bed.git_bed


def test_a_failed_command_names_itself_its_exit_code_and_what_git_said(git_bed, tmp_path):
    repo = the_git_bed.a_repository_with_an_origin(git_bed, tmp_path / "shape")
    nowhere = tmp_path / "gone.git"

    with pytest.raises(subprocess.CalledProcessError) as failed:
        the_git_bed._git(repo, "push", str(nowhere), "HEAD:main")

    told = str(failed.value)
    assert "does not appear to be a git repository" in told
    assert f"push {nowhere} HEAD:main" in told
    assert "exit code 128" in told


def test_a_failed_init_of_the_bare_origin_is_told_the_same_way(tmp_path, monkeypatch):
    source = tmp_path / "source"
    source.mkdir()
    # git refuses to start with configuration it cannot parse, so the build's first command fails
    monkeypatch.setenv("GIT_CONFIG_PARAMETERS", "not quoted")

    with pytest.raises(subprocess.CalledProcessError) as failed:
        the_git_bed.a_bare_origin(the_git_bed.Bed(tmp_path / "bed"), source, tmp_path / "copy")

    told = str(failed.value)
    assert "GIT_CONFIG_PARAMETERS" in told
    assert "init -q --bare" in told
    assert f"exit code {failed.value.returncode}" in told


def test_a_flood_of_words_is_cut_to_its_end(tmp_path):
    words = "x" * (3 * the_git_bed.SAID_AT_MOST) + "fatal: the reason"

    told = str(the_git_bed.git_failed()(128, ["git", "push"], "", words))

    assert "fatal: the reason" in told
    assert len(told) < 2 * the_git_bed.SAID_AT_MOST


def test_a_command_that_succeeds_returns_its_output(git_bed, tmp_path):
    repo = the_git_bed.a_repository_with_an_origin(git_bed, tmp_path / "shape")

    assert the_git_bed._git(repo, "branch", "--show-current") == "main\n"
