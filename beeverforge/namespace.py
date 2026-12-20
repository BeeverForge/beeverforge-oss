"""The directory this platform claims inside a CLIENT's repository, and the branches it mints there.

The product is BeeverForge and the folder it writes into a client's repository is `.beeverforge/`
(the product owner, 2026-08-07: everything lives under `.beeverforge`). The folder used to carry an
acronym, and for a while this module was a MIGRATION: readers answered to both names, writers
emitted only the new one. That code left on 2026-08-25, with the decision that the public
repository has no old installation to migrate — the one deployment that ran under the former name
renamed its own files.

WHAT REMAINS OF THE OLD NAME IS A REFUSAL, NOT A READ. A repository that still carries the retired
directory and nothing under the new one is refused BY NAME, with the sentence saying what to rename.
The alternative — a reader that simply does not look there — would report "no manifest" to a
repository that plainly has one, and the person reading that would go looking for a typo in a file
the platform never opened. That is the absence-read-as-compliance class, and a rename is exactly
where it breeds.

AN EXPLICIT PATH IS NEVER OVERRIDDEN. `Project.manifest_path` exists so a client can put the file
where their conventions say; the refusal below applies only to OUR default location, because the
retired name has a twin only there.

THE OPENFACTORY NAME IS READ AGAIN — AMENDED 2026-11-07 (GitHub issue #265). The paragraphs above
are the history of the `.sdlc` name and still hold for it: that name is refused, never read. The
platform's previous release, OpenFactory 0.7, called the folder `.openfactory/`, and the people
who ran it have repositories that carry it. Renaming those on the platform's own initiative would
rewrite a client's repository nobody asked us to touch, so the core READS both names:

    `.beeverforge/` when the repository has it — it wins when both are there, and `doctor` names
        the other as stale;
    `.openfactory/` (`FORMER_DIR`) when only that one is there;
    `.beeverforge/` for a repository that has neither — what the platform creates is created
        under the current name.

`dir_in(root)` is that one answer, and every reader and every writer into an EXISTING repository
takes the directory from it — a writer never moves a client's file to the other name. The guards
that match paths under the folder (the context-write policy, the preview's shape files, the
floor's protected glob) match BOTH names, from the one tuple `DIRS`.

…AND THE ONE EXCEPTION IS A PULL REQUEST, which is written here because it is the exception to the
paragraph above (GitHub issue #259). READING honours a `manifest_path` outside the repository,
through the very same `root / relative` join — an absolute value wins it, which is exactly what
makes setup, the gates, `box prove`, `doctor` and `conformance` work against a manifest the client
keeps elsewhere.
PROPOSING one cannot: a pull request carries only files that live in the repository it is opened
on. So `env apply --pr` and `onboard` refuse such a row BY NAME, before they clone and before they
write — they used to take the same join, write the manifest over the real file outside the
throwaway clone, and only then be refused by `git add` with git's words about a path the platform
had composed. `propose_manifest.leaves_the_repository` is that one rule, asked once.
"""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

log = logging.getLogger("beeverforge.namespace")

#: The directory this platform claims inside a client's repository.
DIR = ".beeverforge"

#: The prefix of every branch this platform mints in a client's repository — the job branches
#: (`beeverforge/<ticket>`, unless the deployment names another: `job_branch_prefix`), the
#: onboarding proposal, the environment rehearsal, the box proof.
#: The most visible name the product has: it is born in EVERY pull request on the client's own
#: repository, which is why it carries the product's name and not an acronym the client never
#: chose (#106 item 5).
BRANCH_PREFIX = "beeverforge"

#: The variable a deployment names the prefix of its JOB branches with (#742), for a repository
#: whose CI accepts only names of its own convention. The platform's other branches (box proof,
#: onboarding, rehearsal) keep `BRANCH_PREFIX`.
JOB_BRANCH_PREFIX_ENV = "BEEVERFORGE_JOB_BRANCH_PREFIX"
_A_JOB_BRANCH_PREFIX = re.compile(r"[a-z][a-z0-9_-]{0,39}")


class BadJobBranchPrefix(ValueError):
    """`JOB_BRANCH_PREFIX_ENV` holds something no job branch can start with. Its sentence names
    the variable, the value and what is accepted: each door that starts a job says it, and starts
    none."""


