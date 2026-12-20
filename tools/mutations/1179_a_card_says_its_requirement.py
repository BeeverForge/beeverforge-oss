"""#1179: a board's card says which requirement it carries out, proven red.

The guard is `tests/test_a_card_says_its_requirement.py`: the real local board read over HTTP,
the board's publication to a fake sink, a delivered card in Done, an unparseable text (null and a
warning, never a failed read), and a state written before the field existed republishing once.
The two document rows are held by the contract test and the committed API description.
"""

TEST = "tests/test_a_card_says_its_requirement.py"
CONTRACT = "tests/test_the_front_end_api_is_a_contract.py"
VERSIONED = "tests/test_the_api_is_versioned.py"
PARSE = "beeverforge/adapters/tracker/parse.py"
APP = "beeverforge/api/app.py"
DELIVERED = "beeverforge/floor/delivered.py"
MODELS = "beeverforge/api/read_models.py"
DOC = "docs/reference/the-front-end-api.md"

MUTATIONS = [
    ("the board read of open cards leaves the requirement out again", APP,
     '                  **requester_fields(s.body), **requirement_field(s.body)}\n',
     '                  **requester_fields(s.body)}\n'),

    ("the cards closed as delivered, in Done, leave the requirement out", DELIVERED,
     '                        **requester_fields(s.body), **requirement_field(s.body)})\n',
     '                        **requester_fields(s.body)})\n'),

    ("the reader of a card's requirement always answers null", PARSE,
     '        return {"requirement": _cited_requirement(body or "")}\n',
     '        return {"requirement": None}\n'),

    ("a text that cannot be parsed takes the board read down instead of answering null", PARSE,
     '    except Exception as exc:  # noqa: BLE001 — one unparsed card is null, not a failed board read\n',
     '    except LookupError as exc:  # noqa: BLE001 — one unparsed card is null, not a failed board read\n'),

    ("an unparsed card logs nothing a person can find", PARSE,
     '        log.warning("a card\'s requirement could not be read from its text (%s) — the field is "\n',
     '        log.debug("a card\'s requirement could not be read from its text (%s) — the field is "\n'),

    ("the read model does not declare the requirement field", MODELS,
     "    requirement: int | None = None\n",
     "",
     VERSIONED),

    ("the front-end API does not describe the field", DOC,
     "**The requirement each card carries out.**",
     "**The requirement on each card.**",
     CONTRACT),
]
