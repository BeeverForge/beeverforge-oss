"""A ticket the factory creates on a scoped Jira project lands inside its scope (#105, #810).

THE GAP. `scope_jql` narrows every read of a Jira project's board and `find_ticket` (#752), but
`JiraTracker.create_ticket` wrote only the project, summary, description and issue type — so under
`labels = "of-api"` every ticket the factory created (a split's children, the product role's
cards, an impediment) fell outside the slice: the poller never picked it up, the panel did not show
it, and `find_ticket` did not find it, so a retry filed a duplicate.

WHAT IS NOW TRUE. Two tracker options say what a created ticket carries to land in the scope:
`scope_labels` (added to `fields.labels`) and `scope_component` (added to `fields.components`).
Unset, the create body is what it was. A value that is not a list of non-empty strings is refused
when the tracker is built, naming the option. `beeverforge doctor` compares `scope_jql` with what
a created ticket carries — its labels, its component, and a `project` clause against the tracker's
`project_key`, since the adapter ANDs `project = "<project_key>"` in front of the scope (#810). A
scope that does not select it, with or without either option, FAILS the check, so the verdict is
not "OK — can run a ticket"; a scope the doctor cannot read is a note, with or without either. The kind is
read as the registry reads it, so a `Jira` or `JIRA` row is checked too (#810).

DRIVEN through `build_tracker` from registry options, against a fake at `urllib.request.urlopen`
(no network) that keeps the issues a create made and answers `search/jql` by the label the JQL
names, as Jira does.
"""

from __future__ import annotations

import json
import re

import pytest

from beeverforge import doctor
from beeverforge.adapters.tracker.registry import build_tracker
from beeverforge.contracts.project import Project, ProviderRef
from tests.pinned_probes import a_fully_pinned_probe_set

KEY = "DAR"
SITE = "https://acme-team.atlassian.net"
SCOPE = 'labels = "of-api"'


class _Answer:
    def __init__(self, payload) -> None:
        self._body = json.dumps(payload).encode()

    def __enter__(self):
        return self

    def __exit__(self, *_exc) -> bool:
        return False

    def read(self) -> bytes:
        return self._body


class _Site:
    """A Jira site that stores what is created and searches it by the label the JQL names."""

    def __init__(self) -> None:
        self.created: list[dict] = []

    def urlopen(self, req, timeout=0):
        route = req.full_url.split("/rest/api/3/", 1)[1].split("?", 1)[0]
        if (req.get_method(), route) == ("POST", "issue"):
            fields = json.loads(req.data)["fields"]
            self.created.append(fields)
            return _Answer({"key": f"{KEY}-{len(self.created)}"})
        if (req.get_method(), route) == ("POST", "search/jql"):
            jql = json.loads(req.data)["jql"]
            wanted = re.findall(r'labels = "([^"]+)"', jql)
            return _Answer({"isLast": True, "issues": [
                {"key": f"{KEY}-{n}", "fields": {"summary": f["summary"]}}
                for n, f in enumerate(self.created, 1)
                if all(label in f.get("labels", []) for label in wanted)]})
        raise AssertionError(f"the adapter called {req.get_method()} {route}")


@pytest.fixture
def site(monkeypatch) -> _Site:
    jira = _Site()
    monkeypatch.setattr("urllib.request.urlopen", jira.urlopen)
    return jira


def _project(tmp_path, kind="jira", **options) -> Project:
    return Project(name="api", repo_path=str(tmp_path / "api"),
                   tracker=ProviderRef(kind=kind, repo=KEY, options={
                       "site": SITE, "email": "alice@acme.ai", **options}))


def _tracker(tmp_path, **options):
    return build_tracker(_project(tmp_path, **options), token="t")


def test_a_created_ticket_carries_the_scope_labels(site, tmp_path):
    tracker = _tracker(tmp_path, scope_jql=SCOPE, scope_labels='["of-api", "team-a"]')

    tracker.create_ticket(title="Split child", body="b")

    assert site.created[0]["labels"] == ["of-api", "team-a"]


def test_a_created_ticket_carries_the_scope_component(site, tmp_path):
    tracker = _tracker(tmp_path, scope_jql='component = "API"', scope_component="API")

    tracker.create_ticket(title="Split child", body="b")

    assert site.created[0]["components"] == [{"name": "API"}]


