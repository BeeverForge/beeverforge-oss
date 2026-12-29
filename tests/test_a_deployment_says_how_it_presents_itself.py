"""A deployment says how its panel presents itself, in the read every credential may make.

Asked over the real HTTP app: `whoami` carries what the operator set and what the core knows, and
leaves the rest out. A deployment that sets nothing answers the bytes it answered before.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from beeverforge import doctor, presentation
from beeverforge.api.app import app
from beeverforge.identity import oidc
from beeverforge.identity.base import Subject
from tests.pinned_probes import a_fully_pinned_probe_set
from tests.test_a_person_is_invited_not_signed_up import (  # noqa: F401 - fixtures
    GOOD,
    invite_and_register,
    local,
)
from tests.test_sso_is_a_row_the_core_ships import (  # noqa: F401 - fixtures
    _fresh_cache,
    issuer,
    sso,
)

ROOT = Path(__file__).resolve().parent.parent

SETTINGS = (presentation.NOT_OFFERED_ENV, presentation.SHELL_REMEDY_ENV,
            presentation.DEPLOYMENT_NAME_ENV, presentation.RETURN_TO_ENV,
            presentation.LOGOUT_ENDS_ENV)


def _whoami(token: str = "", client: TestClient | None = None):
    headers = {"authorization": f"Bearer {token}"} if token else {}
    answer = (client or TestClient(app)).get("/api/v1/whoami", headers=headers)
    assert answer.status_code == 200, answer.text
    return answer


# ── nothing set ─────────────────────────────────────────────────────────────────────────────────

def test_a_deployment_that_sets_nothing_answers_the_bytes_it_answered_before(local, monkeypatch):  # noqa: F811
    """Written out, not computed: the bytes of the core before these fields existed."""
    assert _whoami().content == (
        b'{"id":"","display":"somebody with the panel token","known":false,"scopes":null,'
        b'"roles":["admin"],"projects":null,"logout":null}')

    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKENS", "s3cret-a:alice:Alice")
    assert _whoami("s3cret-a").content == (
        b'{"id":"alice","display":"Alice","known":true,"scopes":null,'
        b'"roles":["admin"],"projects":null,"logout":null}')


def test_a_setting_left_blank_is_not_set(local, monkeypatch):  # noqa: F811
    """The compose file's empty row."""
    before = _whoami().content
    for name in SETTINGS:
        monkeypatch.setenv(name, "  ")
    assert _whoami().content == before
    assert presentation.doctor_line() == ("", "")


# ── what the operator sets ──────────────────────────────────────────────────────────────────────

def test_everything_set_is_served_and_nothing_else_changes(sso, monkeypatch):  # noqa: F811
    monkeypatch.setenv(presentation.NOT_OFFERED_ENV,
                       "shell_remedy, preview,register_project,engine_link,preview")
    monkeypatch.setenv(presentation.SHELL_REMEDY_ENV, "Ask the platform team.")
    monkeypatch.setenv(presentation.DEPLOYMENT_NAME_ENV, "Acme · staging")
    monkeypatch.setenv(presentation.RETURN_TO_ENV, "https://portal.acme.example/apps?tab=2")
    monkeypatch.setenv(presentation.LOGOUT_ENDS_ENV, "everywhere")
    monkeypatch.setenv(oidc.THEME_CLAIM_ENV, "https://acme.example/theme")

    said = _whoami(sso.token(locale="pt_BR", **{"https://acme.example/theme": "light"})).json()

    assert said == {
        "id": "ana@acme.example", "display": "Ana Lima", "known": True, "scopes": None,
        "roles": ["admin"], "projects": None, "logout": "/auth/logout",
        "not_offered": ["preview", "register_project", "engine_link", "shell_remedy"],
        "shell_remedy": "Ask the platform team.",
        "deployment_name": "Acme · staging",
        "return_to": "https://portal.acme.example/apps?tab=2",
        "logout_ends": "everywhere", "theme": "light", "language": "pt-BR"}


def test_a_feature_the_core_does_not_know_is_not_served_and_the_doctor_names_it(
        local, monkeypatch):  # noqa: F811
    monkeypatch.setenv(presentation.NOT_OFFERED_ENV, "previews,engine_link")
    assert _whoami().json()["not_offered"] == ["engine_link"]
    said, wrong = presentation.doctor_line()
    assert presentation.NOT_OFFERED_ENV in wrong and "'previews'" in wrong
    assert "engine_link'" not in wrong and all(key in wrong for key in presentation.NOT_OFFERED)
    assert wrong in said

    monkeypatch.setenv(presentation.NOT_OFFERED_ENV, "previews")
    assert "not_offered" not in _whoami().json(), "an empty list is not an answer"


