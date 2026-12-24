"""Does the product's search find the right source? Counted, on a set that ships with it (#1302).

THE SET is `measure_set/`: a made-up product's context repository and questions a person of the
business would ask about it, each with the source that answers it. THE MEASURE reads that
repository and searches it with the product's own code (`documents/ingest.py`, `corpus.py`,
`sync.py`, `search.py`) and counts the questions whose source is among the first 3 hits and the
first 8. No model writes a word and nothing judges an answer: the embedder is the only model.

A RUN THAT DID NOT SEARCH BY MEANING FAILS BY NAME, whatever its counts. Search once fell back to
exact words for days and answered all the while; that is what this is for.

The deployment's own index, records and search record are never touched: the run has a folder of
its own, removed with it.

    python -m beeverforge.product.index.measure
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import yaml

SET_DIR = Path(__file__).with_name("measure_set")

#: The floors, `(first 3, first 8)` questions, per pinned model, keyed by `Embedder.id`. Each is two
#: questions under what was measured when the set was written (28 questions), so that one or two
#: moving with a new release of a library are not an alarm and three are. By words alone the same
#: set answers 5 and 7. A model that is not here has no floor: its counts are said, not judged.
FLOORS: dict[str, tuple[int, int]] = {
    "local:14b5eb39cb4ce566": (11, 13),  # potion-multilingual-128M: measured 13 and 15
    "local:f65d0f325faadc1e": (8, 10),   # potion-base-8M, English only: measured 10 and 12
}


@dataclass(frozen=True)
class Question:
    id: str
    question: str
    source: str
    #: the heading the answer sits under, for a source long enough to have places
    section: str = ""


@dataclass(frozen=True)
class Measured:
    total: int
    top3: int
    top8: int
    #: the questions whose source was not among the first 3, and the first 8, by id
    missed3: tuple[str, ...]
    missed8: tuple[str, ...]
    #: why search did not run by meaning — "" when every question's search did
    degraded: str
    embedder: str
    seconds: float

    @property
    def floors(self) -> tuple[int, int] | None:
        return FLOORS.get(self.embedder)

    def numbers(self) -> str:
        floor3, floor8 = self.floors or (None, None)
        said = [f"{self.top3} of {self.total} in the first 3",
                f"{self.top8} of {self.total} in the first 8"]
        if self.floors:
            said = [f"{said[0]} (floor {floor3})", f"{said[1]} (floor {floor8})"]
        return ", ".join(said)

    def failures(self) -> list[str]:
        """What is wrong with this run — `[]` when nothing is."""
        if self.degraded:
            return [f"search did NOT run by meaning: {self.degraded}"]
        if self.floors is None:
            return []
        return [f"{found} of {self.total} in the first {n} is under the floor of {floor} — not "
                f"found: {', '.join(missed)}"
                for n, found, floor, missed in ((3, self.top3, self.floors[0], self.missed3),
                                                (8, self.top8, self.floors[1], self.missed8))
                if found < floor]


def questions(set_dir: Path = SET_DIR) -> list[Question]:
    asked = yaml.safe_load((set_dir / "questions.yaml").read_text(encoding="utf-8"))
    return [Question(**entry) for entry in asked]


def answers(question: Question, hit) -> bool:
    """Whether `hit` is the source that answers `question` — and, for one that names a section,
    opens there: a long file named at the wrong place is the miss a reader meets."""
    if hit.source != question.source:
        return False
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
    missed3: list[str] = []
    missed8: list[str] = []
    why = "" if embedder is not None else degraded or "no embedder is configured"
    with tempfile.TemporaryDirectory(prefix="search-measure-") as tmp:
        index = build(Path(tmp), embedder=embedder, degraded=degraded, set_dir=set_dir)
        for q in asked:
            found = search(index, Query(q.question, limit=DEFAULT_LIMIT), embedder=embedder,
                           degraded=degraded)
            why = why or found.degraded
            rank = next((n for n, hit in enumerate(found.hits, 1) if answers(q, hit)), None)
            if rank is None or rank > 3:
                missed3.append(q.id)
            if rank is None or rank > 8:
                missed8.append(q.id)
    return Measured(total=len(asked), top3=len(asked) - len(missed3),
                    top8=len(asked) - len(missed8), missed3=tuple(missed3),
                    missed8=tuple(missed8), degraded=why,
                    embedder=getattr(embedder, "id", ""), seconds=time.monotonic() - started)


def main() -> int:
    """What CI runs: measure with the configured model, print, and fail by name. A model with no
    floor fails here — a run that judges nothing is not a pass."""
    from beeverforge.adapters.embed.registry import for_the_index

    embedder, why = for_the_index()
    measured = measure(embedder, why)
    print(f"search measure ({measured.embedder or 'no model'}, {measured.seconds:.1f} s): "
          f"{measured.numbers()}")
    print(f"not in the first 3: {', '.join(measured.missed3) or 'none'}")
    print(f"not in the first 8: {', '.join(measured.missed8) or 'none'}")
    wrong = measured.failures()
    if not wrong and measured.floors is None:
        wrong = [f"no floor is written for the model {measured.embedder}"]
    for line in wrong:
        print(f"FAIL: {line}", file=sys.stderr)
    return 1 if wrong else 0


if __name__ == "__main__":
    raise SystemExit(main())
