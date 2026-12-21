"""#1299: what a forge can do is declared by its adapter and read by the core.

WHAT HAPPENED. The platform learned most of what it does beyond the port on one hosted forge, as
optional methods the others do not have, and the core fell through where one was missing. Nothing
failed in a test: a project on another forge found out when a card stopped for a person.
"""

from __future__ import annotations

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from beeverforge.adapters.forge import base
from beeverforge.adapters.forge.azure_devops import AzureReposForge
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.adapters.forge.local import LocalForge
from beeverforge.adapters.forge.registry import FORGES
from beeverforge.contracts import Manifest, ReviewResult, RunResult
from beeverforge.contracts.checks import decide
from beeverforge.contracts.checks import read as read_checks
from beeverforge.contracts.forge_capabilities import (
    _OF_METHOD,
    CAPABILITIES,
    asked,
    can,
    cannot,
    declared,
)
from beeverforge.orchestrator.merge_policy import a_check_may_settle, named_check_unread
from beeverforge.runtime import later_deploy
from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parents[1]
PR = "https://dev.azure.com/acme/Desk/_git/api/pullrequest/7"

GITHUB = GitHubForge("acme/shop", token="t")
AZURE = AzureReposForge("api", organization="acme", project="Desk", token="t")
LOCAL = LocalForge("shop", "/tmp/shop")
ROWS = {"github": GITHUB, "azure_devops": AZURE, "local": LOCAL}


# ═══ the table ══════════════════════════════════════════════════════════════════════════════════

def test_every_forge_of_this_tree_declares_what_it_can_do():
    assert set(ROWS) == set(FORGES), "a forge was added without its row here"
    assert all(declared(forge) is not None for forge in ROWS.values())


@pytest.mark.parametrize("name", CAPABILITIES)
@pytest.mark.parametrize("kind", ROWS)
def test_an_adapter_declares_exactly_what_it_has(kind, name):
    """A method nobody declared is never called, and one declared and absent fails on a card."""
    has = [callable(getattr(type(ROWS[kind]), m, None)) for m in CAPABILITIES[name].methods]
    assert all(has) == any(has), f"{kind} has half of `{name}`"
    assert (name in declared(ROWS[kind])) is all(has)


def test_a_declaration_names_only_what_the_table_has():
    for kind, forge in ROWS.items():
        assert declared(forge) <= set(CAPABILITIES), kind


def test_the_core_reads_the_declaration_and_not_the_object():
    class _Without(GitHubForge):
        capabilities = GitHubForge.capabilities - {"rerun_failed"}

        def rerun_failed(self, *, pr):
            raise AssertionError("it was called though nobody declared it")

    forge = _Without("acme/shop", token="t")
    assert not can(forge, "rerun_failed") and base.rerun_failed_of(forge, PR) is None
    assert can(GITHUB, "rerun_failed")


def test_an_add_on_that_declares_nothing_is_read_by_its_methods():
    addon = SimpleNamespace(review_comments=lambda *, pr: [], claim=lambda *_a, **_k: None)
    assert declared(addon) is None
    assert can(addon, "review_comments") and asked(addon, "rerun_failed") is None
    assert not can(addon, "claims"), "half of a capability is not one"


#: What the core may read off a forge by name that is not something the forge can DO: how it spells
#: things, its limits, what it was told, and the fields of a project's own forge entry.
DESCRIBES = {"capabilities", "checks_are_typed", "checks_never_run", "ci_write_permissions",
             "closing_keyword", "declared_checks", "delivery_page_cost", "description_length",
             "description_limit", "links_work_items", "kind", "options", "repo", "token",
             "unread_checks",       # what its credential may not read, in its own words (#963)
             "arms_a_named_head", "pins_its_merge_at_once",
             "push_shows_seconds"}  # seconds a just-pushed commit takes to show (#1303)


def _probed() -> list[tuple[str, str, bool]]:
    """Each name the core asks an object for, with its file, and whether the object is a forge."""
    found = []
    for path in sorted((ROOT / "beeverforge").rglob("*.py")):
        for node in ast.walk(parsed(path)):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("getattr", "hasattr")
                    and len(node.args) > 1 and isinstance(node.args[1], ast.Constant)):
                of = ast.unparse(node.args[0])
                found.append((path.name, str(node.args[1].value),
                              of in ("forge", "self.forge", "type(forge)")))
    return found


