"""The words the server owns, as the repository commits them: `docs/reference/vocabulary.json`.

A front end of one's own reads them from `/api/v1/vocabulary` while it runs; its tests read this
file, without running the core, to hold it to keeping no copy. It is generated, never edited by
hand, and a test fails when the two are apart:

    python -m beeverforge.api.vocabulary

writes it again. It holds what is the same on every deployment of a version: the read adds `brand`,
the name a deployment gives its panel, and this file carries none.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

#: Where the words are committed, from the repository's root — beside `openapi.json`.
COMMITTED = Path("docs") / "reference" / "vocabulary.json"

#: What writes them again — said by the test that finds the file stale.
COMMAND = "python -m beeverforge.api.vocabulary"


def render() -> str:
    """`app.server_words()` as the committed file holds it."""
    from beeverforge.api.app import server_words

    return json.dumps(server_words(), indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Write the words to the path given, or to `COMMITTED` under the current directory."""
    args = sys.argv[1:] if argv is None else argv
    target = Path(args[0]) if args else COMMITTED
    try:
        target.write_text(render(), encoding="utf-8")
    except OSError as exc:
        print(f"could not write {target}: {exc}", file=sys.stderr)
        return 1
    print(f"wrote {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
