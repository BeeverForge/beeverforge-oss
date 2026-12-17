"""Search by meaning says when it cannot run, and the `embed` extra holds the set that runs.

Run:  .venv/bin/python tools/mutate.py tools/mutations/search_by_meaning_says_when_it_cannot_run.py

THE CLAIMS:

  1. A model that is configured and verified, but that the installed library cannot run, is
     `broken` — never `semantic` — so the doctor's `product_search` line is a FAIL with the reason,
     not "on" over an index that answers by exact words.
  2. The `embed` extra pins the library AND the two readers it builds a model with exactly: a
     range on `tokenizers` is how a rebuilt image took a release the library could not read.

NOT HERE, AND WHY: the toy model inside `LocalRow.library_works` is proved by
`test_the_installed_pair_can_build_and_run_a_static_model` and the refusal's wording by
`test_a_library_that_cannot_run_a_model_is_refused_with_the_versions`; both skip by name where the
`embed` extra (and `numpy`, `tokenizers`) is not installed, which is the `dev` install this plan was
written on, so a row aimed at them could only print GREEN over a skip.
"""

TEST = "tests/test_the_doctor_says_how_the_product_reads.py"

PAIR = "tests/test_the_embed_pair_works.py"

REGISTRY = "beeverforge/adapters/embed/registry.py"
DOCTOR = "beeverforge/doctor.py"
PYPROJECT = "pyproject.toml"

MUTATIONS = [
    # ── 1. a model the library cannot run is broken, and the doctor says so ─────────────────────
    ("the readiness never asks whether the installed library can run the model", REGISTRY,
     "    try:\n        LocalRow.library_works()\n    except EmbedderUnavailable as exc:\n"
     "        return \"broken\", str(exc)\n",
     ""),

    ("a broken search is reported by the doctor as on", DOCTOR,
     "    if state.search == \"broken\":\n", "    if False:\n"),

    # ── 2. the extra holds the set that runs ───────────────────────────────────────────────────
    ("the library's tokenizer is left to a range again", PYPROJECT,
     "    \"tokenizers==0.23.3\",\n", "    \"tokenizers>=0.20\",\n", PAIR),

    ("the library's weights reader is not pinned with it", PYPROJECT,
     "    \"safetensors==0.8.0\",\n", "", PAIR),
]
