"""A project's product-role memory moves to another deployment (#752), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/752_a_projects_memory_moves_to_another_deployment.py

The claims, each a row:

  1. the layers carried are forget's, the same list, and a layer with no door refuses the export
     (rows 1-3);
  2. both moves are refused while something runs on the project (rows 4-6);
  3. an import does not write over a memory, and a replace forgets it first, a backup before,
     keeping forget's stamp so a process not restarted writes none of it back, the imported
     cases kept (rows 7-11);
  4. an archive is checked whole before anything is written: each member's digest, the members
     the manifest lists, the manifest's own digest, the core that wrote it, the project and the
     product, each row's project, key and kind and the intake's stores, an archive of no shape an
     export writes, and where a member may be written (rows 12-23);
  5. what is carried is what the stores hold now, without a credential — the files people sent
     included: a text file (UTF-8 or UTF-16) redacted and renamed by its new digest, its turns
     following, two files redacting to one keeping both names; every file read whole (its bytes,
     a Word file's parts and text, a PDF's streams, a picture's comment, base64 runs, the rows'
     reading), one holding a credential or not read whole refusing the export — from a store that
     can read it back, and restored whole: the intake's files, this process's copy of the cases
     dropped (rows 24-44);
  6. the operator's rows: a path only from the shell, audited with the counts, the panel leaving
     no archive behind however the send ends, and the contract naming it gzip (rows 45-49);
  7. the core version orders a development build before its release (row 50).
"""

TEST = "tests/test_a_projects_memory_moves_to_another_deployment.py"

CARRY = "beeverforge/product/memory_archive.py"
CATALOG = "beeverforge/actions/catalog.py"
ACTIONS = "beeverforge/actions/__init__.py"
APP = "beeverforge/api/app.py"
SCAN = "beeverforge/product/sent_file_scan.py"
CASE = "beeverforge/product/case.py"