def test_find_ticket_under_the_label_scope_finds_what_was_just_created(site, tmp_path):
    """A retry finds the ticket the first attempt created, so it files nothing twice."""
    tracker = _tracker(tmp_path, scope_jql=SCOPE, scope_labels='["of-api"]')

    key = tracker.create_ticket(title="Split child", body="b")

    assert tracker.find_ticket(title="Split child") == key


def test_without_the_labels_the_scoped_find_ticket_misses_what_was_created(site, tmp_path):
    """The gap, measured: what the factory created is outside its own scope."""
    tracker = _tracker(tmp_path, scope_jql=SCOPE)

    tracker.create_ticket(title="Split child", body="b")

    assert tracker.find_ticket(title="Split child") is None


def test_a_project_without_the_options_creates_exactly_as_before(site, tmp_path):
    _tracker(tmp_path, scope_jql=SCOPE).create_ticket(title="t", body="b")

    assert set(site.created[0]) == {"project", "summary", "description", "issuetype"}


@pytest.mark.parametrize("value", ["[]", '[" "]', '["ok", ""]', '"of-api"', "[1]", "not json",
                                   '{"a": "b"}', '["of api"]'])
def test_scope_labels_that_are_not_a_list_of_non_empty_strings_are_refused(tmp_path, value):
    with pytest.raises(ValueError) as refused:
        _tracker(tmp_path, scope_labels=value)

    assert str(refused.value).startswith(f"scope_labels {value!r} is not a list of non-empty")


# ── the doctor ──────────────────────────────────────────────────────────────────────────────────

def _line(project: Project):
    probes = a_fully_pinned_probe_set(
        jira_scope_create=lambda: doctor.jira_scope_create_line(project))
    return [f for f in doctor.diagnose(probes).findings if f.check == "jira_scope_create"]


@pytest.mark.parametrize("options", [{"scope_jql": SCOPE}])
def test_the_doctor_warns_in_one_line_when_a_scope_has_no_create_side_option(tmp_path, options):
    [finding] = _line(_project(tmp_path, **options))

    assert "\n" not in finding.message
    assert "scope_jql" in finding.message and "scope_labels" in finding.message


@pytest.mark.parametrize("options", [
    {}, {"scope_jql": SCOPE, "scope_labels": '["of-api"]'},
    {"scope_jql": 'component = "API"', "scope_component": "API"},
    # #810: a `project` clause is compared with the key the adapter ANDs in front of the scope,
    # without regard to case, as Jira compares keys; the `project_key` option wins over `repo`.
    {"scope_jql": 'project = DAR AND labels = "of-api"', "scope_labels": '["of-api"]'},
    {"scope_jql": 'project = dar AND labels = "of-api"', "scope_labels": '["of-api"]'},
    {"scope_jql": 'project = BF AND labels = "of-api"', "scope_labels": '["of-api"]',
     "project_key": "BF"},
    {"scope_jql": "project = DAR"}])
def test_the_doctor_says_nothing_when_the_scope_selects_what_is_created(tmp_path, options):
    assert _line(_project(tmp_path, **options)) == []


# THE REVIEW OF #809: the issue asks the doctor to check that `scope_jql` SELECTS what is created,
# not that an option is declared — a label copied from a sibling project is the likely mistake.

@pytest.mark.parametrize("options", [
    {"scope_jql": SCOPE, "scope_labels": '["of-web"]'},
    {"scope_jql": 'component = "API"', "scope_labels": '["of-api"]'},
    {"scope_jql": 'labels = "of-api" AND component = "API"', "scope_labels": '["of-api"]'},
    # #810: the adapter sends `project = "DAR" AND (project = BF AND ...)`, which matches nothing.
    {"scope_jql": 'project = BF AND labels in ("of-api", "of-web")', "scope_labels": '["of-web"]'}])
def test_the_doctor_says_when_the_scope_does_not_select_what_is_created(tmp_path, options):
    [finding] = _line(_project(tmp_path, **options))

    assert "does not select" in finding.message and "\n" not in finding.message


