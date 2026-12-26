"""The long journey (#30, #31, part of #21), with doubles for the installer, the CLI, the
platform's reads and the models: nothing here reaches a daemon, a network or a model. The real
pieces it can have for nothing are real: the synthetic product is generated, the CLI's own parser
and the action catalogue are asked whether each call exists, and this checkout's `install.sh` runs
through the shims a commit candidate uses, over a `docker` that only answers."""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import re
import shutil
import signal
import stat
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml

from beeverforge.memory.ledger import Loop
from beeverforge.product import followup
from beeverforge.runtime import lane_places, lanes
from tests.journey import product as synthetic
from tests.journey.long import __main__ as long_journey
from tests.journey.long import (
    core,
    delivery,
    install,
    invariants,
    pipeline,
    platform,
    report,
    requester,
)
from tests.journey.long.world import Done, World

ROOT = Path(__file__).resolve().parents[1]
#: shaped like nothing, so only the run's own list of secrets can withhold it
CREDENTIAL = "not-a-shape-7f3a9c1e55aa"
GENERATED = "init-made-this-one-4c1d"
FOREIGN = "an-operators-own-container"
STAGE_COUNT = len(delivery.STAGES)
#: one preview, opened from the page of each card that is in it
LINK = "http://panel/card/"
#: the breakdown the double files unless a test says otherwise: `(ref, title, repository)`
CARDS = [("#1", "api", "harbourline"), ("#2", "button", "harbourline-web")]


@pytest.fixture(autouse=True)
def environments(monkeypatch):
    """The product's two environments without Docker: the record its pipeline writes, and the
    running services answering what it says."""
    def deploy(self, environment, commits=None, *, web_port=None):
        commits = commits or {n: self.repository(n).head("main") for n in synthetic.BUILT}
        kept = self.root / "environments" / f"{environment}.json"
        kept.parent.mkdir(exist_ok=True)
        kept.write_text(json.dumps({"commits": commits,
                                    "urls": {"web": f"http://127.0.0.1:{web_port}"}}))

    monkeypatch.setattr(synthetic.Product, "deploy", deploy)
    monkeypatch.setattr(synthetic.Product, "take_down",
                        lambda self, e, **kw: (self.root / "environments" / f"{e}.json").unlink(
                            missing_ok=True))
    monkeypatch.setattr(synthetic.Product, "running",
                        lambda self, e: (self.record(e) or {}).get("commits", {}))


def _moves(checkout: Path, what: str) -> str:
    synthetic.git(checkout, "commit", "-q", "--allow-empty", "-m", what)
    return synthetic.git(checkout, "rev-parse", "HEAD")


