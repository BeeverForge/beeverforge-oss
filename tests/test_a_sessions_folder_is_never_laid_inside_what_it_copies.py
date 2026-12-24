"""The folder a session reads is a copy of the turn's view. A copy laid inside its own source has no
end: it is refused before the first file (seen when a context said no place for its documents)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from beeverforge.roles import running


def test_nothing_is_laid_inside_the_folder_it_copies(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "README.md").write_text("what it promises")
    module = SimpleNamespace(
        _workspace=lambda: (None, SimpleNamespace(path=tmp_path)),
        context=lambda: SimpleNamespace(docs_path=""), sight=lambda: None)

    with pytest.raises(RuntimeError, match="no end"):
        running.lay_the_ground(module, SimpleNamespace(name="acme"), "room")

    assert [one.name for one in tmp_path.iterdir()] == ["README.md"]