def job_branch_prefix() -> str:
    """The prefix this deployment asks for its job branches, `BRANCH_PREFIX` when it asks for none.

    READ WHEN IT IS ASKED FOR, never at import: the CLI, the worker and the panel load `./.env` and
    the operator's `env` file after this module is imported, and a value refused at import would
    end every command, `doctor` included, in a traceback. Asked by what STARTS a job and by what
    looks for a card's pull request (`runtime/job_branch.py`), never by the workflow or a pass."""
    raw = os.environ.get(JOB_BRANCH_PREFIX_ENV) or ""
    if not raw.strip():
        return BRANCH_PREFIX
    if not _A_JOB_BRANCH_PREFIX.fullmatch(raw):
        raise BadJobBranchPrefix(
            f"{JOB_BRANCH_PREFIX_ENV} is {raw[:60]!r}, which is not a prefix a job branch can "
            f"have: it takes one lower-case word of up to 40 letters, digits, `-` and `_` that "
            f"starts with a letter, like `feature`, and no `/`. Correct it, or unset it to have "
            f"`{BRANCH_PREFIX}/<card>`.")
    return raw


def job_branch(ticket_id: str, change: int = 0, *, prefix: str = "") -> str:
    """The branch a job for `ticket_id` works on — the one name every job is known by.

    Recalculated from the ticket id on every entry, so a repair or a resume finds the branch the
    open pull request tracks without anybody storing it.

    `change` IS WHICH CHANGE OF THE CARD THIS IS (#448 slice 4): 0 the first, and one more each
    time its requester said "not yet" at the last gate — after the first change had MERGED. Every
    change had this one name, and the box pushes with `--force` (`publish_branch`), so a second
    change would have been pushed over the branch of the merged one. The first change keeps the
    name it always had; a later one is `<prefix>/<id>-<n>`, n counting changes from 2 — a sibling
    name, never `<prefix>/<id>/…`, which git refuses beside an existing `<prefix>/<id>`. It is
    recalculated like the rest, from the change number the job carries (`JobParams.change`).

    `prefix` IS THE ONE THE JOB WAS STARTED UNDER (#742, `JobParams.branch_prefix`), "" the
    product's own. Handed in and never looked up, because a setting changed while a pull request is
    open must not change the name its repairs push to. Whoever holds no job asks
    `runtime/job_branch.py`."""
    bare = str(ticket_id).lstrip('#')
    name = f"{prefix or BRANCH_PREFIX}/{bare}"
    return f"{name}-{change + 1}" if change > 0 else name


#: The two files that live in it, as the defaults every caller starts from.
MANIFEST = f"{DIR}/project.yaml"
PRODUCT_MANIFEST = f"{DIR}/product.yaml"

#: The directory's RETIRED name. Named here, once, for one purpose: to refuse a repository still
#: on it with a sentence, instead of reporting "no manifest" to somebody looking at one. Nothing
#: reads under it; the guard in `tests/test_the_namespace_is_the_products_name.py` holds this to
#: be the only module that spells it.
RETIRED_DIR = ".sdlc"


#: The directory's FORMER name — OpenFactory 0.7's — which is READ, unlike the retired one (#265).
#: A repository that carries only this directory keeps it: readers find their files there and
#: writers write there. Never created by the platform in a repository that does not have it.
FORMER_DIR = ".openfactory"

#: Both names the folder is read under, the current one first. The ONE place a guard takes them
#: from: a guard that matched one name would let a write into the other straight past it.
DIRS = (DIR, FORMER_DIR)

#: The same two, as the prefixes of a relative POSIX path under them.
PREFIXES = tuple(f"{d}/" for d in DIRS)


def is_ours(relative: str) -> bool:
    """Whether a repository-relative POSIX path is the folder itself or lies under it, by
    EITHER name — the question every guard asks."""
    rel = str(relative).replace("\\", "/").removeprefix("./")
    return rel in DIRS or rel.startswith(PREFIXES)


def dir_in(root: Path) -> str:
    """The folder `root` uses: `.beeverforge` when it has it, else `.openfactory` when it has
    THAT, else `.beeverforge` — a repository with neither is new, and new is the current name."""
    if (Path(root) / FORMER_DIR).is_dir() and not (Path(root) / DIR).is_dir():
        return FORMER_DIR
    return DIR


