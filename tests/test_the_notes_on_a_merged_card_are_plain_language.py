"""A product owner reads what the factory writes on a card at the merge and at the deploy, and
read "the deploy failed ... the last stage the manifest declares" as "it was not done", unable to
tell whether the change was live or who had to do what (PBI 76554). The part a business person
reads says what happened, whether the change is live and who acts, in words that name no setting;
the exact command stays, on its own line, introduced as being for whoever runs the factory."""
import pytest

from beeverforge import after_merge
from beeverforge.after_merge import OPERATOR

DEPLOY = type("Deploy", (), {"workflow": "ENX.CF.TAR", "env": "live", "timeout_minutes": 45})()

NOTES = {
    "nothing follows": after_merge.NOTHING_FOLLOWS,
    "watching (older jobs)": after_merge.watching_a_deploy(DEPLOY),
    "merged, deploy watched": after_merge.delivered_when_deployed(DEPLOY),
    "deploy green": after_merge.deployed("live", "https://app.example/live"),
    "deploy failed": after_merge.not_deployed("live", "failure", 45, project="tar", issue="7"),
    "deploy never seen": after_merge.not_deployed("live", "timeout", 45),
    "delivered by hand": after_merge.deployed_by_hand("Ana"),
}


@pytest.mark.parametrize("name", NOTES)
def test_a_note_for_a_product_owner_names_no_setting_and_no_internal_term(name):
    said = NOTES[name].split(OPERATOR)[0]

    assert "`" not in said
    for word in ("manifest", "chain to walk", "last stage", "environments:"):
        assert word not in said


def test_the_command_that_delivers_a_card_is_for_whoever_runs_the_factory():
    failed = NOTES["deploy failed"]

    said, _, command = failed.partition(OPERATOR)
    assert "`beeverforge act card_move -p tar -i 7 -P column=done`" in command
    assert "move this card to Done" in said or "moving this card to Done" in said
    assert "not live" in said
    assert "Someone who runs the project's pipeline needs to check it" in said
