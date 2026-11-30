"""A card dropped anywhere on a column moves to it, header included (#692).

The drop handler sat on the column's body (`.list`), so a drop on its header did nothing. The
panel's own `_bwire` runs under node here against a stand-in DOM, never read as text.
"""

from __future__ import annotations

import json
import shutil
import subprocess

import pytest

from tests.test_a_refusal_is_not_an_answer import _function


def _drop(target: str) -> list:
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH")
    fn = _function("_bwire")
    assert fn, "the panel has no _bwire"
    script = f"""
const moves=[];
function boardMove(ref,col){{moves.push([ref,col])}}
function boardOpenCard(){{}} function _bkey(){{}}
let _boardReadOnly=false; const _bd={{dragging:true}};
function mk(sel,col){{const h={{}};return {{dataset:{{col}},classList:{{add(){{}},remove(){{}}}},
  addEventListener(n,f){{h[n]=f}},h}}}}
const header=mk(".colhead","Done"), body=mk(".list","Done");
const column=mk(".col","Done");
const view={{querySelectorAll(sel){{return sel===".k"?[]:sel===".list"?[body]:sel===".col"?[column]:[]}}}};
const $=()=>view;
{fn}
_bwire();
const target={{header,body}}["{target}"]||column;
const owner=("{target}"==="body")?body:column;
const ev={{preventDefault(){{}},dataTransfer:{{getData:()=>"7"}}}};
// a drop on the header bubbles to the column; on the body, to the body and then the column
if("{target}"==="body"&&body.h.drop)body.h.drop(ev);
if(column.h.drop)column.h.drop(ev);
console.log(JSON.stringify(moves));
"""
    done = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-800:]
    return json.loads(done.stdout)


def test_a_drop_on_the_column_header_moves_the_card():
    assert _drop("header") == [["7", "Done"]]


def test_a_drop_on_the_column_body_still_moves_the_card_once():
    assert _drop("body") == [["7", "Done"]]
