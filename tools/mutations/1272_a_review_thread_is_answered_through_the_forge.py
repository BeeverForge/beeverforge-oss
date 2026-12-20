"""#1272, proven by breaking it: a reply and a resolve are done, failed or unsupported."""

TEST = "tests/test_a_review_thread_is_answered_through_the_forge.py"

BASE = "beeverforge/adapters/forge/base.py"
FORGE = "beeverforge/adapters/forge/github.py"

MUTATIONS = [
    ("whatever a row answers is a success", BASE,
     '        why = "" if said is True else "it did not say the act was done"\n',
     '        why = ""\n'),
    ("a failed act is raised at the pass", BASE,
     "        why = str(exc)[:300] or type(exc).__name__\n", "        raise\n"),
    ("a failed act is reported as done", BASE,
     '    return ThreadAct("failed", why)\n', '    return ThreadAct("done", why)\n'),
    ("a failed act is not logged", BASE,
     '    log.warning("%s could not %s the review thread %s of %s: %s", display_name(forge), verb,\n',
     '    log.debug("%s could not %s the review thread %s of %s: %s", display_name(forge), verb,\n'),
    ("a forge without the act is a failure", BASE,
     '        return ThreadAct("unsupported",\n', '        return ThreadAct("failed",\n'),
    ("GitHub is sent the same reply again", FORGE,
     '        if any(c.get("viewerDidAuthor") is True\n', '        if any(False\n'),
    ("somebody else's words count as our reply", FORGE,
     '        if any(c.get("viewerDidAuthor") is True\n', '        if any(True\n'),
    ("a reply stored with other line ends is sent again", FORGE,
     '.replace("\\r\\n", "\\n").strip() == body\n', '.strip() == body\n'),
    ("an empty reply is sent", FORGE,
     '        if not body:\n            raise ThreadActFailed("an empty reply was asked for")\n', ""),
    ("a reply GitHub did not confirm is done", FORGE,
     '            raise ThreadActFailed("GitHub did not say the reply was written")\n',
     "            return True\n"),
    ("a resolve GitHub did not confirm is done", FORGE,
     '            raise ThreadActFailed("GitHub did not say the thread is resolved")\n',
     "            return True\n"),
    ("a thread of another pull request is acted on", FORGE,
     '            raise ThreadActFailed(f"it is not a review thread of {pr}")\n',
     "            return found or {}\n"),
    ("the repository's case decides whose thread it is", FORGE,
     "        if (repo.lower(), str(of.get(\"number\") or \"\")) != (self._repo_of_pr(pr).lower(), "
     "number):\n",
     "        if (repo, str(of.get(\"number\") or \"\")) != (self._repo_of_pr(pr), number):\n"),
]
