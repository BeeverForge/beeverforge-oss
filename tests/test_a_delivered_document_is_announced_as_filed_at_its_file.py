"""A delivered document is announced as filed, at its file: the files the change added or changed,
each where it is read at the merged commit — never the file the card only named, never the pull
request, never "live, you can try it".

THE CHECK (a sandbox project, 2026-12-13). A card asked for one design record and named another as
the model to follow. Its change added one file. The requester read, in English after a conversation
in Portuguese: "It's up and you can try it: *Design record …* is live at https://…" and "What was
asked for here is ready — … is in the product. The document delivered is at `docs/adr/0005-….md`
(…/pull/92); `docs/adr/0001-foundations.md` (…/pull/92)".

FOUR WRONGS, ONE SOURCE. The announcement named every path the CARD names
(`readiness.document_paths`), and linked each to the pull request, which is what the card's record
holds. What a change delivered is the change's to say (`forge.changed_files`), and where a person
reads it is the forge's (`forge.file_link`, at the merge commit). And nothing asked whether the
change was one anybody can TRY: a deploy that went green after a Markdown file was merged invited the
person to look at the application.
"""

from __future__ import annotations

import asyncio
import json
import logging
import subprocess
from types import SimpleNamespace

import pytest

from beeverforge.adapters.forge import base as forges
from beeverforge.lifecycle import loops
from beeverforge.memory.ledger import DELIVERY, Loop, open_loop
from beeverforge.product import events, followup
from beeverforge.product.triage import Ticket
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import DeployNotifyInput
from tests import test_every_sentence_a_person_reads_is_in_the_conversations_language as spoken
from tests import the_git_bed
from tests.a_product_with_its_context import CONTEXT, REQUIREMENT_PATH
from tests.test_the_conversation_is_pinned import ledger, table  # noqa: F401

#: The worker's repository bed, this module's fixture as well.
git_bed = the_git_bed.git_bed

MODEL, RECORD = "docs/adr/0001-foundations.md", "docs/adr/0005-last-used-in-local-time.md"
PULL = "https://forge.example/acme/shop/pull/92"
MERGED = "0a1b2c3d4e5f60718293a4b5c6d7e8f901234567"
CARD = Ticket(number="31", title="Design record 0005: last used in local time", state="closed",
              body=f"## Objective\nWrite {RECORD}, in the shape of {MODEL}.\n\n"
                   f"## Acceptance criteria\n- [ ] {RECORD} says which time zone is shown.\n")
CODE = Ticket(number="8", title="Show the last import", state="closed",
              body="## Objective\nThe line shows the last import.\n")


class _Forge:
    """What the forge says of one merged pull request."""

    name = "fake"

    def __init__(self, changed, *, sha=MERGED):
        self.changed, self.sha = changed, sha

    def changed_files(self, *, pr):
        if isinstance(self.changed, Exception):
            raise self.changed
        return self.changed

    def merge_commit_sha(self, *, pr):
        return self.sha

    def file_link(self, *, path, commit, pr):
        return f"{pr.split('/pull/')[0]}/blob/{commit}/{path}"


@pytest.fixture
def delivered(table, ledger, monkeypatch):  # noqa: F811
    """`delivered(forge, card)`: the card was merged by one pull request, which `forge` answers for;
    its delivery is owed to the person, who was speaking Portuguese. Returns what they were told."""
    told: list[dict] = []
    monkeypatch.setattr("beeverforge.product.door.announce_now",
                        lambda project, **kw: told.append(kw) or True)

    def run(forge, card=CARD, *, owed: bool = True, language: str = spoken.PT):
        if language:
            spoken._said_before(language)
            spoken._said_before(language, spoken.ROOM)
        monkeypatch.setattr("beeverforge.product.board.read_board",
                            lambda project, **_k: ([card], ""))
        monkeypatch.setattr("beeverforge.runtime.endings.history_of", lambda project, ref:
                            SimpleNamespace(rows=[SimpleNamespace(facts={"pr_url": PULL})]))
        monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge",
                            lambda project, **_k: forge)
        if owed:
            ledger.append(open_loop(
                DELIVERY, f"cartao-{card.number}", owner="product",
                ts="2026-12-13T10:00:00+00:00",
                context={"issues": card.number, "ticket": "1", "title": card.title,
                         **followup.delivered_to(spoken.PRIVATE, spoken.ANA)}))
        return told

    return run


