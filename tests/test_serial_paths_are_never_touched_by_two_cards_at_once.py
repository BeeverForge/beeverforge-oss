"""A project names serial paths; two cards that touch one never run together (#1323, part 1 of #646).

The pure decision is `runtime/overlap.py`; the manifest reads `serial_paths:`; the scan
(`activities.not_beside_an_overlapping_card`) reads the board and the forge for what each card
touches and records the wait and its release as `card_transition` rows. The last rows run the
shipped scan over a real manifest, the engine's list of running jobs being the only double.
"""

from __future__ import annotations

import asyncio
import re
from types import SimpleNamespace

import pytest

from beeverforge import areas
from beeverforge.contracts.manifest import Manifest
from beeverforge.runtime import lanes, overlap
from beeverforge.runtime.temporal import activities as act

# ── the manifest ────────────────────────────────────────────────────────────────────────────────


def test_a_manifest_lists_serial_paths():
    m = Manifest.model_validate({"version": 1, "serial_paths": ["migrations/**", "app/root.py"]})

    assert m.serial_paths == ["migrations/**", "app/root.py"]
    assert m.serial_paths_refused == [] and m.serial_paths_problem == ""


def test_a_manifest_of_the_previous_release_loads_unchanged():
    m = Manifest.model_validate({"version": 1, "areas": {"api": ["api/**"]}})

    assert m.serial_paths == []
    assert m.serial_paths_refused == [] and m.serial_paths_problem == ""
    assert m.areas == {"api": ["api/**"]}


@pytest.mark.parametrize("raw,why", [("migrations/**", "not_a_list"), (["/etc/**"], "not_relative"),
                                     (["a/../b"], "not_relative"), ([""], "not_a_glob"),
                                     ([3], "not_a_glob"), (["migrations/[a"], "unclosed"),
                                     ({"a": 1}, "not_a_list")])
def test_a_serial_path_that_is_no_glob_is_refused_with_one_sentence_and_the_manifest_loads(raw,
                                                                                          why):
    m = Manifest.model_validate({"version": 1, "serial_paths": raw})

    assert m.serial_paths == []
    assert m.serial_paths_refused[0] == why
    assert m.serial_paths_problem.startswith("the serial paths are refused")
    assert "\n" not in m.serial_paths_problem


@pytest.mark.parametrize("data", [{"serial_paths_refused": ["unclosed", "'x['"]},
                                  {"serial_paths": ["a/**"], "serial_paths_refused": ["x", "y"]}])
def test_the_loaders_words_are_never_a_manifests(data):
    m = Manifest.model_validate({"version": 1, **data})

    assert m.serial_paths_refused == [] and m.serial_paths_problem == ""


# ── a bracket, as fnmatch reads it (review F6) ──────────────────────────────────────────────────

@pytest.mark.parametrize("glob", ["a]b[", "migrations/[a", "x/[!]"])
def test_a_glob_that_opens_a_bracket_it_never_closes_is_refused(glob):
    """Counted, `a]b[` has one of each and passed; fnmatch reads its `[` as the character."""
    m = Manifest.model_validate({"version": 1, "serial_paths": [glob]})

    assert m.serial_paths == []
    assert m.serial_paths_refused == ["unclosed", repr(glob)]
    assert repr(glob) in m.serial_paths_problem


@pytest.mark.parametrize("glob", ["migrations/[0-9]*.py", "a]b", "x/[]]y", "x/[!]]y"])
def test_a_glob_whose_every_bracket_is_closed_is_kept(glob):
    """A `]` with no `[` before it is the character, and `[]]` is the set of `]`, as fnmatch reads
    them: nothing in these is left open."""
    m = Manifest.model_validate({"version": 1, "serial_paths": [glob]})

    assert m.serial_paths == [glob] and m.serial_paths_refused == []


# ── what a card touches ─────────────────────────────────────────────────────────────────────────

def _card(objective: str, raw: str = ""):
    return SimpleNamespace(raw=raw, objective=objective, acceptance_criteria=[])


def test_a_card_touches_the_serial_path_its_text_names():
    card = _card("Add migrations/versions/0042_orders.py")

    assert areas.serial_touched(card, {}, ["migrations/**"]) == ["migrations/**"]


