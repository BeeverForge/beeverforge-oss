"""The evidence that a card's tests pass: which run, on which commit, when, where, and what each
named test came to.

SEEN ON A DEPLOYMENT: to close a requirement's condition, a person asked the product owner for the
record of a passing run of two cards' tests — the run, its commit, its date, the names of the tests
and their results, and which environment it ran in. The role could read none of it and handed the
request to the operators. Every fact of it was somewhere the platform reads.

TWO RUNS MAY HOLD IT, and each is said for what it is:

  the job's     the project's own checks (`validate:`), run by the factory in its box on the change,
                before the merge: from the job's result on the engine, and from its journal when the
                engine no longer keeps it. It says each CHECK's result, and of a test the builder
                named for a criterion whether it was there and the check that runs it passed — never
                the test's own result, which no check reports;
  the project's the pipeline that ran on the change's pull request, and the watched pipeline's
                newest run on the default branch that contains the merge: the run, its commit, its
                date, and each test's own result where the pipeline published them
                (`adapters/forge/base.py::TestResultsForge`).

WHICH TESTS: the ones the card's criteria name as their proof, and the ones the builder named for
them (`NamedTest`). A card that names none is answered with the whole run's counts.

WHAT COULD NOT BE READ IS SAID AS THAT, one sentence each (`Evidence.unread`), and never as "there
is no evidence": a forge that did not answer, an engine that could not be asked, results nobody
could open. Only a read that answered "none" is "none".

WHEN NO RUN HOLDS EACH TEST'S OWN RESULT, `Evidence.pipeline` is the pipeline a person may have run
on the current version — the one the project declares for its tests (`e2e_workflow`), else the one
that checks its pull requests, and NEVER one it declares as a deploy. Nothing here runs anything.

NEVER RAISES. The sentences are a voice table, `en` and `pt-BR`, served through the product voice's
choice.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass

log = logging.getLogger("beeverforge.runtime.test_evidence")

#: How long one read of a pipeline's results may take, and how many runs one answer opens.
WITHIN = 30.0
RUNS_OPENED = 3
#: How many tests one answer names; the rest are counted.
NAMED_AT_MOST = 15

PASSED, FAILED, SKIPPED = "passed", "failed", "skipped"
#: What is known of a test of the job's run: the check that runs it passed or failed as a whole, or
#: the test named is not one of the repository's.
WITH_ITS_CHECK, WITH_A_FAILED_CHECK = "with-its-check", "with-a-failed-check"
NOT_THERE = "not-there"
#: A named test a run's results do not hold.
NOT_IN_IT = "not-in-it"
#: A test name more than one class of the results has, with none to say which is the file's.
AMBIGUOUS = "ambiguous"
#: The source files whose runners publish a test by its class, which need not be named as the file.
#: A runner of any other language publishes the file or its module, so another one there is another
#: test.
_PUBLISHED_BY_CLASS = frozenset({".cs", ".fs", ".vb", ".java", ".kt", ".kts", ".scala", ".groovy",
                                 ".php", ".swift"})
#: What says a file and not a class: a `/`, or the file's ending. A `\\` alone separates namespaces.
_SOURCE_PATH = re.compile(r"/|\.(?:cs|fs|vb|java|kt|kts|scala|groovy|php|swift)\b")


@dataclass(frozen=True)
class Job:
    """The factory's own run of the project's checks on the change."""

    checks: tuple[tuple[str, str], ...] = ()      # (name, "passed" | "failed" | "not-run")
    tests: tuple[tuple[str, str], ...] = ()       # (the test named, what is known of it)
    at: str = ""
    pr: str = ""
    merge: str = ""
    url: str = ""


@dataclass(frozen=True)
class Pipeline:
    """One run of the project's pipeline that carries the change."""

    id: str = ""
    name: str = ""
    url: str = ""
    commit: str = ""
    branch: str = ""
    at: str = ""
    status: str = ""                              # "success" | "failure" | "pending"
    #: (passed, failed, skipped) of everything it published; None: its results could not be read
    counts: tuple[int, int, int] | None = None
    #: (the test asked about, PASSED | FAILED | SKIPPED | NOT_IN_IT | AMBIGUOUS)
    tests: tuple[tuple[str, str], ...] = ()
    failed: tuple[str, ...] = ()                  # the tests that failed, whoever named them


