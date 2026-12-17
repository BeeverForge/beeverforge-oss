"""The `embed` extra's installed set can build and run a static model — and the declaration holds
the set still (2026-12-17).

THE DEFECT: `model2vec` was pinned alone; the `tokenizers` it reads with was not, and a rebuilt
image took `tokenizers 1.0.0`, which has no `Tokenizer.get_vocab` — the call `model2vec` makes to
build a model. The load failed on every search, the index answered by exact words, and the doctor
said "on". The first test fails on such a set; the second keeps the declaration from drifting back.
"""

from __future__ import annotations

import re
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def test_the_installed_pair_can_build_and_run_a_static_model():
    pytest.importorskip("model2vec", reason="the `embed` extra is not installed")
    from beeverforge.adapters.embed.base import EmbedderUnavailable
    from beeverforge.adapters.embed.local import LocalRow

    try:
        LocalRow.library_works()
    except EmbedderUnavailable as exc:  # pragma: no cover — the failure is the message
        pytest.fail(f"the installed embedding set cannot run a model: {exc}")


def test_a_library_that_cannot_run_a_model_is_refused_with_the_versions(monkeypatch):
    """Whatever the cause inside the library, the row says so and names what is installed."""
    import types

    from beeverforge.adapters.embed.base import EmbedderUnavailable
    from beeverforge.adapters.embed.local import LocalRow

    def broken(*_a, **_k):
        raise AttributeError("'Tokenizer' object has no attribute 'get_vocab'")

    monkeypatch.setitem(sys.modules, "model2vec", types.SimpleNamespace(StaticModel=broken))
    pytest.importorskip("numpy")
    pytest.importorskip("tokenizers")
    with pytest.raises(EmbedderUnavailable, match=r"cannot run it.*get_vocab.*tokenizers "):
        LocalRow.library_works()


def test_the_extra_pins_the_library_and_its_readers_exactly():
    extra = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"][
        "optional-dependencies"]["embed"]
    pinned = {re.split(r"==", spec)[0]: spec for spec in extra if "==" in spec}
    for name in ("model2vec", "tokenizers", "safetensors"):
        assert name in pinned, f"the `embed` extra must pin {name} exactly, not leave a range"
    assert len(pinned) == len(extra), f"a loose requirement in the `embed` extra: {extra}"