class FakeWorld(World):
    """One installation that behaves, until a test says otherwise."""

    #: the role's own news of the cards: the work and its order, and no card's number
    WRITTEN = "The work is written. The file comes first, and then the button."

    def __init__(self, **wrong) -> None:
        self.wrong = wrong
        self.clock = 0.0
        self.calls: list[list[str]] = []
        self.stdins: list[str | None] = []
        self.envs: list[dict] = []
        self.requests: list[tuple[str, str, str, dict | None]] = []
        self.removed: list[str] = []
        #: what the role proposed and they have not agreed to yet
        self.kept: list[str] = []
        self.accepted = False
        #: when the deployment's one place was last given: it is counted for some minutes
        self.place_given = 0.0
        #: whether the intake takes cards from the queue
        self.pickup = True
        self.rounds: set[str] = set()
        self.refreshed: set[str] = set()
        self.turns: list[dict] = []
        self.root: Path | None = None
        self.env_file: Path | None = None
        #: card → `{state, head, status}` of its job and pull request
        self.jobs: dict[str, dict] = {}
        #: repository → the commit the preview was built from
        self.built: dict[str, str] = {}
        self.released: set[str] = set()
        self.opened = 0
        self.previews = 0
        self.preview_refused = ""
        self.previewed: list[str] = []
        self.timeout = 0.0

    # ── the change ──
    @property
    def cards(self):
        return self.wrong.get("cards", CARDS)

    def repo_of(self, issue):
        return next(repo for ref, _, repo in self.cards if ref == f"#{issue}")

    def pr(self, issue):
        return f"http://panel/p/harbourline/pr/{issue}"

    def checkout(self, issue):
        return self.root / "repos" / "product" / "work" / self.repo_of(issue)

    def agent(self, text):
        self.turns.append({"role": "agent", "text": text})

    def build(self):
        """As the platform builds a requirement's preview: each built repository at its open
        change's head or else at its base, and none of two open changes to one repository."""
        waiting = [i for i, j in self.jobs.items() if j["status"] == "open"]
        repos = [self.repo_of(i) for i in waiting]
        self.previews += 1
        self.preview_refused = ""
        if len(repos) != len(set(repos)):
            self.preview_refused = ("2 pull requests of this unit are open in one repository — a "
                                    "preview of several changes to one repository is not "
                                    "assembled; merge or close all but one.")
            return
        if self.previews == self.wrong.get("preview_fails_at_build"):
            self.preview_refused = "the build failed."
            return
        self.built = {name: synthetic.git(self.root / "repos" / "product" / "work" / name,
                                          "rev-parse", "HEAD") for name in synthetic.BUILT}
        self.built |= {self.repo_of(i): self.jobs[i]["head"] for i in waiting}
        self.previewed = [self.pr(i) for i in waiting]
        if not self.wrong.get("preview_untold"):
            self.agent(f"Your change is ready to try: {LINK}{waiting[-1]}")

    def browse(self, url, *, timeout):
        self.opened += 1
        if self.wrong.get("moved_after_the_last_preview") and self.opened == 3:
            self.jobs["1"]["head"] = "f" * 40
        return self.wrong.get("page", (200, "<h1>Harbourline bookings</h1>"))

    # ── the clock ──
    def now(self):
        self.clock += 1
        return self.clock

    def sleep(self, seconds):
        self.clock += seconds
        if self.pickup and self.accepted:       # the intake's round: one card, none that waits
            waits = self.wrong.get("waits", {"#2": "#1"})
            merged = {f"#{i}" for i, j in self.jobs.items() if j["status"] == "merged"}
            free = [ref for ref, _, _ in self.cards if ref.lstrip("#") not in self.jobs
                    and waits.get(ref) in (None, *merged)]
            if free:
                self.begin(free[0].lstrip("#"))

    def free_port(self):
        return 40000 + len(self.calls)

    # ── commands ──
    def run(self, argv, *, env, timeout, cwd=None, stdin=None):
        self.calls.append(argv)
        self.envs.append(env)
        self.stdins.append(stdin)
        self.cwd = cwd
        self.timeout = timeout
        assert timeout > 0
        line = " ".join(argv)
        if hook := self.wrong.get("on_command"):
            answered = hook(self, line)
            if answered is not None:
                return answered
        if argv[0] == "curl":
            Path(argv[-1]).write_text("# the release's installer\n")
            return Done(0)
        if argv[0] == "sh":
            folder = Path(argv[argv.index("--dir") + 1])
            self.root, self.env_file = folder.parent, folder / ".env.compose"
            self.env_file.write_text("CLAUDE_CODE_OAUTH_TOKEN=\nPANEL_PORT=8787\n"
                                     f"BEEVERFORGE_PREVIEW_SECRET={GENERATED}\n")
            (folder / "docker-compose.yml").write_text("name: beeverforge\n")
            return Done(0, "installed")
        if argv[:2] == ["docker", "compose"]:
            if "logs" in argv:
                return Done(0, f"worker | token {CREDENTIAL} {GENERATED}\n"
                            + self.wrong.get("logged", ""))
            if "exec" not in argv:
                return Done(0)
            if "python" in argv:
                return self.python(argv[-1], json.loads(stdin))
            return self.cli(argv[argv.index("beeverforge") + 1:])
        return self.docker(argv[1:])

    def docker(self, args):
        if args[0] == "context":
            return Done(0, self.wrong.get("endpoint", "unix:///run/user/7/docker.sock") + "\n")
        if args[0] == "run" and "stat" in args:
            return Done(0, "998\n")
        if args[0] == "run":
            image = next(i for i, a in enumerate(args) if "/beeverforge-cli:" in a)
            return self.cli(args[image + 1:], installed=f"{self.env_file.parent}:/out" in args)
        if args[:2] == ["ps", "-q"]:
            return Done(0, "")
        if args[:2] == ["ps", "-aq"]:
            return Done(0, "stack box theirs\n")
        if args[0] == "inspect":
            project = self.envs[-1]["COMPOSE_PROJECT_NAME"]
            return Done(0, json.dumps([
                {"Id": "stack", "Config": {"Labels": {"com.docker.compose.project": project}}},
                {"Id": "box", "Config": {"Labels": {}},
                 "Mounts": [{"Source": f"{self.root}/work/job-1"}]},
                {"Id": FOREIGN, "Mounts": [{"Source": "/home/somebody/work"}],
                 "Config": {"Labels": {"com.docker.compose.project": "beeverforge"}}}]))
        if args[0] == "rm":
            self.removed += args[3:]
        return Done(0)

    def python(self, script, asked):
        if "pr_head_sha" in script:
            return Done(0, json.dumps({self.pr(i): {
                "head": j["head"], "status": j["status"],
                "repo": self.wrong.get("change_in") or self.repo_of(i)}
                for i, j in self.jobs.items()}))
        if "RULES" in script:
            broken = self.wrong.get("broken", [])
            return Done(0, json.dumps({"I1": {"looked": 2, "broken": broken}}))
        if "/proc" in script:
            return Done(0, json.dumps({"zombies": self.wrong.get("zombies", [])}))
        if "BEEVERFORGE_" in script:
            return Done(0, '{"codes": ["BEEVERFORGE_KNOWN"]}')
        if "trigger()" in script:
            if asked["project"] not in self.rounds:
                return Done(1, "", "workflow not found for ID")
            self.refreshed.add(asked["project"])
            return Done(0, '{"started": true}')
        if "merge_pr" in script:
            return Done(0, '{"merged": true}')
        prompt = asked["prompt"]
        if "Return ONLY one JSON object" not in prompt:
            answer = "Please let customers export their bookings."
        elif self.wrong.get("judge_says") is not None:
            answer = self.wrong["judge_says"]
        elif self.wrong.get("delivery_unread") and "is done and in the product" in prompt:
            answer = "I would rather not say."
        else:
            count = len(re.findall(r"^\d+\. ", prompt.split("## Statements")[1], re.M))
            holds = not (self.wrong.get("judge_refuses")
                         or ("is done and in the product" in prompt
                             and self.delivery not in prompt)
                         or ("It says why." in prompt and self.wrong.get("refusal_unexplained")))
            answer = json.dumps({"verdicts": [{"holds": holds, "why": "it does" if holds else
                                               "it is in another language"}] * count})
        return Done(0, "a line of the worker's own\n" + json.dumps(
            {"text": answer, "cost_usd": self.wrong.get("cost", 0.01)}))

    def cli(self, args, *, installed=False):
        """`installed`: run where the installation's folder is mounted, as the worker is not."""
        said = " ".join(args)
        if said.startswith("project set-rounds") and args[-1] == "on":
            self.rounds |= {args[2]} if self.wrong.get("rounds", True) else set()
        if said.startswith("preflight"):
            written = installed and self.env_file.exists()
            return Done(0 if written else 1, json.dumps({"ok": written, "findings": [
                {"check": "docker_daemon", "ok": True, "answered": True, "remedy": ""},
                {"check": "env_file", "ok": written, "answered": True,
                 "remedy": "" if written else "run `beeverforge init`"}]}))
        if said.startswith("doctor"):
            return Done(0, "a banner\n" + json.dumps(
                {"ok": True, "checks": [{"id": "box", "result": "ok", "remedy": ""}]}))
        if said.startswith("certify verify"):
            marks = "".join(f"{'✗' if n == self.wrong.get('unverified') else '✓'} {n}  said\n"
                            for n in ("contents", "schema", "checksums"))
            return Done(1, marks + "✗ T-01  not met\n")
        if args[0] != "act":
            return Done(0, "ok")
        return Done(0, json.dumps({"ok": True, "data": self.act(
            args[1], dict(a.split("=", 1) for a in args[4::2]))}))

    def act(self, action, params):
        if action == "enable":
            self.pickup = params["enabled"] == "true"
        if action == "onboard_status":
            return {"onboarding": {
                "repos": [{"repo": name, "state": "done",
                           "pr": f"http://panel/p/{name}/pr/1"} for name in synthetic.REPOSITORIES],
                "context": {"repo": synthetic.CONTEXT, "state": "done",
                            "pr": "http://panel/p/harbourline/pr/2"},
                "spend": {"passes": 4, "priced": 4, "cost_usd": 1.5}}}
        if action == "product_requirements":
            return {"requirements": [{"number": 1, "title": "Export bookings"}]
                    if self.accepted else []}
        if action == "product_requirement":
            cards = self.cards
            if self.wrong.get("second_set") and self.turns_after_accept():
                cards = [*cards, ("#3", "api again", "harbourline")]
            return {"status": "accepted", "asked_by": "ana", "why": "exports",
                    "criteria": [{"text": "a file is downloaded", "met": None}],
                    "cards": [{"ref": r, "title": t} for r, t, _ in cards]
                    if self.accepted else []}
        if action == "product_board":
            waits = self.wrong.get("waits", {"#2": "#1"}).get(params["card"])
            repo = next((r for ref, _, r in self.cards if ref == params["card"]), "harbourline")
            keys = [f"depends_on: ['{waits}']"] if waits else []
            keys += [f'belongs_to: "{repo}"'] if repo != "harbourline" else []
            fence = "".join(["---\n", *(f"{k}\n" for k in keys), "---\n"]) if keys else ""
            return {"card": {"body": fence + "The work."}}
        return {}

    def begin(self, issue):
        self.place_given = self.clock
        head = _moves(self.checkout(issue), f"card {issue}")
        synthetic.git(self.checkout(issue), "reset", "-q", "--hard", "HEAD~1")
        self.jobs[issue] = {"state": self.wrong.get("stops", "awaiting_your_merge"),
                            "head": head, "status": "open"}
        # the platform offers a first preview by itself; a later one is asked for
        if not self.previews and len(self.jobs) == len({r for _, _, r in self.cards}):
            self.build()

    def merge(self, issue):
        self.jobs[issue].update(status="merged", state="awaiting_prod_approval")
        _moves(self.checkout(issue), "merge")

    def named(self, issues):
        return " and ".join(f"#{i}" for i in sorted(issues))

    @property
    def delivery(self):
        """In the role's own words, or the platform's when the role could not be asked."""
        if language := self.wrong.get("delivered_in"):
            return followup.delivered_text(Loop(kind=followup.DELIVERY, subject="1"),
                                           language=language)
        return "Your bookings can be saved as a file now. Does it work for you?"

    def turns_after_accept(self):
        return self.accepted and sum(t["role"] == "person" for t in self.turns) > 2

    # ── HTTP ──
    def http(self, method, url, *, token="", body=None, timeout):
        path = "/" + url.split("/", 3)[3]
        self.requests.append((method, path, token, body))
        if path == "/healthz":
            return 200, "ok"
        if path == "/api/temporal/jobs":
            return 200, {"connected": True, "jobs": [
                {"project": "harbourline", "issue": i, "state": j["state"],
                 "action": {"pr_url": self.pr(i), "note": j.get("note", "")}}
                for i, j in self.jobs.items()]}
        if path.endswith("/events"):
            return 200, [{"kind": "note", "message": "box image: `box`"},
                         {"kind": "validation", "message": self.wrong.get("tests", "test: PASS")},
                         *self.jobs[path.split("/")[-2]].get("passes", [])]
        if path.startswith("/api/preview/") and path.endswith("/rebuild"):
            self.build()
            return 200, {"ok": True, "message": "", "data": {}}
        if path.startswith("/api/preview/"):
            if why := self.wrong.get("preview_fails") or self.preview_refused:
                return 200, {"state": "failed", "why": why}
            return 200, {"state": "live", "live": True, "unit": "req0001",
                         "link": LINK + path.rsplit("/", 1)[1],
                         "commits": dict(self.built), "pr_urls": list(self.previewed),
                         "services": [{"name": "web", "url": "http://web.preview.localhost/"}]}
        if path.endswith("/system"):
            return 200, {"state": "published", "sources": [
                {"repo": n} for n in synthetic.REPOSITORIES]} if self.refreshed else {
                    "state": "not-published"}
        if path.startswith("/api/metrics"):
            return 200, {"runs": [{"cost_usd": 0.2, "cost_reported": True}]}
        action, params = path.rsplit("/", 1)[1], body["params"]
        data, message = {}, ""
        if action == "product_thread":
            room = ([{"role": "agent", "text": self.WRITTEN}]
                    if self.accepted and self.wrong.get("told_in_room") else [])
            data = {"turns": room if "thread" in params else
                    [*self.turns, *({"role": "agent", "text": t}
                                    for t in self.wrong.get("also_said", []))]}
        elif action == "product_say":
            agrees = params["message"] in {s.decision for s in requester.SCENARIOS.values()}
            news = (agrees and self.kept) or (self.wrong.get("dictated") and not self.accepted)
            if news:
                self.kept, self.accepted = [], True
                message = "Requirement 1 is written, and its work is being prepared."
            elif self.accepted:
                message = "It is written already."
            else:
                self.kept.append(f"at {len(self.turns)}")
                message = "I drafted it. Shall I write it?"
            self.turns += [{"role": "person", "text": params["message"]},
                           {"role": "agent", "text": message}]
            if news and not self.wrong.get("told_in_room"):
                self.agent(self.WRITTEN)
        elif action == "product_pending":
            data = {"pending": [{"kind": "requirement", "since": s} for s in self.kept]}
        elif action == "start":
            issue = params["issue"].lstrip("#")
            if self.jobs and self.clock < self.place_given + lane_places.GIVEN_FOR:
                return 409, {"ok": False, "message": lanes.said_the_floor_is_full(
                    issue, 1, 1, language=self.wrong.get("floor_in", "en"))}
            if issue in self.jobs:
                return 409, {"ok": False, "message": f"a job for #{issue} is already running."}
            self.begin(issue)
        elif action == "product_board":
            if "card" not in params:
                return 200, {"ok": True, "data": {"cards": self.wrong.get("board", [])}}
            job = self.jobs[params["card"]]
            done = job["state"] == "done"
            data = {"card": {
                "finished": done, "open": not done,
                "adjust": self.wrong.get("adjust", {"offered": True}),
                "accept": self.wrong.get("accept", {"offered": True, "head": job["head"]})}}
        elif action == "product_adjust":
            job = self.jobs[params["number"]]
            if answer := self.wrong.get("pass_changes_nothing"):
                job["passes"] = [{"kind": "note", "message": answer},
                                 {"kind": "pr", "message": "nothing was pushed"}]
            else:
                job["head"] = hashlib.sha1(
                    (job["head"] + params["instruction"]).encode()).hexdigest()
            message = "On it."
        elif action == "product_accept_change":
            held = self.wrong.get("held_for_the_team", {}).get(params["number"])
            data = {"head": params["head"], "merging": held is None}
            if held is None:
                self.merge(params["number"])
            else:
                self.jobs[params["number"]]["note"] = held
            if all(j["status"] == "merged" for j in self.jobs.values()):
                # names the cards before they are delivered, so it is not the news of the delivery
                self.agent(f"{self.named(self.jobs)} were accepted and are on their way to "
                           f"staging.")
        elif action == "merge":
            assert params["head"] == self.jobs[params["issue"]]["head"]
            self.merge(params["issue"])
        elif action == "product_release":
            issue = params["issue"]
            self.jobs[issue]["state"] = "done"
            self.released.add(issue)
            synthetic.git(self.checkout(issue), "tag", f"v0.{issue}")
            if len(self.released) == len(self.cards) and self.wrong.get("reminded"):
                self.agent(followup.release_question(requirement="1", language="en"))
            if len(self.released) == len(self.cards) and not self.wrong.get("delivery_untold"):
                self.agent(self.delivery)
        return 200, {"ok": True, "message": message, "data": data}


