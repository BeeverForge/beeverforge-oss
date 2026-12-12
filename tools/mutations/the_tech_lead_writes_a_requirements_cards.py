# ruff: noqa: E501
"""The Tech Lead writes a requirement's cards (flow v2 lot 3, slice S3), proven by breaking it.

Each cut breaks one claim: the flag is ignored, the cards are still drafted by the product role
or from its instructions, the redraft goes to the wrong author, the vetter is not handed the
gates and the board, a document is sent to the builder, a conversation's attachments are not
filed (or are all filed, or the person is not told where), the breakdown is not handed their
text, the manual-verify question is not asked (or is asked twice, or its yes is not written, or
its no loses the requirement's second yes) and a staged question loses the one behind it. The last
twelve are the third review's: a breakdown that is not the first yes asks too (or says nobody
could be asked), an admin's no does not drop the requester's question, a product before its code
files its documents, and the filing is declared where the gate is.
"""

TEST = "tests/test_the_tech_lead_writes_a_requirements_cards.py"
CARDS = "beeverforge/product/cards.py"
MODULE = "beeverforge/product/module.py"
ROLE = "beeverforge/product/role.py"
CONFIRM = "beeverforge/product/confirm.py"
STAGING = "beeverforge/product/staging.py"
CHAT = "beeverforge/product/from_chat.py"
ENGINE = "beeverforge/product/engine.py"
ACTIVITIES = "beeverforge/runtime/temporal/activities.py"
CATALOG = "beeverforge/actions/catalog.py"

