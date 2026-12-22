"""A caller's filing key files once: every claim of tests/test_a_filing_key_files_once.py cut.

Each row breaks one seam of the key store or of the keyed filing path while the others stay
intact: the key shape, the repeat, the different content, the in-flight refusal, the bound, the
seven-day window, the title lookup a keyed filing must not use, the unreadable store, the pending
record a failed tracker write drops, and the repeat flag.
"""

TEST = "tests/test_a_filing_key_files_once.py"

MUTATIONS = [
    ("a malformed filing key is accepted and the call files",
     "beeverforge/actions/catalog.py",
     "    if not filing_keys.valid_key(text):\n        return \"\", refused(",
     "    if False:\n        return \"\", refused("),

    ("a repeat with the same key files again instead of answering the card",
     "beeverforge/product/filing_keys.py",
     '                return Decision("repeat", card=str(entry.get("card") or ""))',
     '                return Decision("file")'),

    ("the same key with different content is answered as a repeat",
     "beeverforge/product/filing_keys.py",
     '                if str(entry.get("digest") or "") != digest:\n'
     '                    return Decision("reused", card=str(entry.get("card") or ""))',
     '                if False:\n'
     '                    return Decision("reused", card=str(entry.get("card") or ""))'),

    ("a call that finds the key pending is not refused in flight",
     "beeverforge/product/filing_keys.py",
     '            if now - float(entry["at"]) <= WRITE_BOUND_SECONDS:\n'
     '                return Decision("in_flight")',
     '            if False:\n'
     '                return Decision("in_flight")'),

    ("the project's ten thousand live keys do not bound a new keyed call",
     "beeverforge/product/filing_keys.py",
     '        if len(entries) >= MAX_KEYS:\n'
     '            return _full_decision(entries)\n'
     '        entries.append({"key": key, "subject": subject, "digest": digest, "card": "",\n'
     '                        "state": PENDING, "at": now})\n'
     '        _write(path, data)\n'
     '        return Decision("file")\n\n\n'
     'def restore_pending',
     '        if False:\n'
     '            return _full_decision(entries)\n'
     '        entries.append({"key": key, "subject": subject, "digest": digest, "card": "",\n'
     '                        "state": PENDING, "at": now})\n'
     '        _write(path, data)\n'
     '        return Decision("file")\n\n\n'
     'def restore_pending'),

    ("a key never expires at its seven-day limit",
     "beeverforge/product/filing_keys.py",
     '    return [e for e in entries if e is keep or now - float(e["at"]) < TTL_SECONDS]',
     '    return [e for e in entries if e is keep or True]'),

    ("a keyed ticket filing still deduplicates by title, so two subjects with one key get one card",
     "beeverforge/product/module.py",
     "            existing = None if filing_key else tracker.find_ticket(title=name)",
     "            existing = tracker.find_ticket(title=name)"),

    ("a keyed ticket filing still deduplicates a title saved moments ago, so two keys get one card",
     "beeverforge/product/module.py",
     '                act="file a ticket", kind="ticket", text=name, seen=seen,\n'
     '                against=() if filing_key else _CARD_KINDS,',
     '                act="file a ticket", kind="ticket", text=name, seen=seen,\n'
     '                against=_CARD_KINDS,'),

    ("a keyed defect filing still deduplicates a title saved moments ago, so two keys get one card",
     "beeverforge/product/module.py",
     '                act="file a defect", kind="defect", text=title, seen=seen,\n'
     '                against=() if filing_key else _CARD_KINDS,',
     '                act="file a defect", kind="defect", text=title, seen=seen,\n'
     '                against=_CARD_KINDS,'),

    ("an unreadable key store is read as empty instead of refused unavailable",
     "beeverforge/product/filing_keys.py",
     '    except ValueError as exc:\n'
     '        raise Unavailable("the filing key store could not be read — nothing was filed; '
     'this is "\n'
     '                          "safe to repeat") from exc',
     '    except ValueError as exc:\n'
     '        return {"version": 1, "keys": []}'),

    ("a failed tracker write leaves the pending key, so a retry is refused in flight",
     "beeverforge/product/filing_keys.py",
     '        data["keys"] = _prune([e for e in entries if e is not entry], now)\n'
     '        _write(path, data)',
     '        data["keys"] = _prune(entries, now)\n'
     '        _write(path, data)'),

    ("a generated secret lies empty beside the registry while its first writer is still writing",
     "beeverforge/product/filing_keys.py",
     '        token = secrets.token_hex(32)\n'
     '        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{FILENAME}-", suffix=".tmp")\n'
     '        try:\n'
     '            with os.fdopen(fd, "w", encoding="utf-8") as out:\n'
     '                os.fchmod(out.fileno(), 0o600)\n'
     '                out.write(token)\n'
     '                out.flush()\n'
     '                os.fsync(out.fileno())\n'
     '            try:\n'
     '                os.link(tmp, path)\n'
     '            except FileExistsError:\n'
     '                pass\n'
     '        finally:\n'
     '            Path(tmp).unlink(missing_ok=True)',
     '        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)\n'
     '        with os.fdopen(fd, "w", encoding="utf-8") as out:\n'
     '            out.write(token)'),

    ("a repeat answers without data.repeat true",
     "beeverforge/actions/catalog.py",
     '            "repeat": bool(repeat),',
     '            "repeat": False,'),
]
