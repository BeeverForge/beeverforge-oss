"""A card whose only trouble is the main line waits for it, costs nothing, and goes on by itself.

THE CASES SEEN, with accidents planted on purpose: a test that fails for everybody, a test written
around a date gone by, and a package with a published advisory. While the main line was red each
card was blamed and paid for; once it was mended a card that was taken up again went on from its
old branch, where the line was red still, and was paid for four times more; and the one that was
read rightly was paid for once on the build the forge had run before the line was mended.

Here the real `JobRunner` works on a real repository with a real origin. The job around it, which
watches for the line, is `test_a_job_waits_for_a_red_main_line.py`.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest
import test_a_failure_already_red_on_base_does_not_park_a_card as walks
import test_walking_skeleton as spine

from beeverforge.adapters.sandbox.worktree import WorktreeSandbox
from beeverforge.contracts import JobState, Manifest
from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.contracts.run import FAILS_ALONE, GOES_ON, IN_CONFLICT
from beeverforge.orchestrator import base_red, base_red_hold

RED, GREEN = walks._RED, walks._GREEN
GATE = f"APP_TEST_DATABASE_URL=postgresql:///app_test make PY={sys.executable} test"
MAKEFILE = "test:\n\t@$(PY) -m pytest -q -p no:cacheprovider tests\n"
PR = "https://forge/pr/1"

repo = walks.repo


@pytest.fixture(autouse=True)
def _proofs(tmp_path, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path / "proofs"))


def _origin(repo: Path) -> Path:
    return repo.parent / "origin.git"


def _on_main(repo: Path, files: dict[str, str | None], said="on main") -> str:
    """Somebody lands `files` on the main line of the forge; None takes one away."""
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).unlink() if text is None else (repo / name).write_text(text)
    walks._git(["add", "-A"], repo)
    walks._git(["commit", "-m", said], repo)
    walks._git(["push", "origin", "main"], repo)
    return walks._git(["rev-parse", "HEAD"], repo).strip()


def _test(name: str, body: str = RED) -> dict[str, str]:
    return {f"tests/test_{name}.py": body.format(n=name)}


class _Forge(spine.FakeForge):
    def __init__(self, origin: Path | None):
        super().__init__(arm_only=True)
        self.origin = origin

    def push_remote(self) -> str | None:
        return str(self.origin) if self.origin else None


class _Told:
    def __init__(self):
        self.said: list[tuple[str, str]] = []

    def notify(self, *, message: str, level: str = "info") -> None:
        self.said.append((level, message))


class _Agent(walks._Agent):
    """The builder of `walks`, which also says how often it was sent in, and may mend."""

    def __init__(self, card_tests=None, *, files=None, handle=None):
        super().__init__(card_tests, handle)
        self.files, self.built = files or {}, 0

    def execute(self, *, sandbox, workspace, context):
        self.built += 1
        for name, text in self.files.items():
            (workspace.path / name).write_text(text)
        return super().execute(sandbox=sandbox, workspace=workspace, context=context)

    def repair(self, *, workspace, **kw):
        self.stood = walks._git(["rev-parse", "HEAD"], workspace.path).strip()
        return super().repair(workspace=workspace, **kw)


class _Card:
    """One card of a project, through as many calls of its job as a test makes."""

    def __init__(self, repo, tmp_path, n, agent=None, *, told=None, language="", watched=True,
                 gates=None, policy="auto"):
        self.n, self.agent, self.told = n, agent or _Agent(), told or _Told()
        self.forge, self.repo, self.tmp = _Forge(_origin(repo)), repo, tmp_path
        self.tracker = spine.FakeTracker(walks._ticket(n), assignees=["someone"])
        self.watched, self.box = watched, WorktreeSandbox(root=tmp_path / "wt")
        self.project = Project(name="app", repo_path=str(repo), language=language,
                               tracker=ProviderRef(kind="github", repo="testbed/app"))
        self.manifest = Manifest(validate=gates or {"test": GATE}, repair_max_attempts=2,
                                 merge_policy=policy, review_mode="advisory")

    def takes_the_commit_that_was_read(self):
        """The forge names the commit it merges and requires a build on the base."""
        self.forge.complete_named = lambda **kw: None
        self.forge.merge_gates = lambda base: [{"name": "build", "blocking": True, "kind": "code"}]

    def runner(self):
        made = spine._runner(self.repo, self.tracker, self.manifest, self.tmp, agent=self.agent,
                             forge=self.forge, sandbox=self.box, reviewer=spine.FakeReviewer())
        made.project, made.notifier, made.a_watch_follows = self.project, self.told, self.watched
        return made

    def run(self, **more):
        self.result = self.runner().run(f"#{self.n}", **more)
        return self.result

    def on_todays_main(self, **more):
        decided = {**self.result.what_the_policy_reads(), **more,
                   "waits_for_main": self.result.waits_for_main.model_dump()}
        return self.runner().after_main(f"#{self.n}", PR, decided)

    def head(self) -> str:
        return walks._git(["rev-parse", f"beeverforge/{self.n}"], _origin(self.repo)).strip()

    def spent(self) -> tuple[int, int]:
        return self.agent.built, len(self.agent.briefs)


# ── while the main line is red ──────────────────────────────────────────────────────────────────

@pytest.mark.parametrize(("language", "words"), [
    ("", ["nobody has to do anything on it", "is red since ", "`tests/test_a.py::test_a`",
          "goes on by itself"]),
    ("pt-BR", ["ninguém precisa fazer nada nele", "está com erro desde ",
               "`tests/test_a.py::test_a`", "segue sozinho"])])
def test_the_card_says_that_the_line_is_red_since_when_and_that_nobody_is_needed(
        repo, tmp_path, language, words):
    commit = _on_main(repo, {"Makefile": MAKEFILE} | _test("a"))
    card = _Card(repo, tmp_path, "3201" if language else "3200", language=language)

    result = card.run()

    assert result.state is JobState.PR_OPEN and card.spent() == (1, 0)
    waits = result.waits_for_main
    assert (waits.tests, waits.commit, waits.base, waits.then) == (
        ["tests/test_a.py::test_a"], commit, "main", "")
    said = [c for c in card.tracker.comments if "main" in c or "principal" in c]
    assert len(said) == 1 and all(w in said[0] for w in words) and PR in said[0]
    assert "UTC" in said[0], "since when, as a person reads a moment"
    assert card.forge.requested == [] and not result.auto_merge and result.held_by is None
    assert [h.needs_person for h in result.handed_back if h.state is JobState.PR_OPEN] == [False]


def test_it_is_told_once_for_the_project_whatever_cards_meet_it(repo, tmp_path):
    _on_main(repo, {"Makefile": MAKEFILE} | _test("a"))
    told = _Told()

    for n in ("3202", "3203"):
        assert _Card(repo, tmp_path, n, told=told).run().waits_for_main

    about = [(level, said) for level, said in told.said if "main line" in said]
    assert len(about) == 1 and about[0][0] == "warning"
    assert "app" in about[0][1] and "`tests/test_a.py::test_a`" in about[0][1]

    _on_main(repo, _test("b"))
    assert _Card(repo, tmp_path, "3206", told=told).run().waits_for_main
    about = [said for _, said in told.said if "main line" in said]
    assert len(about) == 2 and "test_b" in about[1] and "test_a" not in about[1], (
        "another failure is another thing to mend")
    assert not [said for _, said in told.said if "ready for review" in said]


def test_a_run_that_no_job_watches_leaves_the_merge_to_a_person_as_it_did(repo, tmp_path):
    """Nobody would take it on, so nobody is told that it goes on by itself."""
    _on_main(repo, {"Makefile": MAKEFILE} | _test("a"))
    card = _Card(repo, tmp_path, "3204", watched=False)

    result = card.run()

    assert result.waits_for_main is None and result.base_red == ["tests/test_a.py::test_a"]
    assert result.held_by.kind == "checks" and "by itself" in card.tracker.comments[-1]


def test_a_line_that_turns_red_while_the_card_is_built_is_not_the_cards(repo, tmp_path):
    """The change is green on the base it was cut from, and red once today's is under it."""
    _on_main(repo, {"Makefile": MAKEFILE} | _test("ok", GREEN))

    class _Meanwhile(_Agent):
        def execute(self, **kw):
            self.commit = _on_main(repo, _test("a"))
            return super().execute(**kw)

    card = _Card(repo, tmp_path, "3205", _Meanwhile())
    result = card.run()

    assert card.spent() == (1, 0) and card.forge.merge_calls == 0
    assert result.waits_for_main.commit == card.agent.commit
    assert result.waits_for_main.tests == ["tests/test_a.py::test_a"]


