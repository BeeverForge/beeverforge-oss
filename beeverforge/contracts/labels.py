"""A label as a project's settings name it — one spelling to compare by, and the list a person
hands in read into the list kept (`Project.pickup_priority`).

IN THE CONTRACTS, because the registry's model validates the setting with it and the contracts
depend on nothing above them; `runtime/pickup_order.py` orders the queue with the same two.
"""

from __future__ import annotations

from collections.abc import Iterable


def label_key(label: object) -> str:
    """The one spelling two labels are compared by: trimmed, case-folded."""
    return str(label or "").strip().casefold()


def labels_of(value: object) -> list[str]:
    """The setting as a person or a front end handed it in — a list, or the shell's comma-separated
    string — as the list kept: each label trimmed, empty ones dropped, a repeat in another case
    dropped after its first spelling. RAISES `ValueError` naming an entry that is not text, so a
    caller refuses it rather than storing `3` as a label nobody can type."""
    if value is None:
        return []
    if isinstance(value, str):
        items: Iterable[object] = value.split(",")
    elif isinstance(value, list | tuple):
        items = value
    else:
        raise ValueError(f"{value!r} is not a list of labels — pass a list, or labels "
                         f"separated by commas")
    out: list[str] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, str):
            raise ValueError(f"{item!r} is not a label — every label is text")
        label = item.strip()
        if label and label_key(label) not in seen:
            seen.add(label_key(label))
            out.append(label)
    return out
