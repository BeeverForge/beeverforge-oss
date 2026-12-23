# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

from beeverforge import environ

#: What a credential's name looks like — `environ.holds_a_credential`, the rule this table was
#: built on, moved into the package when `beeverforge doctor` needed it too (review of #822): the
#: doctor walks the credentials the core reads for one its store refuses, and a rule written twice
#: is two rules.
_holds_a_credential = environ.holds_a_credential
