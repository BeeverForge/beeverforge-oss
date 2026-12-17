"""A description is written with a fingerprint for every file its citations resolved to, whatever
kind of file; a source that records its commit and no fingerprint gets one from that commit's bytes
before the refresh checks, and a round that did only that publishes it."""

TEST = "tests/test_a_description_written_today_can_be_checked_against_the_code.py"
CONTEXT = "beeverforge/onboarding/context.py"
CONCEPTS = "beeverforge/onboarding/concepts.py"
CHECK = "beeverforge/knowledge/check.py"
RENEW = "beeverforge/onboarding/renew.py"

MUTATIONS = [
    ("a cited file is fingerprinted only when it is one of the map's own sources", CONTEXT,
     "        if path is not None and path.is_file():\n",
     "        if path is not None and path.suffix == \".py\":\n"),
    ("a rule's cited file is written with no fingerprint", CONCEPTS,
     "                    fingerprint=anchorer.fingerprint(evidence.path),\n",
     "                    fingerprint=\"\",\n"),
    ("a module cited by nothing is written with no fingerprint", CONCEPTS,
     "fingerprint=anchorer.fingerprint(module.path))],\n",
     "fingerprint=\"\")],\n"),
    ("a source's bytes at its commit are never read", CHECK,
     "            data = _bytes_at(root, source.commit, source.path)\n",
     "            data = None\n"),
    ("a commit the checkout lacks is read as today's bytes", CHECK,
     "    if done.returncode != 0:\n",
     "    if False:\n"),
    ("the refresh checks before it fingerprints from the commit", RENEW,
     "    fingerprinted = fingerprint_from_its_commit(bundle_dir, source) if existing else 0\n",
     "    fingerprinted = 0\n"),
    ("a round that only fingerprinted does not publish it", RENEW,
     " or self.cleared or self.fingerprinted > 0)\n",
     " or self.cleared)\n"),
]
