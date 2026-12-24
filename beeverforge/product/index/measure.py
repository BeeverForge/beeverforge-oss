"""Does the product's search find the right source? Counted, on a set that ships with it (#1302).

THE SET is `measure_set/`: a made-up product's context repository and questions a person of the
business would ask about it, each with the source that answers it. THE MEASURE reads that
repository and searches it with the product's own code (`documents/ingest.py`, `corpus.py`,
`sync.py`, `search.py`) and counts, from the same searches, two things for the first 3 hits and
the first 8. No model writes a word and nothing judges an answer: the embedder is the only model.

    by source      the answering source is among them, wherever its hit opens
    at the place   …and its hit opens at the named section: a long file found at a neighbouring
                   section is found by source and missed at the place

A RUN THAT DID NOT SEARCH BY MEANING FAILS BY NAME, whatever its counts. Search once fell back to
exact words for days and answered all the while; that is what this is for.

The deployment's own index, records and search record are never touched: the run has a folder of
its own, removed with it.

`beeverforge doctor` runs it on a deployment; CI runs it through `scripts/search_measure.py`.
"""

from __future__ import annotations

import shutil
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import yaml

SET_DIR = Path(__file__).with_name("measure_set")

#: The counts, as they are named to a person.
BY_SOURCE, AT_THE_PLACE = "by source", "at the place"

#: The floors per pinned model, keyed by `Embedder.id`: for each count, `(first 3, first 8)`
#: questions. Each is two questions under what was measured when the set was written
#: (28 questions), so that one or two moving with a new release of a library are not an alarm and
#: three are. A model that is not here has no floor: its counts are said, not judged.
FLOORS: dict[str, dict[str, tuple[int, int]]] = {
    # potion-multilingual-128M: measured 20 and 25 by source, 13 and 15 at the place
    "local:14b5eb39cb4ce566": {BY_SOURCE: (18, 23), AT_THE_PLACE: (11, 13)},
    # potion-base-8M, English only: measured 16 and 19 by source, 10 and 12 at the place
    "local:f65d0f325faadc1e": {BY_SOURCE: (14, 17), AT_THE_PLACE: (8, 10)},
}


@dataclass(frozen=True)
class Question:
    id: str
    question: str
    source: str
    #: the heading the answer sits under, for a source long enough to have places
    section: str = ""


@dataclass(frozen=True)
class Count:
    """One way of counting: the questions not found among the first 3 and the first 8, by id."""

    total: int
    missed3: tuple[str, ...]
    missed8: tuple[str, ...]

    @property
    def top3(self) -> int:
        return self.total - len(self.missed3)

    @property
    def top8(self) -> int:
        return self.total - len(self.missed8)


@dataclass(frozen=True)
class Measured:
    source: Count
    place: Count
    #: why search did not run by meaning — "" when every question's search did
    degraded: str
    embedder: str
    seconds: float

    @property
    def floors(self) -> dict[str, tuple[int, int]] | None:
        return FLOORS.get(self.embedder)

    def counts(self) -> tuple[tuple[str, Count], ...]:
        return (BY_SOURCE, self.source), (AT_THE_PLACE, self.place)

    def numbers(self) -> str:
        """Both counts in words a person reads, by source first."""
        total = self.source.total
        source, place = (f" (floors {a} and {b})" if self.floors else ""
                         for a, b in ((self.floors or {}).get(name, (0, 0))
                                      for name, _count in self.counts()))
        return (f"the answering source for {self.source.top3} of {total} in the first 3 and "
                f"{self.source.top8} of {total} in the first 8{source}; it opens at the right "
                f"section for {self.place.top3} and {self.place.top8}{place}")

    def failures(self) -> list[str]:
        """What is wrong with this run — `[]` when nothing is."""
        if self.degraded:
            return [f"search did NOT run by meaning: {self.degraded}"]
        if self.floors is None:
            return []
        return [f"{name}: {found} of {count.total} in the first {n} is under the floor of {floor} "
                f"— not found: {', '.join(missed)}"
                for name, count in self.counts()
                for n, found, floor, missed in
                ((3, count.top3, self.floors[name][0], count.missed3),
                 (8, count.top8, self.floors[name][1], count.missed8))
                if found < floor]


def questions(set_dir: Path = SET_DIR) -> list[Question]:
    asked = yaml.safe_load((set_dir / "questions.yaml").read_text(encoding="utf-8"))
    return [Question(**entry) for entry in asked]


def opens_there(question: Question, hit) -> bool:
    """Whether `hit` opens where the answer is — for a question that names no section, anywhere."""
    here = f"§ {question.section}"
    return not question.section or hit.locator == here or hit.locator.startswith(f"{here},")


class _NobodyReads:
    """The documents' reader that asks no model: the measure searches their text alone."""

    def read(self, record, *, part=(1, 1)):
        from beeverforge.product.documents.reading import Reading

        return Reading(by="not read by a model")


def build(folder: Path, *, embedder=None, degraded: str = "", set_dir: Path = SET_DIR):
    """The set's index, built in `folder` as the product builds its own."""
    from beeverforge.product.corpus import load_corpus
    from beeverforge.product.documents.ingest import ingest
    from beeverforge.product.documents.store import Store
    from beeverforge.product.index.store import Index
    from beeverforge.product.index.sync import sync

    # A COPY, so that no date is read from the history of whatever checkout the package sits in
    context = folder / "context"
    shutil.copytree(set_dir / "context", context)
    project = SimpleNamespace(name="search-measure", product=None)
    store = Store("project:search-measure", root=folder / "records")
    ingest(project, root=context, store=store, reader=_NobodyReads(),
           announce=lambda *_a, **_kw: False)
    index = Index(store.key, path=folder / "index" / "memory.sqlite")
    sync(index, records=store, corpus=load_corpus(context / "requirements"), embedder=embedder,
         degraded=degraded, embed_limit=None)
    return index


def measure(embedder=None, degraded: str = "", *, set_dir: Path = SET_DIR) -> Measured:
    """Build the set's index and put every question to the product's search. `embedder` and
    `degraded` are what `adapters/embed/registry.py::for_the_index` answers."""
    from beeverforge.product.index.search import DEFAULT_LIMIT, Query, search

    started = time.monotonic()
    asked = questions(set_dir)
    #: (count's name, how many first hits) -> the questions not found among them
    missed: dict[tuple[str, int], list[str]] = {
        (name, n): [] for name in (BY_SOURCE, AT_THE_PLACE) for n in (3, 8)}
    why = "" if embedder is not None else degraded or "no embedder is configured"
    with tempfile.TemporaryDirectory(prefix="search-measure-") as tmp:
        index = build(Path(tmp), embedder=embedder, degraded=degraded, set_dir=set_dir)
        for q in asked:
            found = search(index, Query(q.question, limit=DEFAULT_LIMIT), embedder=embedder,
                           degraded=degraded)
            why = why or found.degraded
            # one hit per source (`search._assemble`), so a source has one rank and one place
            rank, hit = next(((n, h) for n, h in enumerate(found.hits, 1)
                              if h.source == q.source), (None, None))
            there = hit is not None and opens_there(q, hit)
            for (name, n), ids in missed.items():
                if rank is None or rank > n or (name == AT_THE_PLACE and not there):
                    ids.append(q.id)
    source, place = (Count(len(asked), tuple(missed[name, 3]), tuple(missed[name, 8]))
                     for name in (BY_SOURCE, AT_THE_PLACE))
    return Measured(source=source, place=place, degraded=why,
                    embedder=getattr(embedder, "id", ""), seconds=time.monotonic() - started)
