"""Where `beeverforge init` sends a person to create a GitHub token is a page of the GitHub the
deployment talks to: a token created on github.com is refused by an Enterprise host."""
from __future__ import annotations

import pytest
from typer.testing import CliRunner

from beeverforge.cli import app
from beeverforge.onboarding.deployment import Answers, render


@pytest.mark.parametrize(("named", "host"), [
    (None, "github.com"), ("github.example.com", "github.example.com"),
    ("tenant.ghe.com", "tenant.ghe.com"),
])
@pytest.mark.parametrize("answers", [
    {"github_auth": "token"}, {"github_auth": "app", "github_account": "personal"},
], ids=["a token", "an app on a personal account"])
def test_the_token_page_named_is_on_the_host_the_deployment_talks_to(monkeypatch, answers, named,
                                                                     host):
    monkeypatch.delenv("GITHUB_HOST", raising=False)
    monkeypatch.delenv("GH_HOST", raising=False)
    if named:
        monkeypatch.setenv("GH_HOST", named)

    out = render(Answers(runtime="compose", forge="github", **answers))

    [to_do] = [line for line in out.remaining if "/settings/tokens" in line]
    for said in (to_do, out.text):
        assert f"{host}/settings/tokens" in said
        if host != "github.com":
            assert "github.com/settings/tokens" not in said


ANSWERED = ["--runtime", "compose", "--forge", "github", "--tracker", "github", "--harness",
            "claude_code", "--github-auth", "token", "--claude-auth", "api_key", "--channel",
            "panel", "--panel-local"]


@pytest.mark.parametrize(("kept", "exported", "host"), [
    ("GH_HOST=github.example.com\n", {}, "github.example.com"),
    ('GH_HOST="github.example.com"\n', {}, "github.example.com"),
    ("GH_HOST=github.example.com\n", {"GH_HOST": "tenant.ghe.com"}, "tenant.ghe.com"),
    ("PANEL_PORT=8090\n", {}, "github.com"),
], ids=["the file's", "the file's, quoted", "the shell's over the file's", "neither"])
def test_a_rerun_names_the_token_page_of_the_host_the_file_it_replaces_sets(tmp_path, kept,
                                                                            exported, host):
    """A re-run over an Enterprise deployment's file, from a shell that exports no host."""
    dest = tmp_path / ".env.compose"
    dest.write_text(kept)
    env = {"BEEVERFORGE_WORK_DIR": str(tmp_path / "work"), "HOME": str(tmp_path),
           "GH_HOST": "", "GITHUB_HOST": "", **exported}

    ran = CliRunner().invoke(app, ["init", "--out", str(dest), "--force", *ANSWERED], env=env)

    assert ran.exit_code == 0, ran.output
    pages = [line for line in (ran.output + dest.read_text()).splitlines()
             if "/settings/tokens" in line]
    assert pages and all(f"{host}/settings/tokens" in line for line in pages), pages
