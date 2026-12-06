"""#935 — a project's merged change requests and releases are published through the sink, and
every way it can go back to republishing everything, overspending the forge's budget or reading a
part the forge does not keep as zero is red.

Run:  .venv/bin/python tools/mutate.py \\
          tools/mutations/935_a_projects_change_requests_and_releases_are_published_through_its_sink.py

The hash guard (rows 1-4): every row offered again, a landed hash forgotten, a comment-only update
republished, a hash that does not cover the work item. The paging bound (rows 5-12): the budget
ignored, the forge's budget never asked, a round that reads past its allowance, GitHub reading
past the watermark, a page's declared cost ignored, Azure's keyset cursor reading its own row
again, a round or a project's activity that reads on past its time. Not available versus zero (rows 13-17): a part the forge does not keep read as
an unreadable one, published as an empty complete history, an available part that does not say
so, Azure Repos answering an empty release list, a GitHub page that failed read as empty. The
rest: an unreadable page published as a readable list, a failed round's partial rows or its
forgotten completeness published beside the marker, the factory's lead line not read for the
work item, a sink that does not take the models read for.
"""

TEST = "tests/test_a_projects_change_requests_and_releases_are_published_through_its_sink.py"
FORGES = "tests/test_every_forge_yields_the_same_change_request_and_release_fields.py"

PUB = "beeverforge/observability/publication.py"
DELIVERY = "beeverforge/observability/delivery.py"
PORT = "beeverforge/adapters/forge/base.py"
GITHUB = "beeverforge/adapters/forge/github.py"
AZURE = "beeverforge/adapters/forge/azure_devops.py"

MUTATIONS = [
    # ── the hash guard ──────────────────────────────────────────────────────────────────────────
    ("every change request read is offered again, changed or not", PUB,
     "        return [row for row in rows if self.hashes.get(row.key) != row.hash]\n",
     "        return list(rows)\n"),

    ("a publication that landed does not remember its rows' hashes", PUB,
     "            self.hashes[row.key] = row.hash\n",
     "            pass\n"),

    ("the hash covers the update stamp, so a comment republishes the change request", PORT,
     '        """What a consumer is given: every field the forge gave, and nothing it did not."""\n'
     '        return self.model_dump(exclude_none=True, exclude={"updated_at"})\n',
     '        """What a consumer is given: every field the forge gave, and nothing it did not."""\n'
     "        return self.model_dump(exclude_none=True)\n"),

    ("the hash covers only the reference, so a changed work item is never published", DELIVERY,
     "    return PublishedRow(key=item.ref, hash=publication.content_hash(body), body=body)\n",
     "    return PublishedRow(key=item.ref, hash=publication.content_hash(item.ref), body=body)\n"),

    # ── the paging bound ────────────────────────────────────────────────────────────────────────
    ("the round reads its own bound whatever the forge's budget says", PUB,
     "    return max(0, min(most, spare // cost))\n",
     "    return most\n"),

    ("the forge's budget is never asked", DELIVERY,
     '            budgeted=forge, page_cost=getattr(forge, "delivery_page_cost", 1))\n',
     '            budgeted=None, page_cost=getattr(forge, "delivery_page_cost", 1))\n'),

    ("a round reads past the pages it was allowed", PUB,
     "    while done < pages and time_left():\n",
     "    while time_left():\n"),

    ("GitHub reads change requests past the watermark", GITHUB,
     "            if updated_since and stamp < updated_since:\n"
     "                return ChangeRequestPage(items=items, cursor=\"\")\n",
     "            if False:\n"
     "                return ChangeRequestPage(items=items, cursor=\"\")\n",
     FORGES),

    ("a page is spent as one request whatever the forge declares it costs", DELIVERY,
     '            budgeted=forge, page_cost=getattr(forge, "delivery_page_cost", 1))\n',
     "            budgeted=forge, page_cost=1)\n"),

    # re-pinned (#935 review): Azure pages one fixed window in the server's own order
    ("Azure Repos pages without closing its window, so a merge mid-pass shifts a page", AZURE,
     '                                        "searchCriteria.maxTime": until,\n',
     "",
     FORGES),

    ("a round keeps reading after its time is up", PUB,
     "    while done < pages and time_left():\n",
     "    while done < pages:\n"),

    ("a project's activity gives its rounds no time to stop by",
     "beeverforge/runtime/temporal/activities.py",
     "    until = clock() + timedelta(seconds=WORK_HISTORY_READ_SECONDS)\n",
     "    until = None\n"),

    # ── not available versus zero ───────────────────────────────────────────────────────────────
    ("a part the forge does not keep is published as one that could not be read", DELIVERY,
     '            missing="unreadable" if forge is None else "not_available", until=until))\n',
     '            missing="unreadable", until=until))\n'),

    ("a part the forge does not keep is published as an empty, complete history", PUB,
     '        meta = {"available": False}\n',
     '        meta = {"complete": True}\n'),

    ("an available part does not say it is available", PUB,
     '        meta = {**({"available": True} if missing == "not_available" else {}),\n',
     "        meta = {**({}),\n"),

    ("Azure Repos answers an empty release list instead of not offering the read", AZURE,
     "    def budget(self) -> str:\n"
     '        """Azure DevOps reports what is left only in the headers',
     "    def cut_releases(self, **_kw):\n"
     "        from beeverforge.adapters.forge.base import ReleasePage\n"
     "        return ReleasePage()\n\n"
     "    def budget(self) -> str:\n"
     '        """Azure DevOps reports what is left only in the headers'),

    ("a GitHub page that could not be read is answered as an empty one", GITHUB,
     '                            self.repo, _redact(p.stderr or "")[-200:])\n'
     "            return None\n",
     '                            self.repo, _redact(p.stderr or "")[-200:])\n'
     '            return [], ""\n',
     FORGES),

    ("a round whose page failed publishes what it had read beside the marker", PUB,
     "            items = []\n            for k in _PASS_KEYS:\n",
     "            for k in _PASS_KEYS:\n"),

    ("an unreadable round's header forgets how complete the history is", PUB,
     "                **pass_header(state.data)}\n",
     "                **({} if unreadable else pass_header(state.data))}\n"),

    # ── the review of the first head: a draft published late, a row that cannot be built ──────
    ("the pass's watermark moves past a draft that is published later", PUB,
     "        if held:\n",
     "        if False:\n"),

    ("GitHub does not say which draft the pass must read back to", GITHUB,
     '        return ReleasePage(items=items, cursor=after, hold=min(drafts) if drafts else "")\n',
     '        return ReleasePage(items=items, cursor=after, hold="")\n',
     FORGES),

    ("a forge that cannot be built fails the project's activity, publishing no marker",
     "beeverforge/runtime/temporal/activities.py",
     "            forge = None\n            notes.append(",
     "            raise\n            notes.append("),

    ("a tracker that cannot be built fails the project's activity, delivery and all",
     "beeverforge/runtime/temporal/activities.py",
     "            tracker = None\n            notes.append(",
     "            raise\n            notes.append("),

    # ── the marker, the work item, the capability ───────────────────────────────────────────────
    ("a page that could not be read is published as a readable list", PUB,
     "        if not isinstance(page, read.page_type):\n            return items, done, True\n",
     "        if not isinstance(page, read.page_type):\n            return items, done, False\n"),

    ("the factory's lead line is not read for the work item it closes", PORT,
     "    lead = _A_LEAD.search(text)\n",
     "    lead = None\n"),

    ("the forge is read for a sink that does not take the models", PUB,
     "    if not takes(sink, model):\n",
     "    if False:\n"),
]
