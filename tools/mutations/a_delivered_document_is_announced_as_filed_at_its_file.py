"""The sandbox check of 2026-12-13, proven by breaking it — a document card announced a file it only
named as a model, linked everything to the pull request and said the record was live.

Run:  .venv/bin/python tools/mutate.py \
        tools/mutations/a_delivered_document_is_announced_as_filed_at_its_file.py

THE CLAIMS, each held by `tests/test_a_delivered_document_is_announced_as_filed_at_its_file.py`:

  1. **What was delivered is the change's to say**: the files it added or changed, never one it
     took away, never what the card names; a change that cannot be read names none, in the log.
  2. **Each is read at its file**, at the merged commit; with no commit known, it is named without
     a link.
  3. **Filed, never live**: the card's own announcement, the green deploy that followed the merge,
     and nothing said twice to somebody who is owed a delivery.
  4. **Each forge says it in its own words**: pages of files, renames, a partial answer refused.
"""

TEST = "tests/test_a_delivered_document_is_announced_as_filed_at_its_file.py"

LOOPS = "beeverforge/lifecycle/loops.py"
CHANGE = "beeverforge/lifecycle/delivered.py"
FOLLOWUP = "beeverforge/product/followup.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
BASE = "beeverforge/adapters/forge/base.py"
GITHUB = "beeverforge/adapters/forge/github.py"
AZURE = "beeverforge/adapters/forge/azure_devops.py"
LOCAL = "beeverforge/adapters/forge/local.py"

MUTATIONS = [
    # ── 1. the change's files ──────────────────────────────────────────────────────────────────
    ("a document the change took away is announced", CHANGE,
     "                     if f.how != REMOVED and prose_only([f.path], folders)}\n",
     "                     if prose_only([f.path], folders)}\n"),

    ("a file of code is announced as a document", CHANGE,
     "                     if f.how != REMOVED and prose_only([f.path], folders)}\n",
     "                     if f.how != REMOVED}\n"),

    ("a change nobody could read is read as one that changed nothing", CHANGE,
     "        if files is None:\n", "        files = files or []\n        if False:\n"),

    ("a read that fails costs the announcement", CHANGE,
     "    except Exception as exc:  # noqa: BLE001 — see the docstring\n"
     "        log.info(\"BEEVERFORGE_DELIVERY_FILES_UNREAD [%s] %s — what its change",
     "    except KeyError as exc:\n"
     "        log.info(\"BEEVERFORGE_DELIVERY_FILES_UNREAD [%s] %s — what its change"),

    ("the forge is asked while every other telling waits", LOOPS,
     "                said_of = named.get(loop.key) or loop\n",
     "                said_of = with_its_documents(project, loop)\n"),

    # ── 2. read at the file ────────────────────────────────────────────────────────────────────
    ("a document is linked to the pull request", CHANGE,
     "        documents = {f.path: file_link_of(forge, path=f.path, commit=commit, pr=pr) for f in files\n",
     "        documents = {f.path: pr for f in files\n"),

    ("a file of another repository of the project is linked in the first one", GITHUB,
     "        return (f\"https://{self._host()}/{self._repo_of_pr(pr)}/blob/{quote(commit)}/\"\n",
     "        return (f\"https://{self._host()}/{self.repo}/blob/{quote(commit)}/\"\n"),

    ("…and on azure", AZURE,
     "        if not at_its_page or \"/_git/\" not in where:\n", "        if True:\n"),

    ("a link is given to whatever version the branch has now", BASE,
     "    if not callable(ask) or not path or not commit:\n", "    if not callable(ask) or not path:\n"),

    # ── 3. filed, never live ───────────────────────────────────────────────────────────────────
    ("a design record is said to be in the product", FOLLOWUP,
     "        table = (_DELIVERED_FILED_TICKET if loop.context.get(\"documents_only\")\n"
     "                 else _DELIVERED_TICKET)\n", "        table = _DELIVERED_TICKET\n"),

    ("a change of code and a document is said to be only filed", LOOPS,
     "            only = only and delivered is not None and delivered.only_documents\n", ""),

    ("a green deploy invites the person to try a document", ACTIVITIES,
     "    return dict(seen.documents) if seen is not None and seen.only_documents else None\n",
     "    return None\n"),

    ("a change nobody could read invites nobody", ACTIVITIES,
     "    return dict(seen.documents) if seen is not None and seen.only_documents else None\n",
     "    return dict(seen.documents) if seen is not None and seen.only_documents else {}\n"),

    ("the operator is asked to look at the deploy of a document", ACTIVITIES,
     "    if inp.status == \"success\" and inp.url and documents is None:\n",
     "    if inp.status == \"success\" and inp.url:\n"),

    ("a person owed the delivery hears it twice", ACTIVITIES,
     "        if any(x.kind == DELIVERY and card in events.issues_of(x)\n"
     "               for x in fold(loop_store.read(project.name))):\n            return\n", ""),

    # ── 4. each forge ──────────────────────────────────────────────────────────────────────────
    ("an answer that is no list of files is believed", BASE,
     "    if not isinstance(found, list) or not all(isinstance(f, ChangedFile) for f in found):\n"
     "        return None\n", ""),

    ("a pull request's second page of files is never read", GITHUB,
     "                        \"--paginate\", \"--jq\", \".[] | [.status, .filename] | @json\"])\n",
     "                        \"--jq\", \".[] | [.status, .filename] | @json\"])\n"),

    ("a refused read is an empty change", GITHUB,
     "            log.warning(\"could not read the files of %s (%s)\", pr,\n"
     "                        _redact((got.stderr or \"\").strip())[:160])\n            return None\n",
     "            return []\n"),

    ("a partial list of files is an answer", AZURE,
     "        if answer.get(\"allChangesIncluded\") is False:\n", "        if False:\n"),

    ("a file's old name is said to be delivered", AZURE,
     "            out.append(ChangedFile(path=path, how=REMOVED if \"delete\" in kinds else\n",
     "            out.append(ChangedFile(path=path, how=REMOVED if kinds == {\"delete\"} else\n"),

    ("a file on azure is linked as its raw text", AZURE,
     "                f\"&_a=preview\")\n", "                f\"\")\n"),

    ("a fast-forwarded change is read as no change", LOCAL,
     "        base = (self._before_the_merge(row, where) if row.get(\"merge_sha\")\n"
     "                else self._out(\"merge-base\", row[\"base\"], row[\"head\"], cwd=where))\n",
     "        base = self._out(\"merge-base\", row[\"base\"], row[\"head\"], cwd=where)\n"),
]
