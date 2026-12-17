"""A product owner reads what the factory writes on a card at the merge and at the deploy, and
read "the deploy failed ... the last stage the manifest declares" as "it was not done", unable to
tell whether the change was live or who had to do what (#998). The part a business person
reads says what happened, whether the change is live and who acts, in words that name no setting;
the exact command stays, on its own line, introduced as being for whoever runs the factory."""
import pytest

from beeverforge import after_merge
from beeverforge.after_merge import OPERATOR

DEPLOY = type("Deploy", (), {"workflow": "deploy.yml", "env": "live", "timeout_minutes": 45})()

NOTES = {
    "nothing follows": after_merge.NOTHING_FOLLOWS,
    "watching (older jobs)": after_merge.watching_a_deploy(DEPLOY),
    "merged, deploy watched": after_merge.delivered_when_deployed(DEPLOY),
    "deploy green": after_merge.deployed("live", "https://app.example/live"),
    "deploy failed": after_merge.not_deployed("live", "failure", 45, project="web", issue="7"),
    "deploy never seen": after_merge.not_deployed("live", "timeout", 45),
    "delivered by hand": after_merge.deployed_by_hand("Ana"),
}


@pytest.mark.parametrize("name", NOTES)
def test_a_note_for_a_product_owner_names_no_setting_and_no_internal_term(name):
    said = NOTES[name].split(OPERATOR)[0]

    assert "`" not in said
    for word in ("manifest", "chain to walk", "last stage", "environments:"):
        assert word not in said


def test_the_failed_note_asks_nobody_to_verify_a_deployment():
    """CHANGED BY T3: the note named a command and asked "someone who runs the pipeline" to check
    the deploy and move the card. The platform checks a later green run itself now."""
    failed = NOTES["deploy failed"]

    said = failed.split(OPERATOR)[0]
    assert "card_move" not in said and "`" not in said
    assert "not live yet" in failed
    assert "the people who run the factory are looking at it" in failed
    assert "nobody needs to verify anything" in failed
    assert "move this card" not in said and "moving this card" not in said


@pytest.mark.parametrize("name", ["watching (older jobs)", "merged, deploy watched"])
def test_the_pipelines_file_is_named_for_whoever_runs_the_factory_only(name):
    plain, _, operator = NOTES[name].partition(OPERATOR)

    assert "deploy.yml" not in plain
    assert "the pipeline watched is `deploy.yml`" in operator


def test_only_the_projects_live_environment_is_called_live():
    staging = {"green": after_merge.deployed("staging"),
               "failed": after_merge.not_deployed("staging", "failure", 45),
               "held": after_merge.delivered_when_deployed(
                   type("D", (), {"workflow": "w.yml", "env": "staging", "timeout_minutes": 5})())}

    for note in staging.values():
        assert "live" not in note.split(OPERATOR)[0], note
    assert "the change is on staging" in staging["green"]
    assert "not on staging" in staging["failed"]
    for env in ("live", "production", "prod"):
        assert "the change is live" in after_merge.deployed(env)
        assert "it is not live yet" in after_merge.not_deployed(env, "failure", 45)


def test_a_deploy_to_the_live_environment_is_put_live_not_on_live():
    for env, said in (("live", "putting the change live,"), ("staging", "putting the change on staging,")):
        cfg = type("D", (), {"workflow": "w.yml", "env": env, "timeout_minutes": 5})()
        assert said in after_merge.delivered_when_deployed(cfg)
