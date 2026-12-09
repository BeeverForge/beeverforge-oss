"""The PO may give a product admin or an engineer the link to a card's pull request and, when the
facts hold it, to the pipeline run that failed; a client is never offered either (#999).

Run:  .venv/bin/python tools/mutate.py tools/mutations/999_an_admin_is_given_a_cards_pull_request_link.py

The claims:

  · the per-speaker prompt block of an ADMIN and of an ENGINEER carries the sentence that allows
    those two links, each of them (the pull request's, the failed pipeline run's);
  · and only in a private conversation, and it says it is the one exception to the audience rules;
  · the block of a CLIENT, and of nobody else, goes without it: the rule that code links never
    reach the channel still holds for the people who are not asked to operate anything.
"""

TEST = ("tests/test_the_speaker_and_the_reply.py::"
        "test_an_admin_or_an_engineer_may_be_given_the_pull_request_and_pipeline_links_a_client_never_is")
SPEAKER = "beeverforge/product/speaker.py"

MUTATIONS = [
    ("THE DEFECT ITSELF: the sentence is never added, so the PO refuses an admin the link", SPEAKER,
     "    if speaker.role in (ADMIN, ENGINEER) and speaker.private:\n        said += _LINKS\n",
     "    if False:\n        said += _LINKS\n"),
    ("an engineer is left without it", SPEAKER,
     "    if speaker.role in (ADMIN, ENGINEER) and speaker.private:\n",
     "    if speaker.role in (ADMIN,) and speaker.private:\n"),
    ("an admin is left without it", SPEAKER,
     "    if speaker.role in (ADMIN, ENGINEER) and speaker.private:\n",
     "    if speaker.role in (ENGINEER,) and speaker.private:\n"),
    ("a client is given it too", SPEAKER,
     "    if speaker.role in (ADMIN, ENGINEER) and speaker.private:\n",
     "    if speaker.private:\n"),
    ("an admin in a room is given it too", SPEAKER,
     "if speaker.role in (ADMIN, ENGINEER) and speaker.private:",
     "if speaker.role in (ADMIN, ENGINEER):"),
    ("the sentence does not say it is the exception to the audience rules", SPEAKER,
     "this is the one \"\n          \"exception to the rules above on what reaches the conversation; ",
     "this is fine; "),
    ("the sentence no longer allows the pull request's link", SPEAKER,
     "you may give the \"\n          \"link to the card's pull request and, when",
     "you may give the \"\n          \"address of the card's change and, when"),
    ("the sentence no longer allows the failed pipeline run's link", SPEAKER,
     "when the facts hold it, the link to the pipeline \"\n          \"run that failed, as a plain link: ",
     "when the facts hold it, the \"\n          \"build that failed, as a plain link: "),
    ("the module never tells the speaker the conversation is private, so no admin gets the link",
     "beeverforge/product/module.py",
     "            speaker = replace(speaker, private=bool(private))\n",
     "            pass\n",
     "tests/test_the_speaker_and_the_reply.py::"
     "test_the_module_gives_an_admin_the_links_in_a_private_conversation_and_in_no_room"),

    # ── the delivered card's pull request (the record's rows) ───────────────────────────────────
    ("the model never asks for the pull requests of its finished jobs", "beeverforge/product/model.py",
     "    _pull_requests_of_finished(name, finished)\n",
     "    pass\n",
     "tests/test_a_delivered_cards_pull_request_reaches_the_role.py"),
    ("the card number is compared as typed, `#58` and `58` two cards", "beeverforge/product/model.py",
     '        urls = found.get(canonical_ref(row.get("issue")))\n',
     '        urls = found.get(str(row.get("issue") or ""))\n',
     "tests/test_a_delivered_cards_pull_request_reaches_the_role.py"),
    ("a delivered job is not given the pull request its record kept", "beeverforge/product/model.py",
     '            row["pr_urls"] = urls\n',
     '            pass\n',
     "tests/test_a_delivered_cards_pull_request_reaches_the_role.py"),
    ("the card does not read a pull request the job row itself carries", "beeverforge/product/model.py",
     '        for source in (job.get("action") or {}, job.get("detail") or {}, job):\n',
     '        for source in (job.get("action") or {}, job.get("detail") or {}):\n',
     "tests/test_a_delivered_cards_pull_request_reaches_the_role.py"),
    ("the record's card is read from `issue`, which the record does not have", "beeverforge/product/model.py",
     '        issue = canonical_ref(rec.get("ticket") or rec.get("issue"))\n',
     '        issue = canonical_ref(rec.get("issue"))\n',
     "tests/test_a_delivered_cards_pull_request_reaches_the_role.py"),
    ("an empty pr_url of the record's last row counts as the pull request", "beeverforge/product/model.py",
     '        if issue in missing and url and url not in found.setdefault(issue, []):\n',
     '        if issue in missing and url not in found.setdefault(issue, []):\n',
     "tests/test_a_delivered_cards_pull_request_reaches_the_role.py"),
    ("a job that already names its pull request is read again", "beeverforge/product/model.py",
     '    missing.discard("")\n    if not missing:\n        return\n',
     '    missing.discard("")\n',
     "tests/test_a_delivered_cards_pull_request_reaches_the_role.py"),
    ("a record that cannot be read stops the model", "beeverforge/product/model.py",
     '    except Exception as exc:  # noqa: BLE001 — without the record the card says what the engine said\n',
     '    except ZeroDivisionError as exc:  # noqa: BLE001\n',
     "tests/test_a_delivered_cards_pull_request_reaches_the_role.py"),
]
