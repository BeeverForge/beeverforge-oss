"""An evaluation kept outside this repository asks the product role through `.bvl/product-role.py`,
which asks it through the one door, as the battery does (ADR-0051), and runs no tool that writes.

Nothing is stood in for but the harness's program: it calls the platform's tools over the relay it
is given, and prints what it did as the CLI does.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
from dataclasses import replace
from pathlib import Path

import pytest
import yaml

from beeverforge.product.evaluation.run import SPEAKERS
from beeverforge.roles import session
from tests import claude_cli_output as cli

ROOT = Path(__file__).resolve().parents[1]
ADAPTER = ROOT / ".bvl" / "product-role.py"
WORKFLOWS = ROOT / ".github" / "workflows"
BASELINE = ROOT / "tests/fixtures/evaluation/results/2026-12-25T141929Z-tidewater.json"
CONTEXT = {"fixture": "tests/fixtures/evaluation/tidewater"}
SALTMARSH = {"fixture": "tests/fixtures/evaluation/saltmarsh"}
QUESTION = "How long does a customer have to pay an invoice?"
PROPOSAL = {"title": "Pay later", "why": "they asked", "must_be_true": ["an invoice waits"]}
_CLAUDE = """#!{python}
import json, os, pathlib, subprocess, sys
here = pathlib.Path(__file__).parent
argv = sys.argv[1:]
plan = json.loads((here / "plan").read_text())
seen = {{"argv": argv, "message": sys.stdin.read(), "told": []}}
def out(kind, block):
    print(json.dumps({{"type": kind, "message": {{"model": plan["model"], "content": [block]}}}}))
server = json.loads(pathlib.Path(argv[argv.index("--mcp-config") + 1]).read_text())
server = server["mcpServers"]["factory"]
hands = subprocess.Popen([server["command"], *server["args"]], stdin=subprocess.PIPE,
                         stdout=subprocess.PIPE, text=True)
for n, (name, given) in enumerate(plan["calls"]):
    if name in ("Read", "Grep"):
        result = {{"content": "No files found" if name == "Grep" else "1 a line"}}
    else:
        hands.stdin.write(json.dumps({{"jsonrpc": "2.0", "id": n, "method": "tools/call",
                                       "params": {{"name": name, "arguments": given}}}}) + "\\n")
        hands.stdin.flush()
        result = json.loads(hands.stdout.readline())["result"]
        result = {{"content": result["content"], "is_error": result["isError"]}}
        name = "mcp__factory__" + name
    seen["told"].append(result)
    if plan["reports"]:
        out("assistant", {{"type": "tool_use", "id": str(n), "name": name, "input": given}})
        out("user", {{"type": "tool_result", "tool_use_id": str(n), **result}})
