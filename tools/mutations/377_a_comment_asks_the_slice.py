"""#377, proven by breaking it — a comment, a refine and an align ask the slice first.

`_card_comment` wrote on any card by key, so under a Jira `scope_jql` or an Azure `scope_epic` a
person on one project commented on another project's card. The product role's `refine` and
`align_card` rewrote a card of the board snapshot, which keeps a card relabelled out of the slice
until the next full sweep (#122 held the close, the removal and the correction only).

FOUR CLAIMS:

  1. **The comment asks**, on Jira and on Azure, and a slice that could not be asked refuses too.
  2. **It asks `holds` alone.** Through `_stage`, an unscoped comment would read the whole board and
     refuse when that read fails.
  3. **Its refusal is its own.** The reopen's sentence would tell the person to reopen the card.
  4. **The refine and the align ask**, before the person is asked for a yes and before the model.

What `holds` answers, and what `_slice_refusal` and `_outside_the_slice` make of each answer, is
broken in the plans `156_a_reopen_asks_the_slice.py` and
`122_a_card_relabelled_out_of_the_slice_is_refused.py`.
"""

TEST = "tests/test_several_projects_on_one_jira_project_read_only_their_own_slice.py"

CATALOG = "beeverforge/actions/catalog.py"
MODULE = "beeverforge/product/module.py"
AZURE = "tests/test_an_azure_board_can_be_scoped_to_one_epic.py"
SWEEP = "tests/test_a_card_relabelled_out_of_the_slice_is_refused_before_the_next_sweep.py"

OUTSIDE = f"{TEST}::test_another_projects_card_is_not_commented_on_from_this_one"
UNREADABLE = f"{TEST}::test_a_slice_that_cannot_be_asked_about_a_card_refuses_to_comment_on_it"
UNSCOPED = f"{TEST}::test_an_unscoped_comment_asks_the_board_nothing"
EPIC = f"{AZURE}::test_a_card_under_another_epic_is_not_commented_on_from_this_project"
REWRITE = (f"{SWEEP}::test_a_rewrite_of_a_card_relabelled_out_of_the_slice_is_refused_before_the_"
           "next_sweep")
YES = f"{SWEEP}::test_the_yes_is_not_asked_for_a_rewrite_of_another_projects_card"

ASK = ("    refusal = await asyncio.to_thread(_slice_refusal, proj, _board, issue, "
       "act=\"comment\")\n")
REFINE = ("        refusal = refusal or self._outside_the_slice("
          "number, act=f\"refine #{number}\",\n"
          "                                                     language=language)\n")
ALIGN = ("        return refusal or self._outside_the_slice(number, act=f\"align #{number}\",\n"
         "                                                  language=language), card\n")

MUTATIONS = [
    ("the comment never asks the slice, so another project's card is written on", CATALOG,
     ASK, "    refusal = \"\"\n", OUTSIDE),

    ("…and a slice that could not be asked reads as holding the card", CATALOG,
     ASK, "    refusal = \"\"\n", UNREADABLE),

    ("…and another Epic's work item is written on from an Azure project", CATALOG,
     ASK, "    refusal = \"\"\n", EPIC),

    ("the comment asks through `_stage`, so an unscoped one waits on the whole board", CATALOG,
     ASK, "    refusal = (await asyncio.to_thread(_stage, proj, _board, issue)).cannot_tell\n",
     UNSCOPED),

    ("the comment is refused in the reopen's words", CATALOG,
     ASK, ASK.replace("comment", "reopen"), UNREADABLE),

    ("the refine never asks the slice, so another project's card is rewritten", MODULE,
     REFINE, "", f"{REWRITE}[refine]"),

    ("…and the person is asked for a yes the act then refuses", MODULE,
     REFINE, "", f"{YES}[_a_refine_staged]"),

    ("the align never asks the slice, so another project's card is rewritten", MODULE,
     ALIGN, "        return refusal, card\n", f"{REWRITE}[align]"),

    ("…and the person is asked for a yes the act then refuses", MODULE,
     ALIGN, "        return refusal, card\n", f"{YES}[_an_align_staged]"),
]
