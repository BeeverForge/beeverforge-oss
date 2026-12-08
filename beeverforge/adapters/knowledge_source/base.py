"""The knowledge-source port — a search in, the passages it found out, as they are found (ADR-0052
D15, ADR-0041).

ONE METHOD, BECAUSE THE CORE CALLS ONE THING. Before the product role is asked, the core searches
the source with the query its own search runs (`index/retrieval.py::query_of`), within the product,
leaving out the places the role already reads natively, and writes the passages as one file of its
facts pack (`product/knowledge_found.py`). The role's own model writes the answer: a source hands
passages, never an answer, so a turn has one model and every claim it makes rests on a passage it
was handed. A source that can do more — answer, a graph — is asked for none of it here: a port that
grows because a provider has a feature is a leak with a Protocol on it (CONTRIBUTING.md).

AS THEY ARE FOUND. `search` yields a `Found` each time it knows more: BeeverForge Knowledge first
hands what the words as written found, then, when its account searches across languages, the whole
result with the query's words in its other languages too. A source with one answer yields once.
The core keeps the last one it was handed within its bound and stops waiting there
(`knowledge_found.py`): what the source had not found by then is said, never waited for.

LEAVING OUT IS THE SOURCE'S JOB. `excluding` names the places whose documents the role reads
natively — the product's context repository, its board — so the source never hands a copy of what
the role's own search already found. The source applies it where it decides what a reader may
read, before it ranks.

NOT ASKED IS A SENTENCE, NEVER A CRASH. A source that refuses, is rate-limited, errs, cannot be
reached, or sends back something that is not a search raises `NotAsked` with one sentence saying
which, and the turn goes on without it: the pack's manifest names the gap (ADR-0041: what could not
be read is not an absence). `Unreachable` is the one the core waits on before asking again, because
a source that is down would otherwise cost every turn a wait. The sentence never carries a
credential or what the source sent back.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class NotAsked(RuntimeError):
    """The source could not be asked, or did not answer; `str(exc)` is the one sentence a person
    reads, naming why and never a secret."""


class Unreachable(NotAsked):
    """The source could not be reached at all: refused, unresolved, or silent past the transport's
    own bound. The core does not ask it again for a while (`knowledge_found.PAUSE_SECONDS`)."""


@dataclass(frozen=True)
class Place:
    """A place whose documents the role reads natively, as the source's connectors name it: `kind`
    the kind of source (`git`, `factory`), `container` where it is (a repository's address, a
    factory project's name)."""

    kind: str
    container: str


@dataclass(frozen=True)
class Elsewhere:
    """Another document the source names about a passage: the one that supersedes it."""

    document_id: str
    title: str
    url: str | None


@dataclass(frozen=True)
class Passage:
    """One passage the source found, and the document it is of, as the source names them."""

    document_id: str
    version: int | None
    title: str
    url: str | None
    excerpt: str
    #: the headings the passage sits under, outermost first
    section: tuple[str, ...] = ()
    #: where its document sits in its source (a repository, then its folders), when it is known
    place: tuple[str, ...] = ()
    #: the kind of source it was read from (`confluence`, `git`) and its scope's place there
    source_kind: str = ""
    scope: str = ""
    #: when the source last read the document, as the source dates it (ISO 8601)
    observed_at: str = ""
    classification: str = ""
    deprecated: bool = False
    #: the document that supersedes this one, as the source's curation found it
    superseded_by: Elsewhere | None = None


@dataclass(frozen=True)
class Found:
    """What one search found so far, best first. `pending` names what the source is still
    searching (its other languages), empty when this is all of it; `read_as` is whom the source
    read as, when it says; `left_out` how many places of `excluding` held something the reader may
    read, when it says."""

    query: str
    passages: tuple[Passage, ...] = ()
    read_as: str = ""
    pending: tuple[str, ...] = ()
    left_out: int = 0


@runtime_checkable
class KnowledgeSource(Protocol):
    """One row: `search` yields what it found as it finds it, or raises `NotAsked` with why. A row
    whose `search` takes `stop` (a `threading.Event`) is handed one, set when the turn stops
    waiting: it ends its read there and closes what it opened. One that does not is called
    without it, and its reader ends when its own search does.

    A row whose `search` takes `person` is handed, when the product's binding asks for it
    (`product.knowledge.names_person`) and the turn has one, the subject the deployment's identity
    knows the person asking by — never text from the turn. It leaves the deployment, so a row
    sends it nowhere but its own service and writes it in no log line, sentence or audit text."""

    def search(self, query: str, *, product: str = "",
               excluding: tuple[Place, ...] = ()) -> Iterator[Found]: ...
