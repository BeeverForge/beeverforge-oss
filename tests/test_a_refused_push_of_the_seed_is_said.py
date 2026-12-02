"""#893: a context repository whose push git refuses its owner is a said failure, not a raw
`gitowner.Refused` escaping `seed_context_repository`."""
from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from beeverforge import gitowner


def test_a_refused_push_of_the_seed_raises_a_value_error_that_says_why(monkeypatch, tmp_path):
    from beeverforge.adapters.forge import registry
    from beeverforge.product import onboard

    class Creating:
        def create_repository(self, *, name):
            return name, True

        def clone_url(self, name):
            return str(tmp_path / "ctx.git")

    @contextmanager
    def serving(args, target=""):
        if "push" in args:
            raise gitowner.Refused("git refused the repository: run it as its owner")
        yield list(args)

    @contextmanager
    def upload_pack(target):
        yield []

    class Done:
        returncode = 1

    monkeypatch.setattr(registry, "build_forge", lambda project: Creating())
    monkeypatch.setattr(gitowner, "run_git", lambda *a, **k: Done())
    monkeypatch.setattr(gitowner, "serving", serving)
    monkeypatch.setattr(gitowner, "upload_pack", upload_pack)
    monkeypatch.setattr(onboard.subprocess if hasattr(onboard, "subprocess") else __import__("subprocess"),
                        "run", lambda *a, **k: SimpleNamespace(returncode=0))
    with pytest.raises(ValueError, match="run it as its owner"):
        onboard.seed_context_repository(SimpleNamespace(name="p"), "ctx", sources=[])
