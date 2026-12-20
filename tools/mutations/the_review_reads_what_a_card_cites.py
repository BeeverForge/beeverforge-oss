"""A review reads what a card cites, and says which criterion it could not judge — proven by
breaking it.

THE CLAIMS. A card that delivers documents was held for ever on one criterion: its cited documents
were cut at 12,000 characters each and 60,000 together, the last record a criterion needs was said
as not read, and the platform turned that criterion `unknown` on every attempt. Now the bounds hold
what such a card cites and are settings (rows 1-4), and the hold names each criterion it could not
judge with the platform's reason (rows 5-9), on the gate item, the tech lead's line and the
verdict query.
"""

TEST = "tests/test_a_review_reads_what_a_card_cites_and_says_what_it_could_not.py"

MATERIAL = "beeverforge/runtime/product_material.py"
VERDICT = "beeverforge/review/verdict.py"

MUTATIONS = [
    ("the per-document bound goes back to what a record overruns", MATERIAL,
     "REVIEW_DOCUMENT_MAX = 40_000\n", "REVIEW_DOCUMENT_MAX = 12_000\n"),

    ("the total bound goes back to what a card of records overruns", MATERIAL,
     "REVIEW_DOCUMENTS_MAX = 240_000\n", "REVIEW_DOCUMENTS_MAX = 60_000\n"),

    ("the environment no longer sets the bounds", MATERIAL,
     "        wanted = int(os.environ.get(name, \"\").strip() or default)\n",
     "        wanted = default\n"),

    ("a bound that is not above zero is taken", MATERIAL,
     "    return wanted if wanted > 0 else default\n", "    return wanted\n"),

    ("a bound that is no number stops the review", MATERIAL,
     "    except ValueError:\n        return default\n", "    except ValueError:\n        raise\n"),

    ("the verdict query drops the reason a criterion was not passed", VERDICT,
     "                           if c.status != \"passed\" else {})}",
     "                           if False else {})}"),

    ("the hold does not name the criterion that could not be judged", VERDICT,
     "    for at, c in unknown[:_CRITERIA_SHOWN]:\n", "    for at, c in []:\n"),

    ("the hold names the criterion and not why", VERDICT,
     "                   + (f\" — {why}\" if why else \"\"))\n", "                   )\n"),

    ("the criterion is numbered from zero, not as the card lists it", VERDICT,
     "        (c for c in (verdict.get(\"acceptance\") or []) if isinstance(c, dict)), start=1)\n",
     "        (c for c in (verdict.get(\"acceptance\") or []) if isinstance(c, dict)), start=0)\n"),

    ("the reason is not bounded", VERDICT,
     "    return \" \".join(str(check.get(\"evidence\") or \"\").split())[:_UNKNOWN_WHY]\n",
     "    return \" \".join(str(check.get(\"evidence\") or \"\").split())\n"),

    ("the tech lead's line says nothing of the criterion it could not judge", VERDICT,
     "            for at, c in _unjudged(verdict)[:_CRITERIA_SHOWN])\n",
     "            for at, c in [])\n"),

    ("the tally comes before the criteria it counts", VERDICT,
     "    unknown = _unjudged(verdict)\n",
     "    unknown = _unjudged(verdict)\n    out.append(\"acceptance criteria: early\")\n"),
]