def _really(world, line):
    """The commands that make a commit's candidate, run for real; its images' build is not."""
    argv = world.calls[-1]
    if argv[0] in ("git", "tar") or "collect-release-assets.sh" in line:
        done = subprocess.run(argv, cwd=world.cwd, env=world.envs[-1], capture_output=True, text=True)
        return Done(done.returncode, done.stdout, done.stderr)
    return None


def _play(tmp_path, world, *, candidate="v9.9.9", **environ):
    environ = {"HOME": str(tmp_path / "home"), "PATH": os.environ["PATH"],
               "LONG_JOURNEY_RUNS": str(tmp_path / "runs"),
               "JOURNEY_CLAUDE_CODE_OAUTH_TOKEN": CREDENTIAL,
               "ANTHROPIC_API_KEY": "the-shells-own-key", "BEEVERFORGE_REGISTRY": "/theirs",
               **environ}
    code = long_journey.journey(candidate, environ=environ, world=world)
    [folder] = (tmp_path / "runs").iterdir()
    result = json.loads((folder / "report" / "result.json").read_text())
    return code, folder, result


def _verdicts(result):
    return [s["verdict"] for s in result["stages"]]


def _taken_down(world, folder):
    assert any("down" in c and "-v" in c for c in world.calls), "the stack was not taken down"
    assert not (folder / "install" / ".env.compose").exists(), "the credential file was left"


@pytest.mark.parametrize("endpoint, reach", [
    ("unix:///run/user/7/docker.sock",
     ["-v", "/run/user/7/docker.sock:/var/run/docker.sock", "--group-add", "998"]),
    ("tcp://10.0.0.2:2375", ["-e", "DOCKER_HOST=tcp://10.0.0.2:2375"])])
def test_preflight_is_asked_where_the_installation_is_and_not_in_the_worker(
        tmp_path, endpoint, reach):
    """Asked in the worker, which mounts neither the folder nor `.env.compose`, it says that the
    file was never written, and the first live run ended there (2026-12-25)."""
    world = FakeWorld(endpoint=endpoint)
    code, folder, _ = _play(tmp_path, world)
    assert code == 0
    [asked] = [c for c in world.calls if "preflight" in c]
    assert asked[:3] == ["docker", "run", "--rm"] and "exec" not in asked
    assert asked[-3:] == [f"{install.REGISTRY}/beeverforge-cli:v9.9.9", "preflight", "--json"]
    assert f"{folder.resolve()}/install:/out" in asked
    assert f"{folder.resolve()}/work:{folder.resolve()}/work" in asked
    assert " ".join(reach) in " ".join(asked)


def test_a_preflight_that_is_not_green_names_the_finding(tmp_path):
    def unwritten(world, line):
        if line.endswith("preflight --json"):
            world.env_file.unlink()

    code, _, result = _play(tmp_path, FakeWorld(on_command=unwritten))
    assert code == 1
    why = result["stages"][0]["why"]
    assert "preflight is green" in why and "env_file" in why and "docker_daemon" not in why


# ── a run ──────────────────────────────────────────────────────────────────────────────────────

def test_a_run_passes_its_ten_stages_takes_down_what_it_started_and_reports(tmp_path):
    world = FakeWorld()
    code, folder, result = _play(tmp_path, world)

    page = (folder / "report" / "index.html").read_text()
    assert code == 0, page
    assert _verdicts(result) == ["passed"] * STAGE_COUNT
    _taken_down(world, folder)
    assert world.removed == ["stack", "box"], "it removed what is not the run's, or missed a box"
    assert "not a browser" in page
    for said in ("requester", "I drafted it", FakeWorld.WRITTEN):
        assert said in page
    assert "over" in result["cost"]["judge"] and result["cost"]["platform"].startswith("$0.8000")
    assert result["cost"]["onboarding"].startswith("$1.5000")


@pytest.mark.parametrize("named, said", [
    ({"JOURNEY_MODEL": "claude-opus-5-5"}, "claude-opus-5-5"), ({}, report.THE_DEFAULT)])
def test_the_model_named_is_every_projects_and_is_on_the_report(tmp_path, named, said):
    world = FakeWorld()
    code, folder, result = _play(tmp_path, world, **named)
    assert code == 0, result
    assert result["model"] == said
    asked = [c[c.index("set-model") + 1:] for c in world.calls if "set-model" in c]
    assert asked == ([[name, said] for name in (*synthetic.REPOSITORIES, synthetic.CONTEXT)]
                     if named else [])
    for args in asked:
        _parses(["project", "set-model", *args])


