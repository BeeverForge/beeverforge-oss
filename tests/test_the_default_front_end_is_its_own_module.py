"""The default front end is a module of its own, on the API contract alone, and the guide to
building another one works (#22).

The API installs the front end and knows nothing else about the page; the front end takes from the
server only what `/api/v1/vocabulary` publishes to anybody. The guide's example page is run here
against the real routes, so a path or a field that changes under it fails this file.
"""

from __future__ import annotations

import ast
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from beeverforge import frontend
from beeverforge.api.app import app
from beeverforge.contracts.project import Project
from beeverforge.registry import ProjectRegistry

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "reference" / "building-a-front-end.md"


def _page_routes() -> list:
    return [r for r in app.routes
            if getattr(getattr(r, "endpoint", None), "__module__", "") == frontend.__name__]


def test_every_page_address_is_the_front_ends_and_goes_away_with_it(monkeypatch):
    paths = {r.path for r in _page_routes()}
    assert paths == {"/", "/p/{project}", "/p/{project}/board", "/p/{project}/card/{ref:path}",
                     "/p/{project}/pr/{ref}", "/p/{project}/preview/{ref:path}", "/logs",
                     "/logs/{project}", "/logs/{project}/{issue}", "/product/{project}"}
    monkeypatch.setenv("BEEVERFORGE_DEFAULT_FRONT_END", "off")
    client = TestClient(app)
    for path in paths:
        answer = client.get(re.sub(r"\{[^}]+\}", "x", path))
        assert answer.status_code == 404 and "BEEVERFORGE_DEFAULT_FRONT_END=off" in answer.text, path


def test_the_api_module_does_not_name_the_page():
    source = (ROOT / "beeverforge" / "api" / "app.py").read_text(encoding="utf-8")
    assert "_read_panel" not in source and "panel.html" not in source


def test_the_front_end_takes_from_the_server_only_what_the_contract_gives():
    tree = ast.parse(Path(frontend.__file__).read_text(encoding="utf-8"))
    taken = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    taken |= {a.name for node in ast.walk(tree) if isinstance(node, ast.Import) for a in node.names}
    # the three modules the published vocabulary is made of, and no other part of the server
    assert {name for name in taken if name.startswith("beeverforge")} == {
        "beeverforge.api.events", "beeverforge.product.corpus",
        "beeverforge.runtime.temporal.vocabulary"}

    published = TestClient(app).get("/api/v1/vocabulary").json()
    given = frontend._panel_vocabulary()
    assert given.pop("alarm") == sorted(published["attention"])
    assert given == {key: published[key] for key in given}


def test_the_front_end_serves_its_page_without_the_api_module_or_the_engines_client():
    code = ("import sys\n"
            "from fastapi import FastAPI\n"
            "from fastapi.testclient import TestClient\n"
            "from beeverforge import frontend\n"
            "app = FastAPI()\n"
            "frontend.install_pages(app)\n"
            "assert TestClient(app).get('/').status_code == 200\n"
            "print([m for m in ('beeverforge.api.app', 'temporalio') if m in sys.modules])\n")
    done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"


def _example() -> str:
    text = GUIDE.read_text(encoding="utf-8")
    return text.split("<!-- example:start -->\n```html\n")[1].split("```\n<!-- example:end -->")[0]


def test_every_api_path_the_guide_names_is_a_route():
    routes = {re.sub(r"\{[^}]+\}", "{}", r.path) for r in app.routes}
    named = set(re.findall(r"/api/[\w/{}.-]*[\w}]", GUIDE.read_text(encoding="utf-8"))) - {"/api/v1"}
    assert {"/api/v1/whoami", "/api/v1/projects", "/api/v1/events"} <= named
    assert {re.sub(r"\{[^}]+\}", "{}", path) for path in named} <= routes
    stream = app.openapi()["paths"]["/api/v1/events"]["get"]["parameters"]
    assert {"cursor", "product", "card"} <= {p["name"] for p in stream}


#: A browser as small as the example needs: its elements, `fetch` answered with what the real
#: routes answered, and an `EventSource` that delivers one frame.
_BROWSER = """
const given = JSON.parse(require("fs").readFileSync(0, "utf8"));
const elements = {}, asked = [];
const element = () => ({children: [], textContent: "", value: "",
  replaceChildren(...c) { this.children = c; }, prepend(c) { this.children.unshift(c); }});
globalThis.document = {getElementById: id => elements[id] ||= element(), createElement: element};
globalThis.fetch = async (url, options) => {
  asked.push([url, options.headers.Authorization]);
  const [status, body] = given.answers[new URL(url).pathname];
  return {ok: status < 300, status, json: async () => body};
};
globalThis.EventSource = class {
  constructor(url) {
    asked.push([url, null]);
    setImmediate(() => this.onmessage(
      {lastEventId: "7", data: JSON.stringify({kind: "update", project: "shop"})}));
  }
  addEventListener() {}
  close() {}
};
new Function(given.script)();
document.getElementById("core").value = "http://core.test/";
document.getElementById("token").value = "try-me";
elements.connect.onsubmit({preventDefault() {}}).then(() => setImmediate(() => console.log(
  JSON.stringify({asked, status: elements.status.textContent,
                  projects: elements.projects.children.map(c => c.textContent),
                  changes: elements.changes.children.map(c => c.textContent)}))));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is not on PATH")
def test_the_guides_example_page_works_against_the_real_routes(monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_PANEL_TOKEN", "try-me")
    ProjectRegistry().add(Project(name="shop", repo_path="/tmp/shop",
                                  tracker={"kind": "local"}, enabled=False))
    client = TestClient(app)
    answers = {}
    for path in ("/api/v1/whoami", "/api/v1/projects"):
        answer = client.get(path, headers={"Authorization": "Bearer try-me"})
        assert answer.status_code == 200, answer.text
        answers[path] = [answer.status_code, answer.json()]
    script = re.search(r"<script>\n(.*)</script>", _example(), re.S).group(1)

    done = subprocess.run(["node", "-e", _BROWSER], capture_output=True, text=True, timeout=60,
                          input=json.dumps({"script": script, "answers": answers}))

    assert done.returncode == 0, done.stderr
    seen = json.loads(done.stdout)
    assert seen["asked"] == [
        ["http://core.test/api/v1/whoami", "Bearer try-me"],
        ["http://core.test/api/v1/projects", "Bearer try-me"],
        ["http://core.test/api/v1/events?token=try-me", None]]
    assert seen["status"] == "Connected as " + answers["/api/v1/whoami"][1]["display"]
    assert seen["projects"] == ["shop (pickup off)"]
    assert seen["changes"] == ["update shop"]