def test_a_card_that_names_nothing_serial_touches_none():
    assert areas.serial_touched(_card("Change web/page.tsx"), {}, ["migrations/**"]) == []


def test_a_card_whose_area_is_declared_as_the_serial_glob_touches_it():
    card = _card("Make orders faster", raw="---\nareas: [schema]\n---\nx")

    assert areas.serial_touched(card, {"schema": ["migrations/**"]}, ["migrations/**"]) \
        == ["migrations/**"]


def test_the_files_of_a_pull_request_are_paths_a_card_touches():
    assert areas.serial_touched(_card("x"), {}, ["migrations/**"],
                                files=["migrations/0001.sql"]) == ["migrations/**"]


# ── whichever of the two is wider (review F1) ───────────────────────────────────────────────────
# An area's glob and a serial path are two sets of paths: the card touches the serial path when
# some path is in both, whichever of the two holds the other. Matched one way only, an area
# `app/**` never touched the serial path `app/composition.py` inside it.

@pytest.mark.parametrize("area,serial,meets", [
    ("migrations/**", "migrations/**", True),                   # equal
    ("app/**", "app/composition.py", True),                     # a wider glob, a narrower path
    ("migrations/**", "migrations/versions/**", True),
    ("migrations/versions/**", "migrations", True),             # a narrower glob, a wider path
    ("migrations/versions/*.py", "migrations/**", True),
    ("**/*.py", "app/composition.py", True),
    ("web/**", "migrations/**", False),                         # disjoint
    ("app/**", "application/**", False),                        # a name's prefix is not its folder
    ("app/*.py", "app.sql", False),
])
def test_an_area_touches_a_serial_path_whichever_of_the_two_is_wider(area, serial, meets):
    card = _card("Make it faster", raw="---\nareas: [mine]\n---\nx")

    assert (areas.serial_touched(card, {"mine": [area]}, [serial]) == [serial]) is meets


def test_a_folder_the_text_names_touches_the_serial_paths_under_it():
    card = _card("Squash the files under migrations/ into one")

    assert areas.serial_touched(card, {}, ["migrations/versions/**"]) == ["migrations/versions/**"]


def test_an_area_the_map_does_not_declare_is_its_top_level_folder():
    """With no map an area is a top-level folder (`areas.area_of`), so it covers what is under it."""
    card = _card("Make it faster", raw="---\nareas: [migrations]\n---\nx")

    assert areas.serial_touched(card, {}, ["migrations/versions/**"]) == ["migrations/versions/**"]
    assert areas.serial_touched(card, {"web": ["web/**"]}, ["web/**"]) == []


def test_a_card_whose_areas_came_from_its_text_is_judged_by_the_paths_it_names():
    """The areas a scan recorded from the card's own text are a coarser copy of the paths that text
    names: the paths are what is read, so `app/views.py` is not held for `app/composition.py`."""
    raw = areas.with_record("Fix app/views.py", areas.Found(["app"], "text"))
    card = _card("Fix app/views.py", raw=raw)

    assert areas.serial_touched(card, {"app": ["app/**"]}, ["app/composition.py"]) == []
    assert areas.serial_touched(card, {"app": ["app/**"]}, ["app/views.py"]) == ["app/views.py"]


#: globs of every shape the overlap reads: literal, `*`, `**`, `?`, sets, negated sets, an unclosed
#: bracket (a literal `[` to fnmatch), a trailing slash, and a glob whose bare prefix keeps a `*`
_SHAPES = ["a", "a/b", "a/", "a/**", "a/*", "*", "**", "a*", "*/b", "a/*b", "a/**/b", "b/**", "?",
           "a/?", "a/[ab]", "a/[!a]", "[ab]/b", "[", "a/[b", "a[]]", "[!]", "[z-a]", "a/[!]]"]


def _paths(alphabet: str, longest: int) -> list[str]:
    out, layer = [""], [""]
    for _ in range(longest):
        layer = [p + c for p in layer for c in alphabet]
        out.extend(layer)
    return out