def test_neither_the_report_nor_a_log_beside_it_carries_a_credential(tmp_path):
    world = FakeWorld()
    _, folder, _ = _play(tmp_path, world)

    tokens = {t for _, _, t, _ in world.requests if t}
    assert len(tokens) == 2, "the requester and the operator present their own credentials"
    written = [p for p in (folder / "report").rglob("*") if p.is_file()]
    assert any("[withheld]" in p.read_text() for p in written), "the logs held the credential"
    for path in written:
        text = path.read_text()
        for secret in (CREDENTIAL, GENERATED, *tokens):
            assert secret not in text, f"{path.name} carries a credential"


def test_a_credential_by_its_shape_is_withheld_though_the_run_never_held_it():
    said = report.redact("Authorization: Bearer ghp_abcdefghij0123456789 and sk-ant-" + "a" * 30
                         + " and https://user:pw@host/x", set())
    assert "ghp_" not in said and "sk-ant-" not in said and "user:pw" not in said


def test_nothing_of_the_operators_shell_reaches_the_installation(tmp_path):
    world = FakeWorld()
    _, folder, _ = _play(tmp_path, world)
    for env in world.envs:
        assert "ANTHROPIC_API_KEY" not in env and "BEEVERFORGE_REGISTRY" not in env
        assert "JOURNEY_CLAUDE_CODE_OAUTH_TOKEN" not in env
        assert env["HOME"] == str(folder / "home")
        assert env["COMPOSE_PROJECT_NAME"].startswith("bfj-")
    assert not any(CREDENTIAL in " ".join(c) for c in world.calls), "a credential on a command line"


@pytest.mark.parametrize("environ", [
    {"JOURNEY_CLAUDE_CODE_OAUTH_TOKEN": ""},
    {"JOURNEY_ANTHROPIC_API_KEY": "both-set"},
    {"JOURNEY_LANGUAGE": "xx"}])
def test_a_run_that_cannot_start_touches_nothing(tmp_path, environ):
    world = FakeWorld()
    with pytest.raises(install.Refused):
        _play(tmp_path, world, **environ)
    assert world.calls == [] and not (tmp_path / "runs").exists()


def test_a_runs_folder_that_cannot_be_made_is_said_in_a_sentence(tmp_path):
    (tmp_path / "a-file").write_text("")
    world = FakeWorld()
    with pytest.raises(install.Refused, match="LONG_JOURNEY_RUNS"):
        _play(tmp_path, world, LONG_JOURNEY_RUNS=str(tmp_path / "a-file"))
    assert world.calls == []


def test_the_judge_of_what_was_said_of_the_cards_is_given_the_requirement(tmp_path):
    """The rubric asks whether a part left out was said, which the cards alone cannot tell."""
    world = FakeWorld()
    _play(tmp_path, world)
    [prompt] = [json.loads(s)["prompt"] for s in world.stdins
                if s and "cards on the board: " in s]
    assert "## the requirement\nexports\na file is downloaded" in prompt


def test_a_failed_stage_ends_the_run_and_nothing_is_tried_twice(tmp_path):
    def broken(world, line):
        return Done(1, "setup: failed") if "box prove harbourline-web" in line else None

    world = FakeWorld(on_command=broken)
    code, folder, result = _play(tmp_path, world)

    assert code == 1
    assert _verdicts(result) == ["failed", *["not run"] * (STAGE_COUNT - 1)]
    assert "box prove harbourline-web" in result["stages"][0]["why"]
    proofs = [" ".join(c) for c in world.calls if "prove" in c and "box" in c]
    assert len(proofs) == len(set(proofs)) == 4
    _taken_down(world, folder)


def test_a_run_past_its_budget_fails_with_its_evidence(tmp_path):
    def slow(world, line):
        if "onboard harbourline" in line:
            world.clock += core.BUDGET_SECONDS
        return None

    world = FakeWorld(on_command=slow)
    code, folder, result = _play(tmp_path, world)

    assert code == 1
    assert _verdicts(result) == ["passed", "failed", *["not run"] * (STAGE_COUNT - 2)]
    assert "budget of 6 hours" in result["stages"][1]["why"]
    _taken_down(world, folder)


@pytest.mark.parametrize("signum", [signal.SIGINT, signal.SIGTERM])
def test_an_interrupt_still_takes_down_and_reports_and_a_second_one_is_ignored(tmp_path, signum):
    def stop(world, line):
        if "preview prove" in line or line.endswith("down -v --remove-orphans"):
            os.kill(os.getpid(), signum)
        return None

    before = signal.getsignal(signum)
    world = FakeWorld(on_command=stop)
    code, folder, result = _play(tmp_path, world)

    assert code == 1 and result["interrupted"] and not result["left_behind"]
    assert result["stages"][0]["why"] == "interrupted"
    assert world.removed == ["stack", "box"]
    _taken_down(world, folder)
    assert signal.getsignal(signum) is before


def test_an_installer_that_fails_is_still_cleaned_up_after(tmp_path):
    world = FakeWorld(on_command=lambda w, line: Done(1, "", "no release")
                      if line.startswith("curl") else None)
    code, _, result = _play(tmp_path, world)
    assert code == 1 and "no release" in result["stages"][0]["why"]
    assert not result["left_behind"]


def test_a_teardown_that_fails_fails_the_run_and_the_other_steps_still_run(tmp_path):
    world = FakeWorld(on_command=lambda w, line: Done(1, "", "busy")
                      if line.endswith("down -v --remove-orphans") else None)
    code, folder, result = _play(tmp_path, world)
    assert code == 1 and "busy" in result["left_behind"][0]
    assert world.removed and not (folder / "install" / ".env.compose").exists()


@pytest.mark.skipif(not (shutil.which("sha256sum") and shutil.which("docker")),
                    reason="needs sha256sum and the docker CLI on PATH")
@pytest.mark.parametrize("fails", ["image rm", "network rm"])
def test_an_image_or_a_previews_network_that_stays_is_said_and_fails_the_run(tmp_path, fails):
    def answers(world, line):
        if line.startswith("docker inspect"):
            return Done(0, json.dumps([{"Id": "preview", "Config": {"Labels": {
                "com.docker.compose.project": "preview-1",
                "com.docker.compose.project.working_dir": f"{world.root}/work/p"}}}]))
        if line.startswith(f"docker {fails}"):
            return Done(1, "", "in use")
        # each is there: an image of the build, and the preview's edge network alone
        if line.startswith("docker image ls") or line.endswith("name=^preview-1-edge$"):
            return Done(0, "abc\n")
        return _really(world, line)

    code, _, result = _play(tmp_path, FakeWorld(on_command=answers), candidate="HEAD")

    assert set(_verdicts(result)) == {"passed"}
    assert code == 1 and "in use" in " ".join(result["left_behind"])


@pytest.mark.skipif(not (shutil.which("sha256sum") and shutil.which("docker")),
                    reason="needs sha256sum and the docker CLI on PATH")
def test_a_commit_is_built_installed_by_its_own_installer_and_its_images_removed(tmp_path):
    def answers(world, line):
        return Done(0, "abc\n") if line.startswith("docker image ls") else _really(world, line)

    world = FakeWorld(on_command=answers)
    code, folder, result = _play(tmp_path, world, candidate="HEAD")

    assert code == 0, result
    sha = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT, capture_output=True, text=True,
                         check=True).stdout.strip()
    [(build, version)] = [(n, env["BEEVERFORGE_VERSION"]) for n, (c, env) in enumerate(
        zip(world.calls, world.envs, strict=True)) if c[-2:] == ["build", "build"]]
    assert version.startswith(f"journey-{sha[:12]}-")
    [(ran, installer)] = [(n, c) for n, c in enumerate(world.calls) if "--dir" in c]
    assert build < ran and installer[installer.index("--version") + 1] == version
    committed = subprocess.run(["git", "show", f"{sha}:install.sh"], cwd=ROOT, check=True,
                               capture_output=True).stdout
    assert Path(installer[1]) == folder / "source" / "install.sh"
    assert Path(installer[1]).read_bytes() == committed
    assert world.envs[ran]["PATH"].startswith(f"{folder / 'shims'}{os.pathsep}")
    assert (folder / "assets" / "docker-compose.yml").is_file()
    [removed] = [c for c in world.calls if c[:3] == ["docker", "image", "rm"]]
    assert removed[3:] and all(image.endswith(f":{version}") for image in removed[3:])


# ── what is judged, and what is asserted ──────────────────────────────────────────────────────

@pytest.mark.parametrize("wrong", [
    {"judge_refuses": True},
    {"judge_says": "I would rather not say."},
    {"judge_says": ""}])
