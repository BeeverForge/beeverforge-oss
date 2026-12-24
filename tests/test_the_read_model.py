"""The role sees what the panel sees — except what `EXCLUDED` names, and never spend (#267 slice 1).

THE GUARD. It finds the panel's project routes in `app.routes` — every GET under `/api/` that
takes a project, in its path or as a query parameter — calls each one on a bed that stands a
product up in process (`tests/the_product_bed.py`), and walks every field the answers carry. Each
field is then held to one of two things:

  * `EXCLUDED` covers it — and then nothing planted under it may reach the role's files;
  * or its value is in the role's files, as the pack a turn writes them.

"In the files" means: a string's text is there (whitespace aside), with the people of other
conversations, the spend and the credentials the bed planted cut out of it — those three must NOT
be there, and each is checked on its own below; a number is there as written; a yes/no is there
under its own key (`readable: yes`); an absence (`None`, `[]`, `{}`) carries no value to find.

NOTHING HERE LISTS A PANEL FIELD. A field a route grows tomorrow is walked tomorrow, and it turns
this red until the model carries it or `EXCLUDED` names it with a reason. That is proven below by
planting one, and by planting spend into the files.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from beeverforge.api import app as panel
from beeverforge.product import facts
from beeverforge.product import model as read_model
from tests import the_product_bed as bed

MEMBERS = ("acme-web", "acme-api")


# ── the discovery ───────────────────────────────────────────────────────────────────────────────

def project_routes() -> list[APIRoute]:
    """Every panel route that answers something about ONE project — found, never listed. A read
    under `/api/v1/` served by the same handler as its unversioned alias (#678) answers the same
    body, so it is read once, at the alias `EXCLUDED` names; one with no such alias is read too."""
    routes = [r for r in panel.app.routes
              if isinstance(r, APIRoute) and "GET" in r.methods and r.path.startswith("/api/")
              and ("{project}" in r.path
                   or any(q.name == "project" for q in r.dependant.query_params))]
    aliased = {(r.path, r.endpoint) for r in routes}
    return [r for r in routes
            if not (r.path.startswith(f"{panel.API_V1}/")
                    and ("/api" + r.path.removeprefix(panel.API_V1), r.endpoint) in aliased)]


def _unfilled(route: APIRoute) -> set[str]:
    return set(re.findall(r"{(\w+)(?::\w+)?}", route.path)) - {"project", "issue", "ref"}


def _passed_over(route: APIRoute) -> bool:
    """A route the guard does not read on purpose: one whose path the bed cannot fill, which
    EXCLUDED withholds whole."""
    return bool(_unfilled(route)) and read_model.excluded(f"{route.path}:x") \
        and read_model.excluded(f"{route.path}:a.b[].c")


def _is_stream(route: APIRoute) -> bool:
    """A route that answers a stream, which a request cannot read to its end — by its own
    declaration (`-> StreamingResponse`), not by its name."""
    return "StreamingResponse" in str(route.endpoint.__annotations__.get("return", ""))


#: How the bed fills each query parameter a project route declares, per member. A parameter the
#: bed cannot fill turns the guard red by name — a new one is a new way to ask for a fact.
def _fill(name: str, member: str) -> list[str]:
    if name == "project":
        return [member]
    if name == "card":
        return [ref for ref, *_ in bed.CARDS[member]]
    if name == "pr":
        return [bed.PR_141] if member == "acme-web" else [""]
    if name == "q":
        # THE PRODUCT'S SEARCH (#988) asked for what the member's own board holds — its first
        # card's title — so the read runs its pipeline, not the blank query's empty answer
        return [bed.CARDS[member][0][1]]
    if name == "limit":
        # as many hits as the search ever answers, so every one it could show is read
        from beeverforge.product.index.retrieval import KNOWLEDGE_MAX

        return [str(KNOWLEDGE_MAX)]
    if name == "done":
        # THE BOARD'S DONE, its window and every delivered card (T5)
        return ["", "all"]
    if name == "done_offset":
        return ["0"]
    if name in ("actor", "action", "outcome", "since", "until"):
        # THE AUDIT READ'S FILTERS (#203): each is optional, and the empty value asks for every
        # record — the bed plants no audit row, so the route answers its empty list and is walked.
        return [""]
    if name == "cursor":
        # THE CARD'S THREAD: the first page; its next page has the same shape
        return [""]
    raise LookupError(f"the bed cannot fill the query parameter {name!r}")


def _calls(route: APIRoute, member: str) -> list[tuple[str, dict]]:
    issues = [i for p, i, *_ in bed.JOBS if p == member] if "{issue}" in route.path else [""]
    refs = [r for r, *_ in bed.CARDS[member]] if "{ref}" in route.path else [""]
    names = [q.name for q in route.dependant.query_params]
    combos: list[dict] = [{}]
    for name in names:
        combos = [{**c, name: v} for c in combos for v in _fill(name, member)]
    # ONE CALL PER CARD, NOT PER CARD AND PULL REQUEST: the drawer opens one of each at a time.
    seen, out = set(), []
    for issue in issues:
        for ref in refs:
            path = (route.path.replace("{project}", member)
                    .replace("{issue}", issue).replace("{ref}", ref))
            for params in combos:
                key = (path, tuple(sorted(params.items())))
                if key not in seen:
                    seen.add(key)
                    out.append((path, params))
    return out


def panel_fields(client) -> tuple[list[tuple[str, object]], list[str]]:
    """`(fields, problems)` — every `(route:path, value)` the project routes answer about the
    product's members, and what the guard could not read."""
    found: list[tuple[str, object]] = []
    problems: list[str] = []
    for route in project_routes():
        if _is_stream(route):
            # A STREAM THE GUARD CANNOT READ MUST BE WITHHELD WHOLE, or the guard is blind to it.
            if not (read_model.excluded(f"{route.path}:x")
                    and read_model.excluded(f"{route.path}:a.b[].c")):
                problems.append(f"{route.path} is a stream this guard cannot read, and EXCLUDED "
                                f"does not withhold it whole")
            continue
        for member in MEMBERS:
            try:
                calls = _calls(route, member)
            except LookupError as exc:
                problems.append(f"{route.path}: {exc}")
                continue
            for path, params in calls:
                answer = client.get(path, params=params)
                if answer.status_code != 200 and _passed_over(route):
                    # A PATH PARAMETER THE BED CANNOT FILL — a file's id — read with the
                    # placeholder spelled out: "no such item" is the right answer, and a route
                    # EXCLUDED withholds whole has nothing to prove here
                    continue
                if answer.status_code != 200:
                    problems.append(f"GET {path} {params} → {answer.status_code}: "
                                    f"{answer.text[:160]}")
                    continue
                found += [(f"{route.path}:{leaf}", value)
                          for leaf, value in read_model.fields(answer.json())]
    return found, problems


# ── the comparison ──────────────────────────────────────────────────────────────────────────────

def _flat(text) -> str:
    return " ".join(str(text).split())


# ── the bed and the pack ────────────────────────────────────────────────────────────────────────

@pytest.fixture
def made(tmp_path, monkeypatch):
    return bed.stand_up(tmp_path, monkeypatch)


def pack(made, root: Path, *, speaker: str = bed.YURI) -> str:
    """The pack a turn in acme-web writes, read back from disk — every file, the README too."""
    model = bed.the_model(made["acme-web"], corpus=bed.corpus())
    files, gaps = facts.gather("acme-web", None, model=model, speaker=speaker)
    into = facts.write_facts(root, files=files, gaps=gaps)
    assert into is not None
    return "\n".join(p.read_text(encoding="utf-8") for p in sorted(into.rglob("*.md")))


@pytest.fixture
def seen(made, tmp_path, a_remote_that_never_answers):
    """`(fields, problems, text)`: what the panel shows, what the guard could not read, and the
    role's files."""
    fields, problems = panel_fields(TestClient(panel.app, raise_server_exceptions=False))
    root = tmp_path / "workspace"
    root.mkdir()
    return fields, problems, pack(made, root)


# ── the invariant ───────────────────────────────────────────────────────────────────────────────

# ── the guard is proven able to fail ────────────────────────────────────────────────────────────

# ── the exclusion list ──────────────────────────────────────────────────────────────────────────

def test_the_factory_s_own_sentences_about_spend_are_withheld_as_their_writers_write_them():
    """Three writers put spend into WORDS that travel as a park note, a job's `why` or a pull
    request's description. Each is built here by its own code, so a reworded writer turns this
    red instead of leaking past a scrub that no longer matches it."""
    from types import SimpleNamespace

    from beeverforge.orchestrator.machine import JobRunner
    from beeverforge.techlead.watch import HarnessReading

    ceiling = JobRunner._cost_reason(SimpleNamespace(manifest=SimpleNamespace(max_cost_usd=5.0)),
                                     7.5)
    billed = HarnessReading(events=12, spent_usd=3.25).note
    source = (Path(__file__).resolve().parents[1] / "beeverforge/orchestrator/machine.py"
              ).read_text(encoding="utf-8")
    # the line is written from one constant since #310: its prefix, then the ticket's total
    prefix = re.search(r'^_COST_LINE = "([^"]*)"', source, re.M)
    shape = re.search(r'f"\{_COST_LINE\}\{result\.total_cost_usd:(\.\d+f)\}"', source)
    assert prefix and shape, (
        "the pull request's cost line changed shape — re-pin `model._SPEND_WORDS`")
    line = f"{prefix.group(1)}{1.2345:{shape.group(1)[:-1]}f}"
    for said in (ceiling, billed, f"adds the export\n\n{line}\nsee the diff"):
        withheld = read_model.scrub_spend(said)
        assert not re.search(r"\$\s?\d", withheld), withheld
    assert "12 events read" in read_model.scrub_spend(billed), "the rest of the note is kept"


# ── the three layers ────────────────────────────────────────────────────────────────────────────

@pytest.fixture
def text(made, tmp_path):
    root = tmp_path / "pack"
    root.mkdir()
    return _flat(pack(made, root))


# ── one product ─────────────────────────────────────────────────────────────────────────────────

# ── names, credentials ──────────────────────────────────────────────────────────────────────────

def test_a_file_held_value_is_withheld_whichever_store_the_deployment_declares(tmp_path,
                                                                                 monkeypatch):
    """`token_env: file:acme-jira` works with no store declared, so what the file store holds is
    withheld then too: every store that lists what it holds is asked, not only the declared one."""
    from beeverforge.adapters.credential_store.file import DIR_VAR
    from beeverforge.adapters.credential_store.registry import STORE_VAR

    directory = tmp_path / "secrets"
    directory.mkdir()
    directory.chmod(0o700)
    (directory / "acme-jira").write_text("held-in-a-file-only-q7\n")
    (directory / "acme-jira").chmod(0o600)
    monkeypatch.setenv(DIR_VAR, str(directory))
    for declared in ("file", None):
        if declared:
            monkeypatch.setenv(STORE_VAR, declared)
        else:
            monkeypatch.delenv(STORE_VAR, raising=False)
        assert (read_model.scrub_credentials("the key is held-in-a-file-only-q7, it said")
                == f"the key is {read_model.WITHHELD_CREDENTIAL}, it said"), declared
    monkeypatch.delenv(DIR_VAR)
    assert "held-in-a-file-only-q7" in read_model.scrub_credentials(
        "the key is held-in-a-file-only-q7"), "with no directory, nothing is known to withhold"


def test_an_installed_store_that_cannot_be_built_does_not_take_the_facts_down(monkeypatch):
    from beeverforge.adapters.credential_store import registry as store
    from beeverforge.certify import pack

    def cannot_be_built():
        raise RuntimeError("vaultx: VAULT_ADDR is not set")

    monkeypatch.setitem(store.STORES, "vaultx", cannot_be_built)
    monkeypatch.delenv(store.STORE_VAR, raising=False)
    monkeypatch.setenv("BEEVERFORGE_TRACKER_TOKEN", "fictitious-env-value-822f")
    assert (read_model.scrub_credentials("the key is fictitious-env-value-822f")
            == f"the key is {read_model.WITHHELD_CREDENTIAL}")
    assert pack._held_values(set()) == set()


#: A value held only in an add-on's store, with no token's shape: only knowing it withholds it.
VAULTED = "held-in-a-vault-only-822f"


class _Vault:
    """An add-on store that answers by name and cannot say what it holds: no `names()`."""

    def __init__(self, held: dict[str, str]) -> None:
        self.held = held

    def resolve(self, name):
        return self.held.get(name)

    def describe(self, name):
        return f"the vault entry `{name}`"


def test_a_declared_store_that_cannot_list_is_asked_every_credential_the_core_reads(monkeypatch):
    """A declared store with no `names()` cannot say what it holds, so the scrub asks it for every
    credential the core reads by name (review of bd178211, X1): a tracker token held only there is
    withheld from the facts and from the pack."""
    from beeverforge.adapters.credential_store import registry as store
    from beeverforge.certify import pack

    monkeypatch.setitem(store.STORES, "vaultx",
                        lambda: _Vault({"BEEVERFORGE_TRACKER_TOKEN": VAULTED}))
    monkeypatch.setenv(store.STORE_VAR, "vaultx")
    monkeypatch.delenv("BEEVERFORGE_TRACKER_TOKEN", raising=False)
    assert (read_model.scrub_credentials(f"the key is {VAULTED}")
            == f"the key is {read_model.WITHHELD_CREDENTIAL}")
    assert VAULTED in pack._held_values(set())


def test_a_reference_the_registry_names_is_withheld_from_a_store_that_cannot_list(monkeypatch):
    """`token_env: vaultx:acme-jira` names an entry no core name asks for, in a store that cannot
    list, so only the reference reaches it (review of bd178211, X2): the pack hands the registry's
    references to `held_values`, which asks each — whether the store is declared or merely
    installed."""
    from types import SimpleNamespace

    from beeverforge.adapters.credential_store import registry as store
    from beeverforge.certify import pack

    monkeypatch.setitem(store.STORES, "vaultx", lambda: _Vault({"acme-jira": VAULTED}))
    row = SimpleNamespace(tracker=SimpleNamespace(options={"token_env": "vaultx:acme-jira"}),
                          forge=None, ci=None, channel_options={})
    for declared in ("vaultx", None):
        if declared:
            monkeypatch.setenv(store.STORE_VAR, declared)
        else:
            monkeypatch.delenv(store.STORE_VAR, raising=False)
        assert VAULTED in pack._secret_values([row], {}), declared
        assert VAULTED not in pack._held_values(set()), "reached by its reference, nothing else"


def test_a_scrub_says_nothing_with_no_directory_or_over_a_refused_file(tmp_path, monkeypatch,
                                                                         caplog):
    """`held_values` reads quietly (review of bd178211, X3 and X4), and a scrub runs for every
    facts file and every briefing line: with no credential directory the file store is not asked
    to list one, and a file the store refuses is one value fewer to withhold, never a warning."""
    import logging

    from beeverforge.adapters.credential_store.file import DIR_VAR
    from beeverforge.adapters.credential_store.registry import STORE_VAR

    monkeypatch.delenv(DIR_VAR, raising=False)
    with caplog.at_level(logging.WARNING):
        for declared in ("file", None):
            if declared:
                monkeypatch.setenv(STORE_VAR, declared)
            else:
                monkeypatch.delenv(STORE_VAR, raising=False)
            assert read_model.scrub_credentials("nothing to withhold") == "nothing to withhold"
    assert not caplog.records, [r.getMessage() for r in caplog.records]

    directory = tmp_path / "secrets"
    directory.mkdir()
    directory.chmod(0o700)
    (directory / "acme-jira").write_text("fictitious-refused-822f\n")
    (directory / "acme-jira").chmod(0o664)  # writable by its group, on a writable mount: refused
    monkeypatch.setenv(DIR_VAR, str(directory))
    with caplog.at_level(logging.WARNING):
        for declared in ("file", None):
            if declared:
                monkeypatch.setenv(STORE_VAR, declared)
            else:
                monkeypatch.delenv(STORE_VAR, raising=False)
            assert read_model.scrub_credentials("nothing to withhold") == "nothing to withhold"
    assert not caplog.records, [r.getMessage() for r in caplog.records]


class _FailingVault:
    """An add-on store that lists what it holds and fails reading each of them."""

    def names(self):
        return ["acme-forge", "acme-jira"]

    def resolve(self, name):
        raise TimeoutError("the vault did not answer")

    def describe(self, name):
        return f"the vault entry `{name}`"


def test_a_scrub_over_a_store_that_fails_says_so_at_debug_never_as_a_warning(monkeypatch, caplog):
    """A quiet read of a store whose `resolve` fails is said at DEBUG, without a traceback (review
    of bd178211): it wrote a warning with a traceback per entry per scrub. A reader that uses the
    credential is still told at WARNING, traceback and all — the failure is never silent."""
    import logging

    from beeverforge.adapters.credential_store import registry as store

    monkeypatch.setitem(store.STORES, "vaultx", _FailingVault)
    monkeypatch.delenv(store.STORE_VAR, raising=False)
    with caplog.at_level(logging.DEBUG, logger=store.log.name):
        for _ in range(3):
            assert read_model.scrub_credentials("nothing to withhold") == "nothing to withhold"
    assert not [r for r in caplog.records if r.levelno >= logging.WARNING], caplog.text
    said = [r for r in caplog.records if "vaultx" in r.getMessage()]
    assert said and not any(r.exc_info for r in said), "said at DEBUG, with no traceback"

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=store.log.name):
        assert store.resolve("vaultx:acme-jira") is None
    assert any(r.levelno == logging.WARNING and r.exc_info for r in caplog.records), caplog.text


# ── what could not be read is said ──────────────────────────────────────────────────────────────

# ── the whole board ─────────────────────────────────────────────────────────────────────────────

# ── the pack and the turn ───────────────────────────────────────────────────────────────────────