def test_two_globs_overlap_exactly_when_some_path_falls_under_both():
    """`globs_overlap` against the definition itself, `_touches`: each path it names as under two
    globs is under both, and where it names none, no path of up to four characters is."""
    from beeverforge.orchestrator.validation import _touches, a_path_under_both, globs_overlap

    paths = _paths("ab/[]!?*", 4)
    under = {shape: {p for p in paths if _touches(p, shape)} for shape in _SHAPES}
    for a in _SHAPES:
        for b in _SHAPES:
            path = a_path_under_both(a, b)
            assert globs_overlap(a, b) is (path is not None)
            if path is None:
                assert not under[a] & under[b], (a, b, sorted(under[a] & under[b], key=len)[:1])
            else:
                assert _touches(path, a) and _touches(path, b), (a, b, path)


# ── the decision, pure ──────────────────────────────────────────────────────────────────────────

def test_two_cards_on_a_serial_path_never_start_together_and_the_hold_names_the_path():
    kept, held = overlap.decide(["Y", "Z"], ["X"], {"X": ["a"], "Y": ["b"], "Z": ["c"]},
                                serials={"X": ["migrations/**"], "Y": ["migrations/**"], "Z": []})

    assert kept == ["Z"]
    assert held == {"Y": overlap.Hold(behind="X", area=overlap.SERIAL, detail="migrations/**")}


def test_a_card_of_this_scan_holds_the_next_card_on_the_same_serial_path():
    kept, held = overlap.decide(["Y", "Z"], [], {"Y": ["a"], "Z": ["b"]},
                                serials={"Y": ["m/**"], "Z": ["m/**"]})

    assert kept == ["Y"]
    assert held["Z"].behind == "Y" and held["Z"].detail == "m/**"


def test_a_running_card_whose_files_could_not_be_read_holds_the_card_that_touches_a_serial_path():
    kept, held = overlap.decide(["Y", "Z"], ["X"], {"X": ["a"], "Y": ["b"], "Z": ["c"]},
                                serials={"X": None, "Y": ["m/**"], "Z": []},
                                serial_cause={"X": ("forge", "the forge said no")})

    assert kept == ["Z"]
    assert held["Y"] == overlap.Hold(behind="X", area=overlap.SERIAL_UNREAD, cause="forge",
                                     detail="the forge said no", unread="X")


def test_a_refused_serial_list_holds_every_card_with_something_ahead_of_it():
    kept, held = overlap.decide(["Y", "Z"], [], {"Y": ["a"], "Z": ["b"]},
                                serial_refused=("not_relative", "'/etc/**'"))

    assert kept == ["Y"]
    assert held["Z"] == overlap.Hold(behind="Y", area=overlap.SERIAL_REFUSED,
                                     cause="not_relative", detail="'/etc/**'")


def test_without_serial_paths_the_decision_is_what_it_was():
    order, running = ["Y", "Z"], ["X"]
    found = {"X": ["a"], "Y": ["a"], "Z": ["b"]}

    assert overlap.decide(order, running, found) == overlap.decide(
        order, running, found, serials=None, serial_refused=None)
    assert overlap.decide(order, running, found) == (
        ["Z"], {"Y": overlap.Hold(behind="X", area="a")})


# ── what it says ────────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("language,fragment", [("en", "serial path"), ("pt-BR", "caminho serial")])
def test_the_wait_names_the_serial_path_in_both_languages(language, fragment):
    said = lanes.said_overlaps("web", "#2", "#1", overlap.SERIAL, detail="migrations/**",
                               language=language)

    assert "migrations/**" in said and "#1" in said and fragment in said


#: words of the English sentences that a Portuguese one never holds (review F3)
_ENGLISH = re.compile(r"\b(the|could|not|be|is|are|refused|must|read|relative|files|glob|entry)\b")

#: each cause in a word its sentence says it with, per language
_REFUSED_SAID = {
    "not_a_list": {"en": "not a list", "pt-BR": "não é uma lista"},
    "not_a_glob": {"en": "not a non-empty string", "pt-BR": "não é um texto"},
    "not_relative": {"en": "not relative to the repository", "pt-BR": "não é relativo ao repositório"},
    "unclosed": {"en": "never closes", "pt-BR": "nunca fecha"},
}
_UNREAD_SAID = {
    "card": {"en": "the card #1 could not be read", "pt-BR": "não foi possível ler o cartão #1"},
    "forge": {"en": "the forge did not say", "pt-BR": "o forge não disse"},
    "files": {"en": "the files of the pull request of #1", "pt-BR": "os arquivos do pull request de #1"},
}