# ── a main line that installs something else ────────────────────────────────────────────────────

def _a_library(repo, tmp_path) -> tuple[Path, dict[str, str], str]:
    """`(where it is installed, the main line that asks for version 2 of it, the setup)`. A version
    is withdrawn by a file of its name."""
    site = tmp_path / "site"
    site.mkdir()
    test = ("from pathlib import Path\n\n\ndef test_lib():\n    assert "
            f"Path('{site}/installed').read_text() == 'lib=={{v}}\\n'\n")
    _on_main(repo, {"Makefile": MAKEFILE, "requirements.txt": "lib==1\n",
                    "tests/test_lib.py": test.format(v=1)})
    return site, {"requirements.txt": "lib==2\n", "tests/test_lib.py": test.format(v=2) + "\n# of another size, or Python takes it for the other\n"}, (
        f"! test -f {site}/$(cat requirements.txt) && cp requirements.txt {site}/installed")


class _Meanwhile(_Agent):
    """While it builds, somebody lands `moved` on the main line."""

    def __init__(self, repo, moved, **more):
        super().__init__(**more)
        self.repo, self.moved = repo, moved

    def execute(self, **kw):
        _on_main(self.repo, self.moved)
        return super().execute(**kw)

    def repair(self, **kw):
        self.installed = self.site.joinpath("installed").read_text()
        return super().repair(**kw)


