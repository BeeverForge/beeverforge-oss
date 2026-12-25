"""The guide to building a front end works (#22).

Its example page is run here against the real routes, so a path or a field that changes under it
fails this file.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from beeverforge.api.app import app
from beeverforge.contracts.project import Project
from beeverforge.registry import ProjectRegistry

ROOT = Path(__file__).resolve().parents[1]
GUIDE = ROOT / "docs" / "reference" / "building-a-front-end.md"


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
