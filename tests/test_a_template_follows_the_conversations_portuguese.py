"""A template follows the conversation's Portuguese, in its variant (#491).

A product language is a free-form code a person types: `pt`, `pt-br`, `pt_BR`, `pt-PT`. The
catalogues hold `pt-BR` (and sometimes `pt-PT`) entries, and every reader matched the key
exactly, so every spelling but `pt-BR` read the English template in a Portuguese conversation:
"Requirement 1 became 2 tasks", "Confirm and record". The model was given no dialect rule for
those spellings either. And Brazilian templates carried European forms ("registado", "está a ser
construído"), which a Brazilian reader reads as meant for somebody else.

WHAT THE SCAN IS, AND IS NOT. `_EUROPEAN` is a list of forms, each one found in these catalogues
or named by the product's own dialect rule (`voice.LANGUAGE_RULES`). It holds those forms out of
the Brazilian templates; it does not prove a template reads as Brazilian. A form both variants
use ("à espera de", "ter de") is not in it.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from beeverforge.contracts.project import Project, ProviderRef
from beeverforge.ops import impediment
from beeverforge.product import cards, confirm, voice
from beeverforge.product.authoring import WriteResult
from beeverforge.techlead import memory as tl_memory
from beeverforge.techlead import voice as tl_voice
from tests.the_tree_read_once import could_say, parsed, source_text

ROOT = Path(__file__).resolve().parents[1]

#: The European forms no Brazilian template carries, each with what Brazil writes instead.
_EUROPEAN = re.compile(r"\b(" + "|".join((
    r"regist(?!r)\w*",                  # registo, registado, registar: "registro", "registrado"
    r"ficheiros?", r"ecrãs?",            # "arquivo", "tela"
    r"equipas?",                         # "time", "equipe" ("equipamento" is Brazilian too)
    r"utilizador\w*",                    # "usuário"
    r"actua(?:l|is|lmente|liz\w*)",      # the spelling before the 1990 agreement: "atual"
    # "está a ser construído": Brazil says it with the gerund, "está sendo construído"
    r"est(?:ou|á|amos|ão|ava|avam) a (?!par\b)\w+[aei]r",
    r"precis\w+ de \w+[aei]r",           # "preciso de saber": "preciso saber"
    r"(?:fic|cont|fal)\w* consigo",      # "fica consigo": "fica com você"
    r"peg\w+ n[oa]s? (?:cart|ticket|card)\w*",   # "pegar no cartão": "pegar o cartão"
)) + r")\b", re.IGNORECASE)
#: Every spelling of Brazilian Portuguese a person types as a product's language.
_BRAZILIAN = ("pt", "pt-br", "pt_BR", "PT-BR", " pt-BR ")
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


def test_a_bare_code_reads_the_products_variant_whatever_the_catalogue_order():
    """`pt` is Brazilian Portuguese by decision, never by which key a table lists first."""
    for catalogue in ({"pt-PT": "pt", "pt-BR": "br", "en": "en"},
                      {"pt-BR": "br", "pt-PT": "pt", "en": "en"}):
        for bare in ("pt", "PT", " pt "):
            assert voice._pick(catalogue, bare) == "br", (bare, list(catalogue))
        assert voice._pick(catalogue, "pt-pt") == "pt", list(catalogue)
        assert voice._pick(catalogue, "pt-AO") == "br", list(catalogue)
    # a table with one Portuguese entry serves every Portuguese with it
    european = {"pt-PT": "pt", "en": "en"}
    assert voice._pick(european, "pt") == voice._pick(european, "pt-BR") == "pt"
    # a language with no variant of the product's: one entry, however the table is ordered
    one = {"es-MX": "mx", "es-AR": "ar", "en": "en"}
    other = {"es-AR": "ar", "es-MX": "mx", "en": "en"}
    assert voice._pick(one, "es") == voice._pick(other, "es") == "ar"


@pytest.mark.parametrize("code", _BRAZILIAN)
def test_the_model_is_told_to_write_brazilian_portuguese(code):
    """The dialect rule reaches the prompt however the product spells its language."""
    assert voice.language_rules(code) == voice.LANGUAGE_RULES["pt-BR"]
    assert "BRAZILIAN Portuguese" in voice.language_rules(code, replying=True)


def test_the_dialect_rule_never_names_a_variant_nobody_asked_for():
    """A region with no rule of its own gets its language's rule or none, never another region's."""
    assert voice.language_rules("pt-pt") == voice.LANGUAGE_RULES["pt-PT"]
    assert voice.language_rules("en-GB") == voice.LANGUAGE_RULES["en"]
    assert voice.language_rules("pt-AO") == ""
    assert voice.language_rules("xx-YY") == ""


def test_the_harness_directive_names_the_variant_of_a_bare_code():
    """"Write in **pt**" left the dialect to the model; a bare code is named by its variant."""
    from beeverforge.adapters.agent.roles import language_directive

    for bare in ("pt", " PT "):
        assert "Write in **pt-BR** by default" in language_directive(bare), bare
    assert "Write in **pt-PT** by default" in language_directive("pt-PT")
    assert "Write in **es** by default" in language_directive("es")
    assert "Write in **en** by default" in language_directive(None)


@pytest.mark.parametrize("code", _BRAZILIAN)
def test_the_tech_lead_speaks_portuguese_however_the_code_is_spelled(code):
    """The operator's phrasebook resolves the code the way the client's does."""
    assert tl_voice.pick({"pt-BR": "br", "en": "en"}, code) == "br"
    said = tl_voice.say(tl_voice.NARRATION, "gather.answered", code, who="Ana", where="docs")
    assert said.startswith("Obrigada, Ana")


def test_a_products_own_portuguese_layout_serves_a_pt_conversation(tmp_path):
    """A card layout is found by the language it is in, not by the spelling of its file name."""
    own = cards.load_template(language="pt-BR").replace("## Objetivo", "## Meta do cartão")
    (tmp_path / "cards").mkdir()
    (tmp_path / "cards" / "template.pt-BR.md").write_text(own, encoding="utf-8")

    for code in _BRAZILIAN:
        assert cards.load_template(str(tmp_path), language=code) == own, code
    assert cards.load_template(str(tmp_path), language="en") == cards.load_template(language="en")


def test_a_products_layout_of_another_region_does_not_displace_the_shipped_one(tmp_path):
    """A product's own `pt-PT` layout serves `pt-PT`; a Brazilian conversation keeps the shipped
    Brazilian layout, as it did before layouts were found by their language."""
    european = cards.load_template(language="pt-BR").replace("## Objetivo", "## Objetivo (PT)")
    (tmp_path / "cards").mkdir()
    (tmp_path / "cards" / "template.pt-PT.md").write_text(european, encoding="utf-8")

    for code in ("pt-PT", "pt-pt", "pt_PT"):
        assert cards.load_template(str(tmp_path), language=code) == european, code
    for code in _BRAZILIAN:
        assert cards.load_template(str(tmp_path), language=code) \
            == cards.load_template(language="pt-BR"), code


def test_the_language_floor_reads_a_code_spelled_with_an_underscore():
    """`pt_BR` is Portuguese to the check that a card is in the conversation's language."""
    from beeverforge.language.written import base, not_in

    english = ("The page is slow when the list of orders is opened, and it should not be like "
               "that for the people who have to use it on a phone.")
    assert base("pt_BR") == base(" PT-br ") == "pt"
    assert not_in(english, "pt-BR") == "en"
    assert not_in(english, "pt_BR") == "en"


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
    """No Brazilian template carries a form of `_EUROPEAN`; the exemption is live."""
    found, exempted = [], set()
    for path in sorted((ROOT / "beeverforge").rglob("*.py")):
        # EVERY FILE THAT NAMES A BRAZILIAN CATALOGUE IS PARSED. The source was searched for the
        # forms first, and a form written across two lines of a literal ("volto a pegar " /
        # "no cartão") is not in the source as text: three cuts of the mutation plan survived.
        if not could_say(source_text(path), r"pt-BR"):
            continue
        rel = path.relative_to(ROOT).as_posix()
        for target, line, word in _european_forms(path):
            if (rel, target) in _EXEMPT:
                exempted.add((rel, target))
            else:
                found.append(f"{rel}:{line} says {word!r} in a pt-BR template")
    # the shipped layouts are Brazilian templates too, and they are not Python: read as text
    layouts = sorted((ROOT / "beeverforge").rglob("*.pt-BR.md"))
    for path in layouts:
        rel = path.relative_to(ROOT).as_posix()
        found += [f"{rel} says {match.group(0)!r} in a pt-BR layout"
                  for match in _EUROPEAN.finditer(path.read_text(encoding="utf-8"))]
    assert not found, "\n".join(found)
    assert exempted == _EXEMPT, f"a dead exemption: {_EXEMPT - exempted}"
    assert layouts, "no `*.pt-BR.md` layout was found: this scan read none"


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


def _local(language: str) -> Project:
    """A project whose impediments land on the person's own board."""
    return Project(name="reservas-web", repo_path="/tmp/reservas-web", language=language,
                   tracker=ProviderRef(kind="local", repo="reservas-web"))


def _repointed(language: str) -> str:
    from beeverforge.runtime.temporal import activities

    return activities._repointed_text(["#1"], 7, language=language, agent_name="")


#: Every site this change routed through the variant lookup, said for one language.
_SAID = {
    "tech_lead": lambda lang: tl_voice.say(tl_voice.NARRATION, "gather.chase", lang, mention="@a"),
    "tech_lead_memory": lambda lang: tl_voice.say(tl_memory.MEMORY, "reason", lang, failed=3),
    "impediment_title": lambda lang: impediment.title_on(_local(lang), impediment.PRODUCT_NO_CODE),
    "repointed_cards": _repointed,
    "card_layout": lambda lang: cards.load_template(language=lang),
    "defect_layout": lambda lang: cards.load_template(kind="defect", language=lang),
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
