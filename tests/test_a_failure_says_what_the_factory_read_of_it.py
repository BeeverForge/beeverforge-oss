"""A failure is said with what the factory READ of it: what failed, where, the lines of the log that
say why, whose it is and what a person has to do (the factory must not need a human; when one has to
act, it has read the failure first).

SEEN: a failed deploy was read (its stage, its link, the end of its log) and told ONCE to the
operators. The card's record kept the stage and the link; the list of what is stopped said "the
people who run the factory have to look at that deploy"; the roles, asked why, could not say. A CI
park carried the first four lines of a log; a preparation that failed for want of disk said "the
box" and no command, no path, no line.

THE CLAIMS:
  1. the telling lines of a log are its error lines, from the middle of a long one, bounded, with no
     credential in them;
  2. a failed deploy with "No space left on device" deep in its log: the card's record, the list
     item (to EVERY reader, in both languages) and the key lines handed to the roles carry the stage
     and that line, and what a person has to do; a secret in the log is shown nowhere;
  3. a CI park carries the error lines, more than four;
  4. the failed preparation of the box class carries the command, the exit code, the line, and what
     to free; the repository's own failure adds nothing (the builder reads it);
  5. a failure the factory could read nothing of keeps the generic words.
"""
# ruff: noqa: F811 — the fixtures are imported by name

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge import after_merge
from beeverforge.contracts import JobState
from beeverforge.runtime import failure_evidence as ev
from beeverforge.runtime.temporal import activities as acts
from beeverforge.runtime.temporal.io import DeployFailureInput, HoldSyncInput
from tests.test_a_merged_card_held_by_its_deploy_is_delivered_by_a_person import (  # noqa: F401
    DEPLOY,
    PR,
    ROOM,
    _asked_for,
    _history,
    _run,
    _settle,
    _the_job_tells_it_merged,
    board,
    deployment,
    told,
    tracker,
)

STAGE = "deploy / az webapp deploy"
FULL = "tar: ./app/lib.so: Cannot write: No space left on device"
SECRET = "ghp_0123456789abcdefghijklmnopqrstuvwxyzAB"


def _the_log() -> str:
    """Two hundred and fifty lines: the error in the middle, a token on an error line before it, the
    last lines the run's own cleanup."""
    lines = [f"deploy\tRun az\t2026-12-15T10:00:00Z copying file {n}" for n in range(100)]
    lines.append(f"deploy\tRun az\t2026-12-15T10:00:01Z error: login failed, token {SECRET}")
    lines += [f"deploy\tRun az\t2026-12-15T10:00:02Z copying file {n}" for n in range(100, 130)]
    lines.append(f"deploy\tRun az\t2026-12-15T10:00:03Z {FULL}")
    lines += [f"deploy\tRun az\t2026-12-15T10:00:04Z copying file {n}" for n in range(130, 200)]
    lines += [f"deploy\tPost job\t2026-12-15T10:00:05Z cleaning up {n}" for n in range(50)]
    return "\n".join(lines)


# ── 1. the telling lines ───────────────────────────────────────────────────────────────────────

def test_the_telling_lines_are_the_error_lines_and_not_the_head_or_the_tail():
    told_ = ev.telling_lines(_the_log())
    assert any(FULL in x for x in told_), told_
    assert not any("cleaning up" in x for x in told_) and not any("file 0" in x for x in told_)
    assert len(told_) <= ev.MOST_LINES and sum(map(len, told_)) <= ev.MOST_CHARS
    assert ev.strongest("\n".join(told_)).endswith("No space left on device")


def test_the_line_said_first_is_the_one_that_names_a_cause_not_the_last():
    excerpt = "copy failed\nwrite error: No space left on device\nProcess exited with code 1"
    assert ev.strongest(excerpt) == "write error: No space left on device"
    assert ev.strongest("step ok\nthe tool failed\nbye") == "the tool failed"
    assert ev.strongest("a\nb") == "b" and ev.strongest("") == ""


def test_a_log_with_no_error_line_is_its_last_lines():
    log = "\n".join(f"step {n} ok" for n in range(40))
    assert ev.telling_lines(log, most_lines=3) == ["step 37 ok", "step 38 ok", "step 39 ok"]


def test_a_credential_in_a_log_is_never_kept():
    told_ = "\n".join(ev.telling_lines(_the_log()))
    assert SECRET not in told_ and "login failed" in told_


# ── 2. a failed deploy, said wherever it is said ───────────────────────────────────────────────

