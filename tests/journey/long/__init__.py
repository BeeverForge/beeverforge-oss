"""THE LONG JOURNEY (#21): a candidate installed by its own `install.sh` and driven, on a real model,
through the main journey against the synthetic product. `make e2e-journey CANDIDATE=<tag|commit>`.

    core.py       stages, checks, the wall-time budget, and the run that plays them
    world.py      the one door to the machine: commands, HTTP, the clock — what a test doubles
    install.py    the candidate, its installation of the run's own, and its removal
    platform.py   the operator's CLI, the platform's readers, the judge and the phrasing model
    requester.py  the synthetic person: a goal, a language, scripted decisions, and their door
    stages.py     the main journey (`STAGES`): a later stage is one more object in the list
    report.py     the one page per run, redacted
    rubric.md     what the judge is asked, versioned

A maintainer's guide is docs/long-journey.md. Not the fixed journey of `tests/journey/`, which
asks no model."""