@dataclass(frozen=True)
class Evidence:
    card: str
    named: tuple[str, ...] = ()
    job: Job | None = None
    runs: tuple[Pipeline, ...] = ()
    #: what could not be read: keys of `_SAID["unread"]`
    unread: tuple[str, ...] = ()
    #: the pipeline that may be run on the current version, and its branch; "" when there is none
    pipeline: str = ""
    branch: str = ""
    #: runs past `RUNS_OPENED`, which were not opened
    not_opened: int = 0

    @property
    def whole(self) -> bool:
        """One run holds every named test's own result — or, for a card that names none, its
        counts."""
        return any(r.counts is not None and sum(r.counts) > 0
                   and all(was not in (NOT_IN_IT, AMBIGUOUS) for _t, was in r.tests)
                   for r in self.runs)

    @property
    def offers(self) -> bool:
        """A run of the pipeline is worth a person's yes."""
        return bool(self.pipeline) and not self.whole


# ── which tests ────────────────────────────────────────────────────────────────────────────────

def tests_of(ticket, handed=()) -> list[str]:
    """The tests a card's criteria name as their proof, then the ones the builder named for them
    (`handed`: `NamedTest`s or their dicts) — each once."""
    from beeverforge.contracts import criteria

    named: list[str] = []
    for decided in criteria.fixed_at_the_start(ticket) if ticket is not None else ():
        proof = getattr(decided, "proof", None)
        if proof is not None and proof.kind == criteria.TEST and proof.what:
            named.append(proof.what)
    named += [_test_named(t) for t in handed or ()]
    return list(dict.fromkeys(" ".join(n.split()) for n in named if n.strip()))


def _test_named(named) -> str:
    return str(named.get("test") if isinstance(named, dict) else getattr(named, "test", "")) or ""


_PIECES = re.compile(r"[\\/:.#>\u203a\[\]()\s]+")
#: What a runner writes after a test's name for one case of it: `[tls]`, `(user: "a")`.
_A_CASE = re.compile(r"[\[(].*[\])]\s*$")


def _pieces(name: str) -> list[str]:
    return [p.casefold() for p in _PIECES.split(str(name)) if p]


def holds(named: str, result: str) -> bool:
    """Whether `result`, a test as a pipeline publishes it, is the test `named` (`file` or
    `file::test`): its own name, when one is named, and its file's. Compared piece by piece,
    because a runner writes a path as a module, a namespace or a class, each its own way — and the
    test's own name ENDS the published one: `revoke` is not `revoke_twice`, and "signs out" is not
    "signs out twice"."""
    path, _sep, test = str(named).partition("::")
    stem = set(_pieces(re.sub(r"\.\w+$", "", path.replace("\\", "/").rsplit("/", 1)[-1])))
    there, asked = _pieces(result), _pieces(test)
    of_its_file = bool(stem) and stem <= set(there)
    if not asked:
        return of_its_file
    if not any(_pieces(name)[-len(asked):] == asked
               for name in (str(result), _A_CASE.sub("", str(result)))):
        return False
    # THE FILE IS NOT ASKED FOR when the runner published only the test's own name
    return of_its_file or not stem or set(there) <= set(asked) or not _says_a_file(result)


def _says_a_file(result: str) -> bool:
    """Whether a published name carries more than the test's own: a path, a module or a class."""
    return len([p for p in re.split(r"[\\/:.]+", str(result)) if p]) > 1


def _of_another_class(named: str, results: list[str]) -> dict[str, tuple[str, ...]]:
    """For a proof none of `results` holds by its file: each result that has the test's own name
    under a class named otherwise, with that class. Empty when the file's own class is in the
    results (the test is not in it) and for a language whose runners publish the file."""
    path, _sep, test = str(named).partition("::")
    file = path.replace("\\", "/").rsplit("/", 1)[-1]
    stem, dot, ending = file.rpartition(".")
    asked = _pieces(test)
    if not asked or f"{dot}{ending}".casefold() not in _PUBLISHED_BY_CLASS:
        return {}
    if any(set(_pieces(stem)) <= set(_pieces(result)) for result in results):
        return {}
    found: dict[str, tuple[str, ...]] = {}
    for result in results:
        for name in (result, _A_CASE.sub("", result)):
            pieces = _pieces(name)
            if pieces[-len(asked):] == asked and not _SOURCE_PATH.search(name):
                found[result] = tuple(pieces[:-len(asked)])
                break
    return found


# ── the job's own run ──────────────────────────────────────────────────────────────────────────

