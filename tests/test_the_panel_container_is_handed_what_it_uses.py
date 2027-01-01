"""The compose stack's `core` container, the one that serves the panel, is handed the credentials
its own process uses, and no other arrives unseen (#409).

The issue asked for the GitHub App key and the model credential to be blanked in `core`'s
`environment:`, on the reading that only the worker needs them. The first tests run what that
process runs, with the environment Compose would hand it, and a blank row breaks each:

  · an installation whose only forge credential is a GitHub App has no other way to a token: the
    pull request page, the board, the promote dialog and the system map mint one IN THIS PROCESS;
  · filing a document from the panel reads it at once, in this process (`product_ingest`, and the
    rows that file an attachment), and a scan, an image or a summary is the model's to give.

The last ones are the bound. Every row of `.env.compose` reaches this container, so each name the
example file offers, and each one `core` declares, is written down here: a credential with what the
panel does with it, or a setting. A name in neither list fails, whatever it is called.

The environment is computed as Compose computes it: the rows of `env_file:`, with `environment:` over
them, its `${…}` resolved from the file when the stack is started with `--env-file` and from nothing
when it is not. What is faked is GitHub, the agent's CLI and the checkout of the product's documents.
"""

from __future__ import annotations

import asyncio
import datetime
import json
import os
import re
from types import SimpleNamespace

import httpx
import jwt
import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from beeverforge import actions
from beeverforge.actions import catalog
from beeverforge.adapters import github_app
from beeverforge.api import app as panel
from beeverforge.certify.redact import holds_a_credential
from beeverforge.product.documents.ingest import SUMMARY_MIN_CHARS
from beeverforge.product.documents.store import Store
from beeverforge.product.key import product_key
from tests import claude_cli_output as cli
from tests import dockerfiles
from tests import documents_bed as documents

#: Each credential that reaches the panel's process, and what that process does with it. A new one is
#: written here with its use, or blanked in `core`'s `environment:` when the panel has none for it.
CREDENTIALS = {
    "BEEVERFORGE_BOT_TOKEN": "reads the forge and the tracker (`credentials.forge_token`)",
    "BEEVERFORGE_FORGE_TOKEN": "the same, for the forge alone",
    "BEEVERFORGE_TRACKER_TOKEN": "the same, for the tracker alone (`credentials.tracker_token`)",
    "BEEVERFORGE_GH_APP_KEY_CONTENT": "mints the token those reads use (`credentials.app_private_key`)",
    "BEEVERFORGE_GH_APP_ID": "the App that key belongs to (`credentials.app_id`)",
    "BEEVERFORGE_GH_APP_INSTALLATION_ID": "where it is installed (`credentials.app_installation_id`)",
    "AZURE_DEVOPS_PAT": "reads an Azure DevOps board or repository (`credentials.vendor_default`)",
    "JIRA_API_TOKEN": "reads a Jira board (`credentials.vendor_default`)",
    "CLAUDE_CODE_OAUTH_TOKEN": "reads a document filed from the panel (`documents.reading`)",
    "ANTHROPIC_API_KEY": "the same, where the subscription token is empty",
    "BEEVERFORGE_PANEL_TOKEN": "admits the panel's callers (`login_names.SHARED_ENV`)",
    "BEEVERFORGE_PANEL_TOKENS": "the same, by name (`login_names.PEOPLE_ENV`)",
    "BEEVERFORGE_PRODUCT_TOKEN": "admits a requirement writer (`login_names.PRODUCT_SHARED_ENV`)",
    "BEEVERFORGE_PRODUCT_TOKENS": "the same, by name (`login_names.PRODUCT_PEOPLE_ENV`)",
    "BEEVERFORGE_BOARD_TOKEN": "admits a caller of the board (`login_names.BOARD_SHARED_ENV`)",
    "BEEVERFORGE_BOARD_TOKENS": "the same, by name (`login_names.BOARD_PEOPLE_ENV`)",
    "BEEVERFORGE_PRODUCER_TOKENS": "admits a producer (`login_names.PRODUCER_PEOPLE_ENV`)",
    "BEEVERFORGE_OIDC_CLIENT_SECRET": "signs the panel in to the identity provider (`identity.oidc`)",
    "BEEVERFORGE_PREVIEW_SECRET": "signs the links of a preview (`preview`)",
}

