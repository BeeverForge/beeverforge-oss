#!/usr/bin/env python3
"""How long the product role's replies are in a folder of saved conversations, and how long the
proposals in them would be laid by the code as it is now.

    measure_the_chat_length.py <folder of *.json> [--after]

Each file has `turns[].reply`. Prints, over every reply, the median, the 90th centile, the
longest, and how many pass 700 and 900 characters. With `--after`, every proposal the file kept
(`after.kept`) is laid again by `beeverforge.roles.in_short`, and the same figures are printed
for the replies as they would read: the role's own words cut to their limit, plus what is laid.

THE SHORT TEXT AND THE DECISIONS ARE THE ROLE'S, and a saved conversation has none: here they are
stand-ins, the title as the person read it for `in_short` and the first decisions that fit, so the
figures show the platform's part of the length, never what a model writes.
"""

from __future__ import annotations

import json
import re
import statistics
import sys
from pathlib import Path

_WHOLE = re.compile(r"\*\*(?:O que vai valer, por inteiro|What will be true, in full)")


def lengths(folder: Path, only_proposals: bool = False) -> list[int]:
    out = []
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        out += [len(str(t.get("reply") or "")) for t in data.get("turns") or ()
                if isinstance(t, dict) and t.get("reply")
                and (not only_proposals or _WHOLE.search(str(t["reply"])))]
    return out


def after(folder: Path, only_proposals: bool = False, block_only: bool = False) -> list[int]:
    from beeverforge.roles import in_short

    out = []
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        kept = {int(k["proposal"]): k for k in (data.get("after") or {}).get("kept") or ()
                if isinstance(k, dict) and k.get("proposal")}
        for turn in data.get("turns") or ():
            reply = str(turn.get("reply") or "") if isinstance(turn, dict) else ""
            if not reply:
                continue
            if not _WHOLE.search(reply):
                if not only_proposals:
                    out.append(len(reply))
                continue
            words = _WHOLE.split(reply)[0].strip()   # the role's own words are never cut
            for row in kept.values():
                read = row.get("spoken") or {}
                entry = {**row, "in_short": str(read.get("title") or row.get("title") or "")[:280],
                         "say_these": [x for x in (read.get("decided_by_you")
                                                    or row.get("decided_by_you") or ())
                                       if len(str(x)) <= in_short.EACH][:in_short.SAY_THESE],
                         "cards": []}
                laid = len(in_short.proposal(entry, "pt-BR", question="Confirma?"))
                out.append(laid if block_only else len(words) + 2 + laid)
                break
    return out


def say(label: str, sizes: list[int]) -> None:
    if not sizes:
        print(f"{label}: no replies")
        return
    ordered = sorted(sizes)
    p90 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.9))]
    print(f"{label}: replies={len(sizes)} median={statistics.median(sizes):.0f} p90={p90} "
          f"longest={ordered[-1]} over700={sum(s > 700 for s in sizes)} "
          f"over900={sum(s > 900 for s in sizes)}")


def main(argv: list[str]) -> int:
    folder = Path(next((a for a in argv if not a.startswith("--")), "."))
    say("as saved", lengths(folder))
    if "--after" in argv:
        say("laid again", after(folder))
        say("proposals as saved", lengths(folder, True))
        say("proposals laid again, the role's words as saved", after(folder, True))
        say("proposals laid again, what the platform lays alone", after(folder, True, True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