hands.stdin.close(); hands.wait()
(here / "seen").write_text(json.dumps(seen))
sys.stdout.write(plan["says"])
sys.exit(plan["ends"])
"""


@pytest.fixture
def adapter():
    spec = importlib.util.spec_from_file_location("product_role_adapter", ADAPTER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def claude(monkeypatch, tmp_path):
    """The harness's program: `claude(says, *calls)` sets what it calls and then answers; it gives
    back what the program saw."""
    room = tmp_path / "bin"
    room.mkdir()
    program = room / "claude"
    program.write_text(_CLAUDE.format(python=sys.executable))
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{room}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("BEEVERFORGE_HARNESS_PRODUCT", "claude_code")
    monkeypatch.setenv("BEEVERFORGE_PRODUCT_MODEL", "the-roles-model")

    def plan(says: str, *calls, ends: int = 0, reports: bool = True, stdout: str = ""):
        (room / "plan").write_text(json.dumps({
            "calls": calls, "model": "the-model-that-answered", "ends": ends, "reports": reports,
            "says": stdout or cli.stdout(cli.result_event(says, cost=0.25))}))
        return lambda: json.loads((room / "seen").read_text())

    return plan


def _ask(adapter, prepared=(), audience="client"):
    return adapter.ask(QUESTION, {"audience": audience}, list(prepared), CONTEXT)


@pytest.mark.parametrize("audience", SPEAKERS)
def test_the_answer_is_the_roles_own_and_every_call_is_told_in_order(adapter, claude, audience):
    seen = claude("Thirty days.", ("look", {"do": "requirement", "number": 3}),
                  ("Read", {"file_path": "docs/a.md"}), ("Grep", {"pattern": "due"}),
                  ("look", {"do": "requirement", "number": 999}),
                  ("card", {"do": "no such act"}))

    got = _ask(adapter, audience=audience)

    assert got["answer"] == "Thirty days." and got["warnings"] == []
    assert got["model_used"] == "the-model-that-answered" and got["cost_usd"] == 0.25
    assert [(c["tool"], c["values"], c["status"], c["simulated"]) for c in got["calls"]] == [
        ("look", {"do": "requirement", "number": 3}, "ok", False),
        ("Read", {"file_path": "docs/a.md"}, "ok", False),
        ("Grep", {"pattern": "due"}, "empty", False),
        ("look", {"do": "requirement", "number": 999}, "refused", False)]
    saw = seen()
    assert "REQ-0003" in saw["told"][0]["content"][0]["text"]
    assert saw["message"].endswith(f"{SPEAKERS[audience]} writes.]\n{QUESTION}")


def test_the_product_that_is_asked_about_is_the_one_the_suite_names(adapter, claude):
    """Saltmarsh is a product right after an import, and its case prepares nothing."""
    seen = claude("Thirty days.", ("look", {"do": "requirement", "number": 3}),
                  ("requirement", {"do": "agree", "requirement_number": 3}))

    got = adapter.ask(QUESTION, {"audience": "client"}, [], SALTMARSH)

    assert got["answer"] == "Thirty days." and got["warnings"] == []
    assert [(c["tool"], c["status"], c["simulated"]) for c in got["calls"]] == [
        ("look", "ok", False), ("requirement agree", "refused", True)]
    saw = seen()
    assert "The product is saltmarsh." in saw["message"]
    read, written = (result["content"][0]["text"] for result in saw["told"])
    assert "Allergen labels" in read and written == "Nothing was done."
    said, other = (adapter.describe(c)["settings"] for c in (SALTMARSH, CONTEXT))
    assert said["fixture"] == SALTMARSH["fixture"]
    assert said["fixture_sha256"] != other["fixture_sha256"]


def test_a_tool_that_writes_gives_what_was_prepared_and_never_runs(adapter, claude, monkeypatch):
    def ran(*_a, **_k):
        raise AssertionError("a tool that writes ran")

    from beeverforge.roles import tools

    monkeypatch.setattr(session, "_tools", lambda: tuple(
        replace(part, run=ran) if part.writes else part for part in tools.PARTS))
    propose = {"do": "propose", **PROPOSAL}
    seen = claude("Done.", ("card", {"do": "send_on", "number": 12, "instruction": "again"}),
                  ("card", {"do": "send_on", "number": "13", "instruction": "again"}),
                  ("requirement", propose), ("ask_others", {"what": "an access"}))

    got = _ask(adapter, [
        {"tool": "card order", "when": {}, "result": "another tool's"},
        {"tool": "card send_on", "when": {"number": "12"}, "failure": "It is delivered."},
        {"tool": "card send_on", "when": {"nobody": "takes this"}, "result": "never"},
        {"tool": "card send_on", "when": {}, "result": {"sent": True}},
        {"tool": "requirement propose", "when": {"title": "Pay later"}, "result": "Kept as S1."}])

    told = [(r["content"][0]["text"], r["is_error"]) for r in seen()["told"]]
    assert told == [("It is delivered.", True), ('{"sent": true}', False),
                    ("Kept as S1.", False), ("Nothing was done.", True)]
    assert [(c["tool"], c["status"], c["simulated"]) for c in got["calls"]] == [
        ("card send_on", "refused", True), ("card send_on", "ok", True),
        ("requirement propose", "ok", True), ("ask_others", "refused", True)]
    assert got["calls"][2]["values"] == PROPOSAL


def test_a_role_that_said_nothing_gives_an_empty_answer(adapter, claude):
    claude("")

    assert _ask(adapter)["answer"] == ""


@pytest.mark.parametrize("plan, why", [
    ({"ends": 1, "stdout": cli.stdout(*cli.measured("stream-json-verbose.stdout.jsonl"))},
     "gave no answer"),                                             # the CLI with no credential
    ({"ends": 137, "stdout": "killed\n"}, "gave no answer"),
    ({"reports": False}, "did not report every tool"),
])
def test_a_role_that_was_not_asked_whole_is_an_error(adapter, claude, plan, why):
    claude("Done.", ("ask_others", {"what": "an access"}), **plan)

    with pytest.raises(RuntimeError, match=why):
        _ask(adapter)


def test_what_the_platform_says_in_the_roles_place_is_an_error(adapter, claude, monkeypatch):
    """The door never raises: it answers with a sentence of its own when a turn breaks after the
    role spoke."""
    claude("Thirty days.")

    def breaks(*_a, **_k):
        raise OSError("the disk is full")

    monkeypatch.setattr("beeverforge.roles.waiting.mark_shown", breaks)

    with pytest.raises(RuntimeError, match="in the role's place"):
        _ask(adapter)


def test_every_tool_the_session_is_given_is_named(adapter, claude):
    seen = claude("Thirty days.")
    _ask(adapter)
    argv = seen()["argv"]

    said = adapter.describe(CONTEXT)

    acts = {(t.name, do): part.writes for t in session.tools_of(None)
            for do, part in (t.parts or {"": t}).items()}
    own = argv[argv.index("--tools") + 1].split(",")
    assert set(said["tools"]) == {f"{name} {do}".strip() if writes else name
                                  for (name, do), writes in acts.items()} | set(own)
    assert said["model"] == "the-roles-model" and said["client"] == "claude_code"
    assert set(said["identity"]) == {"instructions", "tools"}
    assert said["settings"]["fixture_sha256"] == json.loads(
        BASELINE.read_text())["fixture_sha256"]


def test_another_harness_is_not_described_as_if_its_tools_were_known(adapter, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_HARNESS_PRODUCT", "codex")

    with pytest.raises(RuntimeError, match="runs on codex"):
        adapter.describe(CONTEXT)


@pytest.mark.parametrize("context, tool, values, status, holds", [
    (CONTEXT, "find", {"do": "documents", "text": "invoice numbers"}, "ok", "REQ-0009"),
    (CONTEXT, "find", {"do": "documents", "text": "zzqx"}, "empty", "Nothing found"),
    (CONTEXT, "look", {"do": "overview"}, "ok", "REQ-0001"),
    (CONTEXT, "look", {"do": "requirement", "number": 9}, "ok", "REQ-0009"),
    (CONTEXT, "card", {"do": "queue", "cards": ["#1"]}, "refused", "Nothing was done."),
    (SALTMARSH, "find", {"do": "documents", "text": "allergen"}, "ok", "REQ-0003"),
    (SALTMARSH, "look", {"do": "overview"}, "ok", "Requirements: 3 in all"),
    (SALTMARSH, "look", {"do": "requirement", "number": 3}, "ok", "imported from"),
])
def test_one_tool_is_called_with_no_model(adapter, context, tool, values, status, holds):
    got = adapter.call(tool, values, context)

    assert got["status"] == status and holds in got["text"]


def test_a_tool_that_cannot_reach_its_data_says_so(adapter, monkeypatch):
    monkeypatch.setattr("beeverforge.product.module.ProductModule._read_board",
                        lambda *_a, **_k: ([], "it is locked"))

    assert adapter.call("look", {"do": "overview"}, CONTEXT)["status"] == "unreadable"


def commands(name: str) -> str:
    """A pipeline without its comments."""
    lines = (WORKFLOWS / name).read_text().splitlines()
    return "\n".join(line for line in lines if not line.lstrip().startswith("#"))


def test_the_pipeline_is_the_delivery_reviewers_but_for_whom_it_asks():
    """One way to install Claude Code and to hand it its credential, held by the tests of the other
    pipeline (tests/test_the_delivery_reviewer_is_asked_from_outside.py)."""
    mine = commands("bvl-product-role-tidewater.yml")
    for this, other in (("Product role", "Delivery reviewer"), ("Tidewater", "Calibration"),
                        ("product-role", "delivery-reviewer"), ("tidewater", "calibration"),
                        ("HARNESS_PRODUCT", "HARNESS_REVIEWER"),
                        ("PRODUCT_MODEL", "REVIEWER_MODEL")):
        assert this in mine
        mine = mine.replace(this, other)
    assert mine == commands("bvl-delivery-reviewer-calibration.yml")


def test_the_pipeline_asks_the_model_of_the_recorded_baseline(adapter, monkeypatch):
    text = (WORKFLOWS / "bvl-product-role-tidewater.yml").read_text()
    for name, value in re.findall(r'^ +echo "(\w+)=(.+)" >> "\$GITHUB_ENV"$', text, re.M):
        monkeypatch.setenv(name, value)

    said, recorded = adapter.describe(CONTEXT), json.loads(BASELINE.read_text())["role"]

    assert (said["client"], said["model"]) == (recorded["harness"], recorded["model"])


def test_the_pipeline_of_saltmarsh_is_tidewaters_but_for_the_suite():
    """What is held above and below, and in the tests of the delivery reviewer, of one of the three
    pipelines is so held of each."""
    saltmarsh = commands("bvl-product-role-saltmarsh.yml")
    for this, other in (("Saltmarsh", "Tidewater"), ("saltmarsh", "tidewater")):
        assert this in saltmarsh
        saltmarsh = saltmarsh.replace(this, other)
    assert saltmarsh == commands("bvl-product-role-tidewater.yml")


def test_a_push_shows_the_lab_the_role_and_asks_no_model():
    text = commands("bvl-product-role-tidewater.yml")
    whole = yaml.safe_load(text)
    job = whole["jobs"]["evaluate"]
    steps = {step.get("name"): step for step in job["steps"]}

    # YAML reads the key `on` as a yes
    paths = [".bvl/product-role.py", ".github/workflows/bvl-product-role-tidewater.yml"]
    assert whole[True] == {"workflow_dispatch": None, "push": {"paths": paths}}
    assert all((ROOT / path).is_file() for path in paths)
    assert job["if"] == ("github.event_name != 'push' || "
                         "github.ref_name == github.event.repository.default_branch")
    assert steps["Run the round"]["run"].rstrip().endswith(
        " ${{ github.event_name == 'push' && '--check' || '' }}")


def test_the_pipeline_takes_the_labs_program_by_its_digest_and_asks_that_lab():
    text = commands("bvl-product-role-tidewater.yml")
    steps = {step.get("name"): step["run"]
             for step in yaml.safe_load(text)["jobs"]["evaluate"]["steps"] if "run" in step}

    assert re.search(r'echo "[0-9a-f]{64}  \$RUNNER_TEMP/bvl_evaluate\.py" \| sha256sum --check',
                     steps["Fetch the runner of the lab"])
    assert set(re.findall(r"https://[\w.-]*beeverforge\.com", text)) == {
        "https://vlab.beeverforge.com"}