#: The other names: an address, a switch, a name, a path. None of them opens anything.
SETTINGS = frozenset("""
    BEEVERFORGE_BOARD_DB BEEVERFORGE_BOT_EMAIL BEEVERFORGE_BOT_NAME BEEVERFORGE_BOX_CA_FILE
    BEEVERFORGE_EMBED BEEVERFORGE_EMBED_MODEL BEEVERFORGE_EMBED_MODEL_SHA256
    BEEVERFORGE_EXTRACT_ROWS BEEVERFORGE_GUIDELINES_DIR BEEVERFORGE_IDENTITY BEEVERFORGE_LOG_DIR
    BEEVERFORGE_METRICS_DB BEEVERFORGE_METRICS_SINK BEEVERFORGE_NOTIFIER_FALLBACK
    BEEVERFORGE_OCR_LANGS BEEVERFORGE_OIDC_CLIENT_ID BEEVERFORGE_OIDC_GROUPS
    BEEVERFORGE_OIDC_ISSUER BEEVERFORGE_OIDC_REDIRECT_URL BEEVERFORGE_PANEL_CONTAINER
    BEEVERFORGE_PANEL_DEPLOYMENT_NAME BEEVERFORGE_PANEL_LOGOUT_ENDS BEEVERFORGE_PANEL_NOT_OFFERED
    BEEVERFORGE_PANEL_RETURN_TO BEEVERFORGE_PANEL_SHELL_REMEDY BEEVERFORGE_PANEL_URL
    BEEVERFORGE_PLATFORM_NAME BEEVERFORGE_PREVIEW_DOCKER_CONFIG BEEVERFORGE_PREVIEW_DOMAIN
    BEEVERFORGE_PREVIEW_MAX BEEVERFORGE_PREVIEW_PORTS BEEVERFORGE_PREVIEW_REACH
    BEEVERFORGE_PREVIEW_RUNTIME BEEVERFORGE_REGISTRY BEEVERFORGE_REPOS_DIR BEEVERFORGE_ROLE
    BEEVERFORGE_VERSION BEEVERFORGE_WORK_DIR DEBIAN_MIRROR OCR PANEL_BIND PANEL_PORT TEMPORAL_ADDRESS
    TEMPORAL_NAMESPACE TEMPORAL_PORT TEMPORAL_UI_PORT TEMPORAL_UI_URL
""".split())

#: Every other way this process could come by a forge token or a harness credential.
OTHER_WAYS = ("BEEVERFORGE_BOT_TOKEN", "BEEVERFORGE_FORGE_TOKEN", "GH_TOKEN", "GITHUB_TOKEN",
              "BEEVERFORGE_GH_APP_KEY", "BEEVERFORGE_AGENT_TOKENS", "ANTHROPIC_API_KEY",
              "CLAUDE_CODE_OAUTH_TOKEN")


def _core() -> tuple[list[str], dict]:
    """The files `core` reads its environment from, and the rows it declares over them."""
    core = yaml.safe_load((dockerfiles.ROOT / "docker-compose.yml").read_text())["services"]["core"]
    return ([f if isinstance(f, str) else f["path"] for f in core.get("env_file") or []],
            core["environment"])


def _handed_to_core(rows: dict[str, str], *, env_file_flag: bool) -> dict[str, str]:
    """What the `core` container's environment holds for a `.env.compose` of `rows`."""
    files, environment = _core()
    declared = {name: dockerfiles.interpolate(str(value), rows if env_file_flag else {})
                for name, value in environment.items()}
    return {**(rows if ".env.compose" in files else {}), **declared}


@pytest.fixture(params=[True, False], ids=["with --env-file", "without --env-file"])
def core_holding(request, monkeypatch):
    """Put this process where `core`'s is, for a `.env.compose` that holds the given rows."""
    def become(**rows: str) -> None:
        handed = _handed_to_core(rows, env_file_flag=request.param)
        for name in {*OTHER_WAYS, *rows}:
            # Set first, so that the teardown also undoes what the harness writes there itself.
            monkeypatch.setenv(name, "")
            monkeypatch.delenv(name)
        for name in rows:
            if name in handed:
                monkeypatch.setenv(name, handed[name])
    return become