def stale_former_dir(root: Path) -> bool:
    """Whether `root` carries BOTH folders — the current one is read, and the former one is
    stale: nothing under it is read while the current one is there."""
    return (Path(root) / DIR).is_dir() and (Path(root) / FORMER_DIR).is_dir()


def in_repo(root: Path, relative: str) -> str:
    """`relative` as the repository at `root` spells it: a path under OUR default folder is
    moved under the folder the repository actually uses (`dir_in`); anything else — an explicit
    path a client chose — is returned exactly as given."""
    rel = str(relative).replace("\\", "/").removeprefix("./")
    if rel == DIR or rel.startswith(f"{DIR}/"):
        return dir_in(root) + rel[len(DIR):]
    return str(relative)


def spellings(relative: str) -> tuple[str, ...]:
    """Every spelling of `relative` a repository may carry: a path under either of the folder's
    names under BOTH of them, the current one first; anything else, only itself. What a guard
    asks when it holds one path and must recognise the other name too."""
    rel = str(relative).replace("\\", "/").removeprefix("./")
    for d in DIRS:
        if rel == d or rel.startswith(f"{d}/"):
            rest = rel[len(d):]
            return tuple(f"{other}{rest}" for other in DIRS)
    return (str(relative),)


class RetiredNamespace(FileNotFoundError):
    """A repository still on the retired directory name, and nothing under the current one.

    A `FileNotFoundError` on purpose: to every caller that already handles a missing manifest, this
    IS a missing manifest — the only difference is that the sentence says what to rename, which is
    the difference between a client fixing it in a minute and hunting a typo in a file the platform
    never opened."""


class TwoFolders(FileNotFoundError):
    """A repository carrying BOTH folders, with the file asked for only under the former one
    (#469's review). `.beeverforge/` is the one read when both are there, so the file is missing
    from what is read while it sits next door: said by name, as the retired name is, never as a
    plain "no manifest" that tells a person to create a file they already have."""


def _retired_twin(relative: str) -> str:
    """The same path under the retired directory name, or `""` when it is not one of ours."""
    # `removeprefix("./")`, NOT `lstrip("./")`. `lstrip` takes a SET of characters and eats every
    # leading `.` or `/` there is — `.beeverforge/project.yaml` became `beeverforge/…`, matched
    # nothing, and every project fell through to "no manifest" (34 tests red, the day the rename
    # landed). Kept as a comment because the two names still differ by a leading dot.
    rel = str(relative).replace("\\", "/").removeprefix("./")
    if rel == DIR or rel.startswith(f"{DIR}/"):
        return RETIRED_DIR + rel[len(DIR):]
    return ""


def resolve(root: Path, relative: str, *, project: str = "") -> Path:
    """The path to read — and a refusal, by name, when only the retired twin is there.

    A path under OUR default folder is read under the folder the repository uses (`in_repo`):
    `.openfactory/` for a repository that has only that one (#265). A repository with both, whose
    file is only under `.openfactory/`, is refused by name (`TwoFolders`).

    Returns `root / relative` whether or not it exists: "missing" is then reported in the name we
    use, and a client reading the error is told what to create. The one thing this never does is
    answer with the retired path or pretend it did not see it.
    """
    new = root / in_repo(root, relative)
    if new.exists():
        return new
    rel = str(relative).replace("\\", "/").removeprefix("./")
    if stale_former_dir(root) and rel.startswith(f"{DIR}/"):
        former = FORMER_DIR + rel[len(DIR):]
        if (root / former).exists():
            raise TwoFolders(
                f"project {project or root.name!r} has no `{rel}` — the repository has both "
                f"`{DIR}/` and `{FORMER_DIR}/`, only `{DIR}/` is read, and the file is at "
                f"`{former}`. Move it to `{rel}` and remove `{FORMER_DIR}/`, or remove the "
                f"empty `{DIR}/` so `{FORMER_DIR}/` is read.")
    old_rel = _retired_twin(relative)
    if old_rel and (root / old_rel).exists():
        raise RetiredNamespace(
            f"project {project or root.name!r} has no manifest at {new} — it has one at "
            f"`{old_rel}`, which is this platform's former name and is not read. Rename the "
            f"directory `{RETIRED_DIR}/` to `{DIR}/` in that repository; nothing under "
            f"`{RETIRED_DIR}/` is read.")
    return new


