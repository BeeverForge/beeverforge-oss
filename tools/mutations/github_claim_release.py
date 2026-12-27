"""Run with tools/mutate.py from 3fa4c123^."""

TEST = "tests/test_a_claim_is_released_on_every_forge.py"
SOURCE = "beeverforge/adapters/forge/github.py"
MUTATIONS = [
    ("Ignore GitHub's tag refusal", SOURCE, "Invalid object type tag, expected commit",
     "unrecognized refusal",
     TEST + "::test_a_github_release_is_a_compare_and_delete_of_the_claims_own_object"),
    ("Delete a successor's claim", SOURCE, 'f"--force-with-lease={ref}:{before}", ', "",
     TEST + "::test_github_releases_an_annotated_tag_only_at_the_oid_it_read"),
    ("Blame permissions for a gateway error", SOURCE, "— the claim stays until ",
     "— needs contents: write, the claim stays until ",
     TEST + "::test_a_github_release_refused_is_an_error_naming_the_cause"),
]
