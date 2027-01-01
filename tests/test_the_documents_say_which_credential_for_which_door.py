"""Whoever picks an agent credential is told which one suits their deployment, and where the provider
says what a plan allows (#15).

The README and `docs/ONBOARDING.md` offered a subscription token and an API key as two spellings of
one thing, on the door several people share and where jobs start with nobody at the keyboard. What
fits there depends on each provider's terms and on who is billed, and no page said so.

ONBOARDING §1 says it now, once, and every other page that offers both links to it. These hold that
section to the agents the registry runs, so an agent added there arrives with its provider's pages,
and hold each link to a heading that exists. What a provider's page SAYS is not checked here: the
documents link to it and repeat none of it. (The remedy of the doctor and the preflight is held in
`tests/test_the_harness_says_which_credential_it_runs_on.py`.)
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from beeverforge.adapters.agent.registry import HARNESSES

ROOT = Path(__file__).resolve().parents[1]
ONBOARDING = (ROOT / "docs" / "ONBOARDING.md").read_text(encoding="utf-8")
HEADING = "Which credential, for which door"
BOTH = ("CLAUDE_CODE_OAUTH_TOKEN", "ANTHROPIC_API_KEY")


def _section() -> str:
    """The guidance, read inside §1: that is where the remedy sends a person."""
    [first] = re.findall(r"^## 1 · .*?(?=^## 2 · )", ONBOARDING, re.MULTILINE | re.DOTALL)
    found = re.findall(rf"^### {re.escape(HEADING)}\n(.*?)(?=^##)", first, re.MULTILINE | re.DOTALL)
    assert len(found) == 1, f"ONBOARDING §1 has {len(found)} sections called {HEADING!r}"
    return found[0]


def _rows() -> list[list[str]]:
    """The cells of each table row of the section, the header and rule rows included."""
    return [[cell.strip() for cell in line.strip("|").split("|")]
            for line in _section().splitlines() if line.startswith("|")]


def _anchor(heading: str) -> str:
    """The fragment GitHub gives a heading: lower case, punctuation dropped, spaces as hyphens."""
    return re.sub(r"[^\w\- ]", "", heading.lower()).replace(" ", "-")


@pytest.mark.parametrize("kind", sorted(HARNESSES))
def test_every_agent_comes_with_its_providers_own_pages(kind):
    rows = [row for row in _rows() if row[0] == f"`{kind}`"]
    assert len(rows) == 1, f"ONBOARDING §1 has {len(rows)} rows for the agent `{kind}`"
    _agent, signing_in, terms = rows[0]
    for cell in (signing_in, terms):
        assert re.search(r"\]\(https://[^)\s]+\)", cell), f"`{kind}` links no page in {cell!r}"


def test_a_shared_deployment_is_recommended_a_key_its_organisation_owns():
    [shared] = [row for row in _rows() if "several people" in row[0]]
    assert "nobody at the keyboard" in shared[0]
    assert "API key your organisation owns" in shared[1] and "`ANTHROPIC_API_KEY`" in shared[1]
    assert "setup-token" not in shared[1] and "CLAUDE_CODE_OAUTH_TOKEN" not in shared[1]


def test_an_organisation_is_shown_the_routes_that_are_already_configuration():
    [own] = [row for row in _rows() if row[0].startswith("an organisation")]
    for route in ("Amazon Bedrock", "Google Vertex AI", "Microsoft Foundry", "gateway"):
        assert route in own[1], f"the organisation's row does not name {route}"


@pytest.mark.parametrize("page", ["README.md", "docs/pypi.md"])
def test_a_page_that_offers_both_credentials_links_the_guidance_there(page):
    """In the same paragraph or the one after it, not somewhere else on the page."""
    paragraphs = re.split(r"\n\s*\n", (ROOT / page).read_text(encoding="utf-8"))
    offers = [i for i, text in enumerate(paragraphs) if all(name in text for name in BOTH)]
    assert offers, f"{page} offers the two credentials nowhere, so this reads nothing"
    for i in offers:
        near = "\n\n".join(paragraphs[i:i + 2])
        assert f"docs/ONBOARDING.md#{_anchor(HEADING)})" in near, (
            f"{page} offers both credentials and does not link the guidance: {paragraphs[i][:90]!r}")


def test_the_file_a_person_fills_names_the_guidance_too():
    example = (ROOT / ".env.compose.example").read_text(encoding="utf-8")
    above = example[example.index("\nCLAUDE_CODE_OAUTH_TOKEN="):example.index("\nANTHROPIC_API_KEY=")]
    assert "docs/ONBOARDING.md §1" in above


def _what_the_commands_say() -> dict[str, str]:
    from beeverforge.adapters.agent.claude_code import credential_in
    from beeverforge.onboarding.deployment import QUESTIONS

    [paying] = [q for q in QUESTIONS if q.flag == "claude-auth"]
    return {"doctor and preflight": credential_in({})[2], "init's question": paying.effect}


@pytest.mark.parametrize("who", ["doctor and preflight", "init's question"])
def test_a_command_names_the_api_key_first_as_the_guide_recommends(who):
    said = _what_the_commands_say()[who]
    key = "ANTHROPIC_API_KEY" if "ANTHROPIC_API_KEY" in said else "`api_key`"
    token = "CLAUDE_CODE_OAUTH_TOKEN" if "CLAUDE_CODE_OAUTH_TOKEN" in said else "`subscription`"

    assert said.index(key) < said.index(token)
    assert "organisation owns" in said and "several people" in said


def test_init_says_what_a_shared_deployment_is_recommended_beside_a_subscription_token():
    from beeverforge.onboarding.deployment import Answers, render

    out = render(Answers(runtime="compose", claude_auth="subscription"))

    [to_do] = [line for line in out.remaining if "CLAUDE_CODE_OAUTH_TOKEN" in line]
    assert "several people" in to_do and "--claude-auth api_key" in to_do