def operator_dir() -> Path:
    """The operator's directory: `~/.beeverforge/` — or `~/.openfactory/`, OpenFactory 0.7's, on a
    machine that has only that one (#266).

    THE FOLDER'S RULE, APPLIED TO THE HOME (`dir_in`). A 0.7 machine keeps its registry, approver
    store, resume handles, gate key, board database and `env` file under `~/.openfactory/`; an
    upgrade in place that looked only under `~/.beeverforge/` started with no project registered
    and none of that file's settings. So the current name wins when it is there, the former one is
    read AND written when it is the only one, and a machine with neither gets the current name.
    Never moved on the platform's initiative: the operator renames it, and `doctor` says when both
    are there (the former one is then stale, never read)."""
    home = Path.home()
    return home / dir_in(home)


def stale_former_operator_dir() -> bool:
    """Whether the home carries BOTH operator directories — `~/.openfactory/` is then not read."""
    return stale_former_dir(Path.home())


def operator_path(filename: str) -> Path:
    """The operator's file under `operator_dir()` — the registry, the approver store, the resume
    handles, the one-machine deployment's `env`.

    Called from the composition points that resolve these paths (`ProjectRegistry.__init__`,
    `approvals.store_path`), never at import — the house has paid for import-time side effects
    before. An explicit override (env var, argument) bypasses this entirely: an explicit path is
    never second-guessed."""
    return operator_dir() / filename


#: Where a process leaves the build it runs from, for the OTHER halves of the deployment to read
#: (#135). One file per ROLE — `build-worker.json`, `build-panel.json`.
#:
#: HALF A STACK CAN BE STALE AND NOTHING SAYS SO. `build_stamp()` answers "which code am I", and
#: every surface that prints it prints its OWN — so the worker's doctor line said one build while
#: the panel served a page from a build twenty-eight hours older, and the operator read the old
#: page reporting the old state with no way to tell (pilot, 2026-08-17: I had told him to rebuild
#: only the worker, and the fix he was looking for lived in the panel).
#:
#: PER ROLE, AND SYMMETRIC, because the stale half is whichever one you did not rebuild — naming a
#: file after the role that happened to be fresh in the first episode would bake this deployment's
#: accident into the product. Every process that serves a surface announces; every surface can name
#: the ones that disagree with it, including roles that do not exist yet.
BUILD_FILE = "build-{role}.json"


def announce_build(role: str, *, where: str = "") -> str:
    """Record THIS process's build under `role`, in the shared state directory. Returns the stamp.

    Best-effort: a deployment whose state directory is read-only still boots — it simply cannot say
    what it is running, which is where this started, so the failure is logged rather than raised."""
    import json

    stamp, built = build_stamp()
    if not stamp:
        # NOT A BUILT IMAGE — a checkout, where the code on disk IS the code running and there are
        # no separate halves to disagree. Announcing here would mean creating
        # `/var/lib/beeverforge` on somebody's laptop (or logging a permission warning on every
        # boot when that fails) to record that we are nothing in particular.
        return ""
    root = _state_dir(where)
    try:
        root.mkdir(parents=True, exist_ok=True)
        (root / BUILD_FILE.format(role=role)).write_text(
            json.dumps({"stamp": stamp, "built_at": built}), encoding="utf-8")
    except OSError as exc:
        log.warning("could not record this %s's build for the rest of the deployment to read (%s) "
                    "— a stale half beside a fresh one will stay invisible", role, exc)
        return ""
    return stamp


def announced_builds(*, where: str = "") -> dict[str, tuple[str, str]]:
    """`{role: (stamp, built_at)}` for every half that has announced. Empty when none has.

    EMPTY IS NOT A DISAGREEMENT. A deployment whose other half predates this, or whose halves do
    not share a state directory, has told us nothing — and nothing is what a caller must be able to
    distinguish from "told us, and it differs"."""
    import json

    found: dict[str, tuple[str, str]] = {}
    root = _state_dir(where)
    try:
        files = sorted(root.glob(BUILD_FILE.format(role="*")))
    except OSError:
        return found
    prefix, suffix = BUILD_FILE.split("{role}")
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue  # a half-written file is one we have not been told about yet
        role = f.name[len(prefix):-len(suffix)] if suffix else f.name[len(prefix):]
        found[role] = (str(data.get("stamp") or ""), str(data.get("built_at") or ""))
    return found