@pytest.mark.parametrize("language", ["en", "pt-BR"])
@pytest.mark.parametrize("why", sorted(_REFUSED_SAID))
def test_a_refused_list_is_one_sentence_naming_the_cause_in_the_projects_language(why, language):
    said = lanes.said_overlaps("web", "#2", "#1", overlap.SERIAL_REFUSED, cause=why,
                               detail="'/etc/**'", language=language)

    assert _REFUSED_SAID[why][language] in said and "#1" in said
    assert ("'/etc/**'" in said) is (why != "not_a_list")
    assert language == "en" or not _ENGLISH.search(said), said


@pytest.mark.parametrize("language", ["en", "pt-BR"])
@pytest.mark.parametrize("cause", sorted(_UNREAD_SAID))
def test_an_unread_card_is_one_sentence_naming_the_cause_in_the_projects_language(cause, language):
    """The cause is said in the project's language; what the forge answered stays in the record and
    the log, never in a Portuguese sentence."""
    said = lanes.said_overlaps("web", "#2", "#1", overlap.SERIAL_UNREAD, cause=cause,
                               detail="HTTP 502 from the forge", unread="#1", language=language)

    assert _UNREAD_SAID[cause][language] in said
    assert "HTTP 502" not in said
    assert language == "en" or not _ENGLISH.search(said), said


# ── the shipped scan, over a real local board, a real manifest, a fake forge ────────────────────

LANE = "BEEVERFORGE_JOBS_PER_PROJECT"
FLOOR = "BEEVERFORGE_MAX_CONCURRENT_JOBS"
QUEUE = "TO-DO"


class _Engine:
    def __init__(self, running: list[str]) -> None:
        self.running = running

    async def list_workflows(self, query: str):
        for wid in self.running:
            yield SimpleNamespace(id=wid)


class _Forge:
    """The forge, as its contract says it: the pull request of a job's branch, the files of one.
    `files` maps a card's number to the files its pull request touches; `fail` raises."""

    def __init__(self, files: dict[str, list[str]] | None = None, fail: str = "",
                 files_fail: str = "") -> None:
        self.files, self.fail, self.asked = files or {}, fail, []
        self.files_fail = files_fail

    def pr_for_head(self, head: str, *, repo: str = ""):
        self.asked.append(head)
        if self.fail:
            raise RuntimeError(self.fail)
        number = head.rsplit("/", 1)[-1]
        return f"https://forge/pr/{number}" if number in self.files else None

    def changed_files(self, *, pr: str):
        from beeverforge.adapters.forge.base import ChangedFile

        if self.files_fail:
            raise RuntimeError(self.files_fail)
        return [ChangedFile(path=p, how="changed") for p in self.files[pr.rsplit("/", 1)[-1]]]