def test_what_a_command_gives_way_to_is_one_sentence(local, monkeypatch):  # noqa: F811
    """The core's own unless the operator wrote one, and only where commands give way at all."""
    monkeypatch.setenv(presentation.NOT_OFFERED_ENV, "shell_remedy")
    own = _whoami().json()["shell_remedy"]
    assert own == presentation.SHELL_REMEDY
    assert "docker" not in own and "beeverforge" not in own.lower()

    monkeypatch.setenv(presentation.SHELL_REMEDY_ENV, "Ask the platform team.")
    assert _whoami().json()["shell_remedy"] == "Ask the platform team."
    assert presentation.doctor_line()[1] == ""

    monkeypatch.setenv(presentation.NOT_OFFERED_ENV, "preview")
    assert "shell_remedy" not in _whoami().json()
    assert presentation.SHELL_REMEDY_ENV in presentation.doctor_line()[1]


@pytest.mark.parametrize("address", [
    "javascript:alert(1)", "/apps", "//evil.example/", "portal.acme.example", "https:///apps",
    "https:portal.acme.example", "data:text/html,x", "https://portal\t.acme.example/",
    "https://portal.acme.example/a b", "https://portal.acme.example\\.evil.example/",
    "https://ana:s3cret@portal.acme.example/", "https://portal.acme.example:port/",
    "https://[portal/"])
def test_an_address_that_is_not_absolute_http_is_never_served(address, local, monkeypatch):  # noqa: F811
    monkeypatch.setenv(presentation.RETURN_TO_ENV, address)
    assert "return_to" not in _whoami().json()
    wrong = presentation.doctor_line()[1]
    assert presentation.RETURN_TO_ENV in wrong
    assert "s3cret" not in wrong, "an address may carry a password, so it is not repeated"


@pytest.mark.parametrize("address", ["https://portal.acme.example", "http://localhost:3000/x#y"])
def test_an_absolute_address_is_served_as_it_was_written(address, local, monkeypatch):  # noqa: F811
    monkeypatch.setenv(presentation.RETURN_TO_ENV, address)
    assert _whoami().json()["return_to"] == address
    assert presentation.doctor_line()[1] == ""


def test_what_is_not_offered_takes_no_permission_away(local, monkeypatch):  # noqa: F811
    client = TestClient(app)
    may = client.get("/api/v1/may").json()
    assert may["actions"]["project_add"]["allowed"] is True

    monkeypatch.setenv(presentation.NOT_OFFERED_ENV, ",".join(presentation.NOT_OFFERED))
    assert client.get("/api/v1/may").json() == may


# ── what Sign out ends ──────────────────────────────────────────────────────────────────────────

def test_sign_out_ends_this_session_and_the_other_one_goes_on(local, monkeypatch):  # noqa: F811
    """The claim and the behaviour together: two sessions of one person, one signs out."""
    invite_and_register(local)
    here, there = TestClient(app), TestClient(app)
    for client in (here, there):
        client.post("/auth/login", data={"id": "ana@acme.example", "password": GOOD, "next": "/"},
                    follow_redirects=False)
    assert _whoami(client=here).json()["logout_ends"] == "this_session"

    assert here.get("/auth/logout").status_code == 200

    assert here.get("/api/v1/whoami").status_code == 401
    assert _whoami(client=there).json()["id"] == "ana@acme.example"


def test_an_sso_deployment_that_sets_nothing_new_gains_what_the_core_knows_and_no_more(sso):  # noqa: F811
    assert _whoami(sso.token()).content == (
        b'{"id":"ana@acme.example","display":"Ana Lima","known":true,"scopes":null,'
        b'"roles":["admin"],"projects":null,"logout":"/auth/logout",'
        b'"logout_ends":"this_session"}')


def test_where_there_is_no_session_to_end_nothing_says_what_ends(local, monkeypatch):  # noqa: F811
    monkeypatch.setenv(presentation.LOGOUT_ENDS_ENV, "everywhere")
    said = _whoami().json()
    assert said["logout"] is None and "logout_ends" not in said


def test_a_word_that_is_no_end_is_named_and_the_cores_own_is_served(sso, monkeypatch):  # noqa: F811
    monkeypatch.setenv(presentation.LOGOUT_ENDS_ENV, "all")
    assert _whoami(sso.token()).json()["logout_ends"] == "this_session"
    assert presentation.LOGOUT_ENDS_ENV in presentation.doctor_line()[1]


