"""A WORD OF A CLOSED LIST THIS VERSION DOES NOT KNOW, told apart from an entry that is broken.

A project's registry entry holds a few settings that are one word of a closed list: its tech lead's
mode, how its start check stands, who answers for its product role. A newer version adds a word; the
version before it, gone back to over the same file, met that word and read NO project at all: one
entry stopped every other. So such a word has a type of its own. The registry refuses that one
project, by its name, with the setting and the word, and reads the others; anything else wrong with
an entry is refused as it always was.

NEVER READ AS THE DEFAULT. A project whose word is not known is not run as if it had said nothing:
what it asked for is exactly what this version cannot tell.
"""

from __future__ import annotations

from pydantic import ValidationError

#: The settings whose type is a closed list in the model itself, with no validator of ours to raise
#: `UnknownWord`: by where pydantic says the error is.
_BY_PLACE = {("product", "conversation"): "product.conversation"}


class UnknownWord(ValueError):
    """`value` is no word of `setting` (the dotted name, as the entry holds it) in this version."""

    def __init__(self, setting: str, value: object, said: str) -> None:
        super().__init__(said)
        self.setting, self.value = setting, value


def unknown_words(exc: ValidationError) -> tuple[tuple[str, str], ...]:
    """`(setting, word)` for each word of `exc` this version does not know, or `()` when anything
    ELSE is wrong with the entry too: then the entry is broken, and is refused as broken."""
    found: list[tuple[str, str]] = []
    for error in exc.errors():
        cause = (error.get("ctx") or {}).get("error")
        if isinstance(cause, UnknownWord):
            found.append((cause.setting, str(cause.value)))
        elif error.get("type") == "literal_error" and tuple(error["loc"]) in _BY_PLACE:
            found.append((_BY_PLACE[tuple(error["loc"])], str(error.get("input"))))
        else:
            return ()
    return tuple(found)


__all__ = ["UnknownWord", "unknown_words"]