@pytest.fixture
def failed(deployment, tracker, board, told, monkeypatch):
    ref = _asked_for(deployment, tracker, board)
    assert _settle(ref, JobState.MERGED, after_merge.delivered_when_deployed(DEPLOY)) == "merged"
    _the_job_tells_it_merged(ref)

    class _Forge:
        def merge_commit_sha(self, *, pr):
            return "abc123"

        def deploy_run_status(self, *, sha, workflow):
            return "failure", "https://github.com/acme/app/actions/runs/77"

        def deploy_failure(self, *, run):
            return {"stage": STAGE, "url": "https://ci/77/job", "excerpt": _the_log()}

    monkeypatch.setattr(acts, "_forge_for", lambda project: _Forge())
    deploy = _run(acts.deploy_failure_detail, DeployFailureInput(
        project=ROOM, issue=ref, pr_url=PR, workflow="deploy.yml", env=DEPLOY.env,
        watched="failure"))
    note = after_merge.not_deployed(DEPLOY.env, "failure", DEPLOY.timeout_minutes, project=ROOM,
                                    issue=ref)
    assert _run(acts.settle_ticket, HoldSyncInput(
        project=ROOM, issue=ref, state="on_hold", note=note, deploy=deploy)) == "on_hold"
    return SimpleNamespace(ref=ref, project=deployment, deploy=deploy)


def test_the_cards_record_row_carries_the_stage_and_the_line(failed):
    row = _history(failed.ref).latest_move.facts["deploy"]
    assert row["stage"] == STAGE and FULL in row["excerpt"], row
    assert row["whose"] == "box"
    assert SECRET not in str(row)


def _item(project, *, language: str = "en", by=None):
    from beeverforge.product import blockers

    found = blockers.of(project, jobs=[], language=language, **({"by": by} if by else {}))
    [item] = [b for b in found.items if b.source == "deploys"]
    return item


def test_the_list_item_says_what_failed_and_the_line_to_every_reader(failed):
    from tests.test_every_blocker_of_a_product_is_one_list import _actor

    for reader in (None, _actor("somebody-who-is-no-operator")):
        item = _item(failed.project, by=reader)
        assert STAGE in item.why and "No space left on device" in item.why, item.why
        assert "free the machine" in item.why, "and what a person has to do"
        assert "people who run the factory have to look" not in item.why
        assert SECRET not in item.why and SECRET not in item.forward


def test_the_list_item_says_it_in_brazilian_portuguese(failed):
    item = _item(failed.project, language="pt-BR")
    assert "Falhou em" in item.why and "No space left on device" in item.why, item.why
    assert "liberar a máquina" in item.why


def test_the_key_lines_the_roles_are_handed_say_why_the_deploy_failed(failed):
    from beeverforge.lifecycle import story

    lines = "\n".join(story.key_lines(_history(failed.ref), card=failed.ref))
    assert STAGE in lines and "No space left on device" in lines and "free the machine" in lines
    assert SECRET not in lines
    portuguese = "\n".join(story.key_lines(_history(failed.ref), card=failed.ref, language="pt-BR"))
    assert "Por que o deploy falhou" in portuguese and "No space left on device" in portuguese
    assert "No space left on device" in story.account(_history(failed.ref), card=failed.ref)


def test_a_question_why_a_deploy_failed_asks_for_the_cards_story():
    from beeverforge.product import board_claims

    assert board_claims.asked("Why did the deploy of #12 fail?").story == ["12"]
    assert board_claims.asked("Por que o deploy do #12 falhou?").story == ["12"]


def test_a_deploy_the_factory_could_read_nothing_of_keeps_the_generic_words(
        deployment, tracker, board, told, monkeypatch):
    from beeverforge.lifecycle import story

    ref = _asked_for(deployment, tracker, board)
    assert _settle(ref, JobState.MERGED, after_merge.delivered_when_deployed(DEPLOY)) == "merged"
    _the_job_tells_it_merged(ref)
    note = after_merge.not_deployed(DEPLOY.env, "failure", DEPLOY.timeout_minutes, project=ROOM,
                                    issue=ref)
    assert _settle(ref, JobState.ON_HOLD, note) == "on_hold"
    assert "have to look at that deploy" in _item(deployment).why
    assert "Why the deploy failed" not in "\n".join(story.key_lines(_history(ref), card=ref))


# ── 3. the CI park ─────────────────────────────────────────────────────────────────────────────

def test_the_ci_park_carries_the_error_lines_not_just_four():
    from beeverforge.contracts.checks import Check, decide
    from beeverforge.runtime import ci_park

    log = "\n".join(
        f"job\tRun it\t2026-12-09T10:00:{n:02d}Z ##[error]case {n} broke" for n in range(10))
    note = ci_park.note(2, decide([Check(name="backend", bucket="fail", blocking=True, kind="code",
                                         evidence=log, url="https://x/1")]))
    assert all(f"case {n} broke" in note for n in range(10)), note


# ── 4. the failed preparation of the box class ─────────────────────────────────────────────────

def _failed_setup(output: str, code: int = 1, command: str = "npm ci"):
    from beeverforge.orchestrator.errors import SetupFailed

    return SetupFailed(f"setup failed: {command}", command=command, exit_code=code, output=output)