# ── what the person chose ───────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("claim", ["purple", "", 7, None, ["light"], {"a": 1}])
def test_a_theme_nobody_can_read_is_left_out(claim, sso, monkeypatch):  # noqa: F811
    monkeypatch.setenv(oidc.THEME_CLAIM_ENV, "theme")
    assert "theme" not in _whoami(sso.token(theme=claim)).json()


def test_a_theme_is_read_only_from_the_claim_the_deployment_names(sso, monkeypatch):  # noqa: F811
    """OpenID Connect has no claim for one, so a claim called `theme` may mean anything."""
    assert "theme" not in _whoami(sso.token(theme="dark")).json()
    monkeypatch.setenv(oidc.THEME_CLAIM_ENV, "theme")
    assert _whoami(sso.token(theme="Dark")).json()["theme"] == "dark"


@pytest.mark.parametrize("locale", ["en", "pt-BR", "zh-Hant-TW", "es-419", "sl-rozaj-biske",
                                    "de-DE-u-co-phonebk", "en-x-acme"])
def test_the_language_is_the_standard_locale_claim(locale, sso):  # noqa: F811
    assert _whoami(sso.token(locale=locale)).json()["language"] == locale


@pytest.mark.parametrize("locale", ["", "p", "portuguese!", "en-", "-en", "en US", 'en"><script>',
                                    "en-GB\n", "ſl", "en" + "-variant1" * 20, 7, ["en"], None])
def test_a_language_nobody_can_read_is_left_out(locale, sso):  # noqa: F811
    assert "language" not in _whoami(sso.token(locale=locale)).json()


def test_a_row_somebody_installs_may_say_them_and_what_it_says_is_checked_too():
    ana = Subject(id="ana", via="acme", theme="light", language="fr")
    assert presentation.served(ana, logout=False) == {"theme": "light", "language": "fr"}
    assert presentation.served(Subject(id="ana", theme="x", language="?"), logout=False) == {}
    assert ana == Subject(id="ana", via="acme"), "a taste is no part of who somebody is"


# ── the contract, the doctor and the documents ──────────────────────────────────────────────────

def test_the_vocabulary_says_what_goes_away_with_each():
    listed = TestClient(app).get("/api/v1/vocabulary").json()["not_offered"]
    committed = json.loads((ROOT / "docs/reference/vocabulary.json").read_text(encoding="utf-8"))
    assert listed == committed["not_offered"]
    assert [row["key"] for row in listed] == ["preview", "register_project", "engine_link",
                                              "shell_remedy"]
    assert all(row["meaning"].endswith(".") for row in listed)


def test_the_doctor_says_it_and_holds_no_ticket_for_it():
    """It is how a page looks: a wrong word is said, and no card waits for it."""
    def line(said, wrong):
        report = doctor.diagnose(a_fully_pinned_probe_set(presentation=lambda: (said, wrong)))
        assert report.ok
        return [f for f in report.findings if f.check == "presentation"]

    assert line("", "") == []
    assert [(f.message, f.note) for f in line("the panel is told: x", "")] == [
        ("the panel is told: x", "")]
    assert [f.note for f in line("WARN - y", "y")] == ["y"]


def test_the_doctor_is_wired_to_the_settings(monkeypatch):
    monkeypatch.setenv(presentation.RETURN_TO_ENV, "javascript:alert(1)")
    from types import SimpleNamespace

    said, wrong = doctor.probes_for(SimpleNamespace(name="demo")).presentation()
    assert presentation.RETURN_TO_ENV in wrong and said.startswith("WARN")


def test_the_operators_documents_name_every_setting():
    reference = (ROOT / "docs/reference/configuration.md").read_text(encoding="utf-8")
    api = (ROOT / "docs/reference/the-front-end-api.md").read_text(encoding="utf-8")
    example = (ROOT / ".env.compose.example").read_text(encoding="utf-8")
    for name in SETTINGS:
        assert name in reference and name in example, name
    assert oidc.THEME_CLAIM_ENV in reference
    assert oidc.THEME_CLAIM_ENV in (ROOT / "docs/configuration.md").read_text(encoding="utf-8")
    for field in ("not_offered", "shell_remedy", "deployment_name", "return_to", "logout_ends",
                  "theme", "language"):
        assert f"`{field}`" in api, field