def _announced(told) -> str:
    _written, missed = loops.announce(spoken._project(), delivered={"31", "8"})
    assert missed == 0
    [one] = told
    assert one["conversation"] == spoken.PRIVATE
    return one["text"]


# ── the announcement ───────────────────────────────────────────────────────────────────────────

def test_THE_CHECK_a_design_record_is_announced_as_filed_at_its_file(delivered):
    text = _announced(delivered(_Forge([forges.ChangedFile(path=RECORD, how="added")])))

    assert f"https://forge.example/acme/shop/blob/{MERGED}/{RECORD}" in text
    assert MODEL not in text, "a file the card only named as a model is said to be delivered"
    assert PULL not in text, "the document is linked to the pull request"
    for live in ("no produto", "no ar", "experimentar", " live", "in the product"):
        assert live not in text, (live, text)
    assert "arquivad" in text or "registad" in text, text
    spoken._portuguese(text, CARD.title, RECORD, MERGED)


def test_the_announcement_in_english_says_filed_too(delivered):
    text = _announced(delivered(_Forge([forges.ChangedFile(path=RECORD, how="added")]),
                                language=spoken.EN))

    assert "filed" in text and "in the product" not in text and " live" not in text, text


def test_a_changed_document_is_listed_and_a_removed_one_never_is(delivered):
    text = _announced(delivered(_Forge([
        forges.ChangedFile(path=RECORD, how="added"),
        forges.ChangedFile(path=MODEL, how="changed"),
        forges.ChangedFile(path="docs/adr/0002-old.md", how="removed")])))

    assert RECORD in text and MODEL in text and "0002-old" not in text, text


@pytest.mark.parametrize("unread", [None, OSError("the forge did not answer")])
def test_a_change_whose_files_could_not_be_read_names_none(delivered, unread, caplog):
    """Never the card's own words instead: naming the model was the defect."""
    with caplog.at_level(logging.INFO, logger="beeverforge"):
        text = _announced(delivered(_Forge(unread)))

    assert RECORD not in text and MODEL not in text and PULL not in text, text
    assert "BEEVERFORGE_DELIVERY_FILES_UNREAD" in caplog.text


def test_a_forge_that_cannot_say_names_none_and_is_never_asked(delivered):
    text = _announced(delivered(SimpleNamespace(name="old")))

    assert RECORD not in text and PULL not in text, text


def test_a_document_whose_merged_commit_is_not_known_is_named_without_a_link(delivered):
    text = _announced(delivered(_Forge([forges.ChangedFile(path=RECORD, how="added")], sha=None)))

    assert RECORD in text and PULL not in text and "blob" not in text, text


def test_a_document_card_that_also_changed_code_went_into_the_product_and_names_its_document(
        delivered):
    text = _announced(delivered(_Forge([
        forges.ChangedFile(path=RECORD, how="added"),
        forges.ChangedFile(path="app/last_used.py", how="changed")])))

    assert "no produto" in text and RECORD in text and "app/last_used.py" not in text, text


def test_a_card_that_delivers_code_is_announced_as_it_always_was(delivered):
    text = _announced(delivered(_Forge([
        forges.ChangedFile(path="app/last_used.py", how="changed"),
        forges.ChangedFile(path="docs/guide.md", how="changed")]), CODE))

    assert "já entrou no produto" in text and "docs/guide.md" not in text, text


def test_a_requirements_delivery_names_the_document_one_of_its_cards_delivered(monkeypatch):
    monkeypatch.setattr("beeverforge.product.board.read_board",
                        lambda project, **_k: ([CARD, CODE], ""))
    monkeypatch.setattr("beeverforge.runtime.endings.history_of", lambda project, ref:
                        SimpleNamespace(rows=[SimpleNamespace(facts={"pr_url": PULL})]))
    monkeypatch.setattr("beeverforge.adapters.forge.registry.build_forge", lambda project, **_k:
                        _Forge([forges.ChangedFile(path=RECORD, how="added")]))
    loop = Loop(kind=DELIVERY, subject="7", owner="product", context={"issues": "31,8"})

    found = loops.with_its_documents(spoken._project(), loop)

    assert found.context["documents"] == RECORD
    assert "requirement 7" in followup.delivered_text(found, language="en")


