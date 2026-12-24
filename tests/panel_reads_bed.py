"""One product as the panel reads it, with every call to its forge counted (#948).

WHAT IS REAL: the API app, the registry, the board and the tracker (the local rows), the source and
context repositories (bare git repositories on this machine) and the box proof.
WHAT IS STOOD IN FOR: the forge. The project says `github`, and the rows registered under that name
forward to the local ones, count every method that would be a request on a hosted forge, and wait
`delay` seconds for it. A `git ls-remote`, `fetch` or `clone` counts and waits the same way. The
box's image is not asked of any daemon.
"""

from __future__ import annotations

import subprocess
import time
from collections import Counter
from pathlib import Path

from tests.the_git_bed import a_bare_origin

HARBOURLINE = Path(__file__).parent / "fixtures" / "evaluation" / "harbourline"
PROJECT = "harbourline"
ADMIN = "owner@harbourline.example"
SOURCES = ("harbourline", "harbourline-pricing", "harbourline-tracking", "harbourline-web")

#: The reads the issue's table names: `(name, method, path)`.
READS = (
    ("projects", "GET", "/api/v1/projects"),
    ("floor", "GET", "/api/v1/floor"),
    ("floor of one", "GET", f"/api/v1/floor/{PROJECT}"),
    ("factory", "GET", f"/api/factory/{PROJECT}"),
    ("board and card", "GET", f"/api/v1/board/{PROJECT}?card=%2390"),
    ("product_status", "POST", "/api/act/product_status"),
    ("product_requirements", "POST", "/api/act/product_requirements"),
)

_TRACKER_CALLS = ("list_tickets", "get_ticket", "comments", "budget")
_BOARD_CALLS = ("columns", "items_in_status", "set_column")


class Calls:
    """The calls made to the forge, and how long each takes."""

    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self.made: Counter[str] = Counter()

    def one(self, name: str) -> None:
        self.made[name] += 1
        if self.delay:
            time.sleep(self.delay)

    def take(self) -> Counter[str]:
        """What was called since the last take."""
        made, self.made = self.made, Counter()
        return made


class _Counted:
    """`row`, with the named methods counted as requests. Says its whole read is not cheap, as a
    hosted row does (`tracker.base.whole_read_is_cheap`)."""

    whole_read_is_cheap = False

    def __init__(self, row, calls: Calls, axis: str, counted: tuple[str, ...]) -> None:
        self._row, self._calls, self._axis, self._counted = row, calls, axis, counted

    def __getattr__(self, name: str):
        value = getattr(self._row, name)
        if name not in self._counted or not callable(value):
            return value

        def call(*args, **kwargs):
            self._calls.one(f"{self._axis}.{name}")
            return value(*args, **kwargs)

        return call


class _Forge:
    token = None

    def __init__(self, origins: Path, calls: Calls) -> None:
        self._origins, self._calls = origins, calls

    def clone_url(self, repo: str = "", *, token: str | None = None) -> str:
        return origin_of(self._origins, (repo or PROJECT).split("/")[-1]).as_uri()

    def authenticated_url(self, url: str) -> str:
        return url  # no request: the adapter only writes its credential into the address

    def __getattr__(self, name: str):
        def call(*_args, **_kwargs):
            self._calls.one(f"forge.{name}")

        return call


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=bed",
                    "-c", "user.email=bed@example.invalid", *args], check=True,
                   capture_output=True)


def origin_of(origins: Path, name: str) -> Path:
    """The bare repository `name`, and beside it the checkout that pushes to it (`seed`)."""
    return origins / name / "origin.git"


def publish(origins: Path, name: str) -> None:
    """Commit everything in the checkout of `name` and push it to its bare repository."""
    seed = origins / name / "seed"
    _git(seed, "add", "-A")
    _git(seed, "commit", "-qm", "bed")
    _git(seed, "push", "-q", str(origin_of(origins, name)), "HEAD:main")


