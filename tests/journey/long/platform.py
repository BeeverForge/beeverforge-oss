"""THE OPERATOR'S CLI AND THE PLATFORM'S OWN READERS, inside the installation; the judge and the
phrasing model too, on the platform's judge axis and with the installation's own credential, so the
machine needs no agent of its own."""

from __future__ import annotations

import json
import re
from pathlib import Path

from tests.journey.long.core import Run, StageFailed, parsed
from tests.journey.long.install import ADMIN, Installation

RUBRIC = Path(__file__).with_name("rubric.md")

#: One question to the judge axis, in the worker: the prompt on stdin, the answer as one JSON line.
ASK = """
import json, pathlib, sys, tempfile
from beeverforge.adapters.agent.registry import build_asker
from beeverforge.product.evaluation.run import JUDGE_ROLE, bind_judge
from beeverforge.registry import ProjectRegistry

asked = json.load(sys.stdin)
project = ProjectRegistry().get(asked["project"])
spent = []
ask = bind_judge(build_asker(project, role=JUDGE_ROLE), project,
                 pathlib.Path(tempfile.mkdtemp()), spent)
text = ask(asked["prompt"])
print(json.dumps({"text": text, "cost_usd": spent[-1] if spent else None}))
"""

#: The operator's merge of a pull request on the local forge, which is the platform's own.
MERGE = """
import json, sys
from beeverforge.adapters.forge.registry import build_forge
from beeverforge.registry import ProjectRegistry

asked = json.load(sys.stdin)
build_forge(ProjectRegistry().get(asked["project"])).merge_pr(pr=asked["pr"])
print(json.dumps({"merged": True}))
"""


PULL_REQUESTS = """
import json, sys
from beeverforge.adapters.forge.base import repository_of_change
from beeverforge.adapters.forge.registry import build_forge
from beeverforge.registry import ProjectRegistry

found = {}
for project, pr in json.load(sys.stdin)["prs"]:
    forge = build_forge(ProjectRegistry().get(project))
    found[pr] = {"head": forge.pr_head_sha(pr=pr), "status": forge.pr_status(pr=pr),
                 "repo": repository_of_change(forge, pr) or project}
print(json.dumps(found))
"""

#: One project's knowledge refresh, run now: its schedule's own run, not waited six hours for.
KNOWLEDGE_NOW = """
import asyncio, json, sys
from beeverforge.runtime.temporal import schedule, view

async def run(project):
    client = await view.connect()
    await client.get_schedule_handle(f"{schedule.OKF_SCHEDULE_PREFIX}-{project}").trigger()

asyncio.run(run(json.load(sys.stdin)["project"]))
print(json.dumps({"started": True}))
"""

#: The journey's own record rules, which import only the package the worker has.
RECORDS = Path(__file__).parents[1] / "records.py"
RECORDS_ASKED = """
import asyncio, json, sys

asked = json.load(sys.stdin)
found = read(asked["project"], board_db="/var/lib/beeverforge/board.db",
             metrics_db="/var/lib/beeverforge/metrics.db", requirements=asked["requirements"],
             jobs=asyncio.run(open_jobs(asked["project"])))
print(json.dumps(found))
"""


def rubric(path: Path = RUBRIC) -> tuple[str, dict[str, list[str]]]:
    """`(version, {section: statements})`."""
    version, sections, current = "", {}, None
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("version:"):
            version = line.split(":", 1)[1].strip()
        elif line.startswith("## "):
            current = sections.setdefault(line[3:].strip(), [])
        elif current is not None and line.startswith("- "):
            current.append(line[2:].strip())
        elif current and line.startswith("  "):
            current[-1] += " " + line.strip()
    if not version or not sections:
        raise StageFailed(f"{path.name} names no version or no criteria")
    return version, sections