def test_a_line_that_moved_a_library_is_not_red_for_it(repo, tmp_path):
    """The library of before is installed here, and the line's own tests fail with it."""
    site, moved, setup = _a_library(repo, tmp_path)
    card = _Card(repo, tmp_path, "3240", _Meanwhile(repo, moved))
    card.manifest = card.manifest.model_copy(update={"setup": [setup]})

    result = card.run()

    assert result.waits_for_main is None and card.forge.merge_calls == 1 and card.spent() == (1, 0)
    assert (site / "installed").read_text() == "lib==2\n"


def test_a_line_that_cannot_be_installed_is_nobody_knows(repo, tmp_path):
    site, moved, setup = _a_library(repo, tmp_path)
    (site / "lib==2").write_text("withdrawn")
    card = _Card(repo, tmp_path, "3241", _Meanwhile(repo, moved))
    card.agent.site = site
    card.manifest = card.manifest.model_copy(update={"setup": [setup]})

    result = card.run()

    assert result.state is JobState.ON_HOLD and result.waits_for_main is None
    assert "Nobody knows whether `main` fails this too" in result.note


def test_a_red_build_read_on_a_line_that_moved_a_library_leaves_the_pass_its_own(repo, tmp_path):
    site, moved, setup = _a_library(repo, tmp_path)
    card = _Card(repo, tmp_path, "3242", _Meanwhile(repo, {"other.txt": "x"}))
    card.agent.site = site
    card.manifest = card.manifest.model_copy(update={"setup": [setup]})
    assert card.run().all_passed
    _on_main(repo, moved)

    back = card.runner().repair_ci("#3242", _log("tests/test_slow.py::test_x"), pr_url=PR)

    assert back.waits_for_main is None and card.spent() == (1, 1), "its tests pass on that line"
    assert card.agent.installed == "lib==1\n", "the builder was sent in with the line's library"


# ── once it is green ────────────────────────────────────────────────────────────────────────────