def test_a_judge_that_says_no_or_nothing_readable_fails_the_stage(tmp_path, wrong):
    world = FakeWorld(**wrong)
    code, folder, result = _play(tmp_path, world)
    assert code == 1
    assert _verdicts(result)[:4] == ["passed", "passed", "failed", "not run"]
    asked = [e for c, e in zip(world.calls, world.stdins, strict=True) if c[-1] == platform.ASK]
    assert len(asked) == len(set(asked)), "a model was asked the same thing again"
    if wrong.get("judge_refuses"):
        assert "another language" in (folder / "report" / "index.html").read_text()


def test_the_verdict_the_reasoning_and_the_rubrics_version_are_on_the_page(tmp_path):
    _, folder, _ = _play(tmp_path, FakeWorld())
    page = (folder / "report" / "index.html").read_text()
    version, sections = platform.rubric()
    assert version and set(sections) == {"conversation", "requirement", "filed", "told",
                                         "delivered", "refusal"}
    assert "&quot;rubric&quot;: &quot;" + version in page and "it does" in page


@pytest.mark.parametrize("wrong, check", [
    ({"second_set": True}, "no other door filed a second set"),
    ({"waits": {"#1": "#2"}}, "each front was filed after the ones it builds on"),
    ({"cards": [CARDS[0], ("#2", "API ", "harbourline-web")]}, "each front was filed once")])
def test_what_the_breakdown_did_wrong_fails_stage_four(tmp_path, wrong, check):
    code, _, result = _play(tmp_path, FakeWorld(**wrong))
    assert code == 1
    assert _verdicts(result)[:3] == ["passed"] * 3
    assert check in result["stages"][3]["why"]


def test_the_cards_told_in_the_products_room_are_heard(tmp_path):
    code, _, result = _play(tmp_path, FakeWorld(told_in_room=True))
    assert code == 0, result


def test_the_admin_starts_every_card_and_the_queue_none(tmp_path):
    """Left on, it begins the third card while the first waits for a person: two open changes to
    one repository, of which the platform assembles no preview."""
    world = FakeWorld(cards=[*CARDS, ("#3", "totals", "harbourline")])
    code, _, result = _play(tmp_path, world)
    assert code == 0, result
    assert list(dict.fromkeys(b["params"]["issue"] for _, path, _, b in world.requests
                              if path.endswith("/act/start"))) == ["1", "2", "3"]
    assert world.pickup, "the project was left with its pickup off"


def test_a_place_that_is_still_counted_is_waited_for_and_is_no_refusal(tmp_path):
    world = FakeWorld(floor_in="pt-BR")
    code, _, result = _play(tmp_path, world)
    assert code == 0, result
    asked = [b["params"]["issue"] for _, path, _, b in world.requests
             if path.endswith("/act/start")]
    assert asked[0] == "1" and asked.count("2") > 1 and set(asked) == {"1", "2"}
    assert not any("vaga" in str(said) for said in world.stdins), "a passing state was judged"


def _adjusted(world):
    return [(b["params"]["number"], b["params"]["instruction"]) for _, path, _, b in world.requests
            if path.endswith("/act/product_adjust")]


def test_each_adjustment_is_asked_on_the_card_whose_repository_can_make_it(tmp_path):
    asked = requester.SCENARIOS["en"].adjustments
    together = FakeWorld()
    assert _play(tmp_path / "a", together)[0] == 0
    assert _adjusted(together) == [("1", asked["harbourline"][0]),
                                   ("2", asked["harbourline-web"][0])]
    # the first card alone in its wave: the page's card builds on a later one of the service
    alone = FakeWorld(cards=TWO_IN_ONE, waits={"#3": "#2"})
    assert _play(tmp_path / "b", alone)[0] == 0
    assert _adjusted(alone) == [("1", asked["harbourline"][0]), ("1", asked["harbourline"][1])]


@pytest.mark.parametrize("view, leaks", [
    ({"body": "KeyError/ValueError become 400.",
      "adjust": {"offered": True, "criteria": ["a ValueError answers 400"]}}, False),
    ({"body": "The work.", "adjust": {"offered": False, "note": "ValueError: no such card"}}, True),
])
def test_an_exception_of_the_projects_own_code_in_a_cards_brief_is_no_failure_shown(view, leaks):
    class Door:
        turns = room = staticmethod(lambda: [])
        act = staticmethod(lambda action, **params: ("", {"card": view}))

    run = core.Run(FakeWorld(), "c" * 40)
    run.state.update(door=Door(), installed=True)
    assert delivery.card_view(run, "1") == view      # the stages read the whole of it
    assert bool(invariants.no_machinery_in_what_a_person_reads(run)) is leaks


def test_every_language_has_two_adjustments_for_each_repository_of_the_preview():
    for scenario in requester.SCENARIOS.values():
        assert set(scenario.adjustments) == set(synthetic.BUILT)
        assert all(len(set(two)) == 2 for two in scenario.adjustments.values())


def test_the_goal_is_one_the_page_cannot_reach_alone(tmp_path):
    """The service drops what it does not know, so a number of the shipper's own is lost today:
    a page that sends it is not enough, and the breakdown has a card in both repositories."""
    product = synthetic.generate(tmp_path / "product")
    said = subprocess.run(
        [sys.executable, "-c",
         "import json\nfrom harbourline.server import post\n"
         "from harbourline.store import MemoryStore\nstore = MemoryStore()\n"
         "_, quote = post(store, '/quotes', {'shipper': 'ines', 'kilograms': 1})\n"
         "post(store, '/quotes/accept', {'quote': quote['id']})\n"
         "print(post(store, '/bookings', {'quote': quote['id'], 'sailing': 'LIS-SSZ-01',\n"
         "                                'order_number': 'PO-77'})[0], store.bookings())"],
        cwd=product.repository("harbourline").checkout, capture_output=True, text=True,
        timeout=60)
    assert said.stdout.startswith("201 "), said.stderr
    assert "PO-77" not in said.stdout


def test_a_requirement_they_dictated_is_followed_with_no_yes_asked_for(tmp_path):
    world = FakeWorld(dictated=True)
    code, _, result = _play(tmp_path, world)
    assert code == 0, result
    assert requester.SCENARIOS["en"].decision not in [t["text"] for t in world.turns]


def test_the_requester_agrees_in_the_conversation_and_never_before_it_is_proposed(tmp_path):
    """The role keeps its proposal until they say yes there (record 0066): no button is offered."""
    world = FakeWorld()
    code, _, result = _play(tmp_path, world)
    assert code == 0, result
    said = [t["text"] for t in world.turns if t["role"] == "person"][:2]
    assert said[0] != said[1] == requester.SCENARIOS["en"].decision


def test_a_map_that_no_round_publishes_fails_stage_two(tmp_path):
    code, _, result = _play(tmp_path, FakeWorld(rounds=False))
    assert code == 1
    assert _verdicts(result)[:2] == ["passed", "failed"]


def test_a_cost_nobody_said_stays_unknown(tmp_path):
    _, _, result = _play(tmp_path, FakeWorld(cost=None))
    assert result["cost"]["judge"].startswith("unknown")
    assert report.money([0.5, 0.25]) == "$0.7500 over 2 calls"
    assert report.money([0.5, None]).startswith("unknown (1 of 2")


def test_a_later_slice_adds_a_stage_and_an_invariant_without_touching_the_harness(tmp_path):
    class Later:
        key, title = "11-later", "Later"

        def run(self, run):
            run.require("it reads what stage 4 left", run.state["cards"])

    environ = {"HOME": str(tmp_path), "PATH": os.environ["PATH"],
               "LONG_JOURNEY_RUNS": str(tmp_path / "runs"), "JOURNEY_ANTHROPIC_API_KEY": CREDENTIAL}
    code = long_journey.journey("v9.9.9", environ=environ, world=FakeWorld(),
                                stages=(*delivery.STAGES, Later()),
                                invariants=[lambda run: ["a traceback was read"]
                                            if run.stages[-1].started else []])
    [folder] = (tmp_path / "runs").iterdir()
    result = json.loads((folder / "report" / "result.json").read_text())
    assert code == 1 and len(result["stages"]) == STAGE_COUNT + 1
    assert "invariant" in result["stages"][-1]["why"]


# ── the calls exist ───────────────────────────────────────────────────────────────────────────

