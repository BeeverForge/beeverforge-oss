"""A job stopped while opening its pull request is resumed at that step (#952).

Each row puts back a way the card is paid for twice, or opens what nobody reviewed.

    python tools/mutate.py tools/mutations/952_a_resume_opens_the_pull_request_that_was_ready.py
"""

TEST = "tests/test_a_resume_opens_the_pull_request_that_was_ready.py"
WORKFLOW_TEST = "tests/test_a_service_that_did_not_answer_is_tried_again_by_the_factory.py"
MACHINE = "beeverforge/orchestrator/machine.py"
WORKFLOW = "beeverforge/runtime/temporal/workflow.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
BOX = "beeverforge/runtime/boxed_job.py"

MUTATIONS = [
    ("the refusal is raised again, and what the attempt found is lost with it", MACHINE,
     "            if result.pr_url:\n                raise  # it is open",
     "            if True:\n                raise  # it is open"),
    ("a failure after the pull request is open is held as one nobody opened", MACHINE,
     "            if result.pr_url:\n                raise  # it is open",
     "            if False:\n                raise  # it is open"),
    ("a person's stop at that step is held as a refusal of the forge", MACHINE,
     "        except Exception as exc:\n            if result.pr_url:\n",
     "        except BaseException as exc:\n            if result.pr_url:\n"),
    ("the resume builds, validates and reviews the finished change again", MACHINE,
     "            if finished is not None and self._still_as_reviewed(ticket, ws, finished):\n",
     "            if False:\n"),
    ("a branch somebody pushed to is proposed as the one that was reviewed", MACHINE,
     "self._head(ws) == finished.head\n", "True\n"),
    ("a card edited since is proposed with the review of the old one", MACHINE,
     "                and endings.digest(ticket) == finished.card)\n", "                )\n"),
    ("a person's decision is dropped on the way to the pull request", MACHINE,
     "        if self._decision or any(c.instructs for c", "        if any(c.instructs for c"),
    ("the words of who asked for the card are dropped", MACHINE,
     "any(c.instructs for c in _said_since(self._said_since))", "False"),
    ("anybody's remark has the card built again", MACHINE,
     "any(c.instructs for c in _said_since(self._said_since))", "bool(self._said_since)"),
    ("the resume starts from the base when the attempt to open it was lost", MACHINE,
     "resume_handle or (_FROM_THE_FORGE if finished is not None else None)", "resume_handle"),
    ("a try that stops before the pull request forgets the change it was to open", MACHINE,
     "        extra.setdefault(\"finished\", getattr(self, \"_left_to_open\", None))\n", ""),
    ("a pause before the pull request forgets the change it was to open", MACHINE,
     "        finished = getattr(self, \"_left_to_open\", None)\n"
     "        self._left_to_open = None\n",
     "        finished = None\n        self._left_to_open = None\n"),
    ("a run that builds the card again still says the old change is left to open", MACHINE,
     "            self._left_to_open = None\n", ""),
    ("the hold's own Resume starts from the base", MACHINE,
     "            JobState.ON_HOLD, branch=branch, resume_handle=_FROM_THE_FORGE,\n"
     "            validations=result.validations, review=result.review,\n",
     "            JobState.ON_HOLD, branch=branch,\n"
     "            validations=result.validations, review=result.review,\n"),
    ("the workflow does not remember what is left to open", WORKFLOW,
     "                    finished = result.finished\n", "", WORKFLOW_TEST),
    ("the next run is not told what is left to open", WORKFLOW,
     "                finished=finished,\n", "", WORKFLOW_TEST),
    ("a try that only opens a pull request waits as one that pays for a pass", WORKFLOW,
     " or parked.finished is not None:\n", ":\n", WORKFLOW_TEST),
    ("a remote box is sent more than a variable carries", ACTIVITIES,
     "    if len(whole) > SAID_ENV_MAX_CHARS:\n", "    if False:\n"),
    ("a remote box does not read what it was sent", BOX,
     "        finished=_finished(env.get(\"BEEVERFORGE_FINISHED\")),\n", ""),
    ("the finished change carries the account and notes the body already quotes", MACHINE,
     "                \"agent_account\": \"\", \"agent_account_chars\": 0,\n"
     "                \"pr_notes\": None, \"pr_notes_chars\": 0,\n", ""),
    ("a resumed finished change reports the first attempt's cost rows again", MACHINE,
     "        self._agent_runs: list[AgentRunMetric] = []\n"
     "        self._spent_before = _the_earlier_cost(finished)\n",
     "        self._agent_runs: list[AgentRunMetric] = (\n"
     "            list(finished.result.agent_runs) if finished is not None else [])\n"
     "        self._spent_before = _the_earlier_cost(finished)\n"),
    ("a finished change drops the cost rows of the attempt that spent it", MACHINE,
     "            result=result.model_copy(deep=True, update={\n"
     "                \"agent_runs\": list(getattr(self, \"_agent_runs\", [])),\n",
     "            result=result.model_copy(deep=True, update={\n"
     "                \"agent_runs\": [],\n"),
    ("a mend of a finished change that did not finish pushes its partial edits over it", MACHINE,
     "        if kept is None and finished is not None:\n",
     "        if False:\n"),
]
