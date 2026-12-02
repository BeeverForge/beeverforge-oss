"""Which entry of a per-language table serves the language code a person typed (#491).

A product's language is a free-form code in the registry: `pt`, `pt-br`, `pt_BR`, `pt-PT`. The
platform's own words are in tables keyed `pt-BR` (some also `pt-PT`, one `pt`), and every reader
of such a table matched the key exactly. So every spelling but `pt-BR` read as a language nobody
had translated for: a Portuguese conversation was answered "Requirement 1 became 2 tasks", the
tech lead asked its questions in English, and the model was given no dialect rule at all.

ONE RESOLVER, BECAUSE THE READERS HAD DRIFTED. The first fix lived in the product role's `_pick`
alone, and the dialect rule for the model, the tech lead's `pick`, an impediment's title, the
repointed-cards notice, the card layouts, the harness directive and the language floor still
matched the code their own way. A rule each reader writes for itself is a rule only some of them
follow.
"""

from __future__ import annotations

from collections.abc import Iterable

#: THE PRODUCT'S VARIANT of a language whose code names no region: a bare `pt` is Brazilian
#: Portuguese. DECIDED, NOT DERIVED (#491, 2026-12-02). The first lookup took the first key of
#: the table that shared the language, so a table that listed `pt-PT` before `pt-BR` answered a
#: `pt` product in European Portuguese.
PRODUCT_VARIANT = {"pt": "pt-BR"}


def spelled(code: str | None) -> str:
    """A language code as it is compared: trimmed, `_` read as `-`, in any case. `PT_br` is
    `pt-br`, because a registry value is typed by a person."""
    return (code or "").strip().replace("_", "-").casefold()


def serving(keys: Iterable[str], language: str | None, *, another_region: bool = True) -> str:
    """The key of a per-language table that serves `language`, or "" when none does.

    In this order:

      1. the code's own key, however it is spelled (`pt_BR`, `PT-br`);
      2. its language's bare key (`pt` for `pt-AO`);
      3. for a code that names no region, the product's variant (`PRODUCT_VARIANT`);
      4. another region of the same language: the product's variant, else the first one in the
         order of the codes, never in the order of the table.

    `another_region=False` stops after step 3. It is for a table whose entries say which region
    they are for, the dialect rule given to the model: a Portuguese sentence of another region
    is better than an English one, but "write Brazilian Portuguese" told to a `pt-AO` product is
    an instruction nobody gave."""
    codes: dict[str, str] = {}
    for key in keys:
        codes.setdefault(spelled(key), key)
    wanted = spelled(language)
    base, _, region = wanted.partition("-")
    product = spelled(PRODUCT_VARIANT.get(base))
    own = codes.get(wanted) or codes.get(base) or ("" if region else codes.get(product, ""))
    if own or not another_region:
        return own
    same = sorted(code for code in codes if code.partition("-")[0] == base)
    return codes.get(product) or (codes[same[0]] if same else "")


def named(language: str) -> str:
    """The code as an instruction to a model names it: the product's variant for a code that
    names no region (`pt` is `pt-BR`), and the code as it was typed otherwise. "Write in **pt**"
    left the dialect to the model."""
    return PRODUCT_VARIANT.get(spelled(language), language)