def _journal(project, card: str) -> tuple[list[tuple[str, str]], str] | None:
    """`(each check's last result, when)` as the job's journal has them — `([], "")` for a card no
    job of this deployment journaled, None when the journal could not be read."""
    from beeverforge.paths import events_file

    path = events_file(project, card)
    if not path.exists():
        return [], ""
    last: dict[str, str] = {}
    at = ""
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if '"validation"' not in line:
                continue
            event = json.loads(line)
            if event.get("kind") != "validation":
                continue
            name, _sep, said = str(event.get("message") or "").partition(": ")
            last[name] = (PASSED if said.startswith("PASS") else
                          "not-run" if said.startswith("COULD NOT RUN") else FAILED)
            at = str(event.get("ts") or at)
    except (OSError, ValueError) as exc:
        log.warning("BEEVERFORGE_TEST_EVIDENCE_UNREAD project=%s card=%s the job's journal (%s)",
                    getattr(project, "name", "?"), card, str(exc)[:160])
        return None
    return list(last.items()), at


def _on_the_engine(project, card: str) -> dict | None:
    """What the card's latest job says of itself: its result when it ended (`RunResult`'s dict),
    its published verdict while it runs, `{}` when the engine holds no job of this card. RAISES
    when the engine could not be asked."""
    from beeverforge.listeners import ENGINE
    from beeverforge.product.adjust import no_such_workflow

    if not ENGINE.declared():
        return {}       # a deployment with no engine: its jobs are in the journal alone

    async def run() -> dict:
        from temporalio.client import WorkflowExecutionStatus

        from beeverforge.product.release import client
        from beeverforge.runtime.temporal import view as tv

        handle = tv.job_handle(await client(), str(project.name), card)
        described = await handle.describe()
        if described.status == WorkflowExecutionStatus.RUNNING:
            verdict = await handle.query("verdict") or {}
            return {"validations": verdict.get("gates") or []}
        if described.status != WorkflowExecutionStatus.COMPLETED:
            return {}
        got = await handle.result()
        ended = getattr(described, "close_time", None)
        return {**(got if isinstance(got, dict) else {}),
                "ended": ended.isoformat() if ended else ""}

    from beeverforge.runtime.temporal.standing import from_a_thread

    try:
        return from_a_thread(run)
    except Exception as exc:
        if no_such_workflow(exc):
            return {}
        raise


def _of_a_check(row: dict) -> str:
    if row.get("unrunnable"):
        return "not-run"
    return PASSED if row.get("passed") is True else FAILED


def _the_jobs(project, card: str, raw: dict | None, named: list[str], *, pr: str,
              merge: str) -> tuple[Job | None, bool]:
    """`(the job's run, whether the journal was read)` — None when neither holds a check."""
    from beeverforge.contracts.criteria import test_gates

    journal = _journal(project, card)
    rows = [r for r in (raw or {}).get("validations") or [] if isinstance(r, dict)]
    checks = [(str(r.get("name") or ""), _of_a_check(r)) for r in rows] or (journal or ([], ""))[0]
    if not checks:
        return None, journal is not None
    running_tests = set(test_gates([f"{r.get('name')}: {r.get('command') or ''}" for r in rows]
                                   or [name for name, _was in checks]))
    ran = [was for name, was in checks if name in running_tests]
    looked = {_test_named(n): n for n in (raw or {}).get("named_tests") or []}

    def known(test: str) -> str:
        found = looked.get(test) or {}
        found = found if isinstance(found, dict) else found.model_dump()
        if found.get("found") is False:
            return NOT_THERE
        if not ran or "not-run" in ran:
            return ""
        return WITH_ITS_CHECK if all(w == PASSED for w in ran) else WITH_A_FAILED_CHECK

    return Job(checks=tuple(checks), tests=tuple((t, known(t)) for t in named if known(t)),
               at=(journal or ([], ""))[1] or str((raw or {}).get("ended") or ""),
               pr=pr or str((raw or {}).get("pr_url") or ""), merge=merge,
               url=_the_cards_page(project, card)), journal is not None


def _the_cards_page(project, card: str) -> str:
    from beeverforge.adapters.tracker.local import panel_url

    return f"{panel_url()}/p/{project.name}/card/{card}" if panel_url() else ""


# ── the project's pipeline ─────────────────────────────────────────────────────────────────────

def _found_in_the_code(raw: dict | None) -> frozenset[str]:
    """The named tests the job looked for in the repository and found."""
    rows = [n if isinstance(n, dict) else n.model_dump()
            for n in (raw or {}).get("named_tests") or []]
    return frozenset(_test_named(n) for n in rows if n.get("found") is True)


