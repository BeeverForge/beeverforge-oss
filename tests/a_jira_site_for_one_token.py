"""A Jira site that answers one token alone, and a registered project of each vendor.

Shared by the tests that a board is read with the credential its project names: the doctor's
probes (#737) and every other reader (#843). `jira_site` stands at `urllib.request.urlopen`, so the
real Jira adapter builds the request and the site judges the `Authorization` it carries.
"""

from __future__ import annotations

import base64
import io
import json
import urllib.error

from beeverforge.contracts.project import Project, ProviderRef

KEY = "ACME"
SITE = "https://acme.atlassian.net"
EMAIL = "bot@acme.ai"
TOKEN = "named-jira-token"


class Answer:
    def __init__(self, payload) -> None:
        self._body = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> bool:
        return False

    def read(self) -> bytes:
        return self._body


def _refuse(url: str, code: int):
    return urllib.error.HTTPError(url, code, "refused", {}, io.BytesIO(b"{}"))


def jira_site(req, timeout=0):
    """A Jira site that answers the statuses read only for `EMAIL:TOKEN`, and an anonymous call
    as Jira Cloud does: 404 on the resource and 401 on `myself`."""
    route = req.full_url.split("/rest/api/3/", 1)[1].split("?", 1)[0]
    raw = req.get_header("Authorization", "").removeprefix("Basic ")
    signed = base64.b64decode(raw).decode() == f"{EMAIL}:{TOKEN}"
    if route == "myself":
        if signed:
            return Answer({"emailAddress": EMAIL})
        raise _refuse(req.full_url, 401)
    if (req.get_method(), route) == ("GET", f"project/{KEY}/statuses") and signed:
        return Answer([{"name": "Task", "statuses": [
            {"name": "To Do", "statusCategory": {"key": "new"}},
            {"name": "Done", "statusCategory": {"key": "done"}}]}])
    raise _refuse(req.full_url, 404)


def jira_project(tmp_path) -> Project:
    return Project(name="acme", repo_path=str(tmp_path / "acme"),
                   tracker=ProviderRef(kind="jira", repo=KEY, options={
                       "site": SITE, "email": EMAIL, "token_env": "ACME_JIRA_TOKEN",
                       "status_map": '{"todo": "To Do"}'}))


def github_project(tmp_path) -> Project:
    return Project(name="web", repo_path=str(tmp_path / "web"),
                   tracker=ProviderRef(kind="github", repo="acme/web", options={
                       "board_owner": "acme", "board_number": "7"}))


def ado_project(tmp_path) -> Project:
    return Project(name="fx-ado", repo_path=str(tmp_path / "fx-ado"),
                   tracker=ProviderRef(kind="azure_devops", repo="fx", options={
                       "organization": "c", "project": "P", "token_env": "FX_ADO_TOKEN"}))
