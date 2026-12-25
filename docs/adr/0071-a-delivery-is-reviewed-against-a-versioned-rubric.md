# ADR 0071 — A delivery is reviewed against a versioned rubric, and each review says which

- **Status:** Accepted (implemented with #18)
- **Date:** 2026-12-25
- **Relates to:** ADR-0001 D-5 (the independent reviewer), ADR-0054 (a rubric scored by a judge and
  decided by code), ADR-0058 (a product's override in the repository it already keeps).

## Context

The delivery reviewer returned a decision and a number from 0 to 100 with nothing saying what the
number measured. A product could not adjust the criteria, and nobody could tell which criteria an
earlier attempt had used.

## Decision

**D1. A default rubric ships in `org_defaults/review/rubric.yaml`:** `requirement_fulfilment`
(weight 4), `supporting_evidence` (3), `scope_adherence` (2) and `security` (1), each anchored at the
levels 0 to 4.

**D2. The reviewer gives levels, and code computes the score.**
`score = round(100 × Σ weight × level / (4 × Σ weight))`, half rounded up. The reviewer's answer
keeps its shape and gains `dimensions`. The score is computed only when every criterion of the rubric
was given one level from 0 to 4; a partial scoring is none, the reviewer's own number stands and the
record says `score_source: reviewer`. The reviewer's own number is kept as `model_score` otherwise.
`score` stays an integer from 0 to 100.

**D3. A rubric decides the score and nothing else.** The verdict is still the one
`review/evidence.py::settle` computes: `rejected` when a criterion failed or an in-scope finding is
high or critical, otherwise the reviewer's word; a criterion is executed only by a gate that passed.
No threshold reads the score. A rubric has no key that names a gate, a decision or a prompt, unknown
keys are refused, each text is one line of at most 300 characters, and the prompt fences the whole
rubric as data.

**D4. One override: `review/rubric.yaml` in the product's context repository.** It replaces the
default whole, must keep the four default criteria (anchors and weights are its own, weights from 1
to 10) and may add up to four. Precedence is the override, then the default. A product edits it by a
commit and goes back by reverting it.

**D5. An override that cannot be used reviews nothing.** Invalid, over 32,000 bytes or not a regular
file: the reviewer is not asked, the review is one
that did not complete, and the card holds for a person with the file, the commit and the reason. The
default is never put in its place, since that would approve against criteria the product did not
choose. A context repository that cannot be read is another case: nobody can tell whether it has an
override, and a run already goes on without its documents. The default is in force, the journal warns,
and the record's source says `default (<repository> unread)`. A rubric decides only the score, so
this admits no merge an override would have held.

**D6. The rubric is pinned when the attempt begins.** A run that starts an attempt reads it from the
context repository as lent to it. A resume, a repair, a person's pass and a review read again take
the pinned one, kept in `rubrics.json` in the product's state directory.

**D7. Each review records it:** `rubric_id`, `rubric_version`, `rubric_hash` (sha256 of the file),
`rubric_source`, `rubric_revision` (the context commit; the platform's version for the default),
`dimensions`, `score_source` and `model_score`, on the job's result and on the journal's `review`
line (there each criterion's level; its evidence stays with the job's result), and shown on the
pull request, the panel and the Tech Lead's line. A review stored before this
reads as it did and shows the rubric as unavailable.

**D8. Calibration.** `beeverforge/review/calibration_cases.yaml` holds one example of each kind: valid
delivery, unmet requirement, unsupported evidence, missing verification, out-of-scope change,
ambiguous requirement. CI checks them with written readings. `make eval-review` asks the configured
reviewer, which spends tokens, and reports mistaken approvals, mistaken rejections and inconclusive
outcomes apart, with the rubric, harness and model. A maintainer reviews every change to the cases.
The live runs kept, with what they do not show, are in
[`tests/fixtures/review_calibration/`](../../tests/fixtures/review_calibration/README.md).

## Consequences

- Scores before and after this decision, and scores of different rubrics, are not comparable.
- A broken override stops reviews of that product until it is fixed.
- The anchors reach the model, so a product's words can change which level it gives and how it reads
  its findings. What the platform checks by itself cannot be changed that way; a model's judgement can.
- The pin is a file of the machine that runs the job. Where a later pass runs on a machine without
  it, the rubric is read again from the commit the run was lent.

## Not decided here

A jury of reviewers, thresholds on the score, automatic tuning, and an editor in the browser.
