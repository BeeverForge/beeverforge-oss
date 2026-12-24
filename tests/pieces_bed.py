"""What the tests of a long text found in pieces need: an embedder that DILUTES, like a static
model does - a text's vector is the mean of its words' - and builders for long text with one fact
buried at a chosen place.

THE EMBEDDER. A concept word counts for a lot in its concept's dimension, every other word adds to
one noise dimension by its square root, and the vector is unit length. A line with one concept word
among two hundred others still points at the concept (cosine about 0.8); the same word among five
thousand is a vector of nothing in particular (under the search's floor of 0.3) - which is exactly
how one vector of a long line loses what was said in its middle.
"""

from __future__ import annotations

import math
import re
from pathlib import Path

from beeverforge.product.corpus import Requirement
from beeverforge.product.index.store import Index
from beeverforge.product.index.sync import sync

CONCEPTS = (
    {"refund", "reimbursement", "moneyback", "reembolso", "devolucao"},
    {"warranty", "guarantee", "garantia"},
    {"courier", "shipping", "freight", "transportadora", "frete"},
    {"invoice", "billing", "fatura", "cobranca"},
)
FILLER = "alpha bravo charlie delta echo foxtrot golf hotel india juliet kilo lima mike".split()


class Diluting:
    id = "stub:diluting"
    dims = len(CONCEPTS) + 1

    def __init__(self) -> None:
        self.calls = 0

    def embed(self, texts):
        self.calls += len(texts)
        out = []
        for text in texts:
            words = re.findall(r"[a-z]+", str(text).lower())
            vector = [0.0] * self.dims
            for w in words:
                for i, concept in enumerate(CONCEPTS):
                    if w in concept:
                        vector[i] += 20.0
                        break
                else:
                    vector[-1] += 1.0
            vector[-1] = math.sqrt(vector[-1])
            norm = math.sqrt(sum(x * x for x in vector)) or 1.0
            out.append([x / norm for x in vector])
        return out


def prose(words: int, seed: int = 0, *, paragraphs: bool = True) -> str:
    """`words` words of filler, in sentences and (unless told not to) paragraphs, no concept word
    in them."""
    out, sentence = [], []
    for n in range(words):
        sentence.append(FILLER[(n * 7 + seed) % len(FILLER)])
        if len(sentence) == 12:
            out.append(" ".join(sentence).capitalize() + ".")
            sentence = []
            if paragraphs and len(out) % 5 == 0:
                out.append("\n\n")
    if sentence:
        out.append(" ".join(sentence).capitalize() + ".")
    return " ".join(out).replace(" \n\n ", "\n\n")


def long_line(fact: str, *, before: int, after: int) -> str:
    return f"{prose(before, 1)}\n\n{fact}\n\n{prose(after, 2)}"


def requirement(number: int, body: str, *, status: str = "accepted", superseded_by=None):
    return Requirement(number=number, slug=f"rule-{number}", path=f"{number:04d}-rule-{number}.md",
                       title=f"rule {number}", status=status, superseded_by=superseded_by,
                       body=f"# REQ-{number:04d} - rule {number}\n\n{body}", date="2026-05-01")


class Corpus:
    def __init__(self, *reqs) -> None:
        self.requirements = list(reqs)


def index_of(tmp_path: Path, key: str = "acme") -> Index:
    return Index(key, path=tmp_path / "index" / "memory.sqlite")


def built(tmp_path: Path, *, said=(), reqs=(), cards=None, embedder=None) -> Index:
    index = index_of(tmp_path)
    sync(index, corpus=Corpus(*reqs) if reqs else None, cards=cards, member="board",
         said=list(said) if said else None, embedder=embedder, embed_limit=None)
    return index