def _parses(args: list[str]) -> None:
    """The CLI's own parser takes `args`; no command is run."""
    from typer.main import get_command

    from beeverforge.cli import app

    command, rest = get_command(app), list(args)
    context = command.make_context("beeverforge", list(rest))
    while hasattr(command, "commands"):
        rest = [*getattr(context, "_protected_args", getattr(context, "protected_args", [])),
                *context.args]
        name, command, rest = command.resolve_command(context, rest)
        context = command.make_context(name, rest, parent=context)


def test_every_command_action_and_route_the_run_uses_exists(tmp_path):
    from beeverforge.actions import CATALOG
    from beeverforge.api.app import app as panel

    world = FakeWorld(held_for_the_team={"2": LOOSENS})     # the operator's merge is asked too
    code, _, _ = _play(tmp_path, world)
    assert code == 0

    ran = [c[c.index("beeverforge") + 1:] for c in world.calls
           if "exec" in c and "beeverforge" in c]
    ran += [c[i + 1:] for c in world.calls for i, a in enumerate(c)
            if "/beeverforge-cli:" in a and c[1] == "run" and "stat" not in c]
    assert {"preflight", "project", "product", "box", "preview", "doctor", "onboard",
            "act", "certify"} <= {args[0] for args in ran}
    for args in ran:
        _parses(args)
    called = [(a[1], [p.split("=", 1)[0] for p in a[4::2]]) for a in ran if a[0] == "act"]
    called += [(path.rsplit("/", 1)[1], list(body["params"]))
               for _, path, _, body in world.requests if path.startswith("/api/act/")]
    assert "merge" in [name for name, _ in called]
    for name, params in called:
        spec = CATALOG[name]
        assert set(spec.required) <= set(params), f"{name} lacks {set(spec.required) - set(params)}"
        assert set(params) <= {*spec.required, *spec.optional}, f"{name} takes not all of {params}"
    routes = {re.sub(r"\{[^}]+\}", "[^/]+", r.path) for r in panel.routes}
    for _, path, _, _ in world.requests:
        assert any(re.fullmatch(route, path.split("?")[0]) for route in routes), path


def test_every_address_the_requester_uses_is_open_to_their_credential(tmp_path):
    """The panel's own gate, asked of each: a product credential is refused the rest."""
    from beeverforge.actions import PRODUCT
    from beeverforge.api.app import _scope_of_path

    world = FakeWorld()
    code, _, _ = _play(tmp_path, world)
    assert code == 0
    [theirs] = {token for _, path, token, _ in world.requests if path.endswith("/product_say")}
    used = {path.split("?")[0] for _, path, token, _ in world.requests if token == theirs}
    assert any(path.endswith("/rebuild") for path in used)
    assert {path for path in used if _scope_of_path(path) not in (PRODUCT, None)} == set()


@pytest.mark.parametrize("handed", sorted(install.CREDENTIALS))
def test_the_init_answers_the_installer_is_handed_are_ones_init_takes(tmp_path, handed):
    world = FakeWorld()
    _play(tmp_path, world, **({"JOURNEY_CLAUDE_CODE_OAUTH_TOKEN": ""} | {handed: CREDENTIAL}))
    [installer] = [c for c in world.calls if c[0] == "sh"]
    answers = installer[installer.index("--") + 1:]
    assert answers[answers.index("--claude-auth") + 1] == install.CREDENTIALS[handed][1]
    _parses(["init", "--out", "x", "--runtime", "compose", *answers])


def test_the_scripts_the_worker_runs_call_what_the_package_has(monkeypatch, capsys):
    """`ASK` is executed against a double of the harness builder: its imports and the platform's
    judge axis it goes through are the real ones."""
    import io

    from beeverforge.adapters.agent import registry
    from beeverforge.adapters.agent.base import AgentRunResult
    from beeverforge.registry import ProjectRegistry

    class Harness:
        def ask(self, *, sandbox, workspace, prompt, phase):
            return AgentRunResult(ok=True, summary=f"heard {prompt}", cost_usd=0.5)

    monkeypatch.setattr(registry, "build_asker", lambda project, *, role: Harness())
    monkeypatch.setattr(ProjectRegistry, "get", lambda self, name: None)
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps({"project": "p", "prompt": "this"})))
    exec(compile(platform.ASK, "ASK", "exec"), {})
    assert core.parsed(capsys.readouterr().out) == {"text": "heard this", "cost_usd": 0.5}
    compile(platform.MERGE, "MERGE", "exec")
    from beeverforge.adapters.forge.local import LocalForge

    inspect.signature(LocalForge.merge_pr).bind(None, pr="u")
    compile(platform.PULL_REQUESTS, "PULL_REQUESTS", "exec")
    inspect.signature(LocalForge.pr_head_sha).bind(None, pr="u")
    inspect.signature(LocalForge.pr_status).bind(None, pr="u")


def test_the_news_of_the_delivery_is_the_platforms_own_sentence_in_either_language(tmp_path):
    code, _, result = _play(tmp_path, FakeWorld(delivered_in="pt-BR"))
    assert code == 0, [s for s in result["stages"] if s["verdict"] != "passed"]


def test_an_interrupt_while_the_invariants_are_asked_ends_the_run():
    from types import SimpleNamespace

    asked = []

    def interrupted(run):
        raise core.Interrupted("SIGINT")

    stages = [SimpleNamespace(key=k, title=k, run=lambda run, k=k: asked.append(k)) for k in "ab"]
    run = core.Run(FakeWorld(), "v9.9.9")
    core.play(run, stages, [interrupted])

    assert asked == ["a"] and run.interrupted and not run.passed
    assert [(s.verdict, s.why) for s in run.stages] == [("failed", "interrupted"), ("not run", "")]


def test_what_is_left_running_is_a_box_or_a_preview_of_this_run(tmp_path):
    """Not its own stack, not the product's two environments, not somebody else's container; and
    one that ended between the two commands does not end the look."""
    from types import SimpleNamespace

    product = SimpleNamespace(root=tmp_path / "product", context=SimpleNamespace(
        checkout=ROOT / "tests" / "journey" / "product_files" / "harbourline-context"))
    staging, _ = (pipeline.compose_project(product, e) for e in synthetic.ENVIRONMENTS)

    def one(name, project="", source="/somewhere"):
        return {"Id": name, "Name": name, "Mounts": [{"Source": source}],
                "Config": {"Labels": {"com.docker.compose.project": project} if project else {}}}

    there = [one("stack", "bfj-1", f"{tmp_path}/run/install"), one("environment", staging),
             one("box", source=f"{tmp_path}/run/work/job-1"),
             one("preview", f"beeverforge-pv-{delivery.PROJECT}-req0001"),
             one("theirs", "beeverforge-pv-another-req0001", "/home/somebody")]

    def command(argv, *, check=True):
        if argv[1] == "ps":
            return Done(0, "stack environment box preview theirs gone")
        assert not check, "one that is gone makes `docker inspect` exit 1"
        return Done(1, json.dumps(there), "No such object: gone")

    installation = SimpleNamespace(name="bfj-1", root=tmp_path / "run", command=command)
    run = SimpleNamespace(state={"installation": installation, "product": product})
    assert [f.split()[0] for f in delivery.left_running(run)] == ["box", "preview"]


def test_a_zombie_is_told_from_a_process_that_runs(tmp_path, capsys):
    for pid, said in {"7": "7 (git) Z 1 7", "8": "8 (a (b) c) S 1 8"}.items():
        (tmp_path / pid).mkdir()
        (tmp_path / pid / "stat").write_text(said)
    exec(compile(delivery.ZOMBIES.replace('"/proc"', repr(str(tmp_path))), "zombies", "exec"), {})
    assert core.parsed(capsys.readouterr().out) == {"zombies": ["7 (git)"]}


@pytest.mark.whole_tree
def test_the_record_rules_and_the_platforms_error_codes_are_read_in_the_worker(capsys):
    from tests.journey import records

    compile(platform.RECORDS.read_text() + platform.RECORDS_ASKED, "records", "exec")
    inspect.signature(records.read).bind("p", board_db="b", metrics_db="m", requirements={},
                                         jobs=[])
    inspect.signature(records.open_jobs).bind("p")
    exec(compile(invariants.KNOWN_CODES, "codes", "exec"), {})
    codes = core.parsed(capsys.readouterr().out)["codes"]
    assert len(codes) > 50 and all(c.startswith("BEEVERFORGE_") for c in codes)


