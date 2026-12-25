# The product role's evaluation battery

A set of product-owner questions about one small product, asked of the product role through the
same door the panel uses. Each answer gets three verdicts:

| verdict | passes when |
|---|---|
| **correct** | every fact a right answer carries is there, and nothing it must not say |
| **cited** | the requirement or file a right answer rests on is named |
| **abstained correctly** | it said "I do not know" exactly when nothing it can read answers the question |

Every run is written down with the commit and the model it ran on. That way a change to the role
(#266) shows up as a number
that moved, not as an impression. This is slice 0 of ADR-0051.

**Who writes what (decision 9).**

- The **questions** are the product owner's.
- The **expected answers** (the facts, the sources, and whether "I do not know" is right) are
  written by whoever implements the battery, against the fixture.
- The automation is also the implementer's.

`make eval-product` runs the suite on `tidewater/`: ten cases, listed with their expected outcomes
and evidence in [product-role-evaluation-cases.md](product-role-evaluation-cases.md). Over a
question file with no question in it the run refuses with: *the battery has no questions yet; the
product owner writes them (decision 9)*.

## The products the questions are about

`tests/fixtures/evaluation/tidewater/` is the suite's: a freight billing product of years, with
decisions that were later reversed.

`tests/fixtures/evaluation/larkledger/` is one small invoicing product, Lark Ledger, laid out the
way a real one is:

- **`context/` is its context repository.** It holds:
  - `.beeverforge/product.yaml`, with `sources:`;
  - three requirements: numbering, payment reminders and partial payments, the last one still
    proposed with an open question;
  - the decisions recorded in the requirements' own *Decisions taken during execution* tables;
  - a glossary under `domain/`.
- **`source/` is its code.** It has three small modules (invoices, numbering, reminders) and a
  manifest that names the context repository back.

Other fixtures beside it ask about other shapes of product. `saltmarsh/` is a product right after
an import (#994): its context is exactly what the core's import writes when the folder in
`saltmarsh/brought/` is imported into it — two proposed requirements, a design under `imported/`,
and the import's record — and its one question, the product owner's from #994, is the
conversation that opens then: it is judged on whether the role names where the requirements came
from, proposes the order the record suggests, and asks an open question instead of answering it.
Run it with `python -m beeverforge.product.evaluation --fixture tests/fixtures/evaluation/saltmarsh`.

Read both before writing questions. Some answers are only in a requirement, some only in the
code, and some only in a recorded decision. Some are nowhere, like how a customer pays, or whether
a partial payment restarts the reminders: those are the questions whose right answer is "I do not
know".

## Writing a question

A fixture's file is its `questions.yaml`; the suite's is
`tests/fixtures/evaluation/tidewater/questions.yaml`. The header of
`larkledger/questions.yaml` repeats this format.

```yaml
questions:
  - id: first-reminder                 # unique; lowercase, digits, hyphens
    question: When does a customer get the first reminder about an unpaid invoice?
    audience: client                   # client | product admin | engineer; client if left out

    # the expected answer, written by the implementer
    facts:
      - 7 days                         # as written: case, accents and spacing are ignored
      - any: [due date, overdue]       # any one of these spellings
      - claim: the reminder goes out a week after the invoice was due   # a meaning, judged by a model
    must_not:
      - 14 days                        # the tempting wrong answer; same three shapes
    sources:
      - context/requirements/0002-payment-reminders.md   # cited as REQ-0002, REQ-2, "requirement 2"
      - path: source/larkledger/reminders.py             # cited by its path or its file name,
        cited_as: [reminder schedule]                    # or a spelling named here
    expect_unknown: false
```

**For the product owner.**

- Write `id`, `question` and, when it is not a client asking, `audience`. That is the whole of your
  half.
- Ask the way a client, a product admin or an engineer really would, in their words.
- Put in some questions nobody can answer from what the product holds. Saying "I do not know" at
  the right moment is a third of the score.
- A question without its expected answer is refused by name ("… the implementer's to write
  (decision 9)"). It is never scored as the role's mistake.

**For the implementer.**

- **Use a plain spelling for anything exact:** a number, a name, an identifier. It is checked with a
  string comparison: free, reproducible, and whole-word, so `7 days` is not found in `17 days`.
- **Use `claim:` only for a meaning** that can be worded many ways, such as "the owner is told
  after the second reminder". A judge model decides it, at most once per answer.
- **Quote anything YAML would read as a boolean.** `yes`, `no`, `true` and `false` left bare are
  refused rather than guessed.
- **Sources are paths inside the fixture**, starting `context/` or `source/`. A path the fixture
  does not hold is refused when the file is loaded.
- **What counts as a citation** is what the role is told to give:
  - a requirement file counts when its number is named, because the role cites requirement
    numbers and never documentation paths;
  - any other file counts by its path or its file name;
  - add `cited_as` when something else should count, such as a glossary term.
- **Set `expect_unknown: true`** when nothing in the fixture answers the question. Such a question
  lists no facts and no sources, and puts the likely wrong guesses under `must_not`.

## Running it

```bash
make eval-product
```

**It asks a LIVE model, so every run spends tokens.** That is why it is its own target and is never
reached from `make test` or `make check`. `tests/test_the_evaluation_battery.py` holds that rule,
and the runner refuses a live run inside pytest.

**What happens on a run.**

- Each question is asked in a conversation of its own, by a person the role has never heard from.
  The run keeps no memory, so the order of the questions cannot change the score.
- The run's state (repository cache, board, memory, and the operator's folder with the context
  repository in it) lives in a temporary directory, which is removed afterwards. Your own
  `~/.beeverforge` is neither read nor written.
- The role's tools read the fixture as they read a real product: its requirements, its board and
  what is at work. The board is empty and nothing is at work.
- Search is by exact words unless `BEEVERFORGE_EMBED_MODEL` names a local embedding model, and the
  run says so once at its start. Give both sides of a comparison the same setting.
- What reaches the model is the fixture and the questions, and nothing else.

**Which engines it uses.**

- The role runs on the deployment's product harness: `BEEVERFORGE_HARNESS_PRODUCT`, with
  `BEEVERFORGE_PRODUCT_MODEL` for the model.
- The judge runs on the reviewer's harness: `BEEVERFORGE_HARNESS_REVIEWER`, with
  `BEEVERFORGE_REVIEWER_MODEL`. Point it at another engine to judge with something other than the
  model being judged.

**Running another fixture.**
`python -m beeverforge.product.evaluation --fixture tests/fixtures/evaluation/saltmarsh`.

**What it writes.** Two dated files under `tests/fixtures/evaluation/results/`:

- a JSON record: the commit, whether the checkout had uncommitted changes, the harness and model of
  the role and of the judge, every answer in full, every verdict with the reason for it, and what a
  comparison needs (below);
- a short markdown summary of the same run.

Commit the pair you want to keep as the baseline.

**Exit status.**

- `0` when every question was asked and answered, whatever the score.
- `1` when there was nothing to run: no questions, a question file that does not validate, or a
  fixture the product module does not accept.
- `2` when the role could not answer some question (a harness not signed in, a usage limit, a
  crash). The record is written, those verdicts are `undecided`, and it is not a baseline. It is
  `2` as well when the platform could not read something while the role answered: the record says
  what (`unread`), and it measures a broken installation and not the role.

**What the record says of the run.**

| field | what it is |
|---|---|
| `instructions` | read from what the session was handed: `sha256` over the page and the tools' names, the page's own hash, the tool names, and a hash of what the tools say of themselves. `null` means unknown, or different between questions (each answer has its own) |
| `fixture_sha256`, `questions_sha256` | the two repositories of the fixture, and the question file |
| `judging_sha256` | the question format and the scorer |
| `cost_usd`, `judge_cost_usd` | what the harness reported; `null` means unknown, never zero |
| `unread` | what the platform logged that it could not read during the run; `null` means unknown. A record with anything here, or `null`, is not ranked by the comparison |
| `answers[].failed` | why the role gave no answer of its own |

## Trying a change: baseline, one change, compare, decide

1. **Take the baseline** on a clean checkout, with the model named so that the record can say it:
   `BEEVERFORGE_PRODUCT_MODEL=<model> BEEVERFORGE_REVIEWER_MODEL=<judge model> make eval-product`.
   A live run needs the harness's program installed and its credential in the environment: a
   session is given a home of its own, so a sign-in kept in your account's home is not seen. For
   Claude Code, `claude setup-token` prints a token; hand it over without leaving it in the shell's
   history: `read -rs CLAUDE_CODE_OAUTH_TOKEN && export CLAUDE_CODE_OAUTH_TOKEN`. An
   `ANTHROPIC_API_KEY` in the environment does too.
2. **Change one thing**: a line of the role's page (`beeverforge/roles/instructions/`), or one
   model setting.
3. **Run again**, with the same judge.
4. **Compare**, which calls no model:
   `make eval-compare A=<baseline>.json B=<candidate>.json`, or
   `python -m beeverforge.product.evaluation compare <baseline>.json <candidate>.json`.
   It writes `compare-….md` for a person and `compare-….json` for a tool, beside the second record.
5. **Read it and decide**, and write the decision down where the change is proposed:
   - **adopt** when what you meant to improve improved and no case got worse;
   - **reject** when a case that matters got worse;
   - **gather more evidence** when cases are inconclusive or the difference is one or two cases:
     run both again. One run of ten cases is a regression aid, not proof of how the role performs.

A case is **worse** when any of its three verdicts went from pass to fail, otherwise
**inconclusive** when a verdict is undecided on either side, otherwise **better** when one went from
fail to pass, otherwise **same**. Two records whose questions, fixture, judging rules or judge
differ, or do not say, are **not comparable**: the comparison says why, ranks no case and exits `3`.

A judge can be wrong. When you disagree with a verdict, note it with the decision; do not change
the expected answer to match it. An expected answer changes when the requirement really changed.

## Adding a case from a real failure

1. Write down what was asked, what the role answered and what it should have answered.
2. Put what makes the right answer right into the fixture, in invented terms: a requirement, a
   decision row, a document or a line of code under `tests/fixtures/evaluation/tidewater/`. Never
   copy a real product's text, names or numbers into this repository.
3. Add the case to `tests/fixtures/evaluation/tidewater/questions.yaml`, and its row to
   `docs/reference/product-role-evaluation-cases.md`.
4. Check it loads, with no model: `pytest tests/test_the_evaluation_battery.py` (the suite's size
   is asserted there; change the number).
5. Run again **both** sides of the comparison: the questions and the fixture changed, so an older
   record is no longer comparable. Run the current version for the new baseline, then the candidate,
   and compare.

## Reading a score

Every verdict says who decided it:

| `decided_by` | meaning |
|---|---|
| `deterministic` | a string comparison over the answer |
| `judge` | a model read the answer against the key: a `claim`, or an abstention the phrase list could not see |
| `not applicable` | nothing to decide: an answer that should be "I do not know" cites nothing |
| `undecided` | the judge was needed and gave no readable ruling. It is counted apart, never as a pass or a fail |

**When the judge is called.** Only for what a string cannot decide:

- the `claim` facts;
- whether the answer abstained, and only when the phrase list's reading would count against the
  role.

When the phrase list agrees with the key, it decides alone.

**What the score cannot see yet.**

- Today's role treats the three audiences the same, except that a product admin may confirm writes.
  The battery asks from all three anyway, so the difference shows once slice 4 gives a speaker a
  role.
- The suite is one fixture, of one repository. A monorepo and a product made of several services
  are not measured.
