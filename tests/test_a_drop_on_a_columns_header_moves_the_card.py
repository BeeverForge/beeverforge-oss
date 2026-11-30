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


def test_each_column_the_board_paints_carries_the_name_its_drop_moves_to():
    """The drop reads the column from the element the handler is on (`.col`), so it is proven on
    the markup `paintBoard` really writes: `_bwire` is wired over a stand-in built from each
    painted `<section class="col">`'s own `data-col`, and a drop on each moves to that column."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH")
    paint, wire = _function("paintBoard"), _function("_bwire")
    assert paint and wire
    script = f"""
const moves=[]; function boardMove(ref,col){{moves.push([ref,col])}}
function boardOpenCard(){{}} function _bkey(){{}} function _bplace(){{return null}}
function _breplace(){{}} function movedNotice(){{return ""}} const me=null;
function esc(s){{return String(s).replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/"/g,"&quot;")}}
function _bmeta(){{return {{pickup:false,note:"",tone:""}}}}
function _bcard(c){{return `<article class="k" data-ref="${{c.ref}}"></article>`}}
let _boardReadOnly=false;
const _bd={{project:"acme",dragging:true,data:{{columns:["To do","Needs Action","Done"],
  cards:[{{ref:"7",column:"To do"}}]}}}};
const el={{innerHTML:""}}; let cols=[];
const view={{querySelectorAll(sel){{return sel===".col"?cols:[]}}}};
const $=(sel)=>sel==="#boardview"?(view.innerHTML!==undefined?view:Object.assign(view,el)):view;
{wire}
const _wire=_bwire; _bwire=function(){{}};
{paint}
paintBoard();
const html=view.innerHTML;
const painted=[...html.matchAll(/<section class="col[^"]*" data-col="([^"]*)"/g)].map(m=>m[1]);
cols=painted.map(col=>{{const h={{}};return {{dataset:{{col}},classList:{{add(){{}},remove(){{}}}},
  contains(){{return true}},addEventListener(n,f){{h[n]=f}},h}}}});
_wire();
for(const c of cols)c.h.drop({{preventDefault(){{}},dataTransfer:{{getData:()=>"7"}}}});
console.log(JSON.stringify({{painted,moves}}));
"""
    done = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-800:]
    got = json.loads(done.stdout)
    assert got["painted"] == ["To do", "Needs Action", "Done"], got
    assert got["moves"] == [["7", "To do"], ["7", "Needs Action"], ["7", "Done"]], got