@pytest.mark.parametrize("language,free", [("en", "free the box"), ("pt-BR", "liberar a máquina")])
def test_the_box_class_carries_the_command_the_exit_and_the_line(language, free):
    from beeverforge.orchestrator import setup_failure as sf

    failed = _failed_setup("npm ERR! code ENOSPC\nnpm ERR! write /home/app/.npm/_cacache/x: "
                           "No space left on device\n" + "npm ERR! more\n" * 5, command="npm ci")
    cause = sf.whose(failed)
    assert cause == sf.BOX
    said = sf.said(failed, cause=cause, language=language)
    assert "`npm ci`" in said and "(" in said and "/home/app/.npm/_cacache/x" in said, said
    assert "No space left on device" in said and free in said


def test_the_repositorys_own_failure_adds_nothing_and_a_secret_is_not_said():
    from beeverforge.orchestrator import setup_failure as sf

    assert sf.said(_failed_setup("ERESOLVE could not resolve"), cause=sf.REPOSITORY) == ""
    said = sf.said(_failed_setup(f"error: denied for token {SECRET}"), cause=sf.CREDENTIAL)
    assert "denied" in said and SECRET not in said and "credential" in said


# ── 4b. …and through a whole job: the park's note says it ──────────────────────────────────────

pytest_plugins = ["tests.test_walking_skeleton"]


def test_a_job_whose_box_has_no_room_parks_saying_the_command_the_line_and_what_to_free(
        tmp_path, repo):
    from beeverforge.contracts import JobState
    from tests.test_the_builder_mends_a_workspace_it_cannot_prepare import Builder, _job

    setup = ("echo 'write /var/lib/app/cache.bin: No space left on device'; exit 1")
    _runner_, result = _job(repo, tmp_path, Builder({}), setup=(setup,))
    assert result.state is JobState.FAILED
    assert "`" + setup + "`" in result.note and "(exit 1)" in result.note, result.note
    assert "/var/lib/app/cache.bin: No space left on device" in result.note.split("\n\n")[-1]
    assert "free the box" in result.note


# ── 5. what a person cannot be asked to read: the platform's own "cannot" ──────────────────────

def _facts(*, operator: bool):
    from beeverforge.product.blockers_said import SAID

    return SimpleNamespace(words=SAID["en"], language="en", operator=operator, name="acme",
                           operators="the operators", named=lambda c: c)


@pytest.mark.parametrize("operator", [True, False])
def test_the_item_for_a_thing_the_platform_cannot_do_says_what_git_said_to_every_reader(operator):
    from beeverforge.product import blockers

    why = (f"fatal: unable to access 'https://forge.example/acme/app.git/': "
           f"Could not resolve host: forge.example (token {SECRET})")
    item = blockers._cannot(_facts(operator=operator), "mount-empty", "repositories", why)  # noqa: SLF001
    assert "Could not resolve host: forge.example" in item.why, item.why
    assert SECRET not in item.why and SECRET not in item.forward
    assert "answers from where it runs" in item.why, "and what a person has to do"


# ── 6. the roles are handed the evidence BEFORE they write ─────────────────────────────────────

def test_the_row_of_the_failed_deploy_says_the_stage_and_the_line_in_its_own_words(failed):
    row = _history(failed.ref).latest_move
    assert STAGE in row.why and "No space left on device" in row.why, row.why
    assert STAGE in row.facts["note"] and "No space left on device" in row.facts["note"]
    assert "free the machine" in row.facts["note"]
    assert SECRET not in row.why + row.facts["note"]


def test_the_tech_lead_asked_on_the_card_is_handed_the_evidence_before_it_writes(failed):
    from beeverforge.lifecycle import story
    from tests.test_the_tech_leads_reply_says_where_the_card_is_from_the_board import (
        _ask,
        _world,
    )

    lines = story.key_lines(_history(failed.ref), card=failed.ref)[1:]
    prompts: list[str] = []
    _ask(failed.project, _world("It failed.", lines=lines, prompts=prompts),
         body="Why did the deploy fail?")
    [prompt] = prompts
    assert STAGE in prompt and "No space left on device" in prompt and "free the machine" in prompt
    assert "never say you cannot see the cause" in prompt, "and it is told not to raise a notice"


def test_the_tech_leads_chat_and_diagnosis_start_from_the_evidence(failed, monkeypatch):
    from beeverforge.lifecycle import record, story
    from beeverforge.techlead import diagnosis

    told_ = story.told(record.cards(record.keyed_sink(), ROOM), project=ROOM)
    assert "why the deploy did not go green" in told_ and "No space left on device" in told_
    monkeypatch.setattr(diagnosis, "_ticket_text", lambda *a, **k: "")
    monkeypatch.setattr(diagnosis, "_comment_history", lambda *a, **k: "")
    situation = diagnosis._situation(failed.project, issue=failed.ref, state="on_hold",
                                     note="deploy_failed", tracker=object())
    assert STAGE in situation and "No space left on device" in situation, situation
