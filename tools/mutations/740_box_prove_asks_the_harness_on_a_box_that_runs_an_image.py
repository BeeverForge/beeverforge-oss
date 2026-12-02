"""#740, proven by breaking it — `box prove` asks the harness on a box that runs an image too.

FOUR CLAIMS:

  1. **A box that runs an image is asked one question** after the route check, so a credential
     the harness refuses is found before the pickup, not by the first job.
  2. **A refused credential fails the proof with the harness's own words**, and the remedy is
     about the credential the box carries, not a sign-in on this machine.
  3. **A vendor or network failure of that question stays advisory** on that box.
  4. **A route already shown missing is not asked** — that finding names the cause.

The guard under test is `tests/test_740_box_prove_asks_the_harness_in_an_image_box.py`.
"""

TEST = "tests/test_740_box_prove_asks_the_harness_in_an_image_box.py"

PROVE = "beeverforge/box_prove.py"

MUTATIONS = [
    ("a box that runs an image is never asked, and a refused token proves the box again", PROVE,
     "    return p.harness_answers is not None and (not p.honours_image or not missing)",
     "    return not p.honours_image and p.harness_answers is not None",
     TEST + "::test_a_box_that_runs_an_image_asks_the_harness_after_the_route_check"),

    ("the refusal drops the harness's own words, so the reader learns nothing of the cause",
     PROVE,
     '                f"the harness did not answer: {_tail(asked[1])}",',
     '                "the harness did not answer",',
     TEST + "::test_a_credential_the_harness_refuses_fails_the_proof_with_its_own_words"),

    ("a box that runs an image is told to sign in on this machine, where no login is used", PROVE,
     "    if p.honours_image:\n        return _image_auth_remedy(route.name)",
     "    if False:\n        return _image_auth_remedy(route.name)",
     TEST + "::test_a_credential_the_harness_refuses_fails_the_proof_with_its_own_words"),

    ("a vendor's bad afternoon fails a box that runs an image", PROVE,
     "                 \"and everything else here was proven\"),\n"
     "                advisory=True))",
     "                 \"and everything else here was proven\")))",
     TEST + "::test_a_vendor_or_network_failure_stays_advisory_on_a_box_that_runs_an_image"),

    ("a route already shown missing spends an agent call anyway", PROVE,
     "    return p.harness_answers is not None and (not p.honours_image or not missing)",
     "    return p.harness_answers is not None",
     TEST + "::test_a_route_missing_its_variables_is_not_asked_on_a_box_that_runs_an_image"),
]