def test_the_manifests_declare_environments_the_platform_takes_and_the_pipeline_names(tmp_path):
    from beeverforge.contracts.manifest import Manifest

    product = synthetic.generate(tmp_path / "product")
    run = core.Run(FakeWorld(), "v9.9.9")
    pipeline.declare(run, product)
    for name in synthetic.BUILT:
        text = (product.repository(name).checkout / ".beeverforge" / "project.yaml").read_text()
        manifest = Manifest.model_validate(yaml.safe_load(text))
        assert manifest.merge_policy == "auto" and set(manifest.environments) == {"staging", "prod"}
        assert product.repository(name).head("origin/main") == product.repository(name).head("main")
    assert pipeline.compose_project(product, "staging").startswith("harbourline-staging-")


def test_the_page_is_opened_through_redirects_with_each_hosts_cookie():
    seen = []

    class Door(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            seen.append((self.headers["Host"], self.path, self.headers.get("Cookie")))
            self.send_response(303 if self.path.startswith("/enter") else 200)
            if self.path.startswith("/enter"):
                self.send_header("Location", "/page")
                self.send_header("Set-Cookie", "key=abc; HttpOnly; Path=/")
            self.end_headers()
            if self.path == "/page":
                self.wfile.write(b"Harbourline")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Door)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        host = f"web.preview.localhost:{server.server_address[1]}"
        assert World().browse(f"http://{host}/enter?t=1", timeout=10) == (200, "Harbourline")
    finally:
        server.shutdown()
        server.server_close()
    assert seen == [(host, "/enter?t=1", None), (host, "/page", "key=abc")]


# ── stages 5 to 10, each failing for its own reason ───────────────────────────────────────────

@pytest.mark.parametrize("stage, wrong, said", [
    (5, {"stops": "on_hold"}, "stopped at on_hold"),
    (5, {"tests": "test: FAIL"}, "tests ran and passed"),
    (6, {"page": (502, "cannot be reached")}, "reaches the running web front end"),
    (6, {"preview_fails": "the build failed. Press start again."}, "the preview failed"),
    (7, {"adjust": {"offered": False, "note": "Ask an admin to send it back."}},
     "offers another pass"),
    (7, {"pass_changes_nothing": "The requirement fixes that sentence."},
     "changed nothing: The requirement fixes that sentence."),
    (8, {"accept": {"offered": True, "head": "0" * 40}}, "about the head that was tried"),
    (10, {"zombies": ["12 (git)"]}, "no zombie process"),
    (8, {"moved_after_the_last_preview": True}, "about the head that was tried"),
    (10, {"unverified": "contents"}, "the pack validates"),
    (10, {"unverified": "schema"}, "the pack validates"),
    (10, {"unverified": "checksums"}, "the pack validates")])
def test_each_stage_fails_for_its_own_reason(tmp_path, stage, wrong, said):
    code, folder, result = _play(tmp_path, FakeWorld(**wrong))

    assert code == 1
    assert _verdicts(result)[:stage] == ["passed"] * (stage - 1) + ["failed"]
    assert said in result["stages"][stage - 1]["why"], result["stages"][stage - 1]["why"]
    assert not (folder / "install" / ".env.compose").exists()


LOOSENS = ("waiting for your review and merge — it loosens the project's own checks "
           "(`tests/test_server.py`: 2 test(s) told not to run); to release it: the change gives "
           "that back, or a person merges it")


def test_a_change_that_loosens_the_checks_is_merged_by_the_team_after_the_yes(tmp_path):
    """Seen on a live run (2026-12-26): the builder's new tests are skipped where a tool is
    missing, and the platform keeps that merge for a person of the team, whoever said yes."""
    world = FakeWorld(held_for_the_team={"2": LOOSENS})
    code, _, result = _play(tmp_path, world)

    assert code == 0, result
    asked = [(path.rsplit("/", 1)[1], token) for _, path, token, _ in world.requests
             if path.endswith(("/product_accept_change", "/merge"))]
    assert [a for a, _ in asked] == ["product_accept_change", "product_accept_change", "merge"]
    assert asked[2][1] != asked[1][1], "the merge is the operator's, not the requester's"


@pytest.mark.parametrize("note", [
    "", "waiting for your review and merge — the review asks for changes",
    LOOSENS.replace(" — ", " — the review asks for changes; and ")])
def test_a_yes_that_does_not_merge_for_any_other_reason_fails_the_stage(tmp_path, note):
    world = FakeWorld(held_for_the_team={"2": note})
    code, _, result = _play(tmp_path, world)

    assert code == 1
    assert _verdicts(result)[:8] == ["passed"] * 7 + ["failed"]
    assert (note or "nothing says why") in result["stages"][7]["why"]
    assert not any(path.endswith("/merge") for _, path, _, _ in world.requests)


def _started(world):
    return [body["params"]["issue"] for _, path, _, body in world.requests
            if path == "/api/act/start"]


TWO_IN_ONE = [("#1", "api", "harbourline"), ("#2", "csv", "harbourline"),
              ("#3", "button", "harbourline-web")]


def test_no_card_is_started_before_the_one_it_builds_on():
    homes = {"1": "a", "2": "a", "3": "b"}
    assert delivery.waves(["1", "2", "3"], homes, {}) == [["1", "3"], ["2"]]
    # 3 builds on 2, which waits for 1's merge: they are open together
    assert delivery.waves(["1", "2", "3"], homes, {"3": ["2"]}) == [["1"], ["2", "3"]]
    # a card on the board before this breakdown is no part of the cut
    assert delivery.waves(["1", "2", "3"], homes, {"3": ["900"]}) == [["1", "3"], ["2"]]


def test_a_second_card_of_a_repository_is_started_once_the_first_is_merged(tmp_path):
    """The platform assembles no preview of two open changes to one repository."""
    world = FakeWorld(cards=TWO_IN_ONE)
    code, _, result = _play(tmp_path, world)

    assert code == 0, result
    order = [path.rsplit("/", 1)[1] + " " + str(body["params"].get("issue")
                                                 or body["params"].get("number"))
             for _, path, _, body in world.requests
             if path.endswith(("/start", "/product_accept_change"))]
    order = list(dict.fromkeys(order))      # a start is asked again while the place is counted
    assert order == ["start 1", "start 3", "product_accept_change 1", "product_accept_change 3",
                     "start 2", "product_accept_change 2"], order
    assert world.released == {"1", "2", "3"}


@pytest.mark.parametrize("cards, said", [
    ([*CARDS, ("#3", "rates", "harbourline-pricing")], "card 3 is in harbourline-pricing"),
    ([("#1", "rates", "harbourline-tracking"), *[(f"#{n}", t, r) for n, (_, t, r)
                                                 in enumerate(CARDS, 2)]],
     "card 1 is in harbourline-tracking"),
    ([CARDS[0], ("#2", "csv", "harbourline")], "a card in each repository")])
def test_a_breakdown_the_journey_cannot_drive_ends_stage_five_before_a_card_is_started(
        tmp_path, cards, said):
    world = FakeWorld(cards=cards)
    code, folder, result = _play(tmp_path, world)

    assert code == 1
    assert _verdicts(result)[:5] == ["passed"] * 4 + ["failed"]
    assert said in result["stages"][4]["why"], result["stages"][4]["why"]
    assert "can drive the breakdown" in result["stages"][4]["why"]
    assert _started(world) == []
    _taken_down(world, folder)


def test_a_later_card_whose_preview_fails_fails_the_stage_that_accepts_it(tmp_path):
    # the first preview, the two adjustments, then the later card's
    world = FakeWorld(cards=TWO_IN_ONE, preview_fails_at_build=4)
    code, _, result = _play(tmp_path, world)

    assert code == 1
    assert _verdicts(result)[:8] == ["passed"] * 7 + ["failed"]
    assert "the preview failed: the build failed." in result["stages"][7]["why"]


# ── the clean-up fits after the workflow's time limit ─────────────────────────────────────────

def test_a_clean_up_in_which_everything_hangs_ends_within_its_one_deadline(tmp_path, monkeypatch):
    began: list[float] = []
    environments: list[float] = []

    def hangs(world, line):
        if "preview prove" in line:
            began.append(world.clock)
            raise core.Interrupted("SIGTERM")
        if not began:
            return None
        world.clock += world.timeout
        return Done(1, "", "hung")

    world = FakeWorld(on_command=hangs)

    def take_down(self, environment, *, timeout=900):
        environments.append(timeout)
        world.clock += timeout

    monkeypatch.setattr(synthetic.Product, "take_down", take_down)
    code, folder, result = _play(tmp_path, world)

    assert code == 1 and result["left_behind"]
    # the ticks of this clock cost a second a reading
    assert world.clock - began[0] <= core.CLEANUP_SECONDS + 60, world.clock - began[0]
    assert any("down -v" in " ".join(c) for c in world.calls)
    assert len(environments) == 2 and all(0 < t <= pipeline.TAKE_DOWN_WITHIN
                                          for t in environments), environments
    assert not (folder / "install" / ".env.compose").exists()