class Bed:
    """The deployment on disk under `root`; `calls` counts what reading it asks of the forge."""

    def __init__(self, root: Path, monkeypatch, git_bed, *, cards: int = 300,
                 delay: float = 0.0) -> None:
        self.root, self.calls = root, Calls(delay)
        self.origins = root / "origins"
        self.origins.mkdir(parents=True)
        for name, value in (("BOARD_DB", "board.db"), ("REGISTRY", "registry.yaml"),
                            ("LOG_DIR", "logs"), ("STATE_DIR", "state"),
                            ("METRICS_DB", "metrics.db"), ("REPO_CACHE", "cache"),
                            ("PROOFS", "proofs")):
            monkeypatch.setenv(f"BEEVERFORGE_{name}", str(root / value))
        monkeypatch.setenv("BEEVERFORGE_METRICS_SINK", "sqlite")
        monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
        self._publish_the_repositories(git_bed)
        self._stand_in_the_forge(monkeypatch)
        self.project = self._register()
        self._prove_the_box()
        self._fill_the_board(cards)

    def _publish_the_repositories(self, git_bed) -> None:
        for name in ("context", *SOURCES):
            origin = (HARBOURLINE / "context" if name == "context" else
                      HARBOURLINE / "source" if name == PROJECT else
                      HARBOURLINE / "sources" / name)
            bare = a_bare_origin(git_bed, origin, self.origins / name)
            _git(bare, "config", "uploadpack.allowFilter", "true")
            if name != "context":
                manifest = self.tree(name) / ".beeverforge" / "project.yaml"
                manifest.parent.mkdir(exist_ok=True)
                manifest.write_text("docs_repo: bed/context\nvalidate:\n  test: 'true'\n")
                publish(self.origins, name)

    def tree(self, name: str) -> Path:
        """The checkout `publish` sends `name` from."""
        return self.origins / name / "seed"

    def _stand_in_the_forge(self, monkeypatch) -> None:
        from beeverforge import box_prove
        from beeverforge.adapters.board import factory as boards
        from beeverforge.adapters.forge import registry as forges
        from beeverforge.adapters.tracker import registry as trackers

        local_tracker, local_board = trackers.TRACKERS["local"], boards.BOARDS["local"]
        monkeypatch.setitem(trackers.TRACKERS, "github", lambda project, **kw: _Counted(
            local_tracker(self._as_local(project), **kw), self.calls, "tracker", _TRACKER_CALLS))
        monkeypatch.setitem(boards.BOARDS, "github", lambda project, **kw: _Counted(
            local_board(self._as_local(project), **kw), self.calls, "board", _BOARD_CALLS))
        monkeypatch.setitem(forges.FORGES, "github",
                            lambda project, **kw: _Forge(self.origins, self.calls))
        monkeypatch.setattr(box_prove, "_current_digest", lambda image: "sha256:bed")
        real = subprocess.run

        def run(command, *args, **kwargs):
            if isinstance(command, (list, tuple)) and command and command[0] == "git":
                for verb in ("ls-remote", "fetch", "clone"):
                    if verb in command:
                        self.calls.one(f"git {verb}")
            if isinstance(command, (list, tuple)) and command and command[0] == "docker":
                return subprocess.CompletedProcess(command, 1, "", "")
            return real(command, *args, **kwargs)

        monkeypatch.setattr(subprocess, "run", run)

    @staticmethod
    def _as_local(project):
        return project.model_copy(update={"tracker": project.tracker.model_copy(
            update={"kind": "local"})})

    def _register(self):
        from beeverforge.contracts.product import ProductConfig
        from beeverforge.contracts.project import Project, ProviderRef
        from beeverforge.product.board import forget_board
        from beeverforge.registry import ProjectRegistry

        registry = ProjectRegistry()
        ref = ProviderRef(kind="github", repo=f"bed/{PROJECT}")
        registry.add(Project(name=PROJECT, language="en", tracker=ref, forge=ref,
                             repo_path=origin_of(self.origins, PROJECT).as_uri(),
                             product=ProductConfig(docs_repo="bed/context", admins=[ADMIN])))
        forget_board()
        return registry.get(PROJECT)

    def _prove_the_box(self) -> None:
        from beeverforge import box_prove

        assert box_prove.save(box_prove.Proof(project=PROJECT, image="bed:1", ok=True,
                                              digest="sha256:bed"))

    def _fill_the_board(self, cards: int) -> None:
        from beeverforge.adapters.board_setup.local import LocalBoardSetup
        from beeverforge.adapters.tracker.registry import build_tracker

        LocalBoardSetup().create(project=self._as_local(self.project), owner="",
                                 title=PROJECT, token=None)
        tracker = build_tracker(self.project)
        for i in range(cards):
            tracker.create_ticket(title=f"card {i}", body="## Objective\n\nA change\n")
        self.calls.take()

    def client(self):
        from fastapi.testclient import TestClient

        from beeverforge.api.app import app

        return TestClient(app)

    def read(self, client, name: str):
        """Make one of `READS` and answer its body."""
        method, path = next((m, p) for n, m, p in READS if n == name)
        got = (client.get(path) if method == "GET"
               else client.post(path, json={"params": {"project": PROJECT}}))
        assert got.status_code == 200, (name, got.status_code, got.text[:400])
        return got.json()
