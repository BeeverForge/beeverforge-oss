"""A merge by the Tech Lead needs every fact read again inside the tool, at the head commit it read:
all checks green NOW, mergeable, no pipeline / manifest / policy file, no test it changed itself, and
at least one thing it says it verified. Each refusal says what to do instead and asks the catalogue
nothing.
"""
# ruff: noqa: F811 — `floor` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import pytest

from beeverforge.adapters.forge.base import ChangedFile, ChangeRefs
from beeverforge.roles import limits
from tests.a_techlead_session import HEAD, Floor, floor, git_bed  # noqa: F401

CHECKED = ["read the diff against the three criteria; the rounding matches the invoice rule"]


def _ready(floor: Floor) -> str:
    card = floor.a_card()
    floor.stopped_at_the_merge(card)
    text, refused = floor.call("read_change", number=card)
    assert not refused, text
    return card


def _merge(floor: Floor, card: str, checked=CHECKED, turn: str = "m1"):
    return floor.call("merge", floor.desk(turn), number=card, why="green and it does what the "
                      "card asks", checked=checked)


def test_a_change_read_and_green_is_merged_and_the_card_says_what_was_checked(floor):
    card = _ready(floor)

    text, refused = _merge(floor, card)

    assert not refused, text
    # THE COMMIT IT READ TRAVELS WITH THE ACT: the merge is of that commit, never of a later one
    assert floor.acts("merge") == [("merge", {"issue": card, "comment": "green and it does what "
                                                                        "the card asks",
                                              "head": HEAD})]
    said = floor.session.desk().module()._tracker().comments(card, limit=20)
    assert any("What I checked myself" in c.body and "rounding matches" in c.body for c in said)


@pytest.mark.parametrize("checked", [[], [""], ["   "]])
def test_a_merge_that_names_nothing_it_verified_is_refused(floor, checked):
    card = _ready(floor)
    text, refused = _merge(floor, card, checked)
    assert refused and "`checked` names nothing" in text and not floor.acts("merge")


def test_a_change_the_tech_lead_never_read_is_not_merged(floor):
    card = floor.a_card()
    floor.stopped_at_the_merge(card)
    text, refused = _merge(floor, card)
    assert refused and "you have not read this change" in text and not floor.acts("merge")


def test_a_head_that_moved_since_it_was_read_is_refused(floor):
    card = _ready(floor)
    floor.forge.head = "b" * 40
    text, refused = _merge(floor, card)
    assert refused and "moved since you read it" in text and not floor.acts("merge")


def test_a_head_that_moves_while_the_tool_reads_is_refused(floor):
    card = _ready(floor)
    heads = iter([HEAD, "c" * 40])
    floor.forge.change_refs = lambda *, pr: ChangeRefs("beeverforge/7", "main", next(heads))
    text, refused = _merge(floor, card)
    assert refused and "moved while it was read" in text and not floor.acts("merge")


@pytest.mark.parametrize("state", ["failure", "pending", "none", "advisory"])
def test_a_merge_is_made_only_when_every_check_is_green_now(floor, state):
    card = _ready(floor)
    floor.forge.ci = state
    text, refused = _merge(floor, card)
    assert refused and f"`{state}`" in text and "wait_for_checks" in text
    assert not floor.acts("merge")


@pytest.mark.parametrize("state", ["dirty", "behind", "unknown"])
def test_a_change_that_cannot_be_merged_as_it_stands_is_refused(floor, state):
    card = _ready(floor)
    floor.forge.mergeable = state
    text, refused = _merge(floor, card)
    assert refused and f"`{state}`" in text and "take" in text and not floor.acts("merge")


@pytest.mark.parametrize("path", [".beeverforge/project.yaml", "azure-pipelines.yml",
                                  ".github/workflows/ci.yml", "compose.yaml"])