def test_once_the_line_is_green_the_card_goes_on_with_no_pass_and_nothing_pushed(repo, tmp_path):
    _on_main(repo, {"Makefile": MAKEFILE} | _test("a"))
    card = _Card(repo, tmp_path, "3210")
    card.run()
    head, said = card.head(), len(card.tracker.comments)
    assert base_red_hold.load("app") is not None
    # what the mending wrote is nobody's to answer for but its own: a silenced rule holds a merge
    mended = _on_main(repo, _test("a", "def test_{n}():\n    assert True  # noqa: B011\n"))

    back = card.on_todays_main()

    assert back.waits_for_main.then == GOES_ON and back.waits_for_main.commit == mended
    assert back.auto_merge and back.held_by is None and back.all_passed and back.base_red == []
    assert card.spent() == (1, 0) and back.agent_runs == [], "a pass was paid for the old red"
    assert card.head() == head and back.code_changed is False, "what was read is what is there"
    assert card.forge.merge_calls == 0, "its checks run again first"
    assert len(card.tracker.comments) == said + 1 and "green again" in card.tracker.comments[-1]
    assert base_red_hold.load("app") is None
    assert [s for _, s in card.told.said if "green again" in s and "app" in s]


#: The advisories of that run. Its journal kept their names alone; the table is the tool's shape.
ADVISORIES = ["PYSEC-2021-66", "PYSEC-2026-1471", "PYSEC-2026-1473", "PYSEC-2026-1474",
              "PYSEC-2026-1475"]


def test_a_package_with_an_advisory_holds_the_card_until_it_is_taken_out(
        repo, tmp_path, monkeypatch):
    """As it was played: the package and the audit of it are put on the main line, and both are
    taken out again. The audit the card met is then no gate of the project any more."""
    tools = tmp_path / "tools"
    tools.mkdir()
    said = Path(__file__).parent / "fixtures" / "a_red_main_line" / "an_advisory.txt"
    (tools / "pip-audit").write_text(
        f'#!/bin/sh\ngrep -q jinja2 "$2" || exit 0\ncat {said}\nexit 1\n')
    (tools / "pip-audit").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tools}:{os.environ['PATH']}")
    audit = "pip-audit -r requirements-planted.txt --no-deps --disable-pip"
    _on_main(repo, {"requirements-planted.txt": "jinja2==2.11.2\n", "Makefile": MAKEFILE}
             | _test("ok", GREEN))
    card = _Card(repo, tmp_path, "3224", gates={"audit": audit, "test": GATE})

    assert card.run().waits_for_main.tests == ADVISORIES and card.spent() == (1, 0)
    _on_main(repo, {"requirements-planted.txt": None})
    card.manifest = card.manifest.model_copy(update={"validation": {"test": GATE}})
    back = card.on_todays_main()

    assert back.waits_for_main.then == GOES_ON and back.auto_merge and card.spent() == (1, 0)
    assert base_red_hold.load("app") is None


def test_where_the_repository_is_the_forge_its_own_branch_does_not_move(repo, tmp_path):
    _on_main(repo, {"Makefile": MAKEFILE} | _test("a"))
    card = _Card(repo, tmp_path, "3218")
    card.forge = _Forge(None)
    card.run()
    head = walks._git(["rev-parse", "beeverforge/3218"], repo)
    _on_main(repo, _test("a", GREEN))

    assert card.on_todays_main().waits_for_main.then == GOES_ON
    assert walks._git(["rev-parse", "beeverforge/3218"], repo) == head


@pytest.mark.parametrize(("policy", "already", "lands"), [
    ("human", {"auto_merge": True}, True),
    ("auto", {"pushed_after_review": "a-repair"}, False)])
def test_who_merges_it_is_said_as_the_job_will_do_it(repo, tmp_path, policy, already, lands):
    """Somebody ordered the merge while it waited; or a pass wrote to it, and no policy merges it."""
    _on_main(repo, {"Makefile": MAKEFILE} | _test("a"))
    card = _Card(repo, tmp_path, "3221" if lands else "3222", policy=policy)
    card.run()
    _on_main(repo, _test("a", GREEN))

    back = card.on_todays_main(**already)

    assert [h.needs_person for h in back.handed_back] == [not lands]
    assert ("a person's" in card.tracker.comments[-1]) is not lands


def test_a_merge_that_is_a_persons_is_theirs_then_and_not_before(repo, tmp_path):
    _on_main(repo, {"Makefile": MAKEFILE} | _test("a"))
    card = _Card(repo, tmp_path, "3211", policy="human")
    card.run()
    _on_main(repo, _test("a", GREEN))

    back = card.on_todays_main()

    assert back.waits_for_main.then == GOES_ON and not back.auto_merge
    assert back.held_by.kind == "policy" and "a person's" in card.tracker.comments[-1]
    assert [h.needs_person for h in back.handed_back] == [True]


