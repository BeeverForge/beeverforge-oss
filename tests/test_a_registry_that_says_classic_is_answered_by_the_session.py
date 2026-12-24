"""A registry written before there was one way to converse says `conversation: classic`. It loads,
and the project is answered by its session like any other (ADR-0061)."""
# ruff: noqa: F811 — `session` and `git_bed` are fixtures, imported by name

from __future__ import annotations

import uuid

import yaml

from beeverforge.product import engine
from beeverforge.product.module import ProductModule
from beeverforge.registry import ProjectRegistry
from tests.a_product_session import ADMIN, git_bed, session  # noqa: F401
from tests.a_scripted_session import Scripted


def test_a_project_the_registry_calls_classic_is_answered_by_its_session(session, tmp_path):
    entry = session.project.model_dump(mode="json")
    entry["product"]["conversation"] = "classic"
    path = tmp_path / "registry.yaml"
    path.write_text(yaml.safe_dump({"projects": {session.project.name: entry}}), encoding="utf-8")
    project = ProjectRegistry(path).get(session.project.name)
    harness = Scripted("All is well.")

    engine.turn(project, engine.Message(
        project=project.name, conversation=f"person:{ADMIN}", speaker=ADMIN, direct=True,
        text="how are we doing?", id=uuid.uuid4().hex),
        module=ProductModule(project, agent=harness))

    assert len(harness.runs) == 1
