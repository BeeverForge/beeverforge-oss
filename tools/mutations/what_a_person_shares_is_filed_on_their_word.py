"""What a person shares becomes a product document on their word — proven by breaking it.

THE CLAIMS, each held by `tests/test_what_a_person_shares_is_filed_on_their_word.py`:

  1. **Never a tab or a button**: the prompt asks which files are documents and names the act.
  2. **Filed on their yes, with provenance**: the act is staged with who shared each file, when,
     where; the yes files each with its title and audience; a file nobody shared here is said;
     the person's own yes counts only for what they shared; one nobody can confirm is refused.
  3. **Cited on the card through its door**: material section, front matter, an `edited`
     transition that lifts an unchanged hold.
  4. **The instruction, as theirs, and the ask to queue**: written through the door; the Tech Lead
     asked after the yes.
"""

TEST = "tests/test_what_a_person_shares_is_filed_on_their_word.py"

ROLE = "beeverforge/product/role.py"
ENGINE = "beeverforge/product/engine.py"
CONFIRM = "beeverforge/product/confirm.py"
SHARED = "beeverforge/product/shared_files.py"
AUTHORING = "beeverforge/product/authoring.py"

MUTATIONS = [
    ("the prompt sends the person to the Documents tab again", ROLE,
     '                "[[ARQUIVAR: <file> | <title> | <cliente or interno> ; <the card they are '
     'for, if "\n',
     '                "File into the product, on the Documents tab [[ARQ: <file> | <title> | '
     '<cliente or interno> ; <the card they are for, if "\n'),

    ("the act is not read from the answer", ROLE,
     '    (FILE_MARKER, _FILE_RE, "file", "file"),\n',
     ""),

    ("who shared a file is not kept", SHARED,
     '        out.found.append({"id": str(hit["id"]), "name": str(hit["name"]), "shared_by": by,\n',
     '        out.found.append({"id": str(hit["id"]), "name": str(hit["name"]), "shared_by": "",\n'),

    ("a file of another conversation is filed", SHARED,
     '        if hit is None:\n            out.missing.append(name)\n            continue\n',
     '        if hit is None:\n            hit = {"id": "0" * 64, "name": name}\n'),

    ("the title the person agreed to is not kept", SHARED,
     '                      at=str(f.get("shared_at") or ""), title=title)\n',
     '                      at=str(f.get("shared_at") or ""), title="")\n'),

    ("the audience is set without the person who said yes as the actor", SHARED,
     '                moved = module.set_document_audience(path, "client", actor=by,\n',
     '                moved = module.set_document_audience(path, "client", actor="",\n'),

    ("an audience that could not be set is not said", SHARED,
     "                    not_moved = str(getattr(moved, \"detail\", \"\") or write_why(\n"
     "                        \"unmoved\", language=getattr(project, \"language\", None)))\n",
     "                    not_moved = \"\"\n"),

    ("the file is read at its old place after the move", SHARED,
     '                    path = moved.ref\n',
     '                    pass\n'),

    ("filing again rewrites who brought it", SHARED,
     '    before = provenance.read(key).get(path) if already else None\n',
     '    before = None\n'),

    ("anybody's yes files another person's file", CONFIRM,
     '            and bool(files) and all(str(f.get("shared_by") or "") == user for f in files))',
     '            and bool(files))'),

    ("a guest's own yes files what they shared", CONFIRM,
     '    return (str(entry.get("kind") or "") == "file" and bool(user) and not is_guest(user)\n',
     '    return (str(entry.get("kind") or "") == "file" and bool(user)\n'),

    ("a guest's file is staged as their own", ENGINE,
     '        theirs = not is_guest(user) and all(f.get("shared_by") == user for f in files)\n',
     '        theirs = all(f.get("shared_by") == user for f in files)\n'),

    ("a refused instruction is answered as a pass not sent back", CONFIRM,
     '        if entry.get("kind") == "instruct":\n',
     '        if False:\n'),

    ("an act nobody can confirm is staged", ENGINE,
     '        if not theirs and not may_act(project, user) and not _admin_mentions(project):\n'
     '            return said(unauthorized_message(project))\n        card = ',
     '        card = '),

    ("the yes files nothing", CONFIRM,
     '    "file": _confirm_file,\n',
     ""),

    ("the documents are not named in the card's front matter", SHARED,
     "    body = with_relevant_docs(body, paths)\n",
     ""),

    ("the card is written beside its door", SHARED,
     "    moved = transition(project, ref, CardEvent.EDITED, by=by, act=act, tracker=tracker,\n"
     "                       facts={\"note\": note})\n",
     "    act()\n    moved = transition(project, ref, CardEvent.REORDERED, by=by, tracker=tracker,\n"
     "                       facts={\"note\": note})\n"),

    ("the instruction is not written as the person's", SHARED,
     "    said = f\"{words}\\n\\n— {by}, {when[:16].replace('T', ' ')} UTC\" + (",
     "    said = f\"{words}\" + ("),

    ("the Tech Lead is never asked to queue it", CONFIRM,
     "    queued = shared_files.ask_to_queue(project, card, by=user)\n",
     "    queued = shared_files.Written(ok=False)\n"),
]