def test_the_files_are_read_before_the_telling_lock_is_taken(delivered, monkeypatch):
    """A read of the forge is seconds, and every other telling waits on that lock (#492)."""
    import contextlib

    order: list[str] = []
    told = delivered(_Forge([forges.ChangedFile(path=RECORD, how="added")]))
    real = loops.with_its_documents

    @contextlib.contextmanager
    def _held(project, *, required):
        order.append("lock")
        yield None

    monkeypatch.setattr(events, "_held", _held)
    monkeypatch.setattr(loops, "with_its_documents",
                        lambda project, loop: order.append("read") or real(project, loop))

    _announced(told)

    assert order == ["read", "lock"], order


# ── the green deploy ───────────────────────────────────────────────────────────────────────────

INPUT = DeployNotifyInput(project=spoken.ROOM, issue="31", status="success", env="live",
                          run_url="https://ci.example/1", url="https://app.example")


@pytest.fixture
def deployed(delivered, monkeypatch):
    operators: list[tuple[str, str]] = []
    monkeypatch.setattr("beeverforge.factory.notifier_for_project", lambda project: SimpleNamespace(
        notify=lambda *, message, level="info", about="": operators.append((level, message))))
    monkeypatch.setattr(acts, "ProjectRegistry",
                        lambda: SimpleNamespace(get=lambda name: spoken._project()))
    monkeypatch.setattr(acts, "_tracker_for", lambda project: SimpleNamespace(
        get_ticket=lambda ref: SimpleNamespace(title=CARD.title)))

    def run(forge, card=CARD, *, owed=True):
        told = delivered(forge, card, owed=owed)
        asyncio.run(acts.notify_deploy(INPUT.model_copy(update={"issue": card.number})))
        return told, operators

    return run


def test_a_green_deploy_after_a_document_invites_nobody_to_try_it(deployed):
    """Its delivery says it was filed, in the conversation that asked; nothing else is said."""
    told, operators = deployed(_Forge([forges.ChangedFile(path=RECORD, how="added")]))

    assert told == [], told
    [(level, message)] = operators
    assert level == "info" and "https://app.example" not in message, message


def test_a_document_nobody_is_owed_is_said_to_the_room_as_filed(deployed):
    told, _ = deployed(_Forge([forges.ChangedFile(path=RECORD, how="added")]), owed=False)

    [one] = told
    assert f"/blob/{MERGED}/{RECORD}" in one["text"] and "https://app.example" not in one["text"]
    assert "no ar" not in one["text"], one["text"]
    spoken._portuguese(one["text"], CARD.title, RECORD, MERGED)


@pytest.mark.parametrize("changed", [
    [forges.ChangedFile(path="app/last_used.py", how="changed")], None,
    [forges.ChangedFile(path=RECORD, how="added"), forges.ChangedFile(path="app/x.py", how="added")],
])
def test_a_green_deploy_of_code_or_of_what_could_not_be_read_invites_as_before(deployed, changed):
    told, operators = deployed(_Forge(changed), CODE)

    assert "https://app.example" in told[0]["text"]
    assert operators[0][0] == "action_required"


# ── the forge port, on each row ────────────────────────────────────────────────────────────────

def _done(stdout: str, code: int = 0):
    return subprocess.CompletedProcess(args=[], returncode=code, stdout=stdout, stderr="boom")


