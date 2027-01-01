"""A page of an admitted origin reads the gate's refusal: the 401 and the 403 carry the CORS
headers, any other origin is given none, and the preflight is still answered.

The app reads its admitted origins when it is imported, so each run imports it in a process of its
own."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADMITTED, OTHER = "https://ops.example.com", "https://elsewhere.example.com"

_ASK = """
import json, sys
from fastapi.testclient import TestClient
from beeverforge.api.app import app

client = TestClient(app)
got = {}
for origin in sys.argv[1:]:
    for name, method, path, headers in (
            ("none", "GET", "/api/projects", {}),
            ("wrong", "GET", "/api/projects", {"authorization": "Bearer nope"}),
            ("area", "GET", "/api/projects", {"authorization": "Bearer intake-token"}),
            ("preflight", "OPTIONS", "/api/projects",
             {"access-control-request-method": "GET",
              "access-control-request-headers": "authorization"})):
        said = client.request(method, path, headers={"origin": origin, **headers})
        got[f"{name} {origin}"] = [said.status_code,
                                   said.headers.get("access-control-allow-origin")]
print(json.dumps(got))
"""


def test_the_gates_refusals_carry_the_cors_headers_for_an_admitted_origin_only(tmp_path):
    env = {k: v for k, v in os.environ.items() if not k.startswith("BEEVERFORGE_")}
    env |= {"BEEVERFORGE_PANEL_ORIGINS": ADMITTED, "BEEVERFORGE_PANEL_TOKEN": "the-token",
            "BEEVERFORGE_PRODUCER_TOKENS": "intake-token:intake:Intake",
            "BEEVERFORGE_REGISTRY": str(tmp_path / "registry.yaml"),
            "BEEVERFORGE_LOG_DIR": str(tmp_path / "logs"), "HOME": str(tmp_path),
            "PYTHONPATH": str(ROOT)}

    ran = subprocess.run([sys.executable, "-c", _ASK, ADMITTED, OTHER], env=env, cwd=tmp_path,
                         capture_output=True, text=True, timeout=120)

    assert ran.returncode == 0, ran.stderr
    got = json.loads(ran.stdout.strip().splitlines()[-1])
    assert got[f"none {ADMITTED}"] == [401, ADMITTED], got
    assert got[f"wrong {ADMITTED}"] == [401, ADMITTED], got
    assert got[f"area {ADMITTED}"] == [403, ADMITTED], got
    assert got[f"preflight {ADMITTED}"] == [200, ADMITTED], got
    assert got[f"none {OTHER}"] == [401, None], got
    assert got[f"area {OTHER}"] == [403, None], got
    assert got[f"preflight {OTHER}"][1] is None, got