def test_the_clean_up_s_calls_share_what_is_left(tmp_path):
    run = core.Run(world := FakeWorld(), "v9.9.9")
    run.start_cleanup()
    assert run.within(60) == 60
    world.clock += core.CLEANUP_SECONDS - 100
    assert 90 < run.within(420) < 100
    world.clock += 100
    with pytest.raises(core.BudgetExceeded, match="clean-up"):
        run.within(60)


def test_a_second_sigterm_while_the_first_unwinds_does_not_get_past_the_clean_up(tmp_path):
    """`timeout` signals the group and `make` passes its own on. Real signals: the second comes
    after the first stage ended and before the teardown has begun."""
    sent: list[bool] = []

    class World_(FakeWorld):
        def now(self):
            if len(sent) == 1 and not self.wrong.get("done"):
                sent.append(True)
                os.kill(os.getpid(), signal.SIGTERM)
            return super().now()

    def stop(world, line):
        if "preview prove" in line and not sent:
            sent.append(True)
            os.kill(os.getpid(), signal.SIGTERM)
        return None

    before = signal.getsignal(signal.SIGTERM)
    world = World_(on_command=stop)
    code, folder, result = _play(tmp_path, world)

    assert len(sent) == 2
    assert code == 1 and result["interrupted"] and not result["left_behind"]
    _taken_down(world, folder)
    assert signal.getsignal(signal.SIGTERM) is before


def test_stage_nine_fails_when_staging_does_not_run_the_merged_commits(tmp_path, monkeypatch):
    monkeypatch.setattr(synthetic.Product, "running", lambda self, e: {"harbourline": "old"})
    code, _, result = _play(tmp_path, FakeWorld())
    assert code == 1 and _verdicts(result)[:9] == ["passed"] * 8 + ["failed"]
    assert "staging runs the merged commits" in result["stages"][8]["why"]


# ── the invariants, each breached alone ───────────────────────────────────────────────────────

@pytest.mark.parametrize("wrong, evidence", [
    ({"also_said": ["Your pull request is open."]}, "delivery jargon in the conversation"),
    ({"also_said": ["Traceback (most recent call last):\\n  File x"]}, "machinery in"),
    ({"adjust": {"offered": False, "note": "No."}, "refusal_unexplained": True},
     "It says why."),
    ({"board": [{"ref": "#1", "title": "Export"}, {"ref": "#3", "title": "export "}]},
     "for one piece of work"),
    ({"broken": [["#1", "in progress with no job"]]}, "in progress with no job"),
    ({"logged": "2026-12-25T10:00:00Z ERROR x: boom\\n"},
     "an ERROR line with no known code"),
    ({"delivery_untold": True}, "owed and never said: that it is delivered"),
    ({"delivery_untold": True, "reminded": True}, "owed and never said: that it is delivered"),
    ({"delivery_unread": True}, "the judge's answer on 1 of them could not be read")])
def test_each_invariant_breached_fails_the_run_with_its_evidence(tmp_path, wrong, evidence):
    code, folder, result = _play(tmp_path, FakeWorld(**wrong))

    assert code == 1
    [failed] = [s for s in result["stages"] if s["verdict"] == "failed"]
    assert "invariant: " in failed["why"] and evidence in failed["why"], failed["why"]
    page = (folder / "report" / "index.html").read_text()
    assert f"after {failed['key']}, " in page, "where and when"


def test_an_error_line_that_leads_with_the_platforms_code_is_not_a_breach(tmp_path):
    logged = "2026-12-25T10:00:00Z ERROR x: BEEVERFORGE_KNOWN boom\\n"
    code, _, result = _play(tmp_path, FakeWorld(logged=logged))
    assert code == 0, result


# ── isolation, on the real compose file and the real installer ────────────────────────────────

def _installation(tmp_path, candidate="v9.9.9"):
    run = core.Run(World(), candidate)
    made = install.Installation(run, tmp_path / "run", {
        "HOME": str(tmp_path / "theirs"), "PATH": os.environ["PATH"],
        "JOURNEY_ANTHROPIC_API_KEY": CREDENTIAL})
    for folder in ("home", "install", "work"):
        (made.root / folder).mkdir(parents=True, exist_ok=True)
    return made


@pytest.mark.skipif(not shutil.which("docker") or subprocess.run(
    ["docker", "compose", "version"], capture_output=True).returncode != 0,
    reason="needs the docker CLI with the compose plugin")
def test_the_stack_shares_no_name_port_or_folder_with_an_installation(tmp_path):
    made = _installation(tmp_path)
    shutil.copy(ROOT / "docker-compose.yml", made.dir)
    (made.dir / "docker-compose.override.yml").write_text(made.override())
    (made.dir / ".env.compose").write_text("PANEL_PORT=8787\n")
    env = made.env | {"DOCKER_CONFIG": os.path.expanduser("~/.docker")}
    said = subprocess.run(["docker", "compose", "--env-file", ".env.compose", "config",
                           "--format", "json"], cwd=made.dir, env=env, capture_output=True,
                          text=True, check=True)
    config = json.loads(said.stdout)

    assert config["name"] == made.name
    services = config["services"]
    assert services["core"]["container_name"] == f"{made.name}-core"
    worker = services["worker"]["environment"]
    assert worker["BEEVERFORGE_TOOLBOX_VOLUME"] == config["volumes"]["beeverforge_toolbox"]["name"]
    assert worker["BEEVERFORGE_PANEL_CONTAINER"] == f"{made.name}-core"
    ports = [int(p["published"]) for s in services.values() for p in s.get("ports", [])]
    assert len(ports) == 4 and not set(ports) & {8787, 8786, 8080, 7233}
    binds = [v["source"] for s in services.values() for v in s.get("volumes", [])
             if v["type"] == "bind" and v["source"] != "/var/run/docker.sock"]
    assert binds and all(b.startswith(str(made.root)) for b in binds), binds


def _script(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(path.stat().st_mode | stat.S_IXUSR)


@pytest.mark.skipif(not shutil.which("sha256sum"), reason="sha256sum is not on PATH")
def test_this_checkouts_installer_runs_from_a_commits_assets_and_images(tmp_path):
    """What a commit candidate does after its build: the release job's own script assembles the
    assets and `install.sh`, unmodified, takes them and the local images through the shims."""
    made = _installation(tmp_path)
    assets, shims, real = (tmp_path / n for n in ("assets", "shims", "real"))
    for folder in (shims, real):
        folder.mkdir()
    subprocess.run(["sh", "scripts/collect-release-assets.sh", str(assets)], cwd=ROOT, check=True,
                   capture_output=True)
    version, calls = "journey-abc123", tmp_path / "docker-calls"
    _script(real / "curl", 'echo "the network was asked: $*" >&2\nexit 7\n')
    _script(real / "docker", f"""echo "$*" >> {calls}
case "$*" in
    "context inspect"*) echo tcp://127.0.0.1:9 ;;
    *" init "*) printf 'BEEVERFORGE_VERSION=\\n' > {made.dir}/.env.compose ;;
esac
""")
    install.write_shims(shims, assets, version, str(real / "curl"), str(real / "docker"))
    env = made.env | {"PATH": f"{shims}{os.pathsep}{os.environ['PATH']}"}

    done = subprocess.run(
        ["sh", "install.sh", "--dir", str(made.dir), "--version", version, "--no-run", "--",
         "--forge", "local"], cwd=ROOT, env=env, capture_output=True, text=True, timeout=120)

    assert done.returncode == 0, done.stdout + done.stderr
    assert (made.dir / "docker-compose.yml").read_text() == (ROOT / "docker-compose.yml").read_text()
    assert f"BEEVERFORGE_VERSION={version}" in (made.dir / ".env.compose").read_text()
    asked = calls.read_text()
    assert "pull" not in asked and f"beeverforge-cli:{version}" in asked
    assert " up " not in asked, "--no-run started the stack"