def read_run(forge, run: str, named: list[str], *, written: frozenset[str] = frozenset(),
             within: float = WITHIN) -> Pipeline | None:
    """One run of the pipeline with what it came to for `named` — None when the forge cannot say
    (it keeps no such read, or did not answer). `written`: the tests known to be in the code. Only
    one of those is looked for under a class named otherwise than its file: a test nobody wrote
    must not be proven by another class's of the same name."""
    from beeverforge.adapters.forge.base import test_run_of

    got = test_run_of(forge, run=run, timeout=within)
    if got is None:
        return None
    results = got.get("tests")
    said = dict(id=str(got.get("id") or run), name=str(got.get("name") or ""),
                url=str(got.get("url") or ""), commit=str(got.get("sha") or ""),
                branch=str(got.get("branch") or ""), at=str(got.get("at") or ""),
                status=str(got.get("status") or ""))
    if not isinstance(results, list):
        return Pipeline(**said)
    rows = [(str(r.get("name") or ""), str(r.get("result") or "")) for r in results]
    counts = tuple(sum(was == kind for _n, was in rows) for kind in (PASSED, FAILED, SKIPPED))

    def came_to(test: str) -> str:
        """The worst of what carries the name: one case of it that failed is a test that failed."""
        mine = {was for name, was in rows if holds(test, name)}
        if not mine and test in written:
            others = _of_another_class(test, [name for name, _was in rows])
            if len(set(others.values())) > 1:
                return AMBIGUOUS
            mine = {was for name, was in rows if name in others}
        return next((w for w in (FAILED, PASSED, SKIPPED) if w in mine), NOT_IN_IT)

    return Pipeline(**said, counts=counts, tests=tuple((t, came_to(t)) for t in named),
                    failed=tuple(n for n, was in rows if was == FAILED))


def _checks_of(forge, pr: str) -> list[str]:
    """The ids of the runs that checked a pull request. RAISES when the forge did not answer."""
    from beeverforge.adapters.forge.base import run_id_of

    found = [run_id_of(str(row.get("url") or "")) for row in forge.pr_checks(pr=pr) or []]
    return list(dict.fromkeys(i for i in found if i))


def _after_the_merge(forge, manifest, merge: str) -> tuple[str, str]:
    """`(the watched pipeline's newest run on the default branch that contains the merge, why it
    could not be told)`."""
    from beeverforge.adapters.forge.base import contains_of, deploy_runs_of

    watch = getattr(manifest, "post_merge_deploy", None)
    if watch is None or not merge:
        return "", ""
    runs = deploy_runs_of(forge, workflow=watch.workflow,
                          branch=getattr(manifest, "base_branch", "") or "main")
    if runs is None:
        return "", "pipeline"
    unsure = False
    for run in runs:
        if run.get("status") == "pending" or not run.get("sha"):
            continue
        inside = contains_of(forge, sha=merge, commit=str(run["sha"]))
        if inside:
            return str(run.get("id") or ""), ""
        if inside is False:
            break
        unsure = True
    return "", "pipeline" if unsure else ""


def may_be_run(manifest, runs) -> str:
    """The pipeline a person may have run for a card's tests — see the module. `runs` are the ones
    that checked its pull request. `""` when the project has none that is not a deploy."""
    if getattr(manifest, "e2e_workflow", None):
        return str(manifest.e2e_workflow)
    watch = getattr(manifest, "post_merge_deploy", None)
    deploys = str(getattr(watch, "workflow", "") or "").casefold()
    return next((r.name for r in runs if r.name and r.name.casefold() != deploys), "")


# ── one card's evidence ────────────────────────────────────────────────────────────────────────

