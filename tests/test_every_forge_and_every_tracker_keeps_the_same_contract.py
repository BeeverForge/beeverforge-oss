"""One contract, put to every forge and every tracker, over one stand-in for each vendor.

WHAT WAS WRONG. A red required review check was repaired from its findings on GitHub and stopped the
card on Azure DevOps. Every Azure test brought its own fake and asked its own questions, so nothing
asked Azure what was already promised on GitHub. The rules are in `conformance/contract.py`, the
stand-ins in `testing/vendors.py`; which adapter is asked which rule is the table's to say
(`adapters/abilities.py`), never a test's.
"""

from __future__ import annotations

import pytest

from beeverforge.adapters.abilities import FORGE, TRACKER
from beeverforge.conformance.contract import CONTRACT, FORGE_RULES, Broken, Rule
from beeverforge.testing.vendors import VENDORS, GitHub

ASKED = [(table, kind, rule) for table, rules in CONTRACT for kind in table.kinds for rule in rules]


@pytest.mark.parametrize("table,kind,rule", ASKED,
                         ids=[f"{t.axis}-{k}-{r.name}" for t, k, r in ASKED])
def test_every_adapter_keeps_every_promise_the_table_says_it_makes(table, kind, rule, tmp_path):
    if why := rule.asked_of(table, kind):
        pytest.skip(why)
    rule.keeps(VENDORS[kind](tmp_path))


def test_the_table_decides_who_is_asked_and_the_hosted_forges_are_asked_everything():
    for kind in ("github", "azure_devops"):
        assert [r.name for r in FORGE_RULES if r.asked_of(FORGE, kind)] == [], kind
    local = {r.name for r in FORGE_RULES if not r.asked_of(FORGE, "local")}
    assert {"a_change_says_its_branch_its_base_and_its_head_together",
            "every_file_of_a_change_is_listed_with_what_was_done_to_it",
            "every_commit_of_a_change_is_listed_oldest_first_with_who_made_it"} <= local
    assert "only_a_red_required_build_is_run_again" not in local
    assert Rule(("remove_ticket",), print).asked_of(TRACKER, "jira").startswith("remove_ticket: ")


def test_a_promise_that_is_not_kept_is_said_in_a_sentence():
    class Forgets(GitHub):
        def forge(self):
            forge = super().forge()
            forge.pr_head_check = lambda **_kw: "success"
            return forge

    rule = next(r for r in FORGE_RULES if r.name == "a_named_check_is_read_in_the_same_four_words")
    with pytest.raises(Broken, match="nobody reported is absent.*'success'"):
        rule.keeps(Forgets())


def test_a_stand_in_answers_nothing_it_does_not_know():
    with pytest.raises(AssertionError, match="no answer here"):
        GitHub()(["pr", "list"])
    with pytest.raises(AssertionError, match="no answer here"):
        VENDORS["azure_devops"]().call("GET", "git/somewhere")
    with pytest.raises(AssertionError, match="no answer here"):
        VENDORS["jira"]()._call("GET", "myself")