class Platform:
    def __init__(self, run: Run, installation: Installation) -> None:
        self.run = run
        self.installation = installation

    # ── the CLI ──
    def cli(self, *args: str, check: bool = True, stdin: str | None = None):
        return self.installation.compose("exec", "-T", "worker", "beeverforge", *args,
                                         check=check, stdin=stdin)

    def act(self, action: str, **params: str) -> dict:
        """One row of the action layer from the operator's shell; its `data`."""
        done = self.cli("act", action, "--json",
                        *[arg for k, v in params.items() for arg in ("--param", f"{k}={v}")],
                        check=False)
        outcome = parsed(done.out)
        if not outcome.get("ok"):
            self.run.refused(f"the operator's {action}", str(outcome.get("message")))
            raise StageFailed(f"{action} refused: {outcome.get('message')}")
        return outcome.get("data") or {}

    def _python(self, script: str, asked: dict) -> dict:
        return self.python("worker", script, asked)

    def merge(self, project: str, pr: str) -> None:
        self._python(MERGE, {"project": project, "pr": pr})

    def refresh_the_knowledge(self, project: str) -> None:
        self._python(KNOWLEDGE_NOW, {"project": project})

    def pull_requests(self, prs: list[tuple[str, str]]) -> dict[str, dict]:
        """Each `(project, address)` pull request as the forge has it: `{head, status, repo}`. The
        project is the one whose board holds the card, and the local forge's address names it
        whatever repository the change is in: `repo` is where that is."""
        return self._python(PULL_REQUESTS, {"prs": prs})

    def records(self, project: str, requirements: dict[str, str]) -> dict[str, dict]:
        """`records.RULES` over the deployment's board, record and engine, in the worker."""
        return self._python(RECORDS.read_text(encoding="utf-8") + RECORDS_ASKED,
                            {"project": project, "requirements": requirements})

    def python(self, service: str, script: str, asked: dict) -> dict:
        done = self.installation.compose("exec", "-T", service, "python", "-c", script,
                                         stdin=json.dumps(asked))
        return parsed(done.out)

    # ── the panel ──
    def get(self, path: str, *, who: str = ADMIN) -> object:
        status, body = self.run.world.http(
            "GET", self.installation.url + path, token=self.installation.tokens[who],
            timeout=min(300, self.run.remaining()))
        if status != 200:
            raise StageFailed(f"GET {path} answered {status}: {str(body)[:500]}")
        return body

    # ── the models ──
    def ask_model(self, source: str, project: str, prompt: str) -> str:
        """One answer of the judge axis. No answer is a failure, never asked again."""
        answered = self._python(ASK, {"project": project, "prompt": prompt})
        self.run.cost(source, answered.get("cost_usd"))
        text = (answered.get("text") or "").strip()
        if not text:
            raise StageFailed(f"the {source} model did not answer")
        return text

    def judge(self, name: str, section: str, project: str, text: str, **context: str) -> None:
        """`text` against a section of the rubric, each statement a fact of the stage."""
        for one in self.ruled(name, section, project, text, **context):
            self.run.check(f"{name}: {one['statement']}", one["holds"], one["why"])

    def ruled(self, name: str, section: str, project: str, text: str,
              **context: str) -> list[dict]:
        """What the judge says of each statement. The verdict and its reasoning are kept."""
        version, sections = rubric()
        statements = sections[section]
        prompt = "\n".join([
            "You are judging text a software platform showed to a person. Judge only what is "
            "below; open no file.",
            *(f"\n## {k.replace('_', ' ')}\n{v}" for k, v in context.items()),
            "\n## The text (between the lines of dashes)", "----------", text, "----------",
            "\n## Statements", "For EACH, decide whether it holds for the text, and say why.",
            *(f"{n}. {s}" for n, s in enumerate(statements, 1)),
            '\nReturn ONLY one JSON object: {"verdicts": [{"holds": true|false, "why": "..."}]} '
            f"with {len(statements)} entries, in order."])
        answered = self.ask_model("judge", project, prompt)
        found = re.search(r"\{.*\}", answered, re.S)
        try:
            verdicts = json.loads(found.group(0))["verdicts"]
            assert len(verdicts) == len(statements)
            assert all(isinstance(v["holds"], bool) for v in verdicts)
        except (AttributeError, ValueError, KeyError, TypeError, AssertionError):
            self.run.verdicts.append({"name": name, "rubric": version, "unread": answered})
            raise StageFailed(f"the judge ruled on {name}: {answered[:500]}") from None
        ruled = [{"statement": s, "holds": v["holds"], "why": str(v.get("why", ""))}
                 for s, v in zip(statements, verdicts, strict=True)]
        self.run.verdicts.append({"name": name, "rubric": version, "text": text,
                                  "verdicts": ruled})
        return ruled