def _state_dir(where: str = "") -> Path:
    """The directory the halves of this deployment share. Compose mounts it into both."""
    return Path(where or os.environ.get("BEEVERFORGE_STATE_DIR") or "/var/lib/beeverforge")


def build_disagreement(role: str, *, where: str = "") -> dict[str, tuple[str, str]]:
    """The halves whose build differs from THIS process's, `{role: (stamp, built_at)}`.

    Empty means either "everybody agrees" or "there is nothing to compare" — callers that need to
    tell those apart (the panel's banner does; it must not cry wolf) check `build_stamp()` and
    `announced_builds()` themselves."""
    mine, _ = build_stamp()
    if not mine:
        return {}
    return {r: v for r, v in announced_builds(where=where).items()
            if r != role and v[0] and v[0] != mine}


def build_stamp() -> tuple[str, str]:
    """`(code-hash, built-at)` for the image this process runs from — `("", "")` outside one.

    THE QUESTION NOBODY COULD ANSWER (2026-08-14). The compose worker BAKES the package, so
    `git pull && docker compose up -d` restarts the previous build and every command inside
    keeps answering from it — silently, indistinguishably. The pilot operator ran the same
    diagnostic three times against fixes that were on his disk and not in his worker, and
    neither he nor I could tell from the output; I had told him the rebuild was optional, which
    was wrong. A running deployment must be able to say WHICH code it is.

    Read from a file the image writes at build time (`docker/worker.Dockerfile`). Absent means
    "not a built image" — a laptop checkout, where the code on disk IS the code running — and
    that is reported as such rather than invented."""
    import json
    from pathlib import Path

    try:
        data = json.loads(Path("/etc/beeverforge/build.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "", ""
    return str(data.get("code") or ""), str(data.get("built_at") or "")


# ── whether the halves of this deployment agree, as a REPORT ─────────────────────────────────
#
# MOVED OUT OF `api/app.py` (#144). Which code each half runs is a fact about the deployment,
# not about the web layer — the floor's ladder, the CLI and any channel need the same answer,
# and a second copy is how two surfaces come to disagree about what is even running.
def build_agreement(role: str = "panel") -> dict:
    """Which code each half of this deployment runs, and whether they agree (#135).

    A COMPOSE STACK IS TWO IMAGES, and both BAKE the package. `docker compose up -d --build worker`
    leaves the panel serving whatever it was built from — so on 2026-08-17 the pilot rebuilt,
    pressed
    F5, and read a page from an image twenty-eight hours older, reporting the older world. `docker
    ps`
    said `Up 28 hours` beside `Up 2 minutes`, and nothing on the screen he was actually looking at
    could say it. He spent the round believing a fix had not worked.

    Each process could only ever print its OWN stamp, which is why this needs the state volume both
    of them mount: the worker WRITES its build there at boot, and the panel reads it back here.

    THREE ANSWERS, and the third is not a failure:

        agree = True    both halves report the same build
        agree = False   they differ — PROVEN, and the panel says so in the loudest place it has
        agree = None    it cannot be established, and no claim is made. Either this is not a built
                        image at all (a checkout: one tree, no halves to disagree) or the worker
                        has not announced — an older worker, or a deployment whose halves do not
                        share a state directory. Silence beats a false alarm on a working stack,
                        and beats a false all-clear on a split one.
    """
    mine, mine_at = build_stamp()
    others = {r: v for r, v in announced_builds().items() if r != role and v[0]}
    if not mine or not others:
        agree: bool | None = None
    else:
        agree = all(stamp == mine for stamp, _ in others.values())
    return {
        "role": role, "stamp": mine, "built_at": mine_at, "agree": agree,
        "others": {r: {"stamp": s, "built_at": b} for r, (s, b) in sorted(others.items())},
    }
