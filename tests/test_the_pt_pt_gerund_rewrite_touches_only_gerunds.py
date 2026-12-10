"""The European rewrite of "está fazendo" into "está a fazer" converts gerunds and nothing else
(review of the flow-v2 PR).

`language/pt_pt.py::_gerund` read any word after "estar", "ficar" or "continuar" that ends in
-ando, -endo or -indo as a gerund: "está lindo" came out "está a lir". A real gerund has a stem with
a vowel in it (the verbs whose stem is one letter are a short, named list: tendo, vendo, sendo,
vindo, dando, lendo, rindo), and the common words that merely end that way are named.
"""

from __future__ import annotations

import pytest

from beeverforge.language.pt_pt import to_pt_pt


@pytest.mark.parametrize("sentence", [
    "O resultado está lindo",
    "A pasta está no fundo",
    "O quadro está fundo",
    "O prazo está findo",
    "O texto está segundo a regra",
    "A análise ficou profundo",
    "A mesa está redondo",
    "Fica quando quiser",
    "O pedido está a fazer",
    "O resultado está estupendo",
    "O erro ficou horrendo",
])
def test_a_word_that_only_ends_like_a_gerund_is_left_alone(sentence):
    assert to_pt_pt(sentence) == sentence


def test_a_gerund_is_still_said_the_way_portugal_says_it():
    assert to_pt_pt("O sistema está fazendo o relatório") == "O sistema está a fazer o relatório"
    assert to_pt_pt("Estou vendo o quadro") == "Estou a ver o quadro"
    assert to_pt_pt("Ele continua lendo") == "Ele continua a ler"
    assert to_pt_pt("Fica esperando a resposta") == "Fica a esperar a resposta"
    assert to_pt_pt("Estamos saindo") == "Estamos a sair"
    assert to_pt_pt("Estava tendo problemas") == "Estava a ter problemas"


def test_the_stem_must_hold_a_vowel_or_be_one_of_the_named_short_verbs():
    assert to_pt_pt("Está lindo e está dando certo") == "Está lindo e está a dar certo"


def test_a_stem_with_no_vowel_is_no_gerund_even_where_no_list_names_the_word():
    """The rule on the stem, apart from the list: nothing the list has never seen (a made-up word,
    a name, a code) becomes an infinitive of consonants."""
    assert to_pt_pt("Está trindo") == "Está trindo"
    assert to_pt_pt("Ficou vivendo") == "Ficou a viver"