MUTATIONS = [
    ("the flag is ignored: the product role always authors",
     CARDS, "    return AUTHOR_PRODUCT if said == AUTHOR_PRODUCT else AUTHOR_TECHLEAD",
     "    return AUTHOR_PRODUCT"),

    ("the breakdown is drafted by the product role whatever the flag says",
     MODULE, "        issues_for = (self._role(author=author) if author == AUTHOR_TECHLEAD",
     "        issues_for = (self._role(author=author) if False"),

    ("the Tech Lead's harness reads the product role's instructions",
     ROLE, "        role = role_prompt(self.prompt_role) or _FALLBACK",
     '        role = role_prompt("product") or _FALLBACK'),

    ("a card the floor refuses is redrafted by the product role",
     MODULE, "        harness = self._techlead_harness() if author == cards.AUTHOR_TECHLEAD else self._agent",
     "        harness = self._agent"),

    ("the vetter is handed neither the gates nor the board",
     MODULE, "                           **{k: v for k, v in wanted.items() if _takes(self._vetter, k)})",
     "                           )"),

    ("gates that were not read are taken for a project with none",
     MODULE, "        if source.gates_unread or source.no_manifest:\n            return None",
     "        if source.gates_unread or source.no_manifest:\n            pass"),

    ("a document or a decision is sent to the builder as a card",
     MODULE, "        if kind in readiness.NOT_FOR_THE_BUILDER:",
     "        if False:"),

    ("a front that is not a card is lost without a word",
     CONFIRM, "    routed = [r for r in results if getattr(r, \"routed\", None)]\n    if routed:",
     "    routed = []\n    if routed:"),

    ("the breakdown is not handed the documents a person gave",
     MODULE, '        if documents and _takes(issues_for, "documents"):',
     "        if False:"),

    ("the attachments a draft cites are not filed at the first yes",
     CONFIRM, "    documents, said = _the_documents(module, project, entry, user, lang, said)",
     "    documents = []"),

    ("the person is not told where their file was kept",
     CONFIRM, '        said += "\\n\\n" + documents_filed(documents, language=lang)',
     "        pass"),

    ("every attachment of the conversation is filed, cited or not",
     CHAT, "        if re.search(whole, text, re.IGNORECASE) or (\n",
     "        if True or (\n"),

    ("a bare word of the sentence that is a file's stem files the file", CHAT,
     '        marked = rf"[{_MARKS}]{re.escape(stem)}[{_MARKS}]"\n',
     '        marked = rf"(?<!\\w){re.escape(stem)}(?!\\w)"\n'),

    ("a stem marked as a name is no citation", CHAT,
     "                len(stem) >= 4 and stem != name and re.search(marked, text, re.IGNORECASE)):",
     "                False):"),

    ("the catalogue's row files by a function of its own",
     CATALOG, "    filing = await asyncio.to_thread(from_chat.file_attachment, module, proj, key=key,",
     "    filing = await asyncio.to_thread(_own_filing, module, proj, key=key,"),

    ("a card written for a person to verify raises no question",
     CONFIRM, "        if marked and getattr(r, \"ok\", False) and getattr(r, \"ref\", \"\") and not getattr(\n"
              "                r, \"existed\", False):",
     "        if False:"),

    ("a card that was already there is asked about again",
     CONFIRM, "getattr(r, \"ref\", \"\") and not getattr(\n                r, \"existed\", False):",
     "getattr(r, \"ref\", \"\"):"),

    ("a card is not marked with the criteria a person verifies",
     MODULE, "        verified_by_a_person = manual_criteria(draft.acceptance_criteria, draft.proves_with)",
     "        verified_by_a_person = []"),

    ("the yes to the question does not reach the card",
     MODULE, "                tracker.update_body(ref, accepted)",
     "                pass"),

    ("a question's yes stages nothing behind it",
     CONFIRM, '    follow = performed.get("next") or performed.get("then")',
     '    follow = performed.get("next")'),

    ("a no to a question loses the requirement's second yes",
     STAGING, "    if not approved and isinstance(behind, dict) and behind:",
     "    if False:"),

    ("a question behind another is lost to the panel and the other process",
     STAGING, '        elif key == "then" and isinstance(value, dict):\n            # THE QUESTION BEHIND',
     '        elif False:\n            # THE QUESTION BEHIND'),

    ("the requester cannot answer the question about their own card",
     CONFIRM, "    return (str(entry.get(\"kind\") or \"\") == \"manual_verify\" and bool(user)",
     "    return (False and bool(user)"),

    ("a document routed to the requirements opens cards of its own",
     CONFIRM, '    if entry.get("document"):',
     "    if False:"),

    ("the judge of a requirement's cards is borrowed from the author's model", MODULE,
     "            return self._handed_card_judge\n        return cards.build_judge(self.project)",
     "            return self._handed_card_judge or harness\n        return cards.build_judge(self.project)"),

    # -- review of #1051, second round: the question is the requester's alone, and a yes that
    # wrote nothing is not "noted"
    ("an admin answers the manual-verify question the requester was asked",
     CONFIRM, '    if str(entry.get("kind") or "") == "manual_verify" and not _their_own_question(entry, user):',
     "    if False:"),
    ("a card somebody had already accepted is told it was noted",
     CONFIRM, "    if getattr(result, \"existed\", False):\n        # NOTHING WAS WRITTEN",
     "    if False:\n        # NOTHING WAS WRITTEN"),
    ("the tech lead's cards are drafted by another asker than the tech lead's", MODULE,
     '        return build_asker(self.project, role="techlead")',
     '        return build_asker(self.project, role="product")'),

    # -- review of #1051, third round: every breakdown asks about a card a person verifies, the
    # question is the requester's for a no as well, a product before its code files its documents
    ("a breakdown the worker ran ends without asking about a card a person verifies", ACTIVITIES,
     "        text += await _asked_about_what_a_person_verifies(project, inp, results)\n", ""),
    ("the question after a breakdown is said and never staged", CONFIRM,
     "            displaced = staging.remember(staging.key_for(conversation, requester), _chained(asks),\n"
     "                                         lang=lang, project=project, person=requester)\n",
     '            displaced = ""\n'),
    ("a breakdown with nobody to ask says nothing about the card that waits", CONFIRM,
     '    return "\\n\\n" + manual_verify_unasked(refs=refs, language=lang)', '    return ""'),
    ("a card that already existed is asked about again after a breakdown", CONFIRM,
     '              and getattr(r, "ref", "") and not getattr(r, "existed", False)]',
     '              and getattr(r, "ref", "")]'),
    ("the worker's row drops the criteria a person verifies", ACTIVITIES,
     '            "manual_verify": [str(c) for c in getattr(r, "manual_verify", None) or []],\n', ""),
    ("the doors with no conversation say nothing about a card that waits for its requester", CONFIRM,
     "    return said + asked_after_a_breakdown(project, number, results)", "    return said"),
    ("a question that could not be asked costs the telling of what was filed", ACTIVITIES,
     "    except Exception:  # noqa: BLE001 — the cards stand and are told; only the question was lost",
     "    except ZeroDivisionError:  # noqa: BLE001"),
    ("a product before its code files no attachment at the first yes", CONFIRM,
     "    documents, said = _the_documents(module, project, entry, user, lang, said)\n    if code_less:",
     "    documents = []\n    if not code_less:\n"
     "        documents, said = _the_documents(module, project, entry, user, lang, said)\n    if code_less:"),
    ("an admin's typed no drops the question the requester was asked", ENGINE,
     "        if said_no_to_anothers:\n            return Settled(said_no_to_anothers, waiting)\n", ""),
    ("an admin's clicked no drops the question the requester was asked", CONFIRM,
     "        said = not_theirs_to_refuse(project, entry, user)\n        if said:",
     "        said = not_theirs_to_refuse(project, entry, user)\n        if False:"),
    ("the requester's own no to their question is refused too", CONFIRM,
     "                        and not _their_own_question(entry, user))\n    if asked_of_another:",
     "                        )\n    if asked_of_another:"),
    ("the filing at the first yes is not declared among the writes the allowlist does not gate", MODULE,
     "    file_cited_documents                  THE FIRST YES AUTHORISES IT (#1020).",
     "    the filing of what a draft cites      THE FIRST YES AUTHORISES IT (#1020)."),
]
