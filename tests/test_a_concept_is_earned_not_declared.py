# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import json
import subprocess
from pathlib import Path

from beeverforge.onboarding.context import RepoSurvey, SurveyedModule


def _repo(tmp_path: Path) -> Path:
    """A repository with one real file, so a citation has something to resolve against."""
    (tmp_path / "billing").mkdir()
    (tmp_path / "billing" / "rules.py").write_text("def charge():\n    return 1\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    return tmp_path


def _survey(repo: Path, modules: list[SurveyedModule] | None = None) -> RepoSurvey:
    return RepoSurvey(repo=str(repo), modules=modules or [
        SurveyedModule(name="billing", path="billing", purpose="billing",
                       purpose_is_folder_name=True, files=1, file_changes=9)])


def _answer(**over) -> str:
    base = {
        "type": "policy", "title": "Billing rules", "description": "How charging works.",
        "what_it_does": "Charges once per order.",
        "business_rules": [{"text": "A charge is never issued twice",
                            "cites": ["billing/rules.py:2"]}],
        "caveats": [],
    }
    base.update(over)
    return json.dumps(base)
