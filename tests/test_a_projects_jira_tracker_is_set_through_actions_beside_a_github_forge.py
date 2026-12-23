"""#1010: a project's Jira tracker options are set through actions, with the forge and the tracker
of different kinds.

THE OPTIONS WERE A LINE OF YAML. The Jira board and tracker read `site`, `email`, `project_key`,
`scope_jql`, `status_map` and the not-delivered names from the project's tracker options, and no
action wrote them: `project_add` and `project_update` took one kind for every axis, and `jira` is no
forge, so a project whose code is on GitHub and whose cards are in Jira could only be written by
editing the registry file inside the worker.

DRIVEN THROUGH `perform` over a real registry file under `tmp_path`, the real registry rows
(`build_tracker`, `build_board`, `build_forge`, `observer_kind`) and the real doctor probes; the one
thing replaced is the network, by a fake Jira site at `urllib.request.urlopen` that answers only
the named token.
"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import urllib.error

import pytest
import yaml
from typer.testing import CliRunner

from beeverforge import actions
from beeverforge.adapters.tracker.jira import JiraRefused

ADMIN = actions.Actor(id="rob", via="panel", admin=True)
URL = "https://github.com/acme/web.git"
SITE = "https://acme.atlassian.net"
GATEWAY = "https://api.atlassian.com/ex/jira/0f1e2d3c-cloud"
EMAIL = "bot@acme.example"
TOKEN = "named-jira-token"
KEY = "ACME"


def _act(name: str, **params):
    return asyncio.run(actions.perform(name, by=ADMIN, **params))


def _add(**params):
    return _act("project_add", project="acme", repo_path=URL, **params)


def _update(**params):
    return _act("project_update", project="acme", **params)


def _set(options, project="acme"):
    return _act("project_set_tracker_options", project=project, options=options)


def _held(name="acme"):
    from beeverforge.registry import ProjectRegistry

    return ProjectRegistry().get(name)


@pytest.fixture
def registry(tmp_path, monkeypatch):
    path = tmp_path / "registry.yaml"
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(path))
    for var in ("GITHUB_TOKEN", "BEEVERFORGE_BOT_TOKEN", "JIRA_API_TOKEN"):
        monkeypatch.delenv(var, raising=False)
    return path


@pytest.fixture
def split(registry):
    """`acme` registered with its code on GitHub and its cards in Jira."""
    out = _add(tracker="jira", token_env="ACME_JIRA_TOKEN")
    assert out.ok, out
    return registry


#: Every option the issue names, as an action is handed them.
JIRA = {
    "site": SITE,
    "email": EMAIL,
    "project_key": KEY,
    "scope_jql": 'labels = "web"',
    "status_map": {"todo": "To Do", "in_progress": "In Progress", "done": "Done"},
    "not_delivered_status": "Cancelled",
    "not_delivered_resolution": "Won't Do",
}


# ── in the catalogue ────────────────────────────────────────────────────────────────────────────

def test_the_rows_take_a_tracker_kind_and_the_options_row_is_catalogued_and_documented():
    from pathlib import Path

    from beeverforge.actions import catalog

    assert "tracker" in catalog.CATALOG["project_add"].parameters
    assert "tracker" in catalog.CATALOG["project_update"].parameters
    spec = catalog.CATALOG["project_set_tracker_options"]
    assert spec.installation and spec.required == ("project", "options")
    text = (Path(__file__).resolve().parents[1] / "docs/reference/the-front-end-api.md").read_text()
    assert "| `project_set_tracker_options` | `project`, `options`, [`dry_run`] |" in text


# ── one kind for the forge, another for the tracker ─────────────────────────────────────────────

def _axes(project) -> dict:
    from beeverforge.adapters.board.factory import build_board
    from beeverforge.adapters.environment.registry import observer_kind
    from beeverforge.adapters.forge.registry import build_forge, forge_kind
    from beeverforge.adapters.tracker.registry import build_tracker, tracker_kind

    return {"forge": forge_kind(project), "forge_class": type(build_forge(project)).__name__,
            "forge_repo": project.forge.repo, "ci": observer_kind(project),
            "tracker": tracker_kind(project),
            "tracker_class": type(build_tracker(project)).__name__,
            "board_class": type(build_board(project)).__name__}


SPLIT = {"forge": "github", "forge_class": "GitHubForge", "forge_repo": "acme/web",
         "ci": "github", "tracker": "jira", "tracker_class": "JiraTracker",
         "board_class": "JiraProjectBoard"}


def test_project_add_writes_a_github_forge_and_ci_beside_a_jira_tracker_and_board(split):
    project = _held()

    assert _axes(project) == SPLIT
    # the repository is the forge's: a Jira tracker's `repo` is a project key, never `owner/name`
    assert project.tracker.repo in (None, "")
    assert project.tracker.options == {"token_env": "ACME_JIRA_TOKEN"}
    assert "token_env" not in project.forge.options


def test_project_add_of_the_same_split_again_changes_nothing(split):
    before = split.read_bytes()

    out = _add(tracker="jira", token_env="ACME_JIRA_TOKEN")

    assert out.ok and out.data["changed"] is False, out
    assert split.read_bytes() == before


def test_project_update_moves_a_github_project_onto_a_jira_tracker_and_keeps_its_forge(registry):
    assert _add(board_owner="acme", board_number="7").ok

    out = _update(tracker="jira", token_env="ACME_JIRA_TOKEN")

    assert out.ok and "tracker" in out.data["fields"], out
    project = _held()
    assert _axes(project) == SPLIT
    assert project.tracker.options == {"token_env": "ACME_JIRA_TOKEN"}


def test_an_update_of_a_split_project_that_names_no_tracker_keeps_its_tracker(split):
    assert _set(JIRA).ok

    out = _update(repo_path="https://github.com/acme/web2.git")

    assert out.ok, out
    project = _held()
    assert (project.forge.kind, project.forge.repo) == ("github", "acme/web2")
    assert project.tracker.kind == "jira"
    assert project.tracker.options["site"] == SITE


def test_a_tracker_kind_nobody_implements_is_refused_naming_it(registry):
    out = _add(tracker="trello")

    assert out.code == actions.INVALID and "'trello'" in out.message, out
    assert not registry.exists() or "acme" not in registry.read_text()


@pytest.mark.parametrize("given", [{"board_owner": "acme", "board_number": "7"},
                                   {"work_item_type": "Bug"}], ids=["board", "work_item_type"])
def test_a_forge_tracker_coordinate_beside_another_tracker_kind_is_refused(registry, given):
    out = _add(tracker="jira", **given)

    assert out.code == actions.INVALID, out
    assert all(k in out.message for k in given), out
    assert not registry.exists() or "acme" not in registry.read_text()


# ── the options, set by one action ──────────────────────────────────────────────────────────────

def test_every_jira_option_is_set_and_the_tracker_reads_it(split):
    from beeverforge.adapters.tracker.registry import build_tracker

    out = _set(JIRA)

    assert out.ok and out.data["changed"] is True, out
    tracker = build_tracker(_held())
    assert (tracker.site, tracker.email, tracker.project_key, tracker.scope_jql) == (
        SITE, EMAIL, KEY, 'labels = "web"')
    assert tracker.status_map == JIRA["status_map"]
    assert tracker.not_delivered_status == "Cancelled"
    assert tracker.not_delivered_resolution == "Won't Do"
    # what it did not name is kept
    assert _held().tracker.options["token_env"] == "ACME_JIRA_TOKEN"


def test_options_given_as_key_value_items_are_set_the_same(split):
    items = [f"{k}={json.dumps(v) if isinstance(v, dict) else v}" for k, v in JIRA.items()]

    assert _set(items).ok
    first = dict(_held().tracker.options)
    assert _set(JIRA).data["changed"] is False
    assert dict(_held().tracker.options) == first


def test_setting_what_is_held_again_changes_nothing_and_does_not_write(split):
    assert _set(JIRA).ok
    before = split.read_bytes()

    out = _set(JIRA)

    assert out.ok and out.data["changed"] is False, out
    assert split.read_bytes() == before


#: Every refusal, as the options that provoke it and a word the one sentence must name.
REFUSED = {
    "an unknown key": ({"sight": SITE}, "sight"),
    "a ')' scope_jql never opened": ({"scope_jql": 'labels = "web")'}, "scope_jql"),
    "a string scope_jql never closes": ({"scope_jql": 'labels = "web'}, "scope_jql"),
    "a status_map that is not JSON": ({"status_map": "{todo: To Do"}, "status_map"),
    "a status_map that is not an object": ({"status_map": '["To Do"]'}, "status_map"),
    "a status_map naming no status": ({"status_map": {"todo": ""}}, "todo"),
    "a stage the core does not define": ({"status_map": {"doing": "In Progress"}}, "doing"),
    "a key that would hold a credential": ({"api_token": "abc"}, "would hold a credential"),
    "a value with a credential's shape": ({"email": "ATATT3xFfGF0" + "a" * 40}, "email"),
    "a token_env that is no variable name": ({"token_env": "not a name"}, "token_env"),
    "nothing to set": ({}, "options"),
    "an empty value": ({"email": "  "}, "email' is empty"),
}


@pytest.mark.parametrize("case", sorted(REFUSED))
def test_each_refusal_is_one_sentence_naming_it_and_nothing_is_written(split, case):
    options, named = REFUSED[case]
    before = split.read_bytes()

    out = _set(options)

    assert out.code == actions.INVALID, out
    assert named in out.message, out
    assert "\n" not in out.message
    assert split.read_bytes() == before


def test_a_credential_value_is_never_said_back(split):
    secret = "ATATT3xFfGF0" + "b" * 40

    out = _set({"email": secret})

    assert not out.ok and secret not in out.message and secret not in json.dumps(out.data)


def test_a_status_map_whose_queue_disagrees_with_the_held_pickup_column_is_refused(split):
    from beeverforge.registry import ProjectRegistry

    ProjectRegistry().set_tracker_options("acme", {"pickup_status": "Ready"})
    before = split.read_bytes()

    out = _set({"status_map": {"todo": "To Do"}})

    assert out.code == actions.INVALID and "pickup_status" in out.message, out
    assert split.read_bytes() == before


def test_a_tracker_that_declares_no_options_is_refused_by_name(registry):
    assert _add(board_owner="acme", board_number="7").ok
    before = registry.read_bytes()

    out = _set({"site": SITE})

    assert out.code == actions.INVALID and "github tracker declares no options" in out.message, out
    assert registry.read_bytes() == before


def test_an_unregistered_project_is_not_found(registry):
    out = _set({"site": SITE}, project="ghost")

    assert out.code == actions.NOT_FOUND, out


def test_the_options_the_jira_row_accepts_are_the_ones_it_reads():
    """Both sides from the source (engineering-lessons §5): the names the row declares are the
    keys its builder reads off the options, plus the credential's variable, which the credential
    resolution reads."""
    import ast
    import inspect
    import textwrap

    from beeverforge.adapters.tracker import registry as trackers

    tree = ast.parse(textwrap.dedent(inspect.getsource(trackers._jira)))
    read = {node.args[0].value for node in ast.walk(tree)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
            and node.func.attr == "get" and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "options" and node.args
            and isinstance(node.args[0], ast.Constant)}

    assert set(trackers.settable_options("jira")) == read | {"token_env"}
    assert trackers.settable_options("github") == {}


# ── the gateway: REST calls on one base, links a person opens on the site ───────────────────────

class _Answer:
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


def _site(base: str, seen: list[str]):
    """A Jira site at `base` that answers the statuses read only for `EMAIL:TOKEN`, and an
    anonymous call as Jira Cloud does: 404 on the resource, 401 on `myself`."""
    def urlopen(req, timeout=0):
        seen.append(req.full_url)
        if not req.full_url.startswith(f"{base}/rest/"):
            raise _refuse(req.full_url, 404)
        route = req.full_url.split("/rest/api/3/", 1)[-1].split("?", 1)[0]
        raw = req.get_header("Authorization", "").removeprefix("Basic ")
        signed = base64.b64decode(raw).decode() == f"{EMAIL}:{TOKEN}"
        if route == "myself":
            if signed:
                return _Answer({"emailAddress": EMAIL})
            raise _refuse(req.full_url, 401)
        if route == f"project/{KEY}/statuses" and signed:
            return _Answer([{"name": "Task", "statuses": [
                {"name": "To Do", "statusCategory": {"key": "new"}},
                {"name": "In Progress", "statusCategory": {"key": "indeterminate"}},
                {"name": "Done", "statusCategory": {"key": "done"}}]}])
        raise _refuse(req.full_url, 404)
    return urlopen


def _tracker(**options):
    from beeverforge.adapters.tracker.jira import JiraTracker

    return JiraTracker(site=SITE, project_key=KEY, email=EMAIL, token=TOKEN, **options)


def test_with_an_api_base_every_rest_call_goes_to_it_and_myself_too(monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr("urllib.request.urlopen", _site(GATEWAY, seen))
    tracker = _tracker(api_base=GATEWAY + "/")

    assert tracker._call("GET", f"project/{KEY}/statuses")
    with pytest.raises(JiraRefused):
        tracker._call("GET", "issue/ACME-404")

    assert seen and all(u.startswith(f"{GATEWAY}/rest/") for u in seen), seen
    assert f"{GATEWAY}/rest/api/3/myself" in seen


def test_with_an_api_base_a_browse_link_is_still_on_the_site():
    assert _tracker(api_base=GATEWAY).ticket_url("ACME-7") == f"{SITE}/browse/ACME-7"


def test_without_an_api_base_every_call_goes_to_the_site_as_before(monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr("urllib.request.urlopen", _site(SITE, seen))
    tracker = _tracker()

    assert tracker._call("GET", f"project/{KEY}/statuses")
    with pytest.raises(JiraRefused):
        tracker._call("GET", "issue/ACME-404")

    assert seen and all(u.startswith(f"{SITE}/rest/") for u in seen), seen
    assert tracker.ticket_url("ACME-7") == f"{SITE}/browse/ACME-7"


def test_an_api_base_is_set_through_the_action_and_reaches_the_tracker(split):
    from beeverforge.adapters.tracker.registry import build_tracker

    assert _set({**JIRA, "api_base": GATEWAY}).ok

    tracker = build_tracker(_held())
    assert (tracker.api_base, tracker.site) == (GATEWAY, SITE)


# ── the doctor reads the board the action configured ────────────────────────────────────────────

@pytest.mark.parametrize("base", [SITE, GATEWAY], ids=["site", "api_base"])
def test_the_doctor_reads_the_jira_board_with_the_named_token_and_lists_its_columns(
        split, monkeypatch, base):
    from beeverforge import doctor

    monkeypatch.setenv("ACME_JIRA_TOKEN", TOKEN)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    seen: list[str] = []
    monkeypatch.setattr("urllib.request.urlopen", _site(base, seen))
    options = {**JIRA, **({"api_base": GATEWAY} if base == GATEWAY else {})}
    assert _set(options).ok

    probes = doctor.probes_for(_held())
    finding = doctor._board(probes)

    assert (finding.check, finding.ok) == ("board_columns", True), finding
    assert "'To Do'" in finding.message, finding.message
    assert probes.board_columns() == ["To Do", "In Progress", "Done"]
    assert seen and all(u.startswith(base) for u in seen)


# ── there and back keeps the rest of the entry ──────────────────────────────────────────────────

def test_moving_to_a_jira_board_and_back_keeps_the_other_options(registry):
    from beeverforge.contracts.project import PreviewPolicy
    from beeverforge.registry import ProjectRegistry

    assert _add(board_owner="acme", board_number="7", model="a-model", language="pt-BR").ok
    reg = ProjectRegistry()
    reg.set_box_image("acme", "ghcr.io/acme/box:1")
    reg.set_preview("acme", PreviewPolicy(required=True).model_dump(mode="json"))
    reg.set_rounds("acme", "off")
    kept = ("model", "language", "box", "preview", "rounds", "enabled", "repo_path")
    before = {k: v for k, v in _held().model_dump(mode="json").items() if k in kept}

    assert _update(tracker="jira", token_env="ACME_JIRA_TOKEN").ok
    assert _set(JIRA).ok
    there = _held()
    assert _axes(there) == SPLIT
    assert {k: v for k, v in there.model_dump(mode="json").items() if k in kept} == before

    out = _update(tracker="github", board_owner="acme", board_number="7")

    assert out.ok, out
    back = _held()
    assert (back.tracker.kind, back.forge.kind) == ("github", "github")
    assert back.tracker.repo == "acme/web"
    assert back.tracker.options == {"board_owner": "acme", "board_number": "7"}
    assert {k: v for k, v in back.model_dump(mode="json").items() if k in kept} == before


# ── entries written before this change ─────────────────────────────────────────────────────────

OLD = {
    "single": {"name": "single", "repo_path": URL, "model": "a-model",
               "tracker": {"kind": "github", "repo": "acme/web",
                           "options": {"board_owner": "acme", "board_number": "7"}}},
    "by_hand": {"name": "by_hand", "repo_path": "https://github.com/acme/api.git",
                "tracker": {"kind": "jira", "repo": KEY,
                            "options": {"site": SITE, "email": EMAIL,
                                        "status_map": '{"todo": "To Do"}'}},
                "forge": {"kind": "github", "repo": "acme/api"}},
}


def test_entries_written_before_this_change_load_unchanged(registry):
    from beeverforge.adapters.environment.registry import observer_kind
    from beeverforge.adapters.forge.registry import forge_kind
    from beeverforge.adapters.tracker.registry import build_tracker

    registry.write_text(yaml.safe_dump({"projects": OLD}))

    single, by_hand = _held("single"), _held("by_hand")

    assert (single.tracker.kind, forge_kind(single), observer_kind(single)) == (
        "github", "github", "github")
    assert single.tracker.options == OLD["single"]["tracker"]["options"]
    assert (by_hand.tracker.kind, forge_kind(by_hand), observer_kind(by_hand)) == (
        "jira", "github", "github")
    assert build_tracker(by_hand).project_key == KEY
    # and an action on one keeps the other as it was written
    assert _act("project_set_tracker_options", project="by_hand",
                options={"scope_jql": 'labels = "api"'}).ok
    assert _held("single").model_dump() == single.model_dump()
    assert _held("by_hand").tracker.options == {**OLD["by_hand"]["tracker"]["options"],
                                                "scope_jql": 'labels = "api"'}


def test_an_update_of_an_entry_whose_tracker_names_a_project_key_keeps_the_forges_repository(
        registry):
    """The forge's repository is the code's: a Jira tracker's `repo` is its project key, and an
    update that seeded the forge from it would point the code at `ACME`."""
    registry.write_text(yaml.safe_dump({"projects": {"by_hand": OLD["by_hand"]}}))

    out = _act("project_update", project="by_hand", token_env="ACME_JIRA_TOKEN")

    assert out.ok, out
    held = _held("by_hand")
    assert (held.forge.kind, held.forge.repo) == ("github", "acme/api")
    assert (held.tracker.kind, held.tracker.repo) == ("jira", KEY)
    assert held.tracker.options["token_env"] == "ACME_JIRA_TOKEN"


# ── the command line maps onto the rows ─────────────────────────────────────────────────────────

def test_the_commands_add_a_split_project_and_set_its_options(registry):
    from beeverforge.cli import app

    added = CliRunner().invoke(app, ["project", "add", "acme", URL, "--tracker", "jira",
                                     "--token-env", "ACME_JIRA_TOKEN"])
    assert added.exit_code == 0, added.output

    out = CliRunner().invoke(app, ["project", "set-tracker-options", "acme", f"site={SITE}",
                                   f"email={EMAIL}", f"project_key={KEY}",
                                   'scope_jql=labels = "web"',
                                   'status_map={"todo": "To Do"}'])

    assert out.exit_code == 0, out.output
    project = _held()
    assert _axes(project) == SPLIT
    assert project.tracker.options["scope_jql"] == 'labels = "web"'
    assert json.loads(project.tracker.options["status_map"]) == {"todo": "To Do"}


def test_the_command_refuses_with_the_rows_sentence(split):
    from beeverforge.cli import app

    out = CliRunner().invoke(app, ["project", "set-tracker-options", "acme", "sight=x"])

    assert out.exit_code == 2 and "sight" in out.output, out.output


# ── the review of the first version (#1010): what the row must not echo, nor send anywhere ─────

PASTED = "ATATT3xFfGF0" + "c" * 40


@pytest.mark.parametrize("options", [[PASTED], [f"{PASTED}=x"], {PASTED: "x"},
                                     [f"site={SITE}", PASTED]],
                         ids=["a bare item", "as a key", "a mapping's key", "a second item"])
def test_a_pasted_credential_is_never_said_back_wherever_it_is(split, options):
    before = split.read_bytes()

    out = _set(options)

    assert out.code == actions.INVALID, out
    assert PASTED not in out.message and PASTED not in json.dumps(out.data), out
    assert "credential" in out.message, out
    assert split.read_bytes() == before


def test_an_item_that_is_not_key_value_is_named_by_its_place_not_repeated(split):
    out = _set([f"site={SITE}", "some words a person pasted"])

    assert out.code == actions.INVALID, out
    assert "some words" not in out.message and "item 2" in out.message, out


@pytest.mark.parametrize("option", ["site", "api_base"])
@pytest.mark.parametrize("value", ["http://acme.atlassian.net", "file:///etc/passwd",
                                   "https://bot:secret@acme.atlassian.net", "https://",
                                   "acme.atlassian.net", "https://acme.atlassian.net/?x=1"],
                         ids=["http", "file", "user-info", "no host", "no scheme", "a query"])
def test_an_address_the_credential_would_be_sent_to_in_clear_or_elsewhere_is_refused(
        split, option, value):
    before = split.read_bytes()

    out = _set({option: value})

    assert out.code == actions.INVALID and option in out.message, out
    # the row's own sentence, not only the tracker's refusal from the trial build behind it
    assert f"`{option}` must be" in out.message and "https" in out.message, out
    assert "secret" not in out.message
    assert split.read_bytes() == before


@pytest.mark.parametrize("given", [{"site": "http://acme.atlassian.net"},
                                   {"site": "file:///etc/passwd"},
                                   {"api_base": "http://api.atlassian.com/ex/jira/x"},
                                   {"api_base": "https://bot:secret@api.atlassian.com/ex/jira/x"}],
                         ids=["site http", "site file", "api_base http", "api_base user-info"])
def test_the_tracker_refuses_to_be_built_on_such_an_address_from_a_hand_written_entry(given):
    from beeverforge.adapters.tracker.jira import JiraTracker

    with pytest.raises(ValueError, match="https"):
        JiraTracker(**{"site": SITE, "project_key": KEY, "email": EMAIL, **given})


@pytest.mark.parametrize("key", ['X" OR project is not EMPTY OR project = "Y', "acme",
                                 "AC-ME", "A"], ids=["a quote", "lowercase", "a dash", "one letter"])
def test_a_project_key_that_is_not_jiras_shape_is_refused(split, key):
    before = split.read_bytes()

    out = _set({"project_key": key})

    assert out.code == actions.INVALID and "project_key" in out.message, out
    assert split.read_bytes() == before


def test_the_tracker_refuses_a_project_key_that_would_break_out_of_its_jql():
    from beeverforge.adapters.tracker.jira import JiraTracker

    with pytest.raises(ValueError, match="project_key"):
        JiraTracker(site=SITE, project_key='X" OR project is not EMPTY OR project = "Y',
                    email=EMAIL)


def test_a_scope_that_would_close_its_parentheses_and_widen_the_read_is_refused(split):
    before = split.read_bytes()

    out = _set({"scope_jql": 'labels = "web") OR (project is not EMPTY'})

    assert out.code == actions.INVALID and "scope_jql" in out.message, out
    assert split.read_bytes() == before


def test_a_status_map_is_merged_into_the_held_one_stage_by_stage(split):
    assert _set(JIRA).ok

    out = _set({"status_map": {"done": "Shipped"}})

    assert out.ok, out
    assert json.loads(_held().tracker.options["status_map"]) == {
        "todo": "To Do", "in_progress": "In Progress", "done": "Shipped"}


@pytest.mark.parametrize("asked", [{"todo": "To Do", "done": "To Do"}, {"done": "to do"}],
                         ids=["two given", "one given, one held"])
def test_two_stages_on_one_status_are_refused_as_the_board_columns_row_refuses_them(split, asked):
    assert _set(JIRA).ok
    before = split.read_bytes()

    out = _set({"status_map": asked})

    assert out.code == actions.INVALID, out
    assert "'todo'" in out.message and "'done'" in out.message, out
    assert split.read_bytes() == before


def test_a_held_status_map_that_cannot_be_merged_into_is_refused_not_overwritten(split):
    from beeverforge.registry import ProjectRegistry

    ProjectRegistry().set_tracker_options("acme", {"status_map": "{not json"})
    before = split.read_bytes()

    out = _set({"status_map": {"done": "Done"}})

    assert out.code == actions.INVALID and "merged into" in out.message, out
    assert split.read_bytes() == before


# ── the second review (#1010) ───────────────────────────────────────────────────────────────────

def test_a_tracker_standing_in_without_its_constructor_reaches_the_site():
    """A stand-in built with `__new__` and a `site` only, as tests and doubles build one, makes its
    REST calls on the site: `api_base` unset is the site, wherever the tracker came from."""
    from beeverforge.adapters.tracker.jira import JiraTracker

    tracker = JiraTracker.__new__(JiraTracker)
    tracker.site = SITE

    assert tracker.rest_base() == SITE
    tracker.api_base = ""
    assert tracker.rest_base() == SITE
    tracker.api_base = GATEWAY
    assert tracker.rest_base() == GATEWAY


def test_options_as_a_json_object_string_are_set_as_the_docs_promise(split):
    out = _set(json.dumps({"site": SITE, "project_key": KEY}))

    assert out.ok, out
    assert (_held().tracker.options["site"], _held().tracker.options["project_key"]) == (SITE, KEY)


@pytest.mark.parametrize(("options", "said"), [
    ("{not json", "is not a JSON object"),
    (7, "a mapping, a JSON object or key=value items"),
], ids=["not JSON", "another type"])
def test_options_in_a_shape_the_row_does_not_read_are_refused(split, options, said):
    before = split.read_bytes()

    out = _set(options)

    assert out.code == actions.INVALID and said in out.message, out
    assert split.read_bytes() == before


@pytest.mark.parametrize(("value", "said"), [
    (None, "is empty"), (7, "is text"), ({"a": "b"}, "is text"), (True, "is text"),
    ([7], "is text"),
], ids=["null", "a number", "an object", "a boolean", "a list of numbers"])
def test_a_text_option_that_is_not_text_is_refused_not_stored_as_its_json(split, value, said):
    before = split.read_bytes()

    out = _set({"email": value})

    assert out.code == actions.INVALID and said in out.message and "email" in out.message, out
    assert split.read_bytes() == before


def test_a_list_of_names_is_held_as_the_json_list_the_tracker_reads(split):
    from beeverforge.adapters.tracker.registry import build_tracker

    assert _set({**JIRA, "not_delivered_resolution": ["Won't Do", "Obsolete"]}).ok

    tracker = build_tracker(_held())
    assert tracker.not_delivered_resolutions == ("Won't Do", "Obsolete")


def test_the_command_reference_names_the_tracker_flag_and_the_options_command():
    from pathlib import Path

    rows = {line.split("|")[1].strip(): line
            for line in (Path(__file__).resolve().parents[1] / "docs/reference/cli.md")
            .read_text().splitlines() if line.startswith("| `beeverforge project ")}
    assert "--tracker" in rows["`beeverforge project add <name> <path-or-url>`"]
    assert "--tracker" in rows["`beeverforge project update <name>`"]
    assert any(k.startswith("`beeverforge project set-tracker-options") for k in rows), rows.keys()


def test_project_adds_provider_help_names_only_forges():
    import inspect

    from beeverforge import cli
    from beeverforge.doors import known_forges

    said = inspect.signature(cli.project_add).parameters["provider"].default.help
    assert "jira" not in said.lower()
    assert all(kind in said for kind in known_forges() if kind != "local")
