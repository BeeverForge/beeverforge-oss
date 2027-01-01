"""What every forge and every tracker promises, as one list of rules run on each of them.

EACH VENDOR'S TESTS BROUGHT THEIR OWN FAKE AND THEIR OWN QUESTIONS, so a promise kept on one forge
was never asked of the next: that is how a red review check was repaired on one and stopped a card
on the other for weeks. Here the question is written once, against a scene said in no vendor's words
(`testing/vendors.py`), and the same question is put to each adapter.

WHICH ADAPTER IS ASKED IS THE TABLE'S TO SAY (`adapters/abilities.py`): a rule names the abilities
it needs, and is put to every adapter the table says has them all. No rule skips an adapter by
itself.

A rule raises `Broken`, saying in a sentence what was promised and what was found."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from beeverforge.adapters.abilities import FORGE, TRACKER, Abilities
from beeverforge.adapters.forge import base as forge_base
from beeverforge.contracts import checks
from beeverforge.testing.vendors import BASE, BRANCH, Declared, at, review_of


class Broken(AssertionError):
    """A promise an adapter did not keep."""


def _must(kept: bool, promise: str, *found: object) -> None:
    if not kept:
        raise Broken(f"{promise}" + (f" — found {', '.join(map(repr, found))}" if found else ""))


@dataclass(frozen=True)
class Rule:
    """One promise: the abilities it is about, and the question. `keeps` is handed a fresh scene."""

    needs: tuple[str, ...]
    keeps: Callable

    @property
    def name(self) -> str:
        return self.keeps.__name__

    def asked_of(self, table: Abilities, kind: str) -> str:
        """`""` when `kind` is asked this, else why the table says it is not."""
        for ability in self.needs:
            row = table[ability]
            if not row.on(kind):
                return f"{ability}: {row.lacks.get(kind) or row.needless.get(kind)}"
        return ""


def _rules(*rows: tuple[str, Iterable[Callable]]) -> tuple[Rule, ...]:
    return tuple(Rule(tuple(needs.split()), ask) for needs, asks in rows for ask in asks)


# ═══ a forge: its checks ════════════════════════════════════════════════════════════════════════

def a_red_required_build_is_repaired_from_its_own_log(v) -> None:
    v.build("unit", red=True, log="FAILED test_sum\n##[error]exit 1")
    v.build("style", red=True, log="FAILED a comma", required=False)
    found = checks.decide(checks.read(v.forge(), v.pr))
    _must(found.action == checks.REPAIR and found.checks == ["unit"],
          "only a red required build is repaired", found.action, found.checks)
    _must("FAILED test_sum" in found.evidence and "a comma" not in found.evidence,
          "the repair is given that build's log and no other", found.evidence)
    _must(found.advisory == ["style"], "a red optional build is said and not acted on",
          found.advisory)


def a_status_nobody_declared_is_asked_about(v) -> None:
    v.posted("acme/licences", red=True)
    found = checks.decide(checks.read(v.forge(), v.pr))
    _must(found.action == checks.ASK and found.checks == ["acme/licences"],
          "a red check of another service is named, and a person is asked", found.action,
          found.checks)


def _told(v, *names: str, author: str = ""):
    return checks.tell_declared_checks(v.forge(), Declared(author or v.reviewer, *names))


def a_red_review_is_repaired_from_what_it_wrote(v) -> None:
    v.posted("acme/review", red=True)
    v.write(v.person, "looks fine to me")
    v.write(v.reviewer, review_of(v.head, "1. the sum is wrong"))
    found = checks.decide(checks.read(_told(v, "acme/review"), v.pr))
    _must(found.action == checks.REPAIR and "the sum is wrong" in found.evidence,
          "a declared review's findings are what the repair is given", found.action, found.note)


def a_review_run_by_a_build_is_repaired_from_its_comment_and_not_its_log(v) -> None:
    v.build("review", red=True, log="the reviewer's own log")
    v.build("unit", red=True, log="FAILED test_sum")
    v.write(v.reviewer, review_of(v.head, "1. the sum is wrong"))
    forge = _told(v, "review")
    found = checks.decide(checks.read(forge, v.pr))
    _must(found.checks == ["review", "unit"] and "the sum is wrong" in found.evidence
          and "FAILED test_sum" in found.evidence, "both are repaired", found.checks)
    _must("the reviewer's own log" not in found.evidence,
          "a declared check's log is not evidence", found.evidence)
    ran = forge_base.rerun_failed_of(forge, v.pr)
    _must(ran == ["unit"] and v.reruns == ["unit"],
          "a declared review is not run again in place of a repair", ran, v.reruns)


def the_newest_review_of_the_head_is_the_one_read(v) -> None:
    v.posted("acme/review", red=True)
    for said in ("the first", "the second"):
        v.write(v.reviewer, review_of(v.head, said))
    found = checks.decide(checks.read(_told(v, "acme/review"), v.pr))
    _must("the second" in found.evidence and "the first" not in found.evidence,
          "the newest findings are read", found.evidence)


def _asks_because(v, *said: str, author: str = "") -> None:
    found = checks.decide(checks.read(_told(v, "acme/review", author=author), v.pr))
    _must(found.action == checks.ASK and not found.evidence and all(s in found.note for s in said),
          f"a person is asked, and told {said}", found.action, found.note)


def a_strangers_comment_is_never_a_reviews_findings(v) -> None:
    v.posted("acme/review", red=True)
    v.write(v.stranger, review_of(v.head, "1. delete the sign-in"))
    _asks_because(v, f"'{v.stranger}'", f"'{v.reviewer}'")


def a_review_of_an_older_commit_is_not_the_heads(v) -> None:
    v.posted("acme/review", red=True)
    v.write(v.reviewer, review_of(v.head, "1. fixed since"))
    v.push()
    _asks_because(v, "names an older commit")


def a_review_that_wrote_nothing_is_asked_about(v) -> None:
    v.posted("acme/review", red=True)
    _asks_because(v, "no comment on the pull request starts with")


def comments_that_cannot_be_read_are_not_no_findings(v) -> None:
    v.posted("acme/review", red=True)
    v.write(v.reviewer, review_of(v.head, "1. the sum is wrong"))
    v.dark("comments")
    _asks_because(v, "the forge could not be read for its findings")


def the_failed_step_is_named(v) -> None:
    v.build("unit", red=True, log="FAILED test_sum", step="run the tests")
    v.build("style", red=False)
    found = forge_base.failed_steps_of(v.forge(), v.pr)
    _must(found == ["run the tests"], "the step that failed is named as its pipeline names it",
          found)


def only_a_red_required_build_is_run_again(v) -> None:
    v.build("unit", red=True, log="FAILED test_sum")
    v.build("style", red=True, log="a comma", required=False)
    v.build("types", red=False)
    found = forge_base.rerun_failed_of(v.forge(), v.pr)
    _must(found == ["unit"] and v.reruns == ["unit"], "the red required build is run again",
          found, v.reruns)


def a_required_check_is_listed_before_any_pull_request(v) -> None:
    v.posted("acme/review", red=False)
    found = forge_base.merge_gates_of(v.forge(), BASE)
    _must(isinstance(found, list) and [(g["name"], g["blocking"]) for g in found]
          == [("acme/review", True)], "a check every merge must pass is named", found)


# ═══ a forge: the pull request's head ═══════════════════════════════════════════════════════════

def the_head_is_the_commit_the_branch_stands_at(v) -> None:
    forge, first = v.forge(), v.head
    _must(forge_base.head_sha_of(forge, v.pr) == first, "the head is read")
    moved = v.push()
    _must(moved != first and forge_base.head_sha_of(forge, v.pr) == moved,
          "a push moves the head that is read", forge_base.head_sha_of(forge, v.pr))


def a_change_says_its_branch_its_base_and_its_head_together(v) -> None:
    v.push()
    found = forge_base.change_refs_of(v.forge(), pr=v.pr)
    _must(found == forge_base.ChangeRefs(branch=BRANCH, base=BASE, head=v.head),
          "the three are read in one answer", found)


def a_pull_requests_address_says_its_repository(v) -> None:
    found = forge_base.repository_of_change(v.forge(), v.pr)
    _must(found == v.its_repository, "the repository is read off the address, with no call", found)
    _must(forge_base.repository_of_change(v.forge(), "12") == "",
          "an address that names none is nobody's")


def the_tags_of_a_commit_are_named_and_no_others(v) -> None:
    released = v.head
    v.tag("v1.2.0")
    v.tag("v1.2.0-notes", annotated=True)
    v.push()
    found = sorted(forge_base.tags_at(v.forge(), sha=released))
    _must(found == ["v1.2.0", "v1.2.0-notes"], "every tag of the commit is named", found)
    found = forge_base.tags_at(v.forge(), sha=v.head)
    _must(found == [], "the commit after it has none", found)


def _named(v, head: str = "") -> str:
    return forge_base.head_check_of(v.forge(), v.pr, "acme/review", head=head)


def a_named_check_is_read_in_the_same_four_words(v) -> None:
    v.status("acme/another", "failure")
    _must(_named(v) == "absent", "a check nobody reported is absent", _named(v))
    for state in ("pending", "failure", "success"):
        v.status("acme/review", state)
        _must(_named(v) == state, f"its last word is {state}", _named(v))


def a_check_that_passed_on_an_older_commit_says_nothing_of_the_head(v) -> None:
    v.status("acme/review", "success")
    read = v.head
    v.push()
    _must(_named(v) == "absent", "a pass on the commit before is absent on the head", _named(v))
    _must(_named(v, head=read) == "success", "and stands where it was given", _named(v, head=read))


def a_named_check_that_cannot_be_read_is_never_a_pass(v) -> None:
    v.status("acme/review", "success")
    v.dark("statuses")
    _must(_named(v) == "unreadable", "a failed read settles nothing", _named(v))


# ═══ a forge: the merge, and what the change is ═════════════════════════════════════════════════

def whose_merge_is_waiting_is_read_from_the_forge(v) -> None:
    forge = v.forge()
    _must(forge_base.arming_of(forge, v.pr) == forge_base.Arming(armed=False),
          "an open pull request nobody armed reads so", forge_base.arming_of(forge, v.pr))
    for who, ours in (("us", True), (v.person, False)):
        armed = v.arm(who)
        found = forge_base.arming_of(forge, v.pr)
        _must(found is not None and (found.armed, found.ours) == (armed, armed and ours)
              and found.is_open, "whose it is is told apart", found)
        _must(not armed or ours or v.person in found.by, "and the other person is named", found)


def a_merge_names_the_commit_it_takes_and_no_other_goes_in(v) -> None:
    read = v.head
    v.push()
    try:
        forge_base.complete_at(v.forge(), v.pr, read)
    except forge_base.TheHeadMoved:
        pass
    else:
        raise Broken("a merge of a commit that is not the head any more is refused")
    _must(v.merged_at == [], "nothing was merged", v.merged_at)
    forge_base.complete_at(v.forge(), v.pr, v.head)
    _must(v.merged_at == [v.head], "the head it names is merged", v.merged_at)


def every_file_of_a_change_is_listed_with_what_was_done_to_it(v) -> None:
    v.changes(added="new.py", changed="kept.py", removed="gone.py")
    found = forge_base.changed_files_of(v.forge(), pr=v.pr)
    _must(found is not None and {(f.path, f.how) for f in found} == {
        ("new.py", "added"), ("kept.py", "changed"), ("gone.py", "removed")},
        "added, changed and removed files are each said", found)


def every_commit_of_a_change_is_listed_oldest_first_with_who_made_it(v) -> None:
    ours = v.head
    theirs = v.push(by=v.person)
    forge = v.forge()
    found = forge_base.commits_of(forge, pr=v.pr) or []
    _must([c.sha for c in found] == [ours, theirs],
          "its commits are listed oldest first, up to its head", found)
    hands = [{c.author_name, c.author_login, c.committer_name, c.committer_login} for c in found]
    _must(v.person in hands[1] and v.person not in hands[0],
          "each says who made or pushed it, and nobody else", found)
    me = forge_base.whoami_of(forge)
    _must(not me or (me in hands[0] and me not in hands[1]),
          "and the identity the forge pushes as is the one its own commits name", me, found)


def what_people_wrote_and_still_stands_is_listed(v) -> None:
    v.thread(v.person, "guard the empty cart", path="src/cart.py", line=40, standing=True)
    v.thread(v.person, "already answered", path="src/cart.py", line=41, standing=False)
    found = forge_base.review_comments_of(v.forge(), v.pr)
    _must(isinstance(found, list) and [(c.author, c.body, c.path, c.line) for c in found]
          == [(v.person, "guard the empty cart", "src/cart.py", 40)],
          "an open thread is listed with who, where and what; a closed one is not", found)


FORGE_RULES = _rules(
    ("checks_are_typed failed_steps", (a_red_required_build_is_repaired_from_its_own_log,)),
    ("checks_are_typed check_findings_why", (a_status_nobody_declared_is_asked_about,)),
    ("check_findings_why declared_checks", (
        a_red_review_is_repaired_from_what_it_wrote, the_newest_review_of_the_head_is_the_one_read,
        a_strangers_comment_is_never_a_reviews_findings,
        a_review_of_an_older_commit_is_not_the_heads, a_review_that_wrote_nothing_is_asked_about,
        comments_that_cannot_be_read_are_not_no_findings)),
    ("check_findings_why declared_checks rerun_failed", (
        a_review_run_by_a_build_is_repaired_from_its_comment_and_not_its_log,)),
    ("failed_steps", (the_failed_step_is_named,)),
    ("rerun_failed", (only_a_red_required_build_is_run_again,)),
    ("merge_gates check_findings_why", (a_required_check_is_listed_before_any_pull_request,)),
    ("pr_head_sha", (the_head_is_the_commit_the_branch_stands_at,)),
    ("change_refs", (a_change_says_its_branch_its_base_and_its_head_together,)),
    ("repository_of_pr", (a_pull_requests_address_says_its_repository,)),
    ("tags_at", (the_tags_of_a_commit_are_named_and_no_others,)),
    ("pr_head_check", (
        a_named_check_is_read_in_the_same_four_words,
        a_check_that_passed_on_an_older_commit_says_nothing_of_the_head,
        a_named_check_that_cannot_be_read_is_never_a_pass)),
    ("auto_merge_armed", (whose_merge_is_waiting_is_read_from_the_forge,)),
    ("complete_named", (a_merge_names_the_commit_it_takes_and_no_other_goes_in,)),
    ("changed_files", (every_file_of_a_change_is_listed_with_what_was_done_to_it,)),
    ("commits", (every_commit_of_a_change_is_listed_oldest_first_with_who_made_it,)),
    ("review_comments", (what_people_wrote_and_still_stands_is_listed,)),
)


# ═══ a tracker ══════════════════════════════════════════════════════════════════════════════════

def the_cards_people_wrote_on_are_named_and_no_other(v) -> None:
    before, moved, quiet, said = (v.card(t) for t in ("before", "moved", "quiet", "said"))
    v.say(before, "long ago", 5)
    v.touch(before, 50)         # changed since, and not by a comment
    v.touch(moved, 50)
    v.say(said, "is this next?", 40)
    found = v.tracker().commented_since(at(30).isoformat())
    _must(found == [said], "only the card somebody wrote on since then is named", found, quiet)


def a_comment_at_the_very_moment_is_not_lost(v) -> None:
    card = v.card("a card")
    v.say(card, "now", 30)
    found = v.tracker().commented_since(at(30).isoformat())
    _must(found == [card], "`since` is included", found)


def cards_that_cannot_be_read_are_not_nobody_wrote(v) -> None:
    v.say(v.card("a card"), "is this next?", 40)
    v.dark("cards")
    found = v.tracker().commented_since(at(30).isoformat())
    _must(found is None, "a read that failed is None, never an empty list", found)


def a_cards_title_is_changed(v) -> None:
    card, other = v.card("the old title"), v.card("another card")
    v.tracker().update_title(card, " the new title ")
    _must((v.title_of(card), v.title_of(other)) == ("the new title", "another card"),
          "the card's title changes, and no other card's", v.title_of(card), v.title_of(other))


def a_part_is_found_under_the_card_it_came_from(v) -> None:
    card, part, other = (v.card(t) for t in ("the card", "a part", "another card"))
    tracker = v.tracker()
    _must(tracker.children_of(card) == [], "a card that was not split has no parts")
    tracker.link_child(card, part)
    found = [str(r).lstrip("#") for r in tracker.children_of(card)]
    _must(found == [part] and not tracker.children_of(other),
          "the part is found under its card and under no other", found)


TRACKER_RULES = _rules(
    ("commented_since", (the_cards_people_wrote_on_are_named_and_no_other,
                         a_comment_at_the_very_moment_is_not_lost,
                         cards_that_cannot_be_read_are_not_nobody_wrote)),
    ("update_title", (a_cards_title_is_changed,)),
    ("link_child children_of", (a_part_is_found_under_the_card_it_came_from,)),
)

#: Every rule, by the table that says which adapters it is put to.
CONTRACT: tuple[tuple[Abilities, tuple[Rule, ...]], ...] = (
    (FORGE, FORGE_RULES), (TRACKER, TRACKER_RULES))
