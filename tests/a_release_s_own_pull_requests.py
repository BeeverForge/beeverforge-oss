"""The release's own pull requests as the release writes them, and pull requests that hold more or
less, in one repository of the bed (`tests/the_git_bed.py`). The tests of
`scripts/nightly_release.py own` and of the review's step that runs it both read it (#1225).

The version pull request is made by the release's own writers: `declare` for the version lines,
and `scripts/release_notes.py assemble`, run for real, for the notes and the fragments it
removes. Its branches:

  · `main`, which declares `BEFORE` and holds three fragments, one named by a card's key;
    `main-moved`, one commit past it;
  · `version/0.3.12`, the version pull request, and `version/0.3.13.dev0` on it, the
    development version's;
  · `more/…`, the version pull request and one commit more (`more/submodule` adds a submodule
    and a `.gitmodules` that says to ignore it; `more/contract` changes the integration contract
    beyond its release), and `fewer/…`, one that leaves out something the release writes;
    `linked`, whose key-named fragment has the number GitHub links its commit to;
    `dev/notes`, the development version's with notes.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

from tests import the_git_bed

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "nightly_release.py"
NOTES = ROOT / "scripts" / "release_notes.py"

BEFORE, VERSION, NEXT = "0.3.12.dev0", "0.3.12", "0.3.13.dev0"
TITLE, NEXT_TITLE = f"The package declares {VERSION}", f"The package declares {NEXT}"
BRANCH, NEXT_BRANCH = f"version/{VERSION}", f"version/{NEXT}"
OLDER = "## 0.3.11 (2026-12-13)\n\n### Fixes\n\n- An older fix (#1100).\n"
CHANGELOG = f"# Changelog\n\nWhat changed in each release, newest first.\n\n{OLDER}"
FRAGMENTS = {"70876.fix.md": "A merged fix starts its hotfix again.\n",
             "70845.behaviour.md": "**A proposal is short in the chat.** The rest is one step away.\n"}


def night():
    """`scripts/nightly_release.py`, loaded as the tests of the release load it."""
    spec = importlib.util.spec_from_file_location("nightly_release_of_the_bed", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def git(where: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True,
                          check=True)
    return done.stdout.strip()


def _description(version: str, *paths: str) -> str:
    """`docs/reference/openapi.json` as `python -m beeverforge.api.openapi` writes it."""
    return json.dumps({"openapi": "3.1.0",
                       "info": {"title": "BeeverForge", "version": version},
                       "paths": {path: {} for path in ("/api/v1/projects", *paths)}},
                      indent=2) + "\n"


def _contract(version: str, actions: dict | None = None) -> str:
    """`docs/reference/integration-contract.json` as `python -m beeverforge.api.contract` writes it."""
    return json.dumps({"schema": "beeverforge.integration-contract/1",
                       "release": version,
                       "actions": {} if actions is None else actions}, indent=2) + "\n"


def _write(where: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        (where / name).parent.mkdir(parents=True, exist_ok=True)
        (where / name).write_text(text, encoding="utf-8")


def _commit(where: Path, message: str) -> None:
    git(where, "add", "-A")
    git(where, "commit", "-q", "-m", message)


def _declared(where: Path, version: str, *, api: bool = True, contract: bool = True) -> None:
    night().declare(where, version)
    if api:
        _write(where, {"docs/reference/openapi.json": _description(version)})
    if contract:
        _write(where, {"docs/reference/integration-contract.json": _contract(version)})


def _assembled(where: Path, *merged: str) -> None:
    subprocess.run([sys.executable, str(NOTES), "assemble", VERSION, "--date", "2026-12-15",
                    *merged], cwd=where, capture_output=True, text=True, check=True)


def _build(bed: the_git_bed.Bed, where: Path) -> None:
    the_git_bed.a_card_repository(bed, where)
    _write(where, {
        "pyproject.toml": f'[project]\nname = "beeverforge"\nversion = "{BEFORE}"\n'
                          f'dependencies = ["httpx"]\n\n[tool.x]\nversion = "9"\n',
        "beeverforge/__init__.py": f'"""The package."""\n\n__version__ = "{BEFORE}"\n',
        "beeverforge/app.py": "ANSWER = 42\n",
        "docs/reference/openapi.json": _description(BEFORE),
        "docs/reference/integration-contract.json": _contract(BEFORE),
        "CHANGELOG.md": CHANGELOG,
        **{f"changes/{name}": text for name, text in FRAGMENTS.items()}})
    _commit(where, "the package, before its release")
    _write(where, {"changes/ABC-12.fix.md": "A fix named by its card's key.\n"})
    _commit(where, "The card's fix (#70999)")

    git(where, "switch", "-q", "-c", "main-moved", "main")
    _write(where, {"beeverforge/later.py": "LATER = True\n"})
    _commit(where, "merged after the version branch was made")

    git(where, "switch", "-q", "-c", BRANCH, "main")
    _declared(where, VERSION)
    _assembled(where)
    _commit(where, TITLE)
    git(where, "switch", "-q", "-c", NEXT_BRANCH, BRANCH)
    _declared(where, NEXT)
    _commit(where, NEXT_TITLE)

    # ONE COMMIT MORE than the version pull request, each changing what `more(text)` says.
    for name, path, more in (
        ("more/code", "beeverforge/app.py", lambda text: "ANSWER = 43\n"),
        ("more/dependency", "pyproject.toml",
         lambda text: text.replace('["httpx"]', '["httpx", "a-package-nobody-asked-for"]')),
        ("more/api", "docs/reference/openapi.json",
         lambda text: _description(VERSION, "/api/v1/more")),
        ("more/older-notes", "CHANGELOG.md",
         lambda text: text.replace("An older fix", "An older fix, said otherwise")),
        ("more/fragment", "changes/70907.fix.md",
         lambda text: "A fix the night did not assemble.\n"),
    ):
        git(where, "switch", "-q", "-c", name, BRANCH)
        file = where / path
        _write(where, {path: more(file.read_text(encoding="utf-8") if file.exists() else "")})
        _commit(where, f"{TITLE}, and {name}")

    git(where, "switch", "-q", "-c", "more/contract", BRANCH)
    _write(where, {"docs/reference/integration-contract.json": _contract(VERSION, {"planted": {}})})
    _commit(where, f"{TITLE}, and more/contract")

    # A SUBMODULE THE PULL REQUEST'S OWN `.gitmodules` SAYS TO IGNORE: the checkout the review
    # reads stands at the head, so git reads that file there (`more/submodule`).
    git(where, "switch", "-q", "-c", "more/submodule", BRANCH)
    _write(where, {".gitmodules": '[submodule "lib"]\n\tpath = lib\n'
                                  '\turl = https://example.invalid/lib.git\n\tignore = all\n'})
    git(where, "add", "--", ".gitmodules")
    git(where, "update-index", "--add", "--cacheinfo", f"160000,{'1' * 40},lib")
    git(where, "commit", "-q", "-m", f"{TITLE}, and a submodule to be ignored")

    # THE NOTES LEAVE A FRAGMENT OUT: assembled without it, and the fragment removed all the same.
    git(where, "switch", "-q", "-c", "fewer/notes", "main")
    _declared(where, VERSION)
    (where / "changes" / "70876.fix.md").unlink()
    _assembled(where)
    _commit(where, f"{TITLE}, whose notes leave a fragment out")

    git(where, "switch", "-q", "-c", "fewer/key", "main")
    _declared(where, VERSION)
    (where / "changes" / "ABC-12.fix.md").unlink()
    _assembled(where)
    _commit(where, f"{TITLE}, whose notes leave the card's fragment out")

    # AS THE NIGHT ASSEMBLES: by GitHub's link, which a rebase merge's subject does not say
    git(where, "switch", "-q", "-c", "linked", "main")
    _declared(where, VERSION)
    merged = where.parent / "merged.json"
    merged.write_text(json.dumps({"since": "v0.3.11", "pulls": [], "issues": [],
                                  "commits": {git(where, "rev-parse", "main"): 71000}}))
    _assembled(where, "--merged", str(merged))
    merged.unlink()
    _commit(where, TITLE)

    git(where, "switch", "-q", "-c", "fewer/api", "main")
    _declared(where, VERSION, api=False)
    _assembled(where)
    _commit(where, f"{TITLE}, with the API's description left behind")

    git(where, "switch", "-q", "-c", "fewer/contract", "main")
    _declared(where, VERSION, contract=False)
    _assembled(where)
    _commit(where, f"{TITLE}, with the integration contract left behind")

    git(where, "switch", "-q", "-c", "dev/notes", BRANCH)
    _declared(where, NEXT)
    _write(where, {"CHANGELOG.md": (where / "CHANGELOG.md").read_text(encoding="utf-8")
                   + "\nA line more.\n"})
    _commit(where, f"{NEXT_TITLE}, with notes")
    git(where, "switch", "-q", "--detach", "main")


def a_repository(bed: the_git_bed.Bed, dest: Path) -> Path:
    """A fresh copy of the shape at `dest`."""
    return bed.copy("the-release-s-own-pull-requests", dest, lambda where, _env: _build(bed, where))
