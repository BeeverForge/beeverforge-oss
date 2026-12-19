"""#15: the documents say which agent credential suits which deployment, and the remedy sends there.

Run:  .venv/bin/python tools/mutate.py \\
          tools/mutations/15_the_documents_say_which_credential_for_which_door.py

The claims:

  1. every agent the registry runs has a row with its provider's pages (rows 1-2);
  2. the shared door is recommended a key the organisation owns (row 3), and an organisation is
     shown the routes it may already have (row 4);
  3. each page that offers both credentials links the guidance, at a heading that exists (rows 5-7);
  4. the file a person fills (row 8) and the remedy of the doctor and the preflight (row 9) name it.
"""

TEST = "tests/test_the_documents_say_which_credential_for_which_door.py"
REMEDY = "tests/test_the_harness_says_which_credential_it_runs_on.py"

ONBOARDING = "docs/ONBOARDING.md"
README = "README.md"

_LINK = "docs/ONBOARDING.md#which-credential-for-which-door"

MUTATIONS = [
    ("an agent the registry runs has no row", ONBOARDING, "| `kimi` | [Kimi Code", "| Kimi | [Kimi Code"),
    ("an agent's terms are named and not linked", ONBOARDING,
     "[OpenCode](https://opencode.ai/legal/terms-of-service)", "OpenCode"),
    ("the shared door is told a person's token will do", ONBOARDING,
     "an API key your organisation owns: `ANTHROPIC_API_KEY` for Claude Code",
     "either: `CLAUDE_CODE_OAUTH_TOKEN` or `ANTHROPIC_API_KEY`"),
    ("an organisation is not told of its gateway", ONBOARDING,
     "[Microsoft Foundry](setup/foundry.md) or the gateway", "[Microsoft Foundry](setup/foundry.md)"),
    ("the README's Docker door links nothing", README,
     f"[Which credential, for which door]({_LINK})", "Which credential, for which door"),
    ("the README's second offer links a heading that is not there", README,
     f"([which one, for which door]({_LINK}))", "([which one, for which door](docs/ONBOARDING.md#agents))"),
    ("the heading moves and its links do not", ONBOARDING,
     "### Which credential, for which door\n", "### Choosing a credential\n"),
    ("the example file offers both and says no more", ".env.compose.example",
     "owns: docs/ONBOARDING.md §1 says why, and links", "owns: the documents say why, and link"),
    ("the remedy names two credentials and not how to choose", "beeverforge/adapters/agent/claude_code.py",
     "if you bill per token; docs/ONBOARDING.md §1 says which one suits \"\n"
     "             \"which deployment)\"", "if you bill per token)\"", REMEDY),
]