def test_github_says_which_files_a_change_touched_and_where_each_is_read(monkeypatch):
    from beeverforge.adapters.forge.github import GitHubForge

    forge = GitHubForge.__new__(GitHubForge)
    forge.repo = "acme/shop"
    asked: list[list[str]] = []
    rows = [{"filename": RECORD, "status": "added"}, {"filename": MODEL, "status": "modified"},
            {"filename": "docs/new.md", "status": "renamed", "previous_filename": "docs/o.md"},
            {"filename": "docs/gone.md", "status": "removed"}]

    def gh(args, timeout=120, *, stdin=None):
        asked.append(list(args))
        return _done("\n".join(json.dumps([r["status"], r["filename"]]) for r in rows))

    monkeypatch.setattr(forge, "_gh", gh, raising=False)

    found = forges.changed_files_of(forge, pr=PULL)

    assert [(f.path, f.how) for f in found] == [
        (RECORD, "added"), (MODEL, "changed"), ("docs/new.md", "added"), ("docs/gone.md",
                                                                         "removed")]
    assert "repos/acme/shop/pulls/92/files" in " ".join(asked[0]) and "--paginate" in asked[0]
    assert forges.file_link_of(forge, path="docs/a b.md", commit=MERGED, pr=PULL) == (
        f"https://github.com/acme/shop/blob/{MERGED}/docs/a%20b.md")
    # A PROJECT OF SEVERAL REPOSITORIES: the file is in the one its pull request was merged in
    assert forges.file_link_of(forge, path=RECORD, commit=MERGED,
                               pr="https://github.com/acme/portal/pull/7") == (
        f"https://github.com/acme/portal/blob/{MERGED}/{RECORD}")


def test_a_github_that_refuses_the_read_says_it_could_not_never_that_nothing_changed(monkeypatch):
    from beeverforge.adapters.forge.github import GitHubForge

    forge = GitHubForge.__new__(GitHubForge)
    forge.repo = "acme/shop"
    monkeypatch.setattr(forge, "_gh", lambda *a, **k: _done("", 1), raising=False)

    assert forges.changed_files_of(forge, pr=PULL) is None


def test_azure_repos_says_which_files_a_change_touched_and_where_each_is_read(monkeypatch):
    from beeverforge.adapters.forge.azure_devops import AzureReposForge

    forge = AzureReposForge.__new__(AzureReposForge)
    forge.repo, forge.organization, forge.project = "Shop", "acme", "Acme One"

    class _Client:
        def call(self, method, path, *, params=None, **_kw):
            if path == "git/pullrequests/9":
                return {"repository": {"name": "Shop"}, "lastMergeTargetCommit": {"commitId": "b"},
                        "lastMergeSourceCommit": {"commitId": "h"}}
            assert path.endswith("diffs/commits") and params["$top"], params
            return {"changes": [
                {"changeType": "add", "item": {"path": "/docs/adr", "isFolder": True}},
                {"changeType": "add", "item": {"path": "/" + RECORD}},
                {"changeType": "edit", "item": {"path": "/" + MODEL}},
                {"changeType": "edit, rename", "item": {"path": "/docs/new.md"}},
                {"changeType": "delete", "item": {"path": "/docs/gone.md"}},
                {"changeType": "delete, sourceRename", "item": {"path": "/docs/o.md"}}]}

    monkeypatch.setattr(forge, "_client_for", lambda repo: _Client(), raising=False)

    found = forges.changed_files_of(forge, pr="https://dev.azure.com/acme/_git/Shop/pullrequest/9")

    assert [(f.path, f.how) for f in found] == [
        (RECORD, "added"), (MODEL, "changed"), ("docs/new.md", "changed"),
        ("docs/gone.md", "removed"), ("docs/o.md", "removed")]
    assert forges.file_link_of(forge, path=RECORD, commit=MERGED, pr="9") == (
        f"https://dev.azure.com/acme/Acme%20One/_git/Shop?path=/{RECORD}&version=GC{MERGED}"
        f"&_a=preview")
    # A PROJECT OF SEVERAL REPOSITORIES: the file is in the one its pull request was merged in
    assert forges.file_link_of(
        forge, path=RECORD, commit=MERGED,
        pr="https://dev.azure.com/acme/Acme%20Two/_git/Portal/pullrequest/12") == (
        f"https://dev.azure.com/acme/Acme%20Two/_git/Portal?path=/{RECORD}&version=GC{MERGED}"
        f"&_a=preview")