def test_a_line_that_is_red_still_is_waited_for_and_seen_where_it_is_now(repo, tmp_path):
    _on_main(repo, {"Makefile": MAKEFILE} | _test("a") | _test("b"))
    card = _Card(repo, tmp_path, "3212")
    card.run()
    said = len(card.tracker.comments)
    half = _on_main(repo, _test("a", GREEN))

    back = card.on_todays_main()

    assert (back.waits_for_main.then, back.waits_for_main.commit) == ("", half)
    assert back.waits_for_main.tests == ["tests/test_b.py::test_b"]
    assert back.waits_for_main.since == card.result.waits_for_main.since
    assert len(card.tracker.comments) == said, "it was said"
    hold = base_red_hold.load("app")
    assert [(r.test, r.base) for r in hold.reds] == [("tests/test_b.py::test_b", half)]


def test_what_the_red_line_hid_of_the_cards_own_is_the_cards(repo, tmp_path):
    """`make` stops at the first half that fails, and the card broke the second."""
    halves = ("test: first second\nfirst:\n\t@$(PY) -m pytest -q -p no:cacheprovider tests\n"
              "second:\n\t@$(PY) -m pytest -q -p no:cacheprovider more\n")
    _on_main(repo, {"Makefile": halves, "more/test_more.py": GREEN.format(n="more")} | _test("a"))
    card = _Card(repo, tmp_path, "3213", _Agent(files={"more/test_more.py": RED.format(n="more")}))
    assert card.run().waits_for_main
    _on_main(repo, _test("a", GREEN))

    back = card.on_todays_main()

    assert back.waits_for_main.then == FAILS_ALONE and not back.auto_merge
    assert "`more/test_more.py::test_more`" in card.tracker.comments[-1]
    assert back.waits_for_main.tests == ["more/test_more.py::test_more"]
    assert base_red_hold.load("app") is None, "the line is green, whatever this card is"


def test_a_card_that_mends_the_line_itself_does_not_lift_the_hold(repo, tmp_path):
    _on_main(repo, {"Makefile": MAKEFILE} | _test("a") | _test("b"))
    card = _Card(repo, tmp_path, "3214", _Agent({"b": GREEN}))
    assert card.run().waits_for_main.tests == ["tests/test_a.py::test_a"]
    other = _Card(repo, tmp_path, "3215")
    other.run()
    _on_main(repo, _test("a", GREEN))

    assert card.on_todays_main().waits_for_main.then == GOES_ON
    assert base_red_hold.load("app").tests == ("tests/test_b.py::test_b",)


def test_a_check_the_project_took_out_is_red_no_more_and_one_not_run_here_still_is(repo, tmp_path):
    """An audit is taken out of the project with the package it found; the checks of a component
    the card did not touch say nothing either way."""
    from beeverforge.contracts import Component

    _on_main(repo, {"Makefile": MAKEFILE} | _test("ok", GREEN))
    card = _Card(repo, tmp_path, "3219", gates={"test": GATE, "audit": "echo an advisory; exit 1"})
    assert card.run().waits_for_main.tests == ["check:audit"]
    card.manifest = card.manifest.model_copy(update={
        "validation": {"test": GATE}, "components": {"web": Component(
            path="web/**", stack="python", validate={"lint": "make lint"})}})
    base_red_hold.raise_hold("app", base="c1", seen=[
        (base_red.gate_key("lint", "make lint"), "check:lint")], card="#1")

    assert card.on_todays_main().waits_for_main.then == GOES_ON
    assert base_red_hold.load("app").tests == ("check:lint",)


def test_what_went_in_meanwhile_on_the_same_lines_is_a_conflict(repo, tmp_path):
    _on_main(repo, {"Makefile": MAKEFILE} | _test("a"))
    card = _Card(repo, tmp_path, "3216")
    card.run()
    _on_main(repo, _test("a", GREEN) | {"feature.py": "x = 2\n"})

    assert card.on_todays_main().waits_for_main.then == IN_CONFLICT