def of_card(project, card: str) -> Evidence:
    """Everything that can be read now of the runs of a card's tests. NEVER RAISES."""
    from beeverforge.contracts.refs import canonical_ref
    from beeverforge.runtime.job_branch import pull_request_of
    from beeverforge.techlead.conversation import tracker_for

    ref, name = canonical_ref(card), str(getattr(project, "name", "") or "")
    unread: list[str] = []

    def could_not(what: str, exc: object) -> None:
        unread.append(what)
        log.warning("BEEVERFORGE_TEST_EVIDENCE_UNREAD project=%s card=%s %s (%s)", name, ref, what,
                    str(exc)[:160])

    ticket = raw = None
    try:
        ticket = tracker_for(project).get_ticket(str(card))
    except Exception as exc:  # noqa: BLE001 — said: which tests it names is then not known
        could_not("card", exc)
    try:
        raw = _on_the_engine(project, ref)
    except Exception as exc:  # noqa: BLE001 — said; the journal may still hold its checks
        could_not("engine", exc)
    named = tests_of(ticket, (raw or {}).get("named_tests") or ())

    forge = manifest = None
    pr = str((raw or {}).get("pr_url") or "")
    merge = ""
    runs: list[Pipeline] = []
    not_opened = 0
    checked: list[Pipeline] = []
    try:
        forge, manifest = _the_forge(project, ref)
        pr = pr or str(pull_request_of(project, ref, forge)[0] or "")
        merge = str(forge.merge_commit_sha(pr=pr) or "") if pr else ""
    except Exception as exc:  # noqa: BLE001 — said; the job's own run is still told
        could_not("forge", exc)
    if forge is not None and "forge" not in unread:
        ids: list[str] = []
        after, why = _after_the_merge(forge, manifest, merge)
        if why:
            could_not(why, "its runs on the default branch could not be told")
        ids += [after] if after else []
        try:
            mine = _checks_of(forge, pr) if pr else []
        except Exception as exc:  # noqa: BLE001 — said
            mine = []
            could_not("checks", exc)
        every = [*ids, *(i for i in mine if i not in ids)]
        not_opened = max(0, len(every) - RUNS_OPENED)
        for run in every[:RUNS_OPENED]:
            got = read_run(forge, run, named, written=_found_in_the_code(raw))
            if got is None:
                could_not("pipeline", f"run {run} could not be read")
                continue
            runs.append(got)
            if run in mine:
                checked.append(got)
    job, read = _the_jobs(project, ref, raw, named, pr=pr, merge=merge)
    if not read:
        unread.append("journal")
    return Evidence(card=ref, named=tuple(named), job=job, runs=tuple(runs),
                    unread=tuple(dict.fromkeys(unread)), not_opened=not_opened,
                    pipeline=may_be_run(manifest, checked),
                    branch=str(getattr(manifest, "base_branch", "") or "main"))


def _the_forge(project, card: str):
    """`(forge, manifest)` of the repository `card`'s change is in, with the project's own
    credential."""
    from beeverforge.adapters.forge.registry import build_forge
    from beeverforge.credentials import deployment_forge_token, forge_token_for
    from beeverforge.runtime.card_repo import _runner_view, manifest_of

    token = forge_token_for(project) or deployment_forge_token(project)
    view, _key = _runner_view(project, card)
    return build_forge(view, token=token), manifest_of(project, card)


# ── what is said ───────────────────────────────────────────────────────────────────────────────