def test_the_pull_request_page_signs_in_with_the_app_the_file_holds(core_holding, monkeypatch):
    """GitHub is asked by the App the file names, signed with the key the file holds."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    core_holding(BEEVERFORGE_GH_APP_ID="1", BEEVERFORGE_GH_APP_INSTALLATION_ID="7",
                 BEEVERFORGE_GH_APP_KEY_CONTENT=key.private_bytes(
                     serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                     serialization.NoEncryption()).decode())
    until = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1)).isoformat()

    def github(url, *, headers, **_):
        signed = jwt.decode(headers["Authorization"].removeprefix("Bearer "), key.public_key(),
                            algorithms=["RS256"])
        minted = f"minted-by-{signed['iss']}-for-{url.split('/')[-2]}"
        return httpx.Response(201, json={"token": minted, "expires_at": until},
                              request=httpx.Request("POST", url))

    monkeypatch.setattr(github_app.httpx, "post", github)
    project = SimpleNamespace(name="myapp", forge=SimpleNamespace(kind="github", options={}))
    monkeypatch.setattr(panel, "_project_or_404", lambda name: project)
    tokens = []

    def forge(_project, token=None):
        tokens.append(token)
        return SimpleNamespace(pr_status=lambda pr: "open")

    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge", forge)

    assert panel._pr_status_of("myapp", "https://github.com/acme/myapp/pull/1") == "open"
    assert tokens == ["minted-by-1-for-7"], (
        "the panel's process could not mint with the App it was given")


@pytest.mark.parametrize("rows, handed_to_the_agent", [
    ({"CLAUDE_CODE_OAUTH_TOKEN": "the-subscription-token"}, "the-subscription-token|"),
    ({"ANTHROPIC_API_KEY": "the-api-key"}, "|the-api-key"),
    ({"CLAUDE_CODE_OAUTH_TOKEN": "the-subscription-token", "ANTHROPIC_API_KEY": "the-api-key"},
     "the-subscription-token|"),
    ({"BEEVERFORGE_AGENT_TOKENS": json.dumps([{"id": "a", "token": "the-pools", "type": "api"}]),
      "CLAUDE_CODE_OAUTH_TOKEN": "the-subscription-token"}, "|the-pools"),
], ids=["a subscription token", "an API key", "both", "a pool"])
def test_a_document_filed_from_the_panel_is_read_by_the_model_in_this_process(
        core_holding, monkeypatch, tmp_path, rows, handed_to_the_agent):
    """The catalogue's own row, as `POST /api/act/product_ingest` performs it inside the request.
    The document is long enough to owe a summary, which is the model's part of a text."""
    core_holding(**rows)
    seen, answer = tmp_path / "seen", tmp_path / "answer"
    answer.write_text(cli.stdout(
        cli.init_event(), cli.result_event('{"summary": "What was agreed.", "decisions": []}')))
    claude = tmp_path / "bin" / "claude"
    claude.parent.mkdir()
    claude.write_text('#!/bin/sh\nprintf %s "$CLAUDE_CODE_OAUTH_TOKEN|$ANTHROPIC_API_KEY" '
                      f'> "{seen}"\ncat "{answer}"\n')
    claude.chmod(0o755)
    monkeypatch.setenv("PATH", f"{claude.parent}{os.pathsep}{os.environ['PATH']}")
    # Under pytest the seam calls no model. The `claude` it can find here is the one above.
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    product = documents.project(tmp_path)
    tree = tmp_path / "context"
    tree.mkdir()
    line = "The monthly report is sent to the client on the first Monday.\n"
    (tree / "agreed.md").write_text(
        "# The kick-off\n\n" + line * (SUMMARY_MIN_CHARS // len(line) + 1))
    module = SimpleNamespace(context=lambda: SimpleNamespace(
        docs_path=str(tree), docs_commit="", reason="", domain=SimpleNamespace(live=list)))
    monkeypatch.setattr(catalog, "_product_module", lambda name, by=None: (module, product, None))
    # the role's own line about it in the conversation is another model call, not this one
    monkeypatch.setattr("beeverforge.roles.news.write", lambda *_a, **_k: None)

    out = asyncio.run(actions.perform(
        "product_ingest", by=actions.Actor(id="ana", display="Ana", via="panel", admin=True),
        project=product.name, path="agreed.md"))

    assert out.ok and out.data["ingested"] == ["agreed.md"], out.message
    assert seen.read_text() == handed_to_the_agent, "the agent was not given the file's credential"
    store = Store(product_key(product))
    record = store.get("agreed.md", store.index()["paths"]["agreed.md"]["digest"])
    assert record.summary == "What was agreed."


def test_no_credential_reaches_the_panel_unlisted():
    """Every name the example file offers, commented or not, and every one `core` declares."""
    files, environment = _core()
    assert files == [".env.compose"], "`core` reads a file whose rows nobody has listed here"
    example = (dockerfiles.ROOT / ".env.compose.example").read_text(encoding="utf-8")
    arriving = {*re.findall(r"^#?\s*([A-Z][A-Z0-9_]+)=", example, re.MULTILINE), *environment}

    unlisted = arriving - {*CREDENTIALS, *SETTINGS}
    assert not unlisted, (
        f"{sorted(unlisted)} would reach the container that serves the panel. A setting goes in "
        f"SETTINGS. A credential goes in CREDENTIALS with what the panel does with it, and in "
        f"SECURITY.md; if the panel does nothing with it, blank it in `core`'s `environment:`")
    assert not set(CREDENTIALS) - arriving, "a credential is listed that no longer arrives"


def test_no_credential_is_listed_as_a_setting():
    """By the rule the certification pack drops a credential's value with."""
    assert not [name for name in SETTINGS if holds_a_credential(name)]
    assert not SETTINGS & set(CREDENTIALS)