def test_a_line_that_cannot_be_prepared_is_waited_for(repo, tmp_path):
    _on_main(repo, {"Makefile": MAKEFILE + "ready:\n\t@true\n"} | _test("a"))
    card = _Card(repo, tmp_path, "3217")
    card.manifest = card.manifest.model_copy(update={"setup": ["make ready"]})
    card.run()
    broken = _on_main(repo, {"Makefile": MAKEFILE + "ready:\n\t@false\n"})

    back = card.on_todays_main()

    assert (back.waits_for_main.then, back.waits_for_main.commit) == ("", broken)


# ── a card that is taken up again ───────────────────────────────────────────────────────────────

def test_a_card_taken_up_again_starts_on_todays_line(repo, tmp_path):
    """It stopped for another reason while the line was red, and the line was mended since."""
    _on_main(repo, {"Makefile": MAKEFILE} | _test("a"))
    card = _Card(repo, tmp_path, "3220", _Agent({"c": RED}))
    stopped = card.run()
    assert stopped.state is JobState.ON_HOLD and card.spent() == (1, 2)
    assert "`main` is red itself" in stopped.note and "test_a" in stopped.note
    _on_main(repo, _test("a", GREEN))
    card.agent = _Agent({"c": GREEN})

    result = card.run(resume_handle=stopped.resume_handle)

    assert card.spent() == (1, 0) and result.all_passed and result.auto_merge
    assert result.base_red == [] and result.waits_for_main is None


def test_one_whose_lines_the_base_changed_goes_on_from_its_branch(repo, tmp_path):
    _on_main(repo, {"Makefile": MAKEFILE} | _test("ok", GREEN))
    card = _Card(repo, tmp_path, "3223", _Agent({"c": RED}))
    stopped = card.run()
    _on_main(repo, {"feature.py": "x = 2\n"})
    card.agent = _Agent({"c": RED})

    again = card.run(resume_handle=stopped.resume_handle)

    assert card.agent.built == 1 and again.state is JobState.ON_HOLD


# ── the forge's build is red, and the box was green ─────────────────────────────────────────────

def _opened(repo, tmp_path, n, **more):
    _on_main(repo, {"Makefile": MAKEFILE, "app.py": "x = 1\n"} | _test("ok", GREEN))
    card = _Card(repo, tmp_path, n, **more)
    assert card.run().all_passed
    return card


def _log(*tests: str) -> str:
    return "".join(f"FAILED {t} - assert\n" for t in tests) + f"{len(tests)} failed in 1s\n"


def test_a_build_red_for_the_line_alone_makes_the_card_wait_and_pays_nobody(repo, tmp_path):
    card = _opened(repo, tmp_path, "3230")
    red, head = _on_main(repo, _test("a")), card.head()

    back = card.runner().repair_ci("#3230", _log("tests/test_a.py::test_a"), pr_url=PR)

    assert back.state is JobState.PR_OPEN and back.code_changed is False
    assert back.waits_for_main.commit == red and card.spent() == (1, 0) and card.head() == head
    assert "nobody has to do anything on it" in card.tracker.comments[-1]


def test_a_build_red_for_both_is_repaired_for_the_cards_alone(repo, tmp_path):
    card = _opened(repo, tmp_path, "3231", agent=_Agent(files={"app.py": "x = 3\n"}))
    _on_main(repo, _test("a") | {"tests/test_app.py": "def test_app():\n    assert 'x = 3' not in "
                                                     "open('app.py').read()\n"})
    head = card.head()

    card.runner().repair_ci(
        "#3231", _log("tests/test_a.py::test_a", "tests/test_app.py::test_app"), pr_url=PR)

    assert card.spent() == (1, 1)
    order, _, left = card.agent.briefs[0].partition("not this change's to mend:")
    assert "test_app" in order and "test_a.py" not in order and "test_a.py::test_a" in left
    assert card.agent.stood == head, "the builder was sent in on the main line's tree"


@pytest.mark.parametrize("case", ["it names the change", "the line is green"])
def test_a_build_that_is_not_red_for_the_line_is_repaired_as_it_was(repo, tmp_path, case):
    card = _opened(repo, tmp_path, "3232" if "change" in case else "3233")
    if "change" in case:
        _on_main(repo, _test("a"))
    log = _log("tests/test_a.py::test_a") + ("feature.py:1: x\n" if "change" in case else "")

    back = card.runner().repair_ci(f"#{card.n}", log, pr_url=PR)

    assert card.spent() == (1, 1) and back.waits_for_main is None