def test_a_project_clause_without_a_key_cannot_be_told():
    """With no key to compare it with, a `project` clause is never read as selecting (#810)."""
    assert doctor.scope_selects("project = BF", [], "", "") is None


@pytest.mark.parametrize("options", [{"scope_jql": SCOPE, "scope_labels": '["of-web"]'},
                                     {"scope_jql": SCOPE}])
def test_a_scope_that_does_not_select_what_is_created_fails_the_doctor(tmp_path, options):
    """Every split child, product card and impediment would be filed again on each retry, so the
    doctor does not close with "OK — can run a ticket" (#810)."""
    project = _project(tmp_path, **options)
    probes = a_fully_pinned_probe_set(
        jira_scope_create=lambda: doctor.jira_scope_create_line(project))

    report = doctor.diagnose(probes)

    [finding] = [f for f in report.findings if f.check == "jira_scope_create"]
    assert not finding.ok
    assert "scope_labels" in finding.remedy and "project_key" in finding.remedy
    assert doctor.verdict(report, "api").kind != "ok"


def test_a_scope_the_doctor_cannot_read_stays_a_note(tmp_path):
    """The doctor cannot tell, so it does not fail a project it may be wrong about (#810)."""
    project = _project(tmp_path, scope_jql='labels != "of-web"', scope_labels='["of-api"]')
    probes = a_fully_pinned_probe_set(
        jira_scope_create=lambda: doctor.jira_scope_create_line(project))

    report = doctor.diagnose(probes)

    [finding] = [f for f in report.findings if f.check == "jira_scope_create"]
    assert finding.ok and finding.note and "cannot tell" in finding.message
    assert doctor.verdict(report, "api").kind == "ok"


def test_a_scope_the_doctor_cannot_read_without_either_option_stays_a_note(tmp_path):
    """Declared with neither create-side option, a scope the doctor cannot read is a note, as it
    was before #810: only a scope that definitely does not select what is created fails."""
    project = _project(tmp_path, scope_jql="status = Open")
    probes = a_fully_pinned_probe_set(
        jira_scope_create=lambda: doctor.jira_scope_create_line(project))

    report = doctor.diagnose(probes)

    [finding] = [f for f in report.findings if f.check == "jira_scope_create"]
    assert finding.ok and finding.note and "cannot tell" in finding.message
    assert "no label or component" in finding.message
    assert doctor.verdict(report, "api").kind == "ok"


def test_a_scope_that_selects_what_is_created_carries_no_note(tmp_path):
    """The silent pass is silent all through: no note rides on the line `diagnose` leaves out."""
    project = _project(tmp_path, scope_jql=SCOPE, scope_labels='["of-api"]')
    probes = a_fully_pinned_probe_set(
        jira_scope_create=lambda: doctor.jira_scope_create_line(project))

    finding = doctor._jira_scope_create(probes)

    assert finding.ok and finding.message == "" and finding.note == ""


@pytest.mark.parametrize("kind", ["Jira", "JIRA"])
def test_the_doctor_checks_a_jira_tracker_whatever_the_case_of_its_kind(tmp_path, kind):
    """The registry builds a Jira tracker for any case of the kind, so the doctor checks it (#810)."""
    [finding] = _line(_project(tmp_path, kind=kind, scope_jql=SCOPE, scope_labels='["of-web"]'))

    assert "does not select" in finding.message


def test_the_doctor_says_when_it_cannot_read_the_scope(tmp_path):
    [finding] = _line(_project(tmp_path, scope_jql='labels != "of-web"', scope_labels='["of-api"]'))

    assert "cannot tell" in finding.message


def test_the_doctor_says_when_the_tracker_will_refuse_the_labels(tmp_path):
    [finding] = _line(_project(tmp_path, scope_jql=SCOPE, scope_labels="[]"))

    assert "scope_labels" in finding.message and "refused" in finding.message


def test_the_real_doctor_asks_the_scope_of_the_project_it_diagnoses(tmp_path):
    """`probes_for` wires the line: built only through `a_fully_pinned_probe_set`, the check would
    be tested and reached by nothing (the review of #809)."""
    probes = doctor.probes_for(_project(tmp_path, scope_jql=SCOPE, scope_labels='["of-web"]'))

    ok, sentence = probes.jira_scope_create()

    assert ok is False and "does not select" in sentence
