"""A message refused at the gate is a person's words, and it reaches no log line (#205).

`perform` writes one WARNING for each of its three refusals (out of scope, an installation row, not
an admin) and one INFO for what ran. The warnings printed every parameter, so a `product_say`
message refused by scope was written to the log in full, at a level an operator ships off the
host. A free-text parameter is now printed as the audit record keeps it, `{chars, sha256}`, and
a secret is still masked.
"""

from __future__ import annotations

import dataclasses
import hashlib
import re

import pytest

from beeverforge import actions
from beeverforge.actions import base, catalog

WORDS = "the client's salary is 91000 and she is leaving in March"

CASES = {
    "out of scope": (
        {}, actions.Actor(id="ba", via="panel", admin=True, scopes=frozenset({base.FLOOR})),
        "DENIED_SCOPE"),
    "by installation": (
        {"installation": True},
        actions.Actor(id="ba", via="panel", admin=True, scopes=frozenset({base.PRODUCT})),
        "DENIED_INSTALLATION"),
    "as not holding the role": (
        {"role": "operator"}, actions.Actor(id="eng", via="slack"), "DENIED"),
}


@pytest.mark.parametrize("case", CASES)
async def test_a_refused_message_reaches_no_log_line_at_any_level(case, monkeypatch, caplog):
    changes, by, marker = CASES[case]
    spec = dataclasses.replace(catalog.CATALOG["product_say"], **changes)
    monkeypatch.setattr(catalog, "CATALOG", {"product_say": spec})

    with caplog.at_level("DEBUG"):
        out = await actions.perform("product_say", by=by, project="demo", message=WORDS)

    assert not out.ok
    assert marker in caplog.text
    for word in ("salary", "91000", "leaving", WORDS):
        assert word not in caplog.text
    assert f"'chars': {len(WORDS)}" in caplog.text
    assert hashlib.sha256(WORDS.encode()).hexdigest() in caplog.text


async def test_a_secret_is_still_masked_beside_free_text(monkeypatch, caplog):
    spec = dataclasses.replace(catalog.CATALOG["promote"])
    monkeypatch.setattr(catalog, "CATALOG", {"promote": spec})
    by = actions.Actor(id="ba", via="panel", scopes=frozenset({base.PRODUCT}))

    with caplog.at_level("DEBUG"):
        await actions.perform("promote", by=by, project="demo", issue="1", version="1.0.0",
                              approver="alice", password="hunter2")

    assert "hunter2" not in caplog.text
    assert "***" in caplog.text


async def test_the_info_line_keeps_the_action_the_caller_and_the_kept_parameters(
        monkeypatch, caplog):
    async def ran(**_kw):
        return base.done("done")

    spec = dataclasses.replace(catalog.CATALOG["product_say"], run=ran)
    monkeypatch.setattr(catalog, "CATALOG", {"product_say": spec})
    by = actions.Actor(id="U9", display="Ana", via="slack")

    with caplog.at_level("INFO"):
        await actions.perform("product_say", by=by, project="demo", message=WORDS, thread="t1")

    line = next(r.getMessage() for r in caplog.records if r.getMessage().startswith("action="))
    assert "action=product_say" in line
    assert "Ana (via slack)" in line
    assert "'project': 'demo'" in line and "'thread': 't1'" in line
    assert WORDS not in caplog.text and "salary" not in caplog.text


#: The catalogue parameters that took a person's words and were missing from the hand-kept list.
UNLISTED = ("restated", "violates", "requirement", "decision", "term", "context", "display")


@pytest.mark.parametrize("name", UNLISTED)
def test_a_parameter_that_takes_words_is_digested_not_printed(name):
    out = actions._loggable("any", {name: WORDS})

    assert WORDS not in str(out)
    assert out[name]["chars"] == len(WORDS)


def test_every_string_parameter_in_the_catalogue_is_safe_or_digested():
    names = {p for spec in catalog.CATALOG.values() for p in spec.parameters}
    for name in sorted(names - actions._SECRET):
        out = actions._loggable("any", {name: WORDS})[name]
        if name in actions._SAFE:
            assert out == WORDS, name
        else:
            assert out == {"chars": len(WORDS),
                           "sha256": hashlib.sha256(WORDS.encode()).hexdigest()}, name
    assert not set(UNLISTED) & actions._SAFE


#: Where each row of the catalogue takes a person's words under a name that is not `message`,
#: `text` or `reason` (#206): the four the issue measured, and the one its walk turned up here.
UNDER_ANOTHER_NAME = {
    ("product_say", "context"): {"message": "hello"},
    ("product_align_card", "requirement"): {"number": "7"},
    ("product_file_defect", "violates"): {"restated": "it stopped"},
    ("product_confirm_capability", "capability"): {},
    ("product_import", "origin"): {"source": "folder"},
}


@pytest.mark.parametrize(("row", "name"), UNDER_ANOTHER_NAME)
async def test_the_audit_line_of_a_real_row_holds_the_digest_and_not_the_words(
        row, name, monkeypatch, caplog):
    async def ran(**_kw):
        return base.done("done")

    spec = catalog.CATALOG[row]
    assert name in spec.parameters, f"{row} no longer takes {name}: update this table"
    monkeypatch.setattr(catalog, "CATALOG", {row: dataclasses.replace(spec, run=ran,
                                                                      needs_code=False)})
    by = actions.Actor(id="U9", display="Ana", via="slack", admin=True)

    with caplog.at_level("DEBUG"):
        out = await actions.perform(row, by=by, project="demo", **UNDER_ANOTHER_NAME[row, name],
                                    **{name: WORDS})

    assert out.ok, out.message
    assert WORDS not in caplog.text and "salary" not in caplog.text
    assert hashlib.sha256(WORDS.encode()).hexdigest() in caplog.text


#: How the catalogue tells a person that a parameter takes words of their own.
_TAKES_WORDS = re.compile(r"\b(words|sentences?)\b")


def test_no_row_describes_a_parameter_printed_as_given_as_words():
    """The safe list is by name and a name is shared by many rows, so a row added later could take
    a person's words under a name that is an id everywhere else. It says so in what it tells the
    person to fill in, which is read here for every row."""
    for shared in ("message", "reason", "title", "question"):
        assert _TAKES_WORDS.search(base.PARAMS[shared]), f"the pattern no longer reads {shared}"

    printed = {f"{spec.name}.{name}": spec.prose_for(name) for spec in catalog.CATALOG.values()
               for name in spec.parameters if name in actions._SAFE}
    assert printed
    assert {at: said for at, said in printed.items() if _TAKES_WORDS.search(said)} == {}
