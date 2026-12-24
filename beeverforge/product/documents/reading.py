"""The part of a record only a model can write — the summary and the decisions a document
mentions — written ONCE PER VERSION, never per question (#269 slice 1, ADR-0053 point 1).

A PORT OF ITS OWN, PYDANTIC IN AND OUT. A `Reader` is handed the record the parsers already made
(`DocumentRecord`: the normalised text and everything deterministic) and answers a `Reading`. The
default is the configured role's model (`adapters/extract/model.py`: the reviewer's harness, or a
declared role's), in a room holding the document's text and nothing else; a test hands its own.

EVERY FIELD IT WRITES IS MARKED AS A MODEL'S (`contracts/document.py::Derived`), with the harness
and model that wrote it. A reading that failed is recorded as failed, with why, and retried by a
later pass a bounded number of times — the text is not extracted again for it.

THE DOCUMENT IS UNTRUSTED TEXT, AND THE MODEL IS ASKED READ-ONLY. A document that tells the model
to do something can at most bend the summary it writes; the summary is marked as a model's, and it
is evidence to cite, never truth (#266 decision 15: a person confirms before anything is promoted).
"""

from __future__ import annotations

from pathlib import Path
from typing import Protocol, runtime_checkable

from pydantic import BaseModel, Field

from beeverforge.contracts.document import Decision, DocumentRecord
from beeverforge.memory import in_memory

#: The phase the harness is asked under.
PHASE = "documents_record"
#: How much of a document's text one reading takes: what a model opens of a file at once. A longer
#: one is read in parts of this length, to its end (`ingest._read_with_model`), where its first part
#: alone was read and every decision past it, or past the fiftieth, was in no record.
READ_CHARS = 60_000
#: The longest summary kept.
SUMMARY_CHARS = 1_200


class Reading(BaseModel):
    """What a reader answers: the summary and the decisions — or, with `error`, why it could not."""

    summary: str = ""
    decisions: list[Decision] = Field(default_factory=list)
    #: `harness/model` of what wrote it
    by: str = ""
    error: str = ""


@runtime_checkable
class Reader(Protocol):
    def read(self, record: DocumentRecord, *, part: tuple[int, int] = (1, 1)) -> Reading:
        """`part` is which part of how many `record.text` is — `(0, n)` for the text that says, in
        order, what each of the `n` parts is about, which the whole's summary is written from."""
        ...


def prompt(record: DocumentRecord, *, part: tuple[int, int] = (1, 1)) -> str:
    about = [f"`{record.path}`", f"a {record.type or 'document'}"]
    if record.title:
        about.append(f"titled {record.title!r}")
    if record.date:
        about.append(f"dated {record.date}")
    return (
        f"The file `document.txt` in this directory holds the text of a document from a product's "
        f"context repository: {', '.join(about)}."
        + _which_part(*part)
        + "\n\nRead it and answer with ONE JSON object and nothing else:\n\n"
        '{"summary": "…", "decisions": [{"text": "…", "date": "YYYY-MM-DD or empty"}]}\n\n'
        "- `summary`: at most three sentences — what the document is and what it says that "
        "matters to the product.\n"
        "- `decisions`: every decision the document RECORDS — something decided, agreed, "
        "approved, chosen, dropped or reversed — as close to its own words as you can, each with "
        "the date it was taken when the document gives one. An empty list when it records none. "
        "Never infer a decision the document does not state.")


def _which_part(n: int, of: int) -> str:
    if of == 1:
        return ""
    if not n:
        return (f" It was read in {of} parts: the file holds what each part says, in order. "
                "Summarise the WHOLE document from them; its decisions are already recorded, so "
                "`decisions` is empty.")
    return f" It holds part {n} of {of} of the document: say what THIS part says and records."


def _decisions(value) -> list[Decision]:
    out = []
    for item in value if isinstance(value, list) else []:
        if isinstance(item, str) and item.strip():
            out.append(Decision(text=item.strip()))
        elif isinstance(item, dict) and str(item.get("text") or "").strip():
            date = str(item.get("date") or "").strip()
            out.append(Decision(text=str(item["text"]).strip(), date=date[:10]))
    return out


class ModelReader:
    """The default reader: the configured role's model, read-only, one document per room."""

    def __init__(self, *, project=None, harness=None) -> None:
        self.project = project
        self._harness = harness
        self._built = harness is not None
        self._why = ""

    def _asker(self):
        if not self._built:
            from beeverforge.adapters.extract import model as seam

            self._harness, self._why = seam.asker(self.project)
            self._built = True
        return self._harness

    def read(self, record: DocumentRecord, *, part: tuple[int, int] = (1, 1)) -> Reading:
        from beeverforge.adapters.agent.base import json_envelope
        from beeverforge.adapters.extract import model as seam

        harness = self._asker()
        if harness is None:
            return Reading(error=self._why or "no model can read documents here")
        with in_memory.scratch("beeverforge-reading-") as scratch:
            room = Path(scratch)
            (room / "document.txt").write_text(record.text, encoding="utf-8")
            said, why = seam.ask(harness, self.project, room, prompt(record, part=part),
                                 phase=PHASE)
        by = seam.described(harness, self.project)
        if said is None:
            return Reading(error=why, by=by)
        answer = json_envelope(said)
        if answer is None or not isinstance(answer.get("summary"), str):
            return Reading(error="the model's answer was not the JSON object it was asked for",
                           by=by)
        return Reading(summary=" ".join(answer["summary"].split())[:SUMMARY_CHARS],
                       decisions=_decisions(answer.get("decisions")), by=by)