_SAID = {
    "en": {
        "head": "The evidence of {card}'s tests, as it can be read now.",
        "names": "The tests it names: {tests}.",
        "names_none": "The card names no test of its own, so this is what each whole run came to.",
        "job": ("**The factory's own run of the project's checks**{at}, in the factory's isolated "
                "environment, on the change before its merge{pr}: {checks}.{url}"),
        "merged": " (merged as commit `{sha}`)",
        "pr": " ({pr}{merged})",
        "at": ", on {at}",
        "check": {"passed": "`{name}` passed", "failed": "`{name}` failed",
                  "not-run": "`{name}` could not run"},
        "test": {"passed": "passed", "failed": "FAILED", "skipped": "skipped",
                 "with-its-check": ("there, and the check that runs it passed; the check does not "
                                    "report each test's own result"),
                 "with-a-failed-check": "there, and the check that runs it failed",
                 "not-there": "not found among the repository's tests",
                 "not-in-it": "not among the results this run published",
                 "ambiguous": ("not counted: more than one class has a test of this name, and the "
                               "results do not say which is this file's")},
        "run": ("**The project's pipeline{name}**, run {id}{at}, on commit `{commit}` of "
                "`{branch}`: {status}. {counts}{url}"),
        "status": {"success": "it passed", "failure": "it failed", "pending": "it is running",
                   "": "how it ended was not said"},
        "counts": "{passed} tests passed, {failed} failed, {skipped} skipped.",
        "no_results": "It published no test results.",
        "results_unread": "Its test results could not be read.",
        "failing": "Failed: {tests}.",
        "more": "and {n} more",
        "not_opened": "{n} more run(s) were not opened: only the first {most} are.",
        "link": " {url}",
        "none": ("I found no run that holds them: no job of the factory ran checks on this card, "
                 "and no run of the project's pipeline carries its change."),
        "none_read": "I could not find a run that holds them in what I could read.",
        "unread": {
            "card": "The card could not be read, so which tests it names is not known.",
            "engine": "The factory's engine could not be asked what its job ran.",
            "journal": "The journal of its job could not be read.",
            "forge": "The project's repository service did not answer, so its pipeline's runs "
                     "could not be read.",
            "checks": "The runs that checked its pull request could not be read.",
            "pipeline": "A run of the project's pipeline could not be read."},
        "unread_head": "What could not be read (so this may not be all of it):",
        "offer": ("No run I can read holds each test's own result. I can run the project's "
                  "pipeline `{pipeline}` on `{branch}`, the current version, and tell you here "
                  "and on the card what it came to. It runs on the project's own build service."),
        "no_offer": ("I know of no pipeline of the project that I may run for this: one that "
                     "deploys is never run to collect evidence."),
        "started": ("The project's pipeline `{pipeline}` is asked to run on `{branch}` for {card}. "
                    "What it comes to is said here and on the card when it ends."),
        "already": "A run of the pipeline for {card} is already going; its result comes here.",
        "ended": "The run of the project's pipeline asked for by {by} for {card} ended.",
        "never_ended": ("The run of the project's pipeline `{pipeline}` asked for {card} was not "
                        "seen to end in {minutes} minutes, so I have no result to give."),
        "not_started": ("The project's pipeline `{pipeline}` could not be started for {card}. "
                        "Nothing ran."),
        "offer_not_yours": ("No run I can read holds each test's own result. A product admin or "
                            "an operator may ask me to run the project's pipeline `{pipeline}` on "
                            "`{branch}` for it."),
        "ask": "Shall I run it?",
        "title": "The evidence of {card}'s tests, read on {date}",
        "not_kept": ("I could not keep this evidence to file it as a document just now, so "
                     "nothing was proposed to file. Ask me again in a moment."),
    },
    "pt-BR": {
        "head": "A evidência dos testes do {card}, como pode ser lida agora.",
        "names": "Os testes que ele nomeia: {tests}.",
        "names_none": ("O cartão não nomeia nenhum teste, então isto é o que cada execução inteira "
                       "deu."),
        "job": ("**A execução das verificações do projeto feita pela própria fábrica**{at}, no "
                "ambiente isolado da fábrica, sobre a mudança antes do merge{pr}: {checks}.{url}"),
        "merged": " (integrado como commit `{sha}`)",
        "pr": " ({pr}{merged})",
        "at": ", em {at}",
        "check": {"passed": "`{name}` passou", "failed": "`{name}` falhou",
                  "not-run": "`{name}` não pôde ser executada"},
        "test": {"passed": "passou", "failed": "FALHOU", "skipped": "ignorado",
                 "with-its-check": ("está lá, e a verificação que o executa passou; a verificação "
                                    "não informa o resultado de cada teste"),
                 "with-a-failed-check": "está lá, e a verificação que o executa falhou",
                 "not-there": "não encontrado entre os testes do repositório",
                 "not-in-it": "não está entre os resultados que esta execução publicou",
                 "ambiguous": ("não contado: mais de uma classe tem um teste com este nome, e os "
                               "resultados não dizem qual é o deste arquivo")},
        "run": ("**O pipeline do projeto{name}**, execução {id}{at}, no commit `{commit}` de "
                "`{branch}`: {status}. {counts}{url}"),
        "status": {"success": "passou", "failure": "falhou", "pending": "está em andamento",
                   "": "como terminou não foi informado"},
        "counts": "{passed} testes passaram, {failed} falharam, {skipped} ignorados.",
        "no_results": "Ela não publicou resultados de testes.",
        "results_unread": "Os resultados dos testes dela não puderam ser lidos.",
        "failing": "Falharam: {tests}.",
        "more": "e mais {n}",
        "not_opened": "Não abri mais {n} execução(ões): só abro as {most} primeiras.",
        "link": " {url}",
        "none": ("Não encontrei nenhuma execução que os tenha: nenhum trabalho da fábrica executou "
                 "verificações neste cartão, e nenhuma execução do pipeline do projeto contém a "
                 "mudança dele."),
        "none_read": "Não encontrei uma execução que os tenha no que consegui ler.",
        "unread": {
            "card": "O cartão não pôde ser lido, então não se sabe quais testes ele nomeia.",
            "engine": "Não foi possível perguntar ao motor da fábrica o que o trabalho executou.",
            "journal": "O diário do trabalho dele não pôde ser lido.",
            "forge": "O serviço do repositório do projeto não respondeu, então as execuções do "
                     "pipeline não puderam ser lidas.",
            "checks": "As execuções que verificaram o pull request dele não puderam ser lidas.",
            "pipeline": "Uma execução do pipeline do projeto não pôde ser lida."},
        "unread_head": "O que não pôde ser lido (então isto pode não ser tudo):",
        "offer": ("Nenhuma execução que eu consiga ler tem o resultado de cada teste. Posso "
                  "executar o pipeline `{pipeline}` do projeto em `{branch}`, a versão atual, e "
                  "dizer aqui e no cartão o que ele deu. Ele roda no serviço de build do próprio "
                  "projeto."),
        "no_offer": ("Não conheço nenhum pipeline do projeto que eu possa executar para isto: um "
                     "que faz deploy nunca é executado para reunir evidência."),
        "started": ("Pedi que o pipeline `{pipeline}` do projeto execute em `{branch}` para o "
                    "{card}. O que ele der é dito aqui e no cartão quando terminar."),
        "already": ("Uma execução do pipeline para o {card} já está em andamento; o resultado "
                    "chega aqui."),
        "ended": "A execução do pipeline do projeto pedida por {by} para o {card} terminou.",
        "never_ended": ("A execução do pipeline `{pipeline}` do projeto pedida para o {card} não "
                        "foi vista terminar em {minutes} minutos, então não tenho resultado para "
                        "dar."),
        "not_started": ("O pipeline `{pipeline}` do projeto não pôde ser iniciado para o {card}. "
                        "Nada foi executado."),
        "offer_not_yours": ("Nenhuma execução que eu consiga ler tem o resultado de cada teste. "
                            "Um admin do produto ou um operador pode me pedir para executar o "
                            "pipeline `{pipeline}` do projeto em `{branch}` para isso."),
        "ask": "Executo?",
        "title": "A evidência dos testes do {card}, lida em {date}",
        "not_kept": ("Não consegui guardar esta evidência para arquivá-la como documento agora, "
                     "então nada foi proposto para arquivar. Peça de novo daqui a pouco."),
    },
}


