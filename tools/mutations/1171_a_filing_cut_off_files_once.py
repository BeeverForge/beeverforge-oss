"""A filing cut off between its card and its record files once: every claim cut.

Rows cut the proof in the card's front matter, the subject in the HMAC, the settling of a stale
pending record, the board match, the ambiguous value, the digest comparison, the no-card path, an
unreadable board, the restored pending time, the claim a settling call makes on the record, and
the unavailable refusal when the secret cannot be read.
"""

TEST = "tests/test_a_filing_cut_off_files_once.py"

MUTATIONS = [
    ("the filed card's front matter omits the filing_key proof",
     "beeverforge/product/authoring.py",
     '    if filing_key:\n        keys.append(f"filing_key: {json.dumps(filing_key)}")',
     '    if False:\n        keys.append(f"filing_key: {json.dumps(filing_key)}")'),

    ("the proof does not name the subject, so another subject's card matches",
     "beeverforge/product/filing_keys.py",
     '    mac = hmac.new(_secret(), f"{name}|{subject}|{key}".encode(), hashlib.sha256)',
     '    mac = hmac.new(_secret(), f"{name}|{key}".encode(), hashlib.sha256)'),

    ("a stale pending record is refused in flight instead of settled by the board read",
     "beeverforge/product/filing_keys.py",
     '            if now - float(entry["at"]) <= WRITE_BOUND_SECONDS:\n'
     '                return Decision("in_flight")',
     '            if True:\n'
     '                return Decision("in_flight")'),

    ("a card without the proof matches the proof, so a planted key is answered",
     "beeverforge/product/module.py",
     "            if carried and hmac.compare_digest(carried, wanted):",
     "            if True:"),

    ("a proof on more than one card is not refused key_ambiguous",
     "beeverforge/product/filing_keys.py",
     "        if len(found) > 1:",
     "        if False:"),

    ("a settled card with the same content is refused key_reused instead of answered",
     "beeverforge/product/filing_keys.py",
     "            if digest != earlier:\n                return Decision(\"reused\", card=card)",
     "            if True:\n                return Decision(\"reused\", card=card)"),

    ("a stale pending record with no card found is answered as a repeat instead of filing",
     "beeverforge/product/filing_keys.py",
     '        entries = [e for e in entries if e is not entry]\n'
     '        entries = _prune(entries, now)\n'
     '        data["keys"] = entries\n'
     '        if len(entries) >= MAX_KEYS:\n'
     '            return _full_decision(entries)\n'
     '        entries.append({"key": key, "subject": subject, "digest": digest, "card": "",\n'
     '                        "state": PENDING, "at": now})\n'
     '        _write(path, data)\n'
     '        return Decision("file")',
     '        entries = [e for e in entries if e is not entry]\n'
     '        entries = _prune(entries, now)\n'
     '        data["keys"] = entries\n'
     '        if len(entries) >= MAX_KEYS:\n'
     '            return _full_decision(entries)\n'
     '        entries.append({"key": key, "subject": subject, "digest": digest, "card": "",\n'
     '                        "state": PENDING, "at": now})\n'
     '        _write(path, data)\n'
     '        return Decision("repeat", card="")'),

    ("an unreadable board while settling is read as an empty one",
     "beeverforge/product/module.py",
     '        if summaries is None:\n            return [], "the board could not be read"',
     '        if summaries is None:\n            return [], ""'),

    ("a failed settling read moves the pending record's time instead of restoring it",
     "beeverforge/product/filing_keys.py",
     '        entry["at"] = float(original_at)\n'
     '        data["keys"] = _prune(entries, now, keep=entry)',
     '        entry["at"] = now\n'
     '        data["keys"] = _prune(entries, now, keep=entry)'),

    ("a settling call does not move the pending record's time, so a second call settles too",
     "beeverforge/product/filing_keys.py",
     '            original_at = float(entry["at"])\n'
     '            entry["at"] = now\n'
     '            _write(path, data)\n'
     '            return Decision("settle"',
     '            original_at = float(entry["at"])\n'
     '            entry["at"] = original_at\n'
     '            _write(path, data)\n'
     '            return Decision("settle"'),

    ("a refused secret raises instead of refusing the keyed call unavailable",
     "beeverforge/actions/catalog.py",
     '    except filing_keys.Unavailable as exc:\n'
     '        return refused(UNAVAILABLE, exc.sentence, project=project.name)\n'
     '    if decision.kind == "settle":',
     '    except filing_keys.Unavailable as exc:\n'
     '        raise\n'
     '    if decision.kind == "settle":'),
]
