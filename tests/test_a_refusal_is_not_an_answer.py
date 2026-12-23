# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

import json
import pathlib
import re
import shutil
import subprocess

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent


PAGE = (ROOT / "beeverforge/api/panel.html").read_text()


def _without_comments(page: str) -> str:
    """The JavaScript the browser executes, not the prose around it — this page explains every
    defect at length beside its fix, and a guard must not be satisfied by the explanation."""
    page = re.sub(r"/\*.*?\*/", "", page, flags=re.S)
    return "\n".join(re.sub(r"(^|\s)//.*$", r"\1", line) for line in page.splitlines())


CODE = _without_comments(PAGE)


def _function(name: str) -> str:
    """One complete production function, or "" when this page has none of that name (so a case can
    be driven against a page that predates the fix and fail on what it DOES, not on a lookup)."""
    at = CODE.find(f"function {name}(")
    if at < 0:
        return ""
    start = at - 6 if CODE[max(0, at - 6):at] == "async " else at
    depth = 0
    for pos in range(CODE.index("{", at), len(CODE)):
        if CODE[pos] == "{":
            depth += 1
        elif CODE[pos] == "}":
            depth -= 1
            if depth == 0:
                return CODE[start:pos + 1]
    raise AssertionError(f"could not find the end of panel function {name}")


def _const(name: str) -> str:
    found = re.search(rf"^const {re.escape(name)}=.*$", CODE, re.M)
    return found.group(0) if found else ""


#: What every case stands on: a `fetch` that answers from a table and records what was asked, a
#: clock the case moves, the two storages, a `location` that records a reload instead of doing one,
#: and a DOM of exactly the nodes the case names. `routes[url]` is a list of answers consumed in
#: order, the last one repeating; `{network: true}` is a request that never reached the panel.
PRELUDE = r"""
const calls=[];let routes={};let clock=1700000000000;Date.now=()=>clock;
function fetch(u,o){calls.push(((o&&o.method)||"GET")+" "+u);
  const q=routes[u];if(!q)return Promise.reject(new TypeError("Failed to fetch"));
  const a=q.length>1?q.shift():q[0];
  if(a.network)return Promise.reject(new TypeError("Failed to fetch"));
  return Promise.resolve({status:a.status,ok:a.status>=200&&a.status<300,clone(){return this},
    json:async()=>{if(a.text!==undefined)throw new SyntaxError("Unexpected token <");
                   return JSON.parse(JSON.stringify(a.body))}})}
function storage(){const s={};return{getItem:k=>(k in s?s[k]:null),setItem:(k,v)=>{s[k]=String(v)},
  removeItem:k=>{delete s[k]}}}
const localStorage=storage(),sessionStorage=storage();
const went=[];const location={pathname:"/p/acme",search:"",origin:"http://panel.test",
  host:"panel.test",protocol:"http:",reload:()=>went.push("reload"),assign:u=>went.push("assign "+u)};
const document={cookie:""};function prompt(){return null}
const nodes={};function node(){return{innerHTML:"",textContent:"",title:"",className:"",style:{display:""}}}
function $(s){return nodes[s]||null}
const toasts=[];function toast(a,b,c){toasts.push([a,b,c])}
const painted=[];function paintFloor(){painted.push("floor")}
let me=null,_surface="floor",_whoAsk=null,_whoAskedAt=0,_boardReadOnly=false;
let _floor=null,_floorAt=0,_floorErr="",_floorRefused="";const _bootAt=0;
let _streamsEnded={};
let engine={connected:true,jobs:[{project:"acme",issue:"7",status:"running"}]},_engineAt=0,_engineErr="";
let projects=[{name:"acme"}];
const settle=async()=>{for(let i=0;i<6;i++)await new Promise(r=>setImmediate(r))};
"""


#: The page's own code every case runs on. `refusal`, `declined` and the session functions do not
#: exist before the fix, and are simply absent then.
CORE = ("esc", "safeUrl", "WHO_AGAIN_MS", "MOVED_KEY", "FS_STALE_MS")


#: `reopenEndedStreams` rides along because an ANSWERED `loadFloor` calls it (#208: a stream the
#: server ended comes back once the floor is answered); with nothing ended it does nothing.
FUNCTIONS = ("authHeaders", "mfetch", "refusal", "api", "declined", "productOnly", "askWhoAgain",
             "takeBootsRoute", "sayWhyThisPage", "sessionWho", "paintSession", "curProject",
             "reopenEndedStreams", "noProductArea", "curBoard")


def run(scenario: str, *more: str, stubs: str = "") -> dict:
    """Run `scenario` (the body of an async function that returns what the case asserts on) over
    the page's real functions. `stubs` is declared at the TOP level, beside them — the page's
    functions are globals and only see what is global, so a painter stubbed inside the scenario
    would be invisible to the function under test."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node is not on PATH — the page's JavaScript cannot be executed here")
    script = "\n".join([
        PRELUDE, stubs, *(_const(c) for c in CORE),
        *(_function(f) for f in (*FUNCTIONS, *more)),
        "(async()=>{" + scenario + "})().then(o=>console.log(JSON.stringify(o)))"
        ".catch(e=>{console.error(String(e&&e.stack||e));process.exit(1)})"])
    done = subprocess.run([node, "-e", script], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr[-1200:]
    return json.loads(done.stdout)