def test_a_change_to_a_pipeline_the_manifest_or_a_policy_file_is_left_to_a_person(floor, path):
    card = _ready(floor)
    floor.forge.files = [ChangedFile(path="src/app.py", how="CHANGED"),
                         ChangedFile(path=path, how="CHANGED")]
    text, refused = _merge(floor, card)
    assert refused and path in text and "ask_person" in text and not floor.acts("merge")


def test_files_that_could_not_be_listed_are_not_read_as_no_protected_file(floor):
    card = _ready(floor)
    floor.forge.files = None
    text, refused = _merge(floor, card)
    assert refused and "could not be read" in text and not floor.acts("merge")


def test_an_unread_diff_is_read_once_more_before_it_is_a_persons(floor):
    """ADR-0003 ("once more before anybody is called"): a difference that could not be read is
    read once more. A transient failure must not become a person's for good."""
    card = _ready(floor)
    calls = []
    real = [ChangedFile(path="src/app.py", how="CHANGED")]

    def changed_files(*, pr):
        calls.append(pr)
        return None if len(calls) == 1 else real

    floor.forge.changed_files = changed_files

    text, refused = _merge(floor, card)

    assert not refused, text
    assert len(calls) == 2, "the second reading is only asked once more, not in a loop"


def test_a_merge_the_job_held_on_an_unread_diff_decides_on_what_the_tl_reads_now(floor):
    """ADR-0003: when the job's OWN stored reading held the merge on an unreadable diff, and the
    Tech Lead's own fresh reading (above) finds the files fine, it decides on THAT reading, with
    the same bars as any reading — not on the stale "nothing was measured" of the old one."""
    card = _ready(floor)
    floor.change = floor.change.model_copy(update={"diff_unreadable": True})
    floor.forge.files = [ChangedFile(path="src/app.py", how="CHANGED")]

    text, refused = _merge(floor, card)

    assert not refused, text


def test_a_merge_the_job_held_on_an_unread_diff_the_tl_also_cannot_read_stays_a_persons(floor):
    """Never merged on a reading that read no difference: the Tech Lead's own retry (above) also
    failed, so the old diff hold stands and the merge is still a person's."""
    card = _ready(floor)
    floor.change = floor.change.model_copy(update={"diff_unreadable": True})
    floor.forge.files = None

    text, refused = _merge(floor, card)

    assert refused and "could not be read" in text and not floor.acts("merge")


def _with_api_component(floor: Floor) -> None:
    from beeverforge.contracts.manifest import Component

    floor.manifest = floor.manifest.model_copy(
        update={"components": {"api": Component(path="api/**", stack="python")}})


_SKIP_DIFF = ("diff --git a/tests/test_app.py b/tests/test_app.py\n"
             "--- a/tests/test_app.py\n+++ b/tests/test_app.py\n@@ -1,2 +1,3 @@\n"
             '+@pytest.mark.skip(reason="flaky")\n def test_total():\n     pass\n')


def test_11_a_re_read_diff_the_forge_cannot_show_at_all_stays_a_persons(floor):
    """Finding 11: the FILE LIST reading fine (above) is not the DIFF reading fine. With no
    component touched and no suppression to find, the forge still cannot show the diff's own
    text, so the hold stays exactly as an unread diff always did."""
    card = _ready(floor)
    floor.change = floor.change.model_copy(update={"diff_unreadable": True})
    floor.forge.files = [ChangedFile(path="src/app.py", how="CHANGED")]
    floor.forge.pr_diff = lambda *, pr, repo="", max_chars=60000: None

    text, refused = _merge(floor, card)

    assert refused and "could not be read" in text and not floor.acts("merge")


def test_11_a_component_touched_on_a_re_read_diff_stays_a_persons_though_the_files_read_fine(
        floor):
    """Finding 11 (8d0c87332, D: "the Tech Lead merges what was never measured"). The file list
    alone cleared the hold before: a component's OWN gate never ran on a difference nobody could
    read, so a touched component must still leave the merge a person's, never on the file names
    alone."""
    card = _ready(floor)
    _with_api_component(floor)
    floor.change = floor.change.model_copy(update={"diff_unreadable": True})
    floor.forge.files = [ChangedFile(path="api/handler.py", how="CHANGED")]

    text, refused = _merge(floor, card)

    assert refused and "could not be read" in text and not floor.acts("merge")