def test_an_azure_answer_that_left_changes_out_is_no_answer(monkeypatch, caplog):
    """A change of more files than one read lists: the first page is never said to be all of it."""
    from beeverforge.adapters.forge.azure_devops import AzureReposForge

    forge = AzureReposForge.__new__(AzureReposForge)
    forge.repo, forge.organization, forge.project = "Shop", "acme", "Acme One"
    def call(method, path, *, params=None, **_kw):
        if path == "git/pullrequests/9":
            return {"repository": {"name": "Shop"}, "lastMergeTargetCommit": {"commitId": "b"},
                    "lastMergeSourceCommit": {"commitId": "h"}}
        return {"allChangesIncluded": False,
                "changes": [{"changeType": "add", "item": {"path": "/" + RECORD}}]}

    client = SimpleNamespace(call=call)
    monkeypatch.setattr(forge, "_client_for", lambda repo: client, raising=False)

    assert forges.changed_files_of(
        forge, pr="https://dev.azure.com/acme/_git/Shop/pullrequest/9") is None


def test_a_cards_record_that_cannot_be_read_says_it_could_not(monkeypatch, caplog):
    """Never raised at whoever asks: the green deploy asks this too, and says what it always did."""
    from beeverforge.lifecycle import delivered as change

    def _down(project, ref):
        raise OSError("the store did not answer")

    monkeypatch.setattr("beeverforge.runtime.endings.history_of", _down)
    with caplog.at_level(logging.INFO, logger="beeverforge"):
        assert change.what_a_change_delivered(spoken._project(), "31") is None
    assert "BEEVERFORGE_DELIVERY_FILES_UNREAD" in caplog.text


def test_the_local_forge_says_which_files_a_change_touched_from_git(tmp_path, git_bed):
    from beeverforge.adapters.forge.local import LocalForge

    repo = the_git_bed.a_served_tree(git_bed, CONTEXT, tmp_path / "shop")
    gone = next(p for p in sorted(repo.rglob("*.md")) if REQUIREMENT_PATH not in str(p))

    def git(*args):
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "-c",
                        "commit.gpgSign=false", *args], check=True, capture_output=True)

    git("checkout", "-qb", "work")
    (repo / "docs").mkdir(exist_ok=True)
    (repo / "docs" / "new.md").write_text("new\n")
    (repo / REQUIREMENT_PATH).write_text("changed\n")
    gone.unlink()
    git("add", "-A")
    git("commit", "-qm", "work")
    forge = LocalForge.__new__(LocalForge)
    forge._row = lambda pr: {"base": "main", "head": "work", "merge_sha": "", "repo": ""}
    forge._where = lambda row: repo

    found = forges.changed_files_of(forge, pr="1")

    assert sorted((f.path, f.how) for f in found) == sorted([
        (REQUIREMENT_PATH, "changed"), ("docs/new.md", "added"),
        (gone.relative_to(repo).as_posix(), "removed")])


def test_the_local_forge_still_says_it_once_the_change_was_fast_forwarded(tmp_path, git_bed):
    """After the merge the branch and its base are one commit, so `base...head` is empty."""
    from beeverforge.adapters.forge.local import LocalForge

    repo = the_git_bed.a_served_tree(git_bed, CONTEXT, tmp_path / "shop")

    def git(*args):
        return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c",
                               "user.email=t@t", "-c", "commit.gpgSign=false", *args], check=True,
                              capture_output=True, text=True).stdout.strip()

    git("checkout", "-qb", "work")
    for name in ("one", "two"):
        (repo / f"{name}.md").write_text(name)
        git("add", "-A")
        git("commit", "-qm", name)
    git("checkout", "-q", "main")
    git("merge", "-q", "--ff-only", "work")
    row = {"base": "main", "head": "work", "merge_sha": git("rev-parse", "HEAD"), "repo": ""}
    forge = LocalForge.__new__(LocalForge)
    forge._row = lambda pr: row
    forge._where = lambda row: repo

    assert sorted(f.path for f in forges.changed_files_of(forge, pr="1")) == ["one.md", "two.md"]

    row["merge_sha"] = "f" * 40
    assert forges.changed_files_of(forge, pr="1") is None, "a move git no longer records was read"


def test_an_answer_that_is_no_list_of_files_is_not_read_as_nothing_changed():
    assert forges.changed_files_of(SimpleNamespace(changed_files=lambda *, pr: "x"), pr="1") is None
    assert forges.changed_files_of(SimpleNamespace(), pr="1") is None
    assert forges.file_link_of(SimpleNamespace(), path="a", commit="b", pr=PULL) == ""
    assert forges.file_link_of(_Forge([]), path="a", commit="", pr=PULL) == ""