@pytest.mark.whole_tree
def test_no_core_module_asks_an_object_whether_it_has_one_of_these_methods():
    """The one exception refuses a test double, and reads the declaration beside it."""
    assert [(file, name) for file, name, _ in _probed() if name in _OF_METHOD] == [
        ("checks.py", "check_findings_why")]


def _asked_for_a_forge() -> list[tuple[str, str, bool]]:
    """Each `asked(<forge>, "<method>")` with a constant method, its file, and whether the
    object is a forge."""
    found = []
    for path in sorted((ROOT / "beeverforge").rglob("*.py")):
        for node in ast.walk(parsed(path)):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "asked"
                    and len(node.args) > 1 and isinstance(node.args[1], ast.Constant)
                    and isinstance(node.args[1].value, str)):
                of = ast.unparse(node.args[0])
                found.append((path.name, node.args[1].value,
                              of in ("forge", "self.forge", "type(forge)")))
    return found


@pytest.mark.whole_tree
def test_a_new_optional_act_is_declared_before_the_core_may_ask_for_it():
    """`rerun_check` came to `main` as a probe while this table was being written."""
    known = set(vars(base.ForgeAdapter)) | set(_OF_METHOD) | DESCRIBES
    assert {"merge_gates", "rerun_failed"} <= {
        name for _, name, forge in _asked_for_a_forge() if forge}
    unknown_probe = {(file, name) for file, name, forge in _probed()
                     if forge and name not in known}
    unknown_asked = {(file, name) for file, name, forge in _asked_for_a_forge()
                     if forge and name not in _OF_METHOD}
    assert unknown_probe | unknown_asked == set()


# ═══ the stop names what is missing ═════════════════════════════════════════════════════════════

def test_every_capability_says_what_happens_without_it():
    for name, entry in CAPABILITIES.items():
        said = cannot(AZURE, name)
        assert said == f"on Azure DevOps the factory cannot {entry.what}: {entry.instead}"
        assert entry.instead and not entry.instead.endswith(".")


def test_a_red_review_check_on_a_forge_that_cannot_read_it_says_so():
    """The card stops for a person either way. It said only that there was no failure log."""
    class _Red(AzureReposForge):
        def pr_checks(self, *, pr):
            return [{"name": "opus/review", "bucket": "fail", "blocking": True, "kind": "unknown",
                     "url": "https://ci.example.com/1"}]

    said = decide(read_checks(_Red("api", organization="acme", project="Desk", token="t"), PR))
    assert said.action == "ask"
    assert ("'opus/review' is failing and its findings are not readable: on Azure DevOps the "
            "factory cannot read what a failing check reported. Read it on the forge "
            "(https://ci.example.com/1)") in said.note


def test_a_status_that_is_not_a_review_is_not_called_a_review_check():
    class _Cla(AzureReposForge):
        def pr_checks(self, *, pr):
            return [{"name": "license/cla", "bucket": "fail", "blocking": True, "kind": "unknown",
                     "url": "https://cla.example/2"}]

    said = decide(read_checks(_Cla("api", organization="acme", project="Desk", token="t"), PR))
    assert said.action == "ask"
    assert "cannot read what a failing check reported" in said.note
    assert "review check" not in said.note


def test_a_change_only_the_named_check_could_settle_says_that_nobody_reads_it():
    review = ReviewResult(decision="approved", score=90, evidence_checked=True, acceptance=[
        {"criterion": "it sums", "status": "passed"}])  # read, and executed by no gate
    result = RunResult(ticket_id="7", state="pr_open", review=review)
    auto = Manifest(merge_policy="auto", merge_verified_by="opus/review")
    assert a_check_may_settle(result), "the premise: NOT VERIFIED alone holds it"

    assert cannot(AZURE, "named_check") in named_check_unread(auto, result, AZURE)
    assert named_check_unread(auto, result, GITHUB) == ""
    assert named_check_unread(Manifest(merge_policy="auto"), result, AZURE) == ""
    assert named_check_unread(Manifest(merge_verified_by="opus/review"), result, AZURE) == ""


def test_the_other_stops_name_the_act():
    with pytest.raises(RuntimeError, match="cannot merge a change only at the commit that was "
                                           "checked"):
        base.force_merge_at(object(), PR, "a" * 40)
    assert cannot(LOCAL, "review_comments") == str(base.review_comments_of(LOCAL, "1"))
    assert base.resolve_thread_of(AZURE, pr=PR, thread="1").why == cannot(AZURE, "answer_threads")
    looked = later_deploy.look(SimpleNamespace(), merge_sha="a" * 40, workflow="ship", branch="main")
    assert "cannot read the runs of a deployment pipeline" in looked.why