MUTATIONS = [
    # 1. the layers are forget's
    ("the archive keeps a list of layers of its own", CARRY,
     "LAYERS = forget.LAYERS\n",
     "LAYERS = (forget.CONVERSATIONS, forget.ENGINE, forget.LOOPS, forget.RECORDS, forget.INTAKE,\n"
     "          forget.CLOSED_CARDS, forget.CONTEXT, forget.PROCESSES)\n"),
    ("a layer of forget's has no door", CARRY,
     "    forget.LOOPS: Door(_read_loops, _held_loops, _write_loops,\n"
     "                       rows_of=lambda t: ((t.name,), _ledger_kinds())),\n",
     ""),
    ("a layer with no door is skipped, not refused", CARRY,
     "    found = DOORS.get(layer)\n    if found is None:\n",
     "    found = DOORS.get(layer)\n    if False:\n"),

    # 2. refused while something runs
    ("TODAY'S DEFECT, ONE OF IT: an export is taken while a turn writes to the layers", CATALOG,
     '    if carry.busy(flight, nothing="exported"):\n',
     "    if False:\n"),
    ("an import writes while a turn writes to the same layers", CATALOG,
     '    if carry.busy(flight, nothing="imported"):\n',
     "    if False:\n",
     f"{TEST}::test_an_import_is_refused_while_a_job_runs_on_the_project"),
    ("a running turn is not read as running", CARRY,
     "    if running:\n        return (f\"{', '.join(running)} — running now",
     "    if False:\n        return (f\"{', '.join(running)} — running now"),

    # 3. it does not write over a memory
    ("an import writes over the memory already here", CATALOG,
     "    if here and not replace:\n",
     "    if False:\n"),
    ("a replace writes beside what was there instead of over it", CATALOG,
     "            cleared = await asyncio.to_thread(carry.clear, found, list(here))\n",
     "            cleared = []\n"),
    ("TODAY'S DEFECT: a replace drops forget's stamp; a stale process writes old cases back",
     CARRY, "                raw = {**raw, **({case.FORGOTTEN: stamp} if stamp else {})}\n", ""),
    ("the stamp drops the imported cases with the stale ones", CASE,
     "                        if case.opened_ts < forgotten and c not in held]:\n",
     "                        if case.opened_ts < forgotten]:\n"),
    ("a replace takes no backup first", CATALOG,
     "            backup = str(await asyncio.to_thread(forget.backup, found))\n",
     '            backup = ""\n'),

    # 4. an archive is checked before anything is written
    ("a member changed after the export is imported", CARRY,
     "        if hashlib.sha256(data).hexdigest() != listed[name]:\n",
     "        if False:\n"),
    ("a member the manifest does not list is imported", CARRY,
     "    if set(listed) != set(members):\n",
     "    if False:\n"),
    ("a manifest changed after the export is believed", CARRY,
     '    if manifest.get("digest") != _digest(manifest):\n',
     "    if False:\n"),
    ("an archive a newer core wrote is imported", CARRY,
     "    if (our_key is not None and their_key > our_key) or",
     "    if False or"),
    ("another project's memory is imported under this one's name", CARRY,
     '    if manifest.get("project") != t.name:\n',
     "    if False:\n",
     f"{TEST}::test_another_projects_archive_is_refused"),
    ("a memory of another product is imported into this one's partition", CARRY,
     '    if manifest.get("product") != _where(t).key:\n',
     "    if False:\n"),
    ("TODAY'S DEFECT: a row of another project is written by its own project", CARRY,
     "        if (not isinstance(row, dict) or project not in partitions\n",
     "        if (not isinstance(row, dict)\n"),
    ("a row of a kind its layer does not carry is written", CARRY,
     '                or row.get("pk", project) != project or row.get("kind") not in kinds\n',
     '                or row.get("pk", project) != project\n'),
    ("a row keyed under another project than it names is written there", CARRY,
     '                or row.get("pk", project) != project or row.get("kind") not in kinds\n',
     '                or row.get("kind") not in kinds\n'),
    ("an intake carrying a store it does not keep is written", CARRY,
     "        if stray:\n            raise BadArchive(MISMATCH,",
     "        if False:\n            raise BadArchive(MISMATCH,"),
    ("an archive of no shape an export writes fails the import instead of being refused", CARRY,
     "    except (ValueError, TypeError, AttributeError, KeyError, IndexError) as exc:\n",
     "    except ZeroDivisionError as exc:\n"),
    ("a member climbing out of its folder is written where it points", CARRY,
     "                if (not info.isfile() or spelled.is_absolute() or \"..\" in spelled.parts\n",
     "                if (not info.isfile() or spelled.is_absolute()\n"),

    # 5. what is carried
    ("a file another layer keeps is written as the conversations'", CARRY,
     "                    or rel.parts[:1] not in [(p,) for p in _STATE_PARTS]):\n",
     "                    ):\n"),
    ("what retention expired is carried back to life", CARRY,
     "    return expires is None or (isinstance(expires, int | float) and expires > now)\n",
     "    return True\n"),
    ("a credential leaves in the archive", CARRY,
     "    if isinstance(value, str):\n        return scrub_credentials(value)\n",
     "    if isinstance(value, str):\n        return value\n"),
    ("TODAY'S DEFECT: a text file sent with a credential leaves as it was sent", CARRY,
     "        if read is not None and scan.holds_a_credential(read[0]):\n",
     "        if False:\n"),
    ("a text file in UTF-16 is read as no text, and its credential leaves", CARRY,
     '        if data.startswith(mark):\n',
     '        if False:\n'),
    ("TODAY'S DEFECT: a file that is not text leaves with the credential it holds", CARRY,
     "        if hidden:\n            raise Uncarriable(_unredactable(t, found, old))\n",
     "        if False:\n            raise Uncarriable(_unredactable(t, found, old))\n"),
    ("a file that cannot be read whole is carried unread", CARRY,
     "        except scan.Unreadable as why:\n            raise Uncarriable(",
     "        except scan.Unreadable as why:\n            hidden = False\n"
     "            if False: raise Uncarriable("),
    ("a binary file is read as latin-1, and a token after a high byte passes unseen", SCAN,
     '    return data.translate(_PRINTABLE).decode("ascii")\n',
     '    return data.decode("latin-1")\n'),
    ("TODAY'S DEFECT: a Word file's parts are not inflated, nor read as Word reads them", SCAN,
     '    if data.startswith(b"PK\\x03\\x04") or kind in _ROWS:\n        yield from _zip(',
     '    if False:\n        yield from _zip('),
    ("a Word file is inflated but not read as Word reads it, so a word split across runs passes",
     SCAN, "    if kind in _ROWS:\n        row = getattr(office, _ROWS[kind])()\n",
     "    if False:\n        row = getattr(office, _ROWS[kind])()\n"),
    ("TODAY'S DEFECT: a PDF's compressed pages are not read", SCAN,
     '    if data.lstrip()[:5] == b"%PDF-" or kind == "pdf":\n        yield from _pdf(',
     '    if False:\n        yield from _pdf('),
    ("a picture's compressed comment is not read", SCAN,
     "    if data.startswith(_PNG):\n        yield from _png(",
     "    if False:\n        yield from _png("),
    ("a run of base64 (a page's data URI) is not decoded", SCAN,
     "    for found in _BASE64.finditer(plain):\n",
     "    for found in []:\n"),
    ("a file no row opens is read as holding nothing", SCAN,
     "    elif not (read.fallback == \"scanned\" or read.reason == \"it holds no text\"):\n"
     "        # a PDF",
     "    elif False:\n        # a PDF"),
    ("an old binary office file is carried unread", SCAN,
     "    if data.startswith(_OLE):\n        raise Unreadable(",
     "    if False:\n        raise Unreadable("),
    ("a file carried redacted keeps the name of the file it was", CARRY,
     '            rel = f"attachments/{renamed[ident][0]}.json"\n',
     ""),
    ("TODAY'S DEFECT: two files that redact to the same bytes keep one conversation's name",
     CARRY, '                    "names": {**(held.get("names") or {}), '
            '**(meta.get("names") or {})}}\n',
     '                    }\n'),
    ("a turn names a file carried redacted by the digest it had", CARRY,
     '                sent["id"], sent["size"] = renamed[sent["id"]]\n',
     "                pass\n"),
    ("a store that cannot read rows back by key is read as empty", CARRY,
     "    if not isinstance(sink, KeyedSink):\n        raise Uncarriable(",
     "    if False:\n        raise Uncarriable("),
    ("the intake is counted and not written", CARRY,
     "            replace_atomically(path, json.dumps(raw, ensure_ascii=False))\n",
     "            pass\n"),
    ("this process goes on answering from the cases it held before the import", CARRY,
     "    case.drop_copies(t.project)\n",
     ""),

    # 6. the operator's rows
    ("a credential that reaches the row reads any file on the server", CATALOG,
     '    raw = str(archive or "").strip()\n    if by.via == "cli":\n',
     '    raw = str(archive or "").strip()\n    if True:\n'),
    ("the audit line says nothing of what moved", ACTIONS,
     "            if carried in outcome.data:\n"
     "                out[carried] = outcome.data[carried]\n",
     "            if carried in outcome.data:\n                pass\n"),
    ("the streamed archive stays on the server", APP,
     "        finally:\n            Path(self.path).unlink(missing_ok=True)\n",
     "        finally:\n            pass\n"),
    ("the contract says the archive is JSON", APP,
     '@app.get("/api/projects/{name}/memory", dependencies=_AUTH, response_class=_Archive)',
     '@app.get("/api/projects/{name}/memory", dependencies=_AUTH)'),
    ("an archive sent to the panel stays in its import folder", APP,
     "    finally:\n        held.unlink(missing_ok=True)\n",
     "    finally:\n        pass\n"),

    # 7. the core version
    ("a development build reads as its own release", CARRY,
     "    stage = (_PRE[pre], int(n or 0)) if pre else (len(_PRE), 0)\n",
     "    stage = (0, 0)\n"),
]
