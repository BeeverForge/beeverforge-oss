r"""`people invite` vouches as the login that runs it, proven by letting a typed name back in.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/204_an_invitation_is_vouched_for_by_the_shell_login.py

Three claims (#204, ADR-0057 D3): the invitation's voucher and the audit line's actor are the shell
login; `--by` is refused with the remedy and issues nothing; a shell with no login name issues
nothing either.
"""

TEST = "tests/test_a_person_is_invited_not_signed_up.py"
SOURCE = "beeverforge/cli.py"
REFUSED = TEST + "::test_a_script_that_still_names_the_voucher_is_told_what_to_do"

MUTATIONS = [
    ("--by is accepted and ignored",
     SOURCE,
     "    if by is not None:\n        typer.echo(\"people invite: --by is gone",
     "    if False:\n        typer.echo(\"people invite: --by is gone",
     REFUSED),
    ("an empty --by goes through",
     SOURCE,
     "    if by is not None:\n        typer.echo(\"people invite: --by is gone",
     "    if by:\n        typer.echo(\"people invite: --by is gone",
     REFUSED),
    ("the refusal names no remedy",
     SOURCE,
     "Run it without --by, as the person \"\n                   \"who vouches.",
     "\"\n                   \"",
     REFUSED),
    ("the option is offered in the help",
     SOURCE,
     '"--by", hidden=True, help="gone: the login that runs it vouches"',
     '"--by", help="gone: the login that runs it vouches"',
     REFUSED),
    ("a shell with no login name vouches as 'unknown'",
     SOURCE,
     "    if _shell_user() == _NO_LOGIN:\n",
     "    if False:\n",
     TEST + "::test_a_shell_with_no_login_name_vouches_for_nobody"),
    ("the actor is not the login",
     SOURCE,
     "    try:\n        return getpass.getuser()\n",
     "    try:\n        return \"cli\"\n",
     TEST + "::test_the_shell_prints_the_link_once_and_names_who_vouched"),
    # the line the log prints shows the display alone, so only the actor itself says this
    ("the actor's id is not the login",
     SOURCE,
     "    who = _shell_user()\n    from beeverforge.observability.audit import new_correlation_id\n\n"
     "    return asyncio.run(act_layer.perform(\n"
     "        name, by=act_layer.Actor(id=who, display=who, via=\"cli\", admin=True,\n",
     "    who = _shell_user()\n    from beeverforge.observability.audit import new_correlation_id\n\n"
     "    return asyncio.run(act_layer.perform(\n"
     "        name, by=act_layer.Actor(id=\"cli\", display=who, via=\"cli\", admin=True,\n",
     TEST + "::test_the_shell_prints_the_link_once_and_names_who_vouched"),
]