def _words(language: str | None) -> dict:
    from beeverforge.product.voice import _pick

    return _pick(_SAID, language)


def say(key: str, language: str | None, **values) -> str:
    """One sentence of the table."""
    return _words(language)[key].format(**values)


def _when(at: str) -> str:
    return f"{at[:10]} {at[11:16]} UTC" if len(at) >= 16 else at


def _listed(names, words: dict) -> str:
    shown = ", ".join(f"`{n}`" for n in names[:NAMED_AT_MOST])
    left = len(names) - NAMED_AT_MOST
    return f"{shown} {words['more'].format(n=left)}" if left > 0 else shown


def _each(tests, words: dict) -> list[str]:
    return [f"- `{test}`: {words['test'][was]}" for test, was in tests[:NAMED_AT_MOST]]


def _run_said(run: Pipeline, words: dict) -> str:
    if run.counts is None:
        counts = words["results_unread"]
    elif not sum(run.counts):
        counts = words["no_results"]
    else:
        counts = words["counts"].format(passed=run.counts[0], failed=run.counts[1],
                                        skipped=run.counts[2])
    head = words["run"].format(
        name=f" `{run.name}`" if run.name else "", id=run.id,
        at=words["at"].format(at=_when(run.at)) if run.at else "", commit=run.commit[:12] or "?",
        branch=run.branch or "?", status=words["status"].get(run.status, words["status"][""]),
        counts=counts, url=words["link"].format(url=run.url) if run.url else "")
    lines = [head]
    if run.counts is not None and sum(run.counts):
        lines += _each(run.tests, words)
    others = [f for f in run.failed if not any(holds(t, f) for t, _was in run.tests)]
    if others:
        lines.append(words["failing"].format(tests=_listed(others, words)))
    return "\n".join(lines)


def _job_said(job: Job, words: dict) -> str:
    merged = words["merged"].format(sha=job.merge[:12]) if job.merge else ""
    head = words["job"].format(
        at=words["at"].format(at=_when(job.at)) if job.at else "",
        pr=words["pr"].format(pr=job.pr, merged=merged) if job.pr else "",
        checks=", ".join(words["check"][was].format(name=name) for name, was in job.checks),
        url=words["link"].format(url=job.url) if job.url else "")
    return "\n".join([head, *_each(job.tests, words)])


def told(evidence: Evidence, *, language: str | None = None, may_run: bool = True,
         offering: bool = True) -> str:
    """The evidence as a person reads it: the runs on the project's pipeline first, the job's own
    after, what could not be read, and the run that may be asked for — by this person, or
    (`may_run` False) by who may. `offering` False leaves the run out: a document of the evidence
    records what was read, never an offer."""
    from beeverforge.contracts.refs import ref_label

    words = _words(language)
    said = [words["head"].format(card=ref_label(evidence.card))]
    if evidence.named:
        said.append(words["names"].format(tests=_listed(list(evidence.named), words)))
    elif "card" not in evidence.unread:
        said.append(words["names_none"])
    said += [_run_said(run, words) for run in evidence.runs]
    if evidence.job is not None:
        said.append(_job_said(evidence.job, words))
    if not evidence.runs and evidence.job is None:
        # "THERE IS NONE" ONLY WHEN EVERYTHING ANSWERED
        said.append(words["none_read"] if evidence.unread else words["none"])
    if evidence.not_opened:
        said.append(words["not_opened"].format(n=evidence.not_opened, most=RUNS_OPENED))
    if evidence.unread:
        said.append("\n".join([words["unread_head"],
                               *(f"- {words['unread'][what]}" for what in evidence.unread)]))
    if not offering:
        return "\n\n".join(said)
    if evidence.offers:
        said.append(words["offer" if may_run else "offer_not_yours"].format(
            pipeline=evidence.pipeline, branch=evidence.branch))
    elif not evidence.whole and "forge" not in evidence.unread:
        said.append(words["no_offer"])
    return "\n\n".join(said)


