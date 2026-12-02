"""A template follows the conversation's Portuguese, in its variant (#491).

A product language is a free-form code a person types: `pt`, `pt-br`, `pt_BR`, `pt-PT`. The
catalogues hold `pt-BR` (and sometimes `pt-PT`) entries, and `voice._pick` matched the key
exactly, so every spelling but `pt-BR` read the English template in a Portuguese conversation:
"Requirement 1 became 2 tasks", "Confirm and record". And one Brazilian template said
"registado", a European form a Brazilian reader reads as meant for somebody else.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from beeverforge.product import confirm, voice
from beeverforge.product.authoring import WriteResult
from tests.the_tree_read_once import could_say, parsed, source_text

ROOT = Path(__file__).resolve().parents[1]

_EUROPEAN = re.compile(r"\b(registad\w*|ficheiro\w*|ecrã\w*|equipa\w*)", re.IGNORECASE)
_PT_KEYS = ("pt-BR", "pt")
#: (path, assignment target): LANGUAGE_RULES names the words in order to forbid them to the model.
_EXEMPT = {("beeverforge/product/voice.py", "LANGUAGE_RULES")}


def test_pick_resolves_portuguese_by_its_variant():
    """Exact key, any spelling of it, the base language, then the default and English."""
    both = {"pt-BR": "br", "pt-PT": "pt", "en": "en"}
    brazil = {"pt-BR": "br", "en": "en"}

    assert voice._pick(both, "pt-PT") == "pt"
    assert voice._pick(brazil, "pt-PT") == "br"
    for spelled in ("pt", "pt-br", "pt_BR", "PT-BR", " pt-BR ", "pt-BR"):
        assert voice._pick(brazil, spelled) == "br", spelled
        assert voice._pick(both, spelled) == "br", spelled
    for unknown in ("es", "", None):
        assert voice._pick(both, unknown) == "en", unknown
    assert voice._pick({"pt-BR": ("a", "b"), "en": ("c", "d")}, "pt") == ("a", "b")


def _strings(node: ast.AST):
    for sub in ast.walk(node):
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
            yield sub


def _target(tree: ast.Module, node: ast.Dict) -> str:
    """The name of the module-level assignment holding `node`, or ""."""
    for stmt in tree.body:
        if isinstance(stmt, (ast.Assign, ast.AnnAssign)) and any(
                sub is node for sub in ast.walk(stmt)):
            targets = stmt.targets if isinstance(stmt, ast.Assign) else [stmt.target]
            return next((t.id for t in targets if isinstance(t, ast.Name)), "")
    return ""


def _european_forms(path: Path):
    """(target, line, word) for every European form under a pt-BR/pt key of an `en` catalogue."""
    tree = parsed(path)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        keys = {k.value: v for k, v in zip(node.keys, node.values, strict=True)
                if isinstance(k, ast.Constant) and isinstance(k.value, str)}
        if "en" not in keys:
            continue
        for key in _PT_KEYS:
            if key not in keys:
                continue
            for const in _strings(keys[key]):
                for match in _EUROPEAN.finditer(const.value):
                    yield _target(tree, node), const.lineno, match.group(0)


@pytest.mark.whole_tree
def test_no_pt_br_template_carries_a_european_form():
    """No Brazilian template says registado, ficheiro, ecrã or equipa; the exemption is live."""
    found, exempted = [], set()
    for path in sorted((ROOT / "beeverforge").rglob("*.py")):
        text = source_text(path)
        if not (could_say(text, r"pt-BR") and could_say(text, _EUROPEAN)):
            continue
        rel = path.relative_to(ROOT).as_posix()
        for target, line, word in _european_forms(path):
            if (rel, target) in _EXEMPT:
                exempted.add((rel, target))
            else:
                found.append(f"{rel}:{line} says {word!r} in a pt-BR template")
    assert not found, "\n".join(found)
    assert exempted == _EXEMPT, f"a dead exemption: {_EXEMPT - exempted}"


@pytest.mark.parametrize("lang", ["pt", "pt-br"])
def test_a_breakdown_reads_portuguese_in_a_pt_conversation(lang):
    """"Requirement 1 became…" is said in Portuguese however the conversation spells it."""
    reply = confirm._breakdown_reply([WriteResult(ok=True, ref="#40")], 1, "", lang)

    assert "O requisito 1 virou" in reply
    assert "Requirement 1 became" not in reply


def test_the_confirmation_buttons_read_portuguese_for_pt():
    """The confirmation's buttons and a parked card's controls follow the conversation."""
    assert voice.confirm_labels(language="pt")[0] == "Confirmar e registrar"
    first, second = voice.parked_controls("pt"), voice.parked_controls("pt")
    assert first == voice.parked_controls("pt-BR")
    assert first is not second


def _readiness(**given):
    from types import SimpleNamespace

    fields = dict(ready=[], needs_refinement=[], todo=[], in_progress=1, wasting_capacity=False,
                  blocked_by_refinement=False, idle=False)
    return SimpleNamespace(**(fields | given))


def _triage(*kinds):
    from types import SimpleNamespace

    found = [SimpleNamespace(kind=kind, ticket="#7") for kind in kinds]
    return SimpleNamespace(observations=found, skipped=[])


#: Every site this change routed through `_pick`, said for one language.
_SAID = {
    "on_it": lambda lang: voice.on_it(language=lang, seed="x"),
    "stage_text": lambda lang: voice.stage_text("reading", language=lang),
    "announcement": lambda lang: voice.announcement(product="P", language=lang),
    "first_move": lambda lang: voice.announcement(product="P", language=lang,
                                                  readiness=_readiness(ready=["#1"])),
    "question_for": lambda lang: voice.question_for("stalled", lang),
    "triage_report": lambda lang: voice.triage_report(_triage("stalled"), language=lang),
    "triage_clean": lambda lang: voice.triage_report(_triage(), language=lang),
    "situation": lambda lang: voice.situation(_readiness(), language=lang),
    "trend": lambda lang: voice.situation(_readiness(), previous_backlog=3, language=lang),
}


@pytest.mark.parametrize("site", sorted(_SAID))
def test_every_routed_site_reads_portuguese_for_pt(site):
    """A `pt` conversation hears each of these sites in Brazilian Portuguese, not in English."""
    said = _SAID[site]

    assert said("pt") == said("pt-BR")
    assert said("pt") != said("en")
