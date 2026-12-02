"""#692 — the stopped banner says its command once.

'Stopped — <project> will be refused — the box has never been proven — run `beeverforge box prove
<project>`' already carries the remedy in its own sentence; the floor also sends it as `cmd`, and the
panel drew it a second time as a chip. `paintFloor` runs under node here, never read as text.
"""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from tests.test_a_refusal_is_not_an_answer import _function

CMD = "beeverforge box prove acme"
LINE = f"Stopped — acme will be refused — the box has never been proven — run `{CMD}`"


def _paint(fs: dict) -> str:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH")
    fn = _function("paintFloor")
    assert fn, "the panel has no paintFloor"
    script = (
        "const esc=s=>String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');"
        "const out={};const el={style:{},title:'',className:''};"
        "const $=s=>s==='#floor'?el:out;"
        f"const floorNow=()=>({json.dumps(fs)});"
        "const budgetLine=()=>'';const _budget=null;const paintAlso=()=>{};"
        f"{fn}\npaintFloor();console.log(JSON.stringify(out.innerHTML))")
    done = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout)


def _fs(**more) -> dict:
    return {"level": "err", "line": LINE, "detail": "", "meta": "", "clause": "", "cmd": CMD,
            "also": [], **more}


def test_the_command_in_the_sentence_is_not_followed_by_a_chip_of_it():
    assert _paint(_fs()).count(CMD) == 1


def test_a_command_the_sentence_does_not_carry_is_still_shown():
    html = _paint(_fs(line="Stopped — acme will be refused"))
    assert html.count(CMD) == 1 and f'<span class="cmd">{CMD}</span>' in html
