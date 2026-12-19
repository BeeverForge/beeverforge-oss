"""The compose stack's `core` container, the one that serves the panel, is handed the GitHub App key
and the model credential because its own process uses both (#409).

The issue asked for those rows of `.env.compose` to be blanked in `core`'s `environment:`, on the
reading that only the worker needs them. These run what that process runs, with the environment
Compose would hand it, and a blank row breaks each:

  · an installation whose only forge credential is a GitHub App has no other way to a token: the
    pull request page, the board, the promote dialog and the system map mint one IN THIS PROCESS;
  · filing a document from the panel reads it at once, in this process (`product_ingest`, and the
    rows that file an attachment), and a scan, an image or a summary is the model's to give.

The environment is computed as Compose computes it: the rows of `env_file:`, with `environment:` over
them, its `${…}` resolved from the file when the stack is started with `--env-file` and from nothing
when it is not. GitHub and the agent's CLI are the two things faked.
"""

from __future__ import annotations

import datetime
import os
from types import SimpleNamespace

import httpx
import pytest
import yaml
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from beeverforge.adapters import github_app
from beeverforge.api import app as panel
from beeverforge.product.documents.ingest import SUMMARY_MIN_CHARS, ingest
from beeverforge.product.documents.store import Store
from beeverforge.product.key import product_key
from tests import claude_cli_output as cli
from tests import dockerfiles
from tests import documents_bed as documents

#: Every other way this process could come by a forge token or a harness credential.
OTHER_WAYS = ("BEEVERFORGE_BOT_TOKEN", "BEEVERFORGE_FORGE_TOKEN", "GH_TOKEN", "GITHUB_TOKEN",
              "BEEVERFORGE_GH_APP_KEY", "BEEVERFORGE_AGENT_TOKENS", "ANTHROPIC_API_KEY",
              "CLAUDE_CODE_OAUTH_TOKEN")


def _handed_to_core(rows: dict[str, str], *, env_file_flag: bool) -> dict[str, str]:
    """What the `core` container's environment holds for a `.env.compose` of `rows`."""
    core = yaml.safe_load((dockerfiles.ROOT / "docker-compose.yml").read_text())["services"]["core"]
    files = [f if isinstance(f, str) else f["path"] for f in core.get("env_file") or []]
    declared = {name: dockerfiles.interpolate(str(value), rows if env_file_flag else {})
                for name, value in core["environment"].items()}
    return {**(rows if ".env.compose" in files else {}), **declared}


@pytest.fixture(params=[True, False], ids=["with --env-file", "without --env-file"])
def core_holding(request, monkeypatch):
    """Put this process where `core`'s is, for a `.env.compose` that holds the given rows."""
    def become(**rows: str) -> None:
        handed = _handed_to_core(rows, env_file_flag=request.param)
        for name in {*OTHER_WAYS, *rows}:
            monkeypatch.delenv(name, raising=False)
        for name in rows:
            if name in handed:
                monkeypatch.setenv(name, handed[name])
    return become


def test_the_pull_request_page_signs_in_with_the_app_the_file_holds(core_holding, monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048).private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption()).decode()
    core_holding(BEEVERFORGE_GH_APP_ID="1", BEEVERFORGE_GH_APP_INSTALLATION_ID="7",
                 BEEVERFORGE_GH_APP_KEY_CONTENT=key)
    until = (datetime.datetime.now(datetime.UTC) + datetime.timedelta(hours=1)).isoformat()
    monkeypatch.setattr(github_app.httpx, "post", lambda url, **_: httpx.Response(
        201, json={"token": "minted-for-7", "expires_at": until}, request=httpx.Request("POST", url)))
    project = SimpleNamespace(name="myapp", forge=SimpleNamespace(kind="github", options={}))
    monkeypatch.setattr(panel, "_project_or_404", lambda name: project)
    tokens = []

    def forge(_project, token=None):
        tokens.append(token)
        return SimpleNamespace(pr_status=lambda pr: "open")

    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge", forge)

    assert panel._pr_status_of("myapp", "https://github.com/acme/myapp/pull/1") == "open"
    assert tokens == ["minted-for-7"], "the panel's process could not mint with the App it was given"


def test_a_document_filed_from_the_panel_is_read_by_the_model_in_this_process(
        core_holding, monkeypatch, tmp_path):
    """`ingest` with no reader handed in is the call `product_ingest` makes inside the request. The
    document is long enough to owe a summary, which is the model's part of a text."""
    core_holding(CLAUDE_CODE_OAUTH_TOKEN="the-subscription-token")
    seen, answer = tmp_path / "seen", tmp_path / "answer"
    answer.write_text(cli.stdout(
        cli.init_event(), cli.result_event('{"summary": "What was agreed.", "decisions": []}')))
    claude = tmp_path / "bin" / "claude"
    claude.parent.mkdir()
    claude.write_text(f'#!/bin/sh\nprintf %s "$CLAUDE_CODE_OAUTH_TOKEN" > "{seen}"\ncat "{answer}"\n')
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

    report = ingest(product, root=tree, paths=["agreed.md"], announce=lambda *_a, **_k: True)

    assert report.ingested == ["agreed.md"], report
    assert seen.read_text() == "the-subscription-token", "the model was asked with no credential"
    store = Store(product_key(product))
    record = store.get("agreed.md", store.index()["paths"]["agreed.md"]["digest"])
    assert record.summary == "What was agreed."
