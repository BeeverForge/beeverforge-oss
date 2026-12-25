"""THE SYNTHETIC PRODUCT the long journey drives (#21, slice 1): `harbourline`, four repositories
and a context repository, generated fresh into a scratch forge.

    python -m tests.journey.product <an empty folder>        (or: make journey-product DIR=<folder>)

The code is the evaluation battery's `harbourline` fixture, copied, with what makes each repository
run laid over it (`product_files/`). Its requirements are not here: the run writes them, through
the product owner.

The folder holds:

    forge/<name>.git     the scratch forge: one bare repository each
    work/<name>          a checkout of each — what a person registers with the local forge
    environments/        staging's and production's records, once deployed
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.request import urlopen

REPOSITORIES = ("harbourline", "harbourline-web", "harbourline-pricing", "harbourline-tracking")
CONTEXT = "harbourline-context"
#: the repositories an environment and a preview are built from
BUILT = ("harbourline", "harbourline-web")
ENVIRONMENTS = ("staging", "production")

FILES = Path(__file__).with_name("product_files")
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "evaluation" / "harbourline"
#: what each repository takes from the fixture: (where it is there, where it goes)
FROM_THE_FIXTURE = {
    "harbourline": [(f"source/harbourline/{n}.py", f"harbourline/{n}.py")
                    for n in ("__init__", "bookings", "capacity")],
    "harbourline-web": [],
    "harbourline-pricing": [(f"sources/harbourline-pricing/pricing/{n}.py", f"pricing/{n}.py")
                            for n in ("__init__", "freight", "surcharges")],
    "harbourline-tracking": [(f"sources/harbourline-tracking/tracking/{n}.py", f"tracking/{n}.py")
                             for n in ("__init__", "eta", "events")],
    CONTEXT: [("context/domain/glossary.md", "domain/glossary.md")],
}


def git(where, *args) -> str:
    done = subprocess.run(
        ["git", "-C", str(where), "-c", "user.name=journey",
         "-c", "user.email=journey@example.invalid", "-c", "commit.gpgSign=false", *args],
        capture_output=True, text=True)
    if done.returncode:
        raise RuntimeError(f"git {' '.join(args)} in {where}: {done.stderr[-600:]}")
    return done.stdout.strip()


@dataclass(frozen=True)
class Repository:
    name: str
    #: the bare repository on the scratch forge
    remote: Path
    #: a clone of it, with `origin` set to `remote`
    checkout: Path

    def head(self, ref: str = "main") -> str:
        return git(self.checkout, "rev-parse", ref)


@dataclass(frozen=True)
class Product:
    """A generated product, read off the folder it is in: `Product(folder)` after `generate`."""

    root: Path

    def repository(self, name: str) -> Repository:
        if name not in (*REPOSITORIES, CONTEXT):
            raise KeyError(f"{name} is not a repository of this product")
        return Repository(name, self.root / "forge" / f"{name}.git", self.root / "work" / name)

    @property
    def repositories(self) -> dict[str, Repository]:
        """The four that implement the product; the context repository is `context`."""
        return {name: self.repository(name) for name in REPOSITORIES}

    @property
    def context(self) -> Repository:
        return self.repository(CONTEXT)

    # ── staging and production ──

    def deploy(self, environment: str, commits: dict[str, str] | None = None, *,
               web_port: int | None = None) -> dict:
        """The product's own pipeline (`deploy/deploy.py`, as the context repository's checkout has it),
        needing Docker: each repository at `commits[name]`, or at its checkout's `main`."""
        said = [f"--commit={name}={sha}" for name, sha in (commits or {}).items()]
        if web_port:
            said.append(f"--web-port={web_port}")
        self._pipeline(environment, *said)
        return self.record(environment)

    def take_down(self, environment: str, *, timeout: float = 900) -> None:
        self._pipeline(environment, "--down", timeout=timeout)

    def _pipeline(self, environment: str, *more: str, timeout: float = 900) -> None:
        done = subprocess.run(
            [sys.executable, str(self.context.checkout / "deploy" / "deploy.py"), environment,
             "--repos", str(self.root / "work"), "--state", str(self.root / "environments"), *more],
            capture_output=True, text=True, timeout=timeout)
        if done.returncode:
            raise RuntimeError(f"the deploy to {environment} failed: {done.stderr[-2000:]}")

    def record(self, environment: str) -> dict | None:
        """What the last deploy recorded — `commits`, `urls`, `compose_project` — or None when
        nothing is deployed there."""
        if environment not in ENVIRONMENTS:
            raise KeyError(f"{environment} is not an environment of this product")
        kept = self.root / "environments" / f"{environment}.json"
        return json.loads(kept.read_text()) if kept.exists() else None

    def running(self, environment: str) -> dict[str, str]:
        """Which commit each repository runs in `environment`, AS THE RUNNING SERVICES ANSWER
        (`GET /version`), not as the record says; {} when nothing is deployed there."""
        kept = self.record(environment)
        if kept is None:
            return {}
        with urlopen(f"{kept['urls']['web']}/version", timeout=10) as answered:
            return json.load(answered)


def generate(directory: str | Path) -> Product:
    """The product, fresh, in `directory`, which must be empty or not there yet."""
    root = Path(directory).resolve()
    if root.exists() and not root.is_dir():
        raise RuntimeError(f"{root} is a file — name an empty folder to generate the product into.")
    if root.exists() and any(root.iterdir()):
        raise RuntimeError(f"{root} is not empty — the product is generated fresh: name an empty "
                           f"folder, or remove this one first.")
    product = Product(root)
    for name in (*REPOSITORIES, CONTEXT):
        repo = product.repository(name)
        tree = repo.checkout
        shutil.copytree(FILES / name, tree, ignore=shutil.ignore_patterns("__pycache__"))
        for there, here in FROM_THE_FIXTURE[name]:
            (tree / here).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(FIXTURE / there, tree / here)
        shutil.copyfile(FILES / "common" / "gitignore", tree / ".gitignore")
        if name != CONTEXT:
            shutil.copyfile(FILES / "common" / "install.py", tree / "install.py")
        git(tree, "init", "-q", "-b", "main")
        git(tree, "add", "-A")
        git(tree, "commit", "-qm", f"{name}: what the product starts from")
        repo.remote.parent.mkdir(exist_ok=True)
        git(root, "clone", "-q", "--bare", str(tree), str(repo.remote))
        git(tree, "remote", "add", "origin", str(repo.remote))
        git(tree, "fetch", "-q", "origin")
    return product


def main(argv: list[str] | None = None) -> int:
    given = sys.argv[1:] if argv is None else argv
    if len(given) != 1 or not given[0]:
        print("say the folder to generate into: make journey-product DIR=<an empty folder>",
              file=sys.stderr)
        return 2
    try:
        product = generate(given[0])
    except RuntimeError as refused:
        print(refused, file=sys.stderr)
        return 1
    except OSError as refused:
        print(f"the product cannot be generated in {given[0]}: {refused} — name an empty folder "
              f"this account can write to.", file=sys.stderr)
        return 1
    for repo in (*product.repositories.values(), product.context):
        print(f"{repo.name}: {repo.checkout} (forge: {repo.remote}) {repo.head()[:10]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
