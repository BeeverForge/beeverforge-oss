"""A card naming a workflow path is marked at validation, proven by breaking each guard.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/1127_a_card_naming_a_workflow_is_marked_at_validation.py

  1. A glob or a directory form is a workflow path too.
  2. A path under another directory (`docs/.github/workflows/x.yml`) is not one.
  3. A sentence's closing dot is not part of the path.
  4. Called unbound, the validation never touches `self`.
  5. A run's mark is reset, so a second run does not inherit the first's.
  6. The mark is a field of the runner, there before any validation.
"""

TEST = "tests/test_a_card_naming_a_workflow_is_marked_at_validation.py"
FORGETS = "test_a_runner_starts_with_no_workflow_named_and_a_second_run_forgets_the_first"
SRC = "beeverforge/orchestrator/machine.py"
PATTERN = ('_WORKFLOW_PATH = re.compile(r"(?<![\\w./-])\\.github/workflows'
           '(?:/(?:[\\w./*-]*[\\w*-])?)?")')

MUTATIONS = [
    ("a glob is not read (only a plain name)", SRC, PATTERN,
     '_WORKFLOW_PATH = re.compile(r"(?<![\\w./-])\\.github/workflows/[\\w./-]*[\\w-]")',
     TEST + "::test_a_glob_or_a_directory_form_names_the_workflows_too"),

    ("a glob form does not mark the card at validation", SRC, PATTERN,
     '_WORKFLOW_PATH = re.compile(r"(?<![\\w./-])\\.github/workflows/[\\w./-]*[\\w-]")',
     TEST + "::test_a_glob_form_marks_the_card_at_validation"),

    ("another directory's workflow path is matched", SRC,
     '(?<![\\w./-])\\.github', '\\.github',
     TEST + "::test_a_path_that_only_contains_the_directory_is_not_a_workflow_path"),

    ("the sentence's closing dot is part of the path", SRC,
     "(?:[\\w./*-]*[\\w*-])?)?\")", "(?:[\\w./*-]*[\\w*.-])?)?\")",
     TEST + "::test_a_path_ends_without_the_sentence_dot_and_a_name_keeps_its_own_dots"),

    ("the validation touches self when called unbound", SRC,
     "        if self is None:\n            return\n", "",
     TEST + "::test_the_validation_called_unbound_does_not_touch_self"),

    ("a run keeps the mark of the run before it", SRC,
     "        self._workflow_named = named  # reset",
     "        self._workflow_named += named  # reset",
     TEST + "::" + FORGETS),

    ("the mark is not a field of the runner", SRC,
     "    _workflow_named: list[str] = field(default_factory=list, init=False, repr=False)\n", "",
     TEST + "::test_a_constructed_runner_has_the_field_before_any_validation"),

    ("the strip names a file twice", SRC,
     "        self._stripped_workflows = known | set(fresh)",
     "        self._stripped_workflows = known | set(fresh)\n"
     "        self._emit(ticket, \"warning\", \"again\")",
     TEST + "::test_criterion_three_only_the_strip_catches_what_validation_missed"),
]