def _a_project(monkeypatch, tmp_path, *, manifest: str, running: dict[str, str],
               in_todo: dict[str, str], forge=None, language: str = "en", **extra):
    """`shop` on a real local board with a real manifest; `running` and `in_todo` map a title to
    the text of the card, the running cards' jobs listed by the engine, the only other double."""
    from beeverforge import namespace
    from beeverforge.adapters.board import build_board
    from beeverforge.adapters.board_setup.local import LocalBoardSetup
    from beeverforge.adapters.tracker.registry import build_tracker
    from beeverforge.contracts.project import Project, ProviderRef
    from beeverforge.registry import ProjectRegistry

    (tmp_path / namespace.DIR).mkdir(exist_ok=True)
    (tmp_path / namespace.MANIFEST).write_text("version: 1\n" + manifest)
    monkeypatch.setenv("BEEVERFORGE_BOARD_DB", str(tmp_path / "board.db"))
    monkeypatch.setenv("BEEVERFORGE_REGISTRY", str(tmp_path / "registry.yaml"))
    monkeypatch.setenv("BEEVERFORGE_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "worktree")
    monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
    monkeypatch.setenv("BEEVERFORGE_METRICS_DB", str(tmp_path / "metrics.db"))
    monkeypatch.setenv(LANE, "2")
    monkeypatch.setenv(FLOOR, "6")
    registry = ProjectRegistry()
    registry.add(Project(name="shop", repo_path=str(tmp_path), language=language,
                         tracker=ProviderRef(kind="local", repo="shop", options={}), **extra))
    project = registry.get("shop")
    LocalBoardSetup().create(project=project, owner="", title="shop", token=None)
    tracker, board = build_tracker(project), build_board(project)
    refs = {t: tracker.create_ticket(title=t, body=body).lstrip("#")
            for t, body in [*running.items(), *in_todo.items()]}
    for title in in_todo:
        assert board.set_column(issue=refs[title], issue_url="", name=QUEUE) is True
    monkeypatch.setattr(act, "engine_client",
                        lambda: _Engine([f"beeverforge-shop-{refs[t]}" for t in running]))
    monkeypatch.setattr(act, "_forge_for", lambda p: forge if forge is not None else _Forge())
    return SimpleNamespace(refs=refs, tracker=tracker, project=project)


def _scan() -> list[str]:
    from beeverforge.runtime.temporal.io import ScanInput

    return asyncio.run(act.scan_todo(ScanInput(project="shop", board_owner="", board_number="",
                                               pickup_status=QUEUE)))


def _rows(shop, card: str) -> list:
    from beeverforge.lifecycle import record

    return list(record.read(record.keyed_sink(), "shop", shop.refs[card]).rows)


# a manifest whose areas keep the two migrations apart, so only the serial path joins them
SERIAL = ("areas:\n  orders: ['migrations/orders/**']\n  users: ['migrations/users/**']\n"
          "  web: ['web/**']\nserial_paths: ['migrations/**']\n")
ORDERS = "---\nareas: [orders]\n---\nAdd migrations/orders/0042_orders.py"
USERS = "---\nareas: [users]\n---\nAdd migrations/users/0043_users.py"
WEB = "---\nareas: [web]\n---\nChange web/page.tsx"


def test_the_scan_holds_the_second_card_on_a_serial_path_and_says_the_path(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, manifest=SERIAL, running={"X": ORDERS},
                      in_todo={"Y": USERS, "Z": WEB})

    assert _scan() == [shop.refs["Z"]]
    hold = lanes.recorded_overlaps("shop")[shop.refs["Y"]]
    assert hold == overlap.Hold(behind=shop.refs["X"], area=overlap.SERIAL,
                                detail="migrations/**")
    for language, fragment in (("en", "serial path migrations/**"),
                               ("pt-BR", "caminho serial migrations/**")):
        said = lanes.said_overlaps("shop", shop.refs["Y"], hold.behind, hold.area,
                                   detail=hold.detail, language=language)
        assert fragment in said


def test_the_second_card_waits_in_pt_br_too_through_the_boards_reading(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, manifest=SERIAL, running={"X": ORDERS},
                      in_todo={"Y": USERS}, language="pt-BR")

    assert _scan() == []
    jobs = [{"project": "shop", "status": "running", "issue": shop.refs["X"]}]
    shown = lanes.reading("shop", 2, jobs, lanes.recorded("shop"),
                          overlaps=lanes.recorded_overlaps("shop"), language="pt-BR")

    assert "caminho serial migrations/**" in shown["waiting"][0]["said"]


def test_the_wait_and_its_release_are_records_naming_the_other_card_and_the_path(monkeypatch,
                                                                                tmp_path):
    shop = _a_project(monkeypatch, tmp_path, manifest=SERIAL, running={"X": ORDERS},
                      in_todo={"Y": USERS})
    assert _scan() == []
    assert _scan() == []                    # a second scan of the same wait writes nothing new

    rows = _rows(shop, "Y")
    assert [r.event for r in rows] == ["held_behind"]
    assert rows[0].facts["behind"] == shop.refs["X"]
    assert rows[0].facts["path"] == "migrations/**"
    assert rows[0].by == "the factory" and "migrations/**" in rows[0].why

    # the running card's job ends: the card it held starts, and the wait is over
    monkeypatch.setattr(act, "engine_client", lambda: _Engine([]))
    assert _scan() == [shop.refs["Y"]]
    assert _scan() == [shop.refs["Y"]]      # …and the release is written once

    rows = _rows(shop, "Y")
    assert [r.event for r in rows] == ["held_behind", "hold_lifted"]
    assert rows[1].facts["path"] == "migrations/**"
    assert rows[1].facts["behind"] == rows[0].facts["behind"]


def test_a_running_cards_pull_request_files_are_what_it_touches(monkeypatch, tmp_path):
    """X's text names nothing serial, but its pull request changes a migration: Y waits."""
    forge = _Forge()
    shop = _a_project(monkeypatch, tmp_path, manifest=SERIAL, running={"X": WEB},
                      in_todo={"Y": USERS}, forge=forge)
    forge.files[shop.refs["X"]] = ["migrations/orders/0042_orders.py"]

    assert _scan() == []
    assert lanes.recorded_overlaps("shop")[shop.refs["Y"]].area == overlap.SERIAL
    assert forge.asked == [f"beeverforge/{shop.refs['X']}"]


def test_a_waiting_cards_area_that_covers_the_serial_path_a_running_card_changes_holds_it(
        monkeypatch, tmp_path):
    """Review F1, the reviewer's case: B runs in `web` and its pull request changes the serial path
    `app/composition.py`; A waits in `app`, whose `app/**` covers that path, and names no file. The
    areas are apart, so only the serial path holds A — and it must."""
    forge = _Forge()
    shop = _a_project(monkeypatch, tmp_path, forge=forge,
                      manifest="areas:\n  app: ['app/**']\n  web: ['web/**']\n"
                               "serial_paths: ['app/composition.py']\n",
                      running={"B": "---\nareas: [web]\n---\nRework the order page"},
                      in_todo={"A": "---\nareas: [app]\n---\nMake checkout faster"})
    forge.files[shop.refs["B"]] = ["app/composition.py", "web/order.tsx"]

    assert _scan() == []
    assert lanes.recorded_overlaps("shop")[shop.refs["A"]] == overlap.Hold(
        behind=shop.refs["B"], area=overlap.SERIAL, detail="app/composition.py")


def test_a_manifest_without_serial_paths_holds_exactly_as_the_areas_do(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, manifest=SERIAL.replace(
        "serial_paths: ['migrations/**']\n", ""), running={"X": ORDERS},
        in_todo={"Y": USERS, "Z": WEB}, forge=_Forge(fail="never asked"))

    assert _scan() == [shop.refs["Y"]]      # the lane's one free place, in board order
    assert lanes.recorded_overlaps("shop") == {}
    assert _rows(shop, "Y") == []


# ── a read that fails never starts the second card ──────────────────────────────────────────────

def test_a_forge_that_fails_holds_the_card_that_touches_a_serial_path_with_the_cause(monkeypatch,
                                                                                    tmp_path):
    shop = _a_project(monkeypatch, tmp_path, manifest=SERIAL, running={"X": ORDERS},
                      in_todo={"Y": USERS, "Z": WEB},
                      forge=_Forge(fail="forge is down"))

    assert _scan() == [shop.refs["Z"]]       # only the card that cannot meet a serial path starts
    hold = lanes.recorded_overlaps("shop")[shop.refs["Y"]]
    assert hold.area == overlap.SERIAL_UNREAD and hold.cause == "forge"
    assert hold.unread == shop.refs["X"]
    rows = _rows(shop, "Y")
    assert [r.event for r in rows] == ["held_behind"]
    assert "forge is down" in rows[0].facts["detail"]       # what the forge said, for whoever looks


def test_a_pull_request_whose_files_cannot_be_read_holds_with_that_cause(monkeypatch, tmp_path):
    forge = _Forge(files_fail="the list of files timed out")
    shop = _a_project(monkeypatch, tmp_path, manifest=SERIAL, running={"X": WEB},
                      in_todo={"Y": USERS}, forge=forge)
    forge.files[shop.refs["X"]] = ["web/page.tsx"]

    assert _scan() == []
    hold = lanes.recorded_overlaps("shop")[shop.refs["Y"]]
    assert (hold.area, hold.unread, hold.cause) == (overlap.SERIAL_UNREAD, shop.refs["X"], "files")


def test_a_forge_that_answers_differently_scan_after_scan_is_one_wait(monkeypatch, tmp_path):
    """What a failing read answered is kept, not compared: a timeout, then a 502, is one wait."""
    forge = _Forge(fail="the forge timed out")
    shop = _a_project(monkeypatch, tmp_path, manifest=SERIAL, running={"X": ORDERS},
                      in_todo={"Y": USERS}, forge=forge)

    assert _scan() == []
    forge.fail = "HTTP 502"
    assert _scan() == []

    assert [r.event for r in _rows(shop, "Y")] == ["held_behind"]


def test_a_card_the_board_cannot_read_holds_the_card_that_touches_a_serial_path(monkeypatch,
                                                                              tmp_path):
    shop = _a_project(monkeypatch, tmp_path, manifest=SERIAL, running={"X": ORDERS},
                      in_todo={"Y": USERS})
    real = shop.tracker.get_ticket

    def flaky(ref):
        if str(ref).lstrip("#") == shop.refs["X"]:
            raise RuntimeError("the board is down")
        return real(ref)

    monkeypatch.setattr(act, "_tracker_for", lambda p: SimpleNamespace(
        get_ticket=flaky, **{n: getattr(shop.tracker, n) for n in dir(shop.tracker)
                             if not n.startswith("_") and n != "get_ticket"}))

    assert _scan() == []
    # THE SERIAL BRANCH, not the areas' (review F5): #1163's `unread` would hold Y too, so only the
    # serial kind, the card and the cause prove that the serial reading is what held it
    hold = lanes.recorded_overlaps("shop")[shop.refs["Y"]]
    assert (hold.area, hold.unread, hold.cause) == (overlap.SERIAL_UNREAD, shop.refs["X"], "card")
    assert [r.event for r in _rows(shop, "Y")] == ["held_behind"]


def test_a_manifest_with_an_invalid_glob_starts_no_card_beside_another(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, manifest="serial_paths: ['/etc/**']\n",
                      running={"X": ORDERS}, in_todo={"Y": WEB})

    assert _scan() == []
    hold = lanes.recorded_overlaps("shop")[shop.refs["Y"]]
    assert (hold.area, hold.cause, hold.detail) == (overlap.SERIAL_REFUSED, "not_relative",
                                                    "'/etc/**'")
    assert [r.event for r in _rows(shop, "Y")] == ["held_behind"]


@pytest.mark.parametrize("manifest,running", [
    ("serial_paths: ['/etc/**']\n", {"X": ORDERS}),
    (SERIAL, {"X": ORDERS}),
])
def test_the_board_says_a_serial_wait_in_portuguese_with_no_english_in_it(monkeypatch, tmp_path,
                                                                          manifest, running):
    """Review F3: the refused list and the unread card were said in pt-BR around an English
    sentence ("the serial paths are refused: …", "the card could not be read")."""
    shop = _a_project(monkeypatch, tmp_path, manifest=manifest, running=running,
                      in_todo={"Y": USERS}, language="pt-BR", forge=_Forge(fail="HTTP 502"))

    assert _scan() == []
    jobs = [{"project": "shop", "status": "running", "issue": shop.refs["X"]}]
    said = lanes.reading("shop", 2, jobs, lanes.recorded("shop"),
                         overlaps=lanes.recorded_overlaps("shop"),
                         language="pt-BR")["waiting"][0]["said"]

    assert "esperando atrás de" in said and not _ENGLISH.search(said), said
    assert "'/etc/**'" in said or "o forge não disse" in said, said


def test_with_the_hold_off_serial_paths_are_not_read(monkeypatch, tmp_path):
    shop = _a_project(monkeypatch, tmp_path, manifest=SERIAL, running={"X": ORDERS},
                      in_todo={"Y": USERS}, hold_overlap=False)

    assert _scan() == [shop.refs["Y"]]
    assert lanes.recorded_overlaps("shop") == {}


# ── what the hold costs a scan (review F4) ──────────────────────────────────────────────────────

def _manifest_reads_of_one_scan(monkeypatch, where, **hold) -> int:
    import beeverforge.loader as loader

    real, reads = loader.load_manifest, []
    monkeypatch.setattr(loader, "load_manifest",
                        lambda *a, **k: reads.append(1) or real(*a, **k))
    where.mkdir()
    _a_project(monkeypatch, where, manifest=SERIAL, running={"X": ORDERS},
               in_todo={"Y": USERS, "Z": WEB}, **hold)
    _scan()
    monkeypatch.setattr(loader, "load_manifest", real)
    return len(reads)


def test_the_serial_paths_cost_the_scan_no_read_of_the_manifest_of_their_own(monkeypatch,
                                                                             tmp_path):
    """The scan reads the manifest for its areas whether the hold is on or off; the serial paths
    are in that same read. They were a second `load_manifest`, its own 60 s budget, on every scan
    of a project with a lane above one — serial paths or none."""
    off = _manifest_reads_of_one_scan(monkeypatch, tmp_path / "off", hold_overlap=False)
    on = _manifest_reads_of_one_scan(monkeypatch, tmp_path / "on")

    assert lanes.recorded_overlaps("shop")       # the hold was on, and held
    assert on == off, (on, off)


def test_a_card_that_never_waited_costs_no_read_of_its_record_scan_after_scan(monkeypatch,
                                                                              tmp_path):
    """The serial waits read every admitted card's record on every scan, to find a wait to end.
    Only a card the last scan left held on a serial path can have one, so only such a card is
    read — and every card is, once, when there is no last scan to go by."""
    from beeverforge.lifecycle import serial_hold

    shop = _a_project(monkeypatch, tmp_path, manifest=SERIAL, running={"X": ORDERS},
                      in_todo={"Y": USERS, "Z": WEB})
    real, read = serial_hold._latest, []
    monkeypatch.setattr(serial_hold, "_latest",
                        lambda project, card, tracker: read.append(card) or real(project, card,
                                                                                tracker))

    assert _scan() == [shop.refs["Z"]]
    assert shop.refs["Z"] in read               # the first scan has no last one to go by
    read.clear()
    assert _scan() == [shop.refs["Z"]]
    assert _scan() == [shop.refs["Z"]]
    assert shop.refs["Z"] not in read, read
    assert [r.event for r in _rows(shop, "Y")] == ["held_behind"]


# ── real conditions: a real two-lane project, the real poller and queue loop ────────────────────

def test_a_real_two_lane_project_runs_the_card_on_a_serial_path_after_the_first_merges():
    """`local_flow.run_queue`: a real manifest whose areas keep two migrations apart and whose
    `serial_paths` joins them, a lane of two, the poller's own `scan_todo` and `start_jobs`. The
    two cards are never running together; the second waits — its record names the first and the
    path — and starts at the tick after the first merged."""
    from beeverforge.testing.local_flow import run_queue

    run = run_queue(
        cards=[("first", "Add migrations/orders/0042_orders.py"),
               ("second", "Add migrations/users/0043_users.py")],
        manifest_extra=("areas:\n  orders: ['migrations/orders/**']\n"
                        "  users: ['migrations/users/**']\nserial_paths: ['migrations/**']\n"),
        scans=4, record=True)
    first, second = run.refs

    assert run.started[0] == [first]                  # a lane of two, and only one card starts
    assert run.holds[0][second].area == overlap.SERIAL
    assert run.holds[0][second].detail == "migrations/**"
    assert run.holds[0][second].behind == first
    assert second not in run.started[0] and second not in run.started[1]
    assert [e for e, _ in run.waits[0][second]] == ["held_behind"]
    held = run.waits[0][second][0][1]
    assert held["behind"] == first and held["path"] == "migrations/**"
    # the first merged after the second tick; the card it held starts, and the wait is over
    assert any(second in started for started in run.started[2:])
    assert [e for e, _ in run.waits[-1][second]] == ["held_behind", "hold_lifted"]
    assert run.waits[-1][second][1][1]["path"] == "migrations/**"


def test_the_same_real_project_without_serial_paths_starts_both_cards_together():
    from beeverforge.testing.local_flow import run_queue

    run = run_queue(
        cards=[("first", "Add migrations/orders/0042_orders.py"),
               ("second", "Add migrations/users/0043_users.py")],
        manifest_extra="areas:\n  orders: ['migrations/orders/**']\n  users: ['migrations/users/**']\n",
        scans=2, record=True)

    assert sorted(run.started[0]) == sorted(run.refs)
    assert run.holds[0] == {}