def as_document(evidence: Evidence, *, language: str | None, at: str) -> tuple[str, bytes, str]:
    """THE EVIDENCE AS A DOCUMENT OF THE PRODUCT (the live check of 2026-12-15): `(its file name,
    its bytes, its title)` — a Markdown file whose title says which card and when it was read
    (`at`, an ISO time), and whose body is what a person was told (`told`), without the offer to
    run anything. Filed by the act that files any file of a conversation, so this only writes it.
    The name is the card's, one a context repository can hold: `test-evidence-55.md`."""
    from beeverforge.contracts.refs import ref_label

    words = _words(language)
    title = words["title"].format(card=ref_label(evidence.card), date=str(at or "")[:10] or "?")
    slug = re.sub(r"[^A-Za-z0-9]+", "-", str(evidence.card)).strip("-") or "card"
    body = told(evidence, language=language, may_run=False, offering=False)
    return f"test-evidence-{slug}.md", f"# {title}\n\n{body}\n".encode(), title


def start(project, card: str, *, pipeline: str, branch: str, by: str, display: str = "",
          conversation: str = "", language: str | None = None) -> tuple[bool, str]:
    """Run `pipeline` on `branch` for `card`'s tests, after a person's yes: `(whether it was asked
    for, what is said)`. Who may say yes is the caller's door. Its result is told on the card and
    in `conversation` when it ends (`runtime/temporal/card_tests.py`). NEVER RAISES."""
    from beeverforge.contracts.refs import canonical_ref, ref_label
    from beeverforge.runtime.temporal.standing import from_a_thread

    ref, words = canonical_ref(card), dict(card=ref_label(card), pipeline=pipeline)

    async def run() -> bool:
        from beeverforge.product.release import client
        from beeverforge.runtime.temporal import card_tests
        from beeverforge.runtime.temporal.io import CardTestsRun

        return await card_tests.start(await client(), CardTestsRun(
            project=project.name, card=ref, pipeline=pipeline, branch=branch, by=by,
            display=display, conversation=conversation,
            language=language or str(getattr(project, "language", "") or "en")))

    try:
        begun = from_a_thread(run)
    except Exception as exc:  # noqa: BLE001 — said as "nothing ran", which is what is true
        log.warning("BEEVERFORGE_TEST_RUN_NOT_STARTED project=%s card=%s (%s)",
                    getattr(project, "name", "?"), ref, str(exc)[:160])
        return False, say("not_started", language, **words)
    return True, (say("started", language, branch=branch, **words) if begun else
                  say("already", language, card=words["card"]))


def of_one_run(project, card: str, run: str, *, tracker, language: str | None = None) -> str:
    """What one run of the pipeline came to for a card's tests — the run a person asked for."""
    from beeverforge.contracts.refs import canonical_ref

    words = _words(language)
    unread: list[str] = []

    def read(what: str, ask):
        try:
            return ask()
        except Exception as exc:  # noqa: BLE001 — the run is told whole, and why its tests are not
            log.warning("BEEVERFORGE_TEST_EVIDENCE_UNREAD project=%s card=%s %s (%s)",
                        getattr(project, "name", "?"), card, what, str(exc)[:160])
            unread.append(words["unread"][what])
            return None

    ticket = read("card", lambda: tracker.get_ticket(str(card)))
    raw = read("engine", lambda: _on_the_engine(project, canonical_ref(card))) or {}
    named = tests_of(ticket, raw.get("named_tests") or ())
    try:
        got = read_run(_the_forge(project, canonical_ref(card))[0], run, named,
                       written=_found_in_the_code(raw))
    except Exception as exc:  # noqa: BLE001 — said
        log.warning("BEEVERFORGE_TEST_EVIDENCE_UNREAD project=%s card=%s run %s (%s)",
                    getattr(project, "name", "?"), card, run, str(exc)[:160])
        got = None
    return "\n\n".join([words["unread"]["pipeline"] if got is None else _run_said(got, words),
                         *unread])
