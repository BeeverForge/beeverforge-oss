"""The names of the variables that close the panel: its logins, and nothing else (#739).

A LEAF, WITH NO IMPORT OF ITS OWN. Two modules need these names and must not need each other:
`identity/local.py`, which reads them to decide who may sign in, and `former_names.py`, which
every process entry loads first to carry the environment and which withholds each of them under
its OpenFactory 0.7 name. Kept here, carrying the environment never loads the identity package,
its registry or its plugins, and the identity provider reads the withheld logins without a cycle.
What each name means is said where it is read, in `identity/local.py`.
"""

#: The panel's per-person rows, and its one shared password.
PEOPLE_ENV = "BEEVERFORGE_PANEL_TOKENS"
SHARED_ENV = "BEEVERFORGE_PANEL_TOKEN"

#: The product role's rows and token (#98).
PRODUCT_PEOPLE_ENV = "BEEVERFORGE_PRODUCT_TOKENS"
PRODUCT_SHARED_ENV = "BEEVERFORGE_PRODUCT_TOKEN"

#: The board's rows and token (#562).
BOARD_PEOPLE_ENV = "BEEVERFORGE_BOARD_TOKENS"
BOARD_SHARED_ENV = "BEEVERFORGE_BOARD_TOKEN"

#: A producer's rows (#263): per person only, so a submission always has a name.
PRODUCER_PEOPLE_ENV = "BEEVERFORGE_PRODUCER_TOKENS"

#: EVERY VARIABLE THAT CLOSES THE DOOR — the credentials the local identity provider issues. Read
#: by `open_to_everyone`, by the readiness report and by `former_names.NEVER_CARRIED`, so a
#: variable added here closes all three.
CLOSING_ENVS = (PEOPLE_ENV, SHARED_ENV, PRODUCT_PEOPLE_ENV, PRODUCT_SHARED_ENV, BOARD_PEOPLE_ENV,
                BOARD_SHARED_ENV, PRODUCER_PEOPLE_ENV)