def test_11_a_re_read_diff_that_adds_a_skip_marker_stays_a_persons(floor):
    """Finding 11: the hold cleared on the file list alone also missed a suppression ADR-0003
    leaves to a person — a skip marker the diff itself adds, read only from its text, never from
    paths. No component is touched here: only the diff's own content holds it."""
    card = _ready(floor)
    floor.change = floor.change.model_copy(update={"diff_unreadable": True})
    floor.forge.files = [ChangedFile(path="tests/test_app.py", how="CHANGED")]
    floor.forge.pr_diff = lambda *, pr, repo="", max_chars=60000: _SKIP_DIFF

    text, refused = _merge(floor, card)

    assert refused and "loosens" in text.lower() and not floor.acts("merge")


#: What `AzureReposForge.pr_diff` answers, verbatim (`azure_devops.py:2352`): a list of changed
#: paths, never the files' own text — a digest, not a diff, and its own header says so.
_AZURE_PATHS_ONLY = ("# Changed files (Azure DevOps answers a diff as a list of paths; the "
                    "contents of each file are a separate read this does NOT make)\n"
                    "edit       tests/test_app.py")


def test_11_a_forge_that_answers_only_a_list_of_paths_stays_a_persons(floor):
    """Delta reading 3 (4e86e098c): Azure Repos' own `pr_diff` is a list of changed paths, never
    their text. Taking that list for the diff finds no suppression in it
    because there is nothing to find, and a change that adds `@pytest.mark.skip` would merge
    unread. The hold must stay on anything that is not a real unified diff (`diff --git`),
    whatever else it says."""
    card = _ready(floor)
    floor.change = floor.change.model_copy(update={"diff_unreadable": True})
    floor.forge.files = [ChangedFile(path="tests/test_app.py", how="CHANGED")]
    floor.forge.pr_diff = lambda *, pr, repo="", max_chars=60000: _AZURE_PATHS_ONLY

    text, refused = _merge(floor, card)

    assert refused and "could not be read" in text and not floor.acts("merge")


def test_11_a_clean_re_read_diff_with_no_component_touched_merges(floor):
    """Finding 11's other half: nothing touches a declared component (there is none), the diff is
    read whole, and it holds nothing — the new checks gate exactly what they must, and a change
    that is really clean still merges, the same text read for its own content and all."""
    card = _ready(floor)
    clean_diff = ("diff --git a/src/app.py b/src/app.py\n--- a/src/app.py\n+++ b/src/app.py\n"
                 "@@ -1,2 +1,3 @@\n def total():\n+    return round(x, 2)\n     pass\n")
    floor.change = floor.change.model_copy(update={"diff_unreadable": True})
    floor.forge.files = [ChangedFile(path="src/app.py", how="CHANGED")]
    floor.forge.pr_diff = lambda *, pr, repo="", max_chars=60000: clean_diff

    text, refused = _merge(floor, card)

    assert not refused, text


def test_a_test_the_tech_lead_changed_itself_is_never_merged_by_it(floor):
    card = _ready(floor)
    limits.written(floor.desk("m0"), card, "hand_in", "mended the conflict", "pushed",
                   files=["src/app.py", "tests/test_app.py"], tests=["tests/test_app.py"])
    text, refused = _merge(floor, card)
    assert refused and "tests/test_app.py" in text and "ask_person" in text
    assert not floor.acts("merge")


def test_the_forge_refusing_the_merge_is_said_with_what_to_do(floor):
    card = _ready(floor)
    floor.refuses["merge"] = "branch protection refused"
    text, refused = _merge(floor, card)
    assert refused and "branch protection refused" in text and "Nothing was changed" in text
