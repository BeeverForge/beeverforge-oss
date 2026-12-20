import ast
import re
from pathlib import Path

from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from tests.the_tree_read_once import parsed

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "beeverforge" / "api" / "app.py"
PAGE = ROOT / "beeverforge" / "api" / "panel.html"
GUIDE = ROOT / "docs" / "reference" / "building-a-front-end.md"
SETTING = "BEEVERFORGE_DEFAULT_FRONT_END"


def test_page_routes_and_branding_live_in_the_front_end_module():
    from beeverforge import frontend
    from beeverforge.api.app import app

    assert frontend.PAGE == PAGE
    routes = [r for r in app.routes if isinstance(r, APIRoute) and "GET" in (r.methods or ())
              and not r.path.startswith(("/api", "/auth"))
              and r.path not in ("/healthz", "/readyz")]
    assert routes and all(r.endpoint.__module__ == frontend.__name__ for r in routes)


def test_the_api_module_no_longer_knows_the_page():
    tree = parsed(APP)
    defined = {n.name for n in ast.walk(tree)
               if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)}
    for gone in ("_read_panel", "_panel_vocabulary", "default_front_end_on", "_page",
                 "index", "project_page", "logs_page", "product_page"):
        assert gone not in defined, gone
    docs = {id(n.body[0].value) for n in ast.walk(tree)
            if isinstance(n, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
            and n.body and isinstance(n.body[0], ast.Expr)
            and isinstance(n.body[0].value, ast.Constant)}
    strings = {n.value for n in ast.walk(tree)
               if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs}
    assert not [s for s in strings if "panel.html" in s]


def test_an_upgrade_keeps_the_default_on_and_serves_the_branded_page(monkeypatch):
    monkeypatch.delenv(SETTING, raising=False)
    monkeypatch.setenv("BEEVERFORGE_PLATFORM_NAME", "Acme Works")
    from beeverforge import frontend
    from beeverforge.api.app import app

    assert frontend.default_front_end_on() is True
    client = TestClient(app)
    for path in ("/", "/p/acme", "/logs/acme/7", "/product/acme"):
        answer = client.get(path)
        assert answer.status_code == 200 and "<!doctype html>" in answer.text, path
        assert "Acme Works" in answer.text and "__BRAND__" not in answer.text, path
    monkeypatch.setenv(SETTING, "off")
    assert frontend.default_front_end_on() is False
    refused = client.get("/")
    assert refused.status_code == 404 and f"{SETTING}=off" in refused.json()["detail"]


def test_the_guide_builds_a_minimal_front_end_on_the_contract():
    from tests.test_the_front_end_api_is_a_contract import _reaches, _rows

    page = GUIDE.read_text(encoding="utf-8")
    for needed in ("the-front-end-api.md", "BEEVERFORGE_PANEL_ORIGINS", "Authorization: Bearer",
                   "BEEVERFORGE_DEFAULT_FRONT_END", "/api/v1/whoami", "/api/v1/projects",
                   "/api/v1/actions", "/api/act/"):
        assert needed in page, needed
    example = re.findall(r"```html\n(.*?)```", page, flags=re.S)[0]
    assert example.strip().startswith("<!doctype html>") and "fetch(" in example
    paths = {p for _m, p in _rows()}
    called = {re.sub(r"\$\{[^}]*\}", "x", f.group(2)).split("?")[0]
              for f in re.finditer(r"(['\"`])(/api/(?:(?!\1).)*?)\1", example)}
    assert called and all(any(_reaches(a, r) for r in paths) for a in called)
