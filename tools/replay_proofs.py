"""Replay the proof rule on cards that reached their merge — model-free (proof at the source).

WHAT IT ANSWERS, per card: the proof the start check would write for each criterion and why; the
"how it ends" line it would say on the card; whether the card would have started, and if not which
criterion stopped it and why; and what the merge decision would have been had every gate passed.
Then the totals the rule is judged by: of the cards that were HELD at their merge, how many merge by
themselves, how many are stopped at the start, how many wait for a person step declared at the
start; of the cards that MERGED, how many would have been kept from starting (a false hold: must be
0) or would no longer merge by themselves; and every criterion the classifier left undecided,
verbatim, so the rule can be judged.

NOTHING IS ASKED OF A MODEL, A FORGE OR A TRACKER: the cards and the projects are read from files.
The review is not run again: each reading is taken as read and met by it, and every gate as
passed — what is replayed is the rule, not a model's next reading.

    python tools/replay_proofs.py CARDS.json --projects PROJECTS.json [--merges MERGES.json]
                                  [--out REPLAY.md]

CARDS.json is a list of cards, or `{"cards": [...], "projects": {...}}`. A card:

    {"project": "shop", "card": "12", "title": "...", "raw": "<the card's body>",
     "criteria": [{"text": "...", "verified_by": ""}],
     "outcome": "merged" | "held", "held_said": ["what the card was told at the merge"],
     "merge": {"tests_changed": true | false | null, "review": "approved" | "rejected" | null,
               "tests": ["tests/test_x.py", ...] | null, "named": {"1": ["tests/test_x.py"]}}}

`raw` is optional (the title, the objective and the front matter are read from it); `criteria`, when
given, are the card's criteria as they were. `merge` is optional: a test proof with
`tests_changed` unknown is answered for both cases.

EACH CRITERION NAMES ITS TEST (2026-12-13), and no past card's builder was asked to: `tests` are the
test files its merged head is known to hold, and `named` the test of each criterion where somebody
has read which one it is. The replay answers BOTH rules: the merge as it was decided per card, and
what the per-criterion rule adds — which criteria have a name already (`named`, or the file the card
itself names), which of those names are not there, whether a gate runs them, and so whether a
builder that names nothing more would be asked for one more pass.

PROJECTS.json maps a project's name to what its manifest declares:

    {"shop": {"gates": ["test: pytest -q", "lint: ruff check ."], "watch": "deploy-main",
              "merge_policy": "auto", "docs": ["docs"]}}

`watch` is the watched pipeline (`post_merge_deploy.workflow`), or null when none is declared.
`artefacts`, optional, is whether the project's forge can list what a run of it published (GitHub
and Azure DevOps can): a criterion that only says a run publishes a file it names is then seen after
the merge, in that run; absent, it is decided as for a forge that cannot.

MERGES.json, optional, says what happened at a card's merge where the cards file does not:
`{"shop#12": {"tests_changed": true}}`, merged over each card's `merge`.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

from beeverforge.adapters.tracker.parse import parse_ticket_body
from beeverforge.contracts import ValidationResult
from beeverforge.contracts.criteria import (
    AFTER_MERGE,
    BECAUSE,
    MANUAL_VERIFY,
    TEST,
    is_a_test_path,
    leaves_no_room_for_a_test,
    test_gates,
)
from beeverforge.contracts.handover import in_the_file
from beeverforge.contracts.run import NamedTest
from beeverforge.contracts.ticket import AcceptanceCriterion
from beeverforge.product import readiness as r
from beeverforge.review.plan import (
    NAMED_MISSING,
    NAMED_NOT_RUN,
    NO_TEST,
    NOT_NAMED,
    TESTS_UNREAD,
    verify,
)

#: How each reason a proof was decided reads in the table.
_BECAUSE_SAID = {
    "declared": "named by its writer",
    "unrecognised": "its writer named something that is not a proof",
    "a-test-is-named": "the criterion names the test that proves it",
    "behaviour": "about behaviour",
    "the-document": "about what the document it delivers holds",
    "document-card": "on a card that delivers a document, it names no behaviour",
    "code-card": "on a card that delivers code (no word of it points elsewhere)",
    "documents-only": "the card delivers only documents",
    "the-run-after": "only the watched run on the default branch shows it (it goes green, it "
                     "deploys)",
    "what-the-run-does": "NEEDS A FAILING CHECK IN THE PIPELINE: it claims what a run does or "
                         "leaves, which a green run alone does not prove",
    "the-artefact": "only that a run publishes a file it names: the watch looks for it in the run",
    "said-in-words": "the card's own words ask for that proof",
    "the-files-it-changes": "it limits which files change: read off the change",
    "about-a-file": "the card changes only configuration or documents, and it says what a file "
                    "holds",
    "judgement": "asks for a person's judgement",
}
assert set(_BECAUSE_SAID) == set(BECAUSE), "every reason a proof is decided reads in the table"

#: The kinds of a start-check problem this design decides; the others are rules it leaves as they
#: were, said apart so the replay is judged on its own rule.
_THIS_RULE = frozenset({r.NO_PROOF, r.NO_CHECK, r.PROJECT_GAP, r.MANUAL_UNACCEPTED})

#: What each card ends as, for the totals.
MERGES = "merges by itself"
MERGES_IF_A_TEST = ("merges by itself if its change adds or changes a test (not in the evidence); "
                    "else after one repair pass that adds it")
MERGES_AFTER_REPAIR = ("merges by itself after one repair pass that adds the test its change "
                       "lacked (or the operators are told)")
STOPPED = "stopped at the start"
PERSON = "waits for a person step declared at the start"
HELD_OTHER = "held at the merge for another reason"
VERDICTS = (MERGES, MERGES_IF_A_TEST, MERGES_AFTER_REPAIR, STOPPED, PERSON, HELD_OTHER)


@dataclass
class Replayed:
    """One card, replayed."""

    project: str
    card: str
    title: str
    outcome: str
    held_said: str
    rows: list[tuple[int, str, str, str]] = field(default_factory=list)  # n, proof, why, text
    ignored: list[tuple[int, str]] = field(default_factory=list)
    ends: str = ""
    started: bool = True
    stopped: list[str] = field(default_factory=list)
    suspected: list[str] = field(default_factory=list)
    other_rules: list[str] = field(default_factory=list)
    decision: str = ""
    verdict: str = MERGES
    #: the per-criterion rule's own answer (`_per_criterion`), and how many criteria it is about
    naming: str = ""
    asked: int = 0
    undecided: list[tuple[int, str, str]] = field(default_factory=list)


def _cards_and_projects(cards_path: Path, projects_path: Path | None) -> tuple[list, dict]:
    loaded = json.loads(cards_path.read_text(encoding="utf-8"))
    cards = loaded.get("cards", []) if isinstance(loaded, dict) else loaded
    projects = dict(loaded.get("projects", {})) if isinstance(loaded, dict) else {}
    if projects_path is not None:
        projects.update(json.loads(projects_path.read_text(encoding="utf-8")))
    return list(cards), projects


def _ticket(card: dict):
    ticket = parse_ticket_body(id=f"#{str(card.get('card') or '').lstrip('#')}",
                               title=str(card.get("title") or ""),
                               body=str(card.get("raw") or ""), repo="replay")
    given = card.get("criteria")
    if isinstance(given, list) and given:
        ticket = ticket.model_copy(update={"acceptance_criteria": [
            AcceptanceCriterion(text=str(c.get("text") or ""),
                                verified_by=str(c.get("verified_by") or "") or None)
            for c in given if isinstance(c, dict)]})
    return ticket


def _requester(ticket) -> str:
    import re

    found = re.search(r"^requester:\s*\"?([^\"\n]+)\"?\s*$", ticket.raw or "", re.MULTILINE)
    return found.group(1).strip() if found else ""


def replay(card: dict, project: dict) -> Replayed:
    """One card: its proofs, how it ends, whether it starts, and its merge with every gate
    passed."""
    ticket = _ticket(card)
    folders = tuple(project.get("docs") or r.DOCS_FOLDERS)
    gates = list(project.get("gates") or [])
    watch = project.get("watch") or None
    policy = str(project.get("merge_policy") or "auto")
    out = Replayed(project=str(card.get("project") or ""), card=str(card.get("card") or ""),
                   title=str(card.get("title") or ticket.title),
                   outcome=str(card.get("outcome") or ""),
                   held_said=" ".join(" ".join(card.get("held_said") or []).split()))
    inside = project.get("artefacts") if watch is not None else False
    decided = r.proofs_of(ticket, folders, artefacts=inside)
    for n, (criterion, d) in enumerate(zip(ticket.acceptance_criteria, decided, strict=True), 1):
        text = " ".join(criterion.text.split()).removeprefix("[ ] ").removeprefix("[x] ")
        out.rows.append((n, d.proof.spelled if d.proof else "UNDECIDED",
                         _BECAUSE_SAID.get(d.because, d.because), text))
        if d.ignored:
            out.ignored.append((n, d.ignored))
        if d.proof is None:
            out.undecided.append((n, _BECAUSE_SAID.get(d.because, d.because), text))
    problems = r.readiness(ticket, gates=gates, watch=watch is not None, folders=folders,
                           artefacts=inside)
    # WHAT STOPS AT A DOOR, AS THE DOOR READS IT (`readiness.stops_the_start`): what the card
    # declares; what was read off its prose is a suspicion — the card is rehearsed and starts
    stops = [p for p in problems if r.stops_the_start(p)]
    out.stopped = [f"{p.kind}: {p.text}" for p in stops if p.kind in _THIS_RULE]
    out.other_rules = [f"{p.kind}: {p.text}" for p in stops if p.kind not in _THIS_RULE]
    out.suspected = [f"{p.kind}: {p.text}" for p in problems
                     if p.kind in r.START_BLOCKS and not r.stops_the_start(p)]
    out.started = not out.stopped
    requester = _requester(ticket)
    out.ends = r.how_it_ends(ticket, decided, policy=policy, requester=requester,
                             pipeline=watch or "", folders=folders, artefacts=inside)
    if not out.started:
        out.verdict, out.decision = STOPPED, "not started"
        return out
    out.decision, out.verdict = _the_merge(ticket, decided, card, gates, policy, requester,
                                           watch)
    out.naming, out.asked = _per_criterion(decided, card, gates,
                                           files_limited=leaves_no_room_for_a_test(ticket))
    return out


def _per_criterion(decided, card: dict, gates: list[str], *,
                   files_limited: bool = False) -> tuple[str, int]:
    """`(what the per-criterion rule asks of this card, how many criteria it would be asked for)`,
    with every gate passed: each criterion proven by a test is looked for by the name known for it,
    and one with no name is a builder that must give one."""
    merge = card.get("merge") if isinstance(card.get("merge"), dict) else {}
    tests = [n for n, d in enumerate(decided, 1) if d.proof is not None and d.proof.kind == TEST]
    if not tests:
        return "no criterion is proven by a test: the rule asks nothing", 0
    known = merge.get("tests")
    given = {str(k): [str(x) for x in v] for k, v in (merge.get("named") or {}).items()}
    named: list[NamedTest] = []
    for n in tests:
        what = decided[n - 1].proof.what
        for name in given.get(str(n)) or ([what] if is_a_test_path(what) else []):
            # NOT KNOWN IS NOT MISSING: with no listing of the head's tests, a name is unread —
            # except where the change is known to have added none, and the card names a NEW test
            found = (in_the_file(name)[0] in known if isinstance(known, list) else
                     False if merge.get("tests_changed") is False else None)
            named.append(NamedTest(criterion=n, test=name, found=found))
    validations = [ValidationResult(name=g.partition(":")[0].strip(),
                                    command=g.partition(":")[2].strip() or g, exit_code=0,
                                    passed=True) for g in gates]
    plan = verify([d.spelled for d in decided], validations=validations, named=named,
                  files_limited=files_limited)
    why = dict(plan.not_proven)
    has = {n.criterion for n in named}
    ok = [i + 1 for i, _ in plan.proven if i + 1 in tests and i + 1 in has]
    parts = [f"named and there: {_listed(ok)}"] if ok else []
    for reason, words in ((NAMED_MISSING, "named, and not there"),
                          (NAMED_NOT_RUN, "named, and run by no gate"),
                          (TESTS_UNREAD, "named, and whether it is there is not in the evidence"),
                          (NOT_NAMED, "no name in the evidence")):
        at = [n for n in tests if why.get(n - 1) == reason]
        if at:
            parts.append(f"{words}: {_listed(at)}")
    if files_limited and (bare := [n for n in tests if n not in has]):
        parts.append(f"no test asked for, the card limits the files it changes: {_listed(bare)}")
    asked = [n for n in tests if why.get(n - 1) in (NAMED_MISSING, NAMED_NOT_RUN, NOT_NAMED)]
    ends = ("the builder must name the test of " + _listed(asked) + " in its hand-over, or it is "
            "asked for them in one repair pass" if asked else "nothing more is asked")
    return "; ".join([*parts, ends]), len(asked)


def _the_merge(ticket, decided, card: dict, gates: list[str], policy: str, requester: str,
               watch: str | None) -> tuple[str, str]:
    """What the merge decision would have been with every gate passed."""
    merge = card.get("merge") if isinstance(card.get("merge"), dict) else {}
    tests_changed = merge.get("tests_changed")
    validations = [ValidationResult(name=g.partition(":")[0].strip(),
                                    command=g.partition(":")[2].strip() or g, exit_code=0,
                                    passed=True) for g in gates]
    proofs = [d.spelled for d in decided]
    texts = [c.text for c in ticket.acceptance_criteria]

    # THE REVIEW IS NOT RUN AGAIN: each reading is taken as read and met, each other criterion as
    # not judged — what the replay measures is the rule, not a model's next reading
    from beeverforge.contracts import ReviewResult
    from beeverforge.contracts.review import AcceptanceCheck

    read = ReviewResult(decision="approved", score=90, summary="replayed", acceptance=[
        AcceptanceCheck(criterion=f"{n}. {t}", status="passed" if d.proof is not None
                        and d.proof.kind == "reading" else "unknown")
        for n, (t, d) in enumerate(zip(texts, decided, strict=True), 1)])

    def plan(changed):
        return verify(proofs, criteria=texts, review=read, validations=validations,
                      tests_changed=changed, test_gates=test_gates(gates),
                      files_limited=leaves_no_room_for_a_test(ticket))

    later = [(n + 1, d.proof.what or "run") for n, d in enumerate(decided)
             if d.proof is not None and d.proof.kind == AFTER_MERGE]
    seen = ("; delivered when the watched pipeline " + (f"`{watch}`" if watch else "")
            + " confirms — until then the card says what is still to be seen: "
            + ", ".join(f"criterion {n} ({what})" for n, what in later)) if later else ""
    by_hand = [n + 1 for n, d in enumerate(decided)
               if d.proof is not None and d.proof.kind == MANUAL_VERIFY]
    if by_hand:
        who = requester or "the requester"
        return (f"waits for {who} to verify criteria {_listed(by_hand)} by hand — said at the start"
                f"{seen}", PERSON)
    if policy.lower() == "human":
        return f"a person merges it — the project's policy is human{seen}", PERSON
    if str(merge.get("review") or "").lower().startswith("reject"):
        return "held: the review rejected it (a finding)", HELD_OTHER
    tests = [n + 1 for n, d in enumerate(decided) if d.proof is not None and d.proof.kind == TEST]
    if tests and tests_changed is None and not leaves_no_room_for_a_test(ticket):
        return (f"merges by itself if the change adds or changes a test (criteria "
                f"{_listed(tests)} are proven by a test; whether it did is not in the evidence); "
                f"if it adds none, one repair pass asks for it, then it merges or the operators "
                f"are told{seen}", MERGES_IF_A_TEST)
    verified = plan(bool(tests_changed) if tests else True)
    if verified.not_proven and all(why in (NO_TEST, TESTS_UNREAD)
                                   for _, why in verified.not_proven):
        return (f"one repair pass: the change adds no test for criteria {_listed(tests)}; then "
                f"it merges by itself, or the operators are told{seen}", MERGES_AFTER_REPAIR)
    if verified.undecided:
        return (f"held: criteri{'on' if len(verified.undecided) == 1 else 'a'} "
                f"{_listed([i + 1 for i in verified.undecided])} "
                f"{'has' if len(verified.undecided) == 1 else 'have'} no proof fixed before the "
                f"start (an escape)", HELD_OTHER)
    if verified.holds:
        return f"held: {verified}", HELD_OTHER
    return f"merges by itself{seen}", MERGES


def _listed(numbers: list[int]) -> str:
    return ", ".join(str(n) for n in numbers)


# ── the report ──────────────────────────────────────────────────────────────────────────────────

def _cell(text: str, limit: int = 0) -> str:
    one = " ".join(str(text or "").split()).replace("|", "\\|")
    return one if not limit or len(one) <= limit else one[:limit].rsplit(" ", 1)[0] + "…"


def report(replayed: list[Replayed]) -> str:
    """The replay as Markdown: the table per card, the totals, the undecided criteria verbatim."""
    lines = ["# Proof at the source — the replay", ""]
    lines += ["| card | outcome then | started | how it ends (said at the start) | "
              "merge with every gate passed |", "|---|---|---|---|---|"]
    for c in replayed:
        lines.append(f"| {c.project} #{c.card} | {c.outcome} | "
                     f"{'yes' if c.started else 'NO'} | {_cell(c.ends) or '—'} | "
                     f"{_cell(c.decision)} |")
    lines += ["", "## Totals", ""]
    held = [c for c in replayed if c.outcome == "held"]
    merged = [c for c in replayed if c.outcome == "merged"]
    lines.append(f"Of the {len(held)} held at their merge:")
    for verdict in VERDICTS:
        these = [c for c in held if c.verdict == verdict]
        named = ", ".join(f"{c.project} #{c.card}" for c in these)
        lines.append(f"- {verdict}: {len(these)}" + (f" ({named})" if these else ""))
    kept = [c for c in merged if not c.started]
    lost = [c for c in merged if c.started and c.verdict not in (MERGES, MERGES_IF_A_TEST)]
    lines.append(f"\nOf the {len(merged)} that merged:")
    lines.append(f"- kept from starting (false holds — must be 0): {len(kept)}"
                 + (f" ({', '.join(f'{c.project} #{c.card}' for c in kept)})" if kept else ""))
    lines.append(f"- started and no longer merging by themselves: {len(lost)}"
                 + (f" ({', '.join(f'{c.project} #{c.card}' for c in lost)})" if lost else ""))
    by_a_test = [c for c in replayed if c.started and any(
        proof.partition(":")[0] in ("test", "new test") or proof.startswith("new test")
        for _n, proof, _w, _t in c.rows)]
    lines += ["", "## One named test per criterion — what the rule of 2026-12-13 asks", "",
              f"{sum(c.asked for c in replayed)} criteria on "
              f"{sum(1 for c in replayed if c.asked)} of these {len(replayed)} cards have no test "
              f"named and found in the evidence: no past builder was asked. A builder that names "
              f"them in its hand-over spends no pass; one that does not is asked once.", ""]
    lines += ([f"- {c.project} #{c.card}: {c.naming}" for c in by_a_test] or ["- none"])
    lines += ["", "## Every criterion left undecided, verbatim", ""]
    undecided = [(c, n, why, text) for c in replayed for n, why, text in c.undecided]
    lines += ([f"- {c.project} #{c.card}, criterion {n} ({why}): “{text}”"
               for c, n, why, text in undecided] or ["- none"])
    failing = [(c, n, text) for c in replayed for n, proof, why, text in c.rows
               if why == _BECAUSE_SAID["what-the-run-does"]]
    lines += ["", "## Claims about what a run does or leaves — each needs a check that fails "
              "without it (a pipeline step or a test the change adds), not a green run", ""]
    lines += ([f"- {c.project} #{c.card}, criterion {n}: “{text}”" for c, n, text in failing]
              or ["- none"])
    weakest = [(c, n, proof, text) for c in replayed for n, proof, why, text in c.rows
               if why == _BECAUSE_SAID["code-card"]]
    lines += ["", "## Decided by the card's kind alone — no word of the criterion pointed anywhere",
              ""]
    lines += ([f"- {c.project} #{c.card}, criterion {n} → `{proof}`: “{text}”"
               for c, n, proof, text in weakest] or ["- none"])
    lines += ["", "## Per card", ""]
    for c in replayed:
        lines += [f"### {c.project} #{c.card} — {_cell(c.title)}", "",
                  f"Then: **{c.outcome}**" + (f" — “{_cell(c.held_said, 400)}”"
                                                if c.held_said else ""), ""]
        lines += ["| # | proof | why | criterion |", "|---|---|---|---|"]
        lines += [f"| {n} | `{proof}` | {why} | {_cell(text, 160)} |"
                  for n, proof, why, text in c.rows]
        if c.ignored:
            first = c.ignored[0][1]
            lines.append(f"\nCriteria {_listed([n for n, _ in c.ignored])}: the rest of the "
                         f"named proof (e.g. “{_cell(first)}”) is not a proof of the set — said, "
                         f"never read.")
        lines += ["", f"- Started: {'yes' if c.started else 'no'}"]
        lines += [f"  - stopped by {s}" for s in c.stopped]
        lines += [f"  - suspected at the door (rehearsed, not refused): {s}" for s in c.suspected]
        lines += [f"  - (a rule this design leaves as it was) {s}" for s in c.other_rules]
        lines += [f"- How it ends: {c.ends or '—'}", f"- The merge: {c.decision}", ""]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("cards", type=Path)
    parser.add_argument("--projects", type=Path, default=None)
    parser.add_argument("--merges", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args(argv)
    cards, projects = _cards_and_projects(args.cards, args.projects)
    if args.merges is not None:
        merges = json.loads(args.merges.read_text(encoding="utf-8"))
        cards = [{**c, "merge": {**(c.get("merge") or {}),
                                 **merges.get(f"{c.get('project')}#{c.get('card')}", {})}}
                 for c in cards]
    missing = sorted({str(c.get("project")) for c in cards} - set(projects))
    if missing:
        print(f"no facts for the project(s) {', '.join(missing)}: give them in --projects",
              file=sys.stderr)
        return 2
    replayed = [replay(c, projects[str(c.get("project"))]) for c in cards]
    said = report(replayed)
    if args.out is not None:
        args.out.write_text(said, encoding="utf-8")
    else:
        sys.stdout.write(said)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
