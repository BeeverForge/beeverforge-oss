"""Where `beeverforge init` sends a person to create a GitHub token is a page of the GitHub the
deployment talks to: a token created on github.com is refused by an Enterprise host."""
from __future__ import annotations

import pytest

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