@pytest.mark.parametrize(("case", "paid"), [
    ("the line was mended since", 0), ("the line did not move", 1), ("it was run again twice", 1)])
def test_a_build_of_a_line_that_is_no_more_is_run_again_and_not_repaired(
        repo, tmp_path, case, paid):
    """As it was seen: the line was mended, the person pressed Merge, and the red build the forge
    had run before was read and paid for."""
    card = _opened(repo, tmp_path, "3234")
    mended = ""
    if "did not move" not in case:
        _on_main(repo, _test("a"))
        mended = _on_main(repo, _test("a", GREEN))

    back = card.runner().repair_ci("#3234", _log("tests/test_a.py::test_a"), pr_url=PR,
                                   may_be_old="twice" not in case)

    assert card.spent() == (1, paid)
    if not paid:
        assert (back.waits_for_main.then, back.waits_for_main.commit) == (GOES_ON, mended)
        assert back.state is JobState.PR_OPEN and back.code_changed is False


def test_each_failure_is_said_since_it_was_first_seen(tmp_path, monkeypatch):
    """One that joins a hold of yesterday is of today, and one seen again keeps its day."""
    days = iter(["2026-12-18T09:00:00+00:00", "2026-12-19T21:25:00+00:00", "2026-12-20T08:00:00"])
    monkeypatch.setattr(base_red_hold, "_now", lambda: next(days))
    for test, new in (("a", ("a",)), ("b", ("b",)), ("a", ())):
        told, _ = base_red_hold.raise_hold("p", base="c1", seen=[("g", test)], card="#1",
                                           root=tmp_path)
        assert told.new == new, "what is told of is what this card found first"
    base_red_hold.measured("p", at="c2", gate="g", red=["a", "b"], root=tmp_path)

    hold = base_red_hold.load("p", root=tmp_path)
    assert [hold.since(t) for t in (["a"], ["b"], ["a", "b"])] == [
        "2026-12-18T09:00:00+00:00", "2026-12-19T21:25:00+00:00", "2026-12-18T09:00:00+00:00"]


def test_the_hold_is_written_by_the_gate_that_was_measured(tmp_path):
    def raised(*seen):
        base_red_hold.raise_hold("p", base="c1", seen=seen, card="#1", root=tmp_path)

    assert base_red_hold.measured("p", at="c2", gate="g", red=[], root=tmp_path) == (None, False)
    raised(("g", "a"), ("g", "b"), ("other", "c"))
    stands, went = base_red_hold.measured("p", at="c2", gate="g", red=["b", "new"], root=tmp_path)
    assert sorted((r.gate, r.test, r.base) for r in stands.reds) == [
        ("g", "b", "c2"), ("other", "c", "c1")] and not went
    stands, went = base_red_hold.measured("p", at="c1", gate="other", red=[], root=tmp_path)
    assert [r.test for r in stands.reds] == ["b"] and not went, "the very commit it was seen on"
    assert base_red_hold.measured("p", at="c2", gate="g", red=[], root=tmp_path) == (None, True)
    assert base_red_hold.load("p", root=tmp_path) is None



def test_every_writer_of_the_hold_takes_one_lock_identity(tmp_path, monkeypatch):
    """Under `BEEVERFORGE_LOCK=shared` the key is the lock: two keys are two locks."""
    from types import SimpleNamespace

    from beeverforge import locks
    from beeverforge.orchestrator import base_red_hold

    real, taken = locks.lock_for, []

    def recorded(path, *, key="", kind=None):
        taken.append(key or str(path))
        return real(path, key=key, kind=kind)

    monkeypatch.setattr(locks, "lock_for", recorded)
    base_red_hold.raise_hold("p", base="a" * 40, seen=[("test", "t::one")], card="#1",
                             root=tmp_path)
    base_red_hold.measured("p", at="b" * 40, gate="test", red=["t::one"], root=tmp_path)
    base_red_hold.reconcile("p", SimpleNamespace(red_gates={"test": ["t::one"]},
                                                 red_commit="c" * 40), root=tmp_path)

    assert len(taken) == 3 and len(set(taken)) == 1, taken
