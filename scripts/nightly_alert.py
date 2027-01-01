"""Warn Nightly Releases when an automatic run stops or misses Lisbon's deadline."""

import json
import os
import re
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from scripts.nightly_release import ZONE, night_of, triggered

REPO = "BeeverForge/beeverforge-oss"
ACTIONS = f"https://github.com/{REPO}/actions"


def published(start: datetime, end: datetime) -> bool:
    # A tag alone, a draft and a release candidate are not published final releases.
    releases = json.loads(subprocess.check_output(
        ["gh", "api", f"repos/{REPO}/releases?per_page=100"], timeout=60))
    return any(not r["draft"] and not r["prerelease"]
               and re.fullmatch(r"v\d+\.\d+\.\d+", r["tag_name"])
               and start <= datetime.fromisoformat(r["published_at"]) <= end
               for r in releases)


def never_started(run_id: int) -> bool:
    """Whether the run was cancelled while it waited. GitHub keeps one waiting run of a group and
    cancels the older ones, so behind a long release an hourly run ends this way with no fault."""
    jobs = json.loads(subprocess.check_output(
        ["gh", "api", f"repos/{REPO}/actions/runs/{run_id}/jobs?per_page=100"], timeout=60))["jobs"]
    return not any(job.get("steps") for job in jobs)


def alert(event: dict, now: datetime, trigger: str) -> str | None:
    if "workflow_run" in event:
        run = event["workflow_run"]
        if run["run_attempt"] != 1 or run["conclusion"] not in (
                "failure", "timed_out", "cancelled"):
            return None
        if run["event"] != "schedule" and not triggered(
                run["event"], 1, run["actor"]["login"], trigger):
            return None
        if run["conclusion"] == "cancelled" and never_started(int(run["id"])):
            return None
        return (f"A execução automática terminou com estado `{run['conclusion']}`. "
                f"[Ver a execução]({ACTIONS}/runs/{int(run['id'])})")
    # THE NIGHT OF THE FIRING, NOT OF THE HOUR THE RUN STARTED: GitHub starts a scheduled run
    # late, past Lisbon's midnight too, and the new day's deadline has not passed then.
    hour = int(event["schedule"].split()[1])
    fired = now.astimezone(UTC).replace(hour=hour, minute=7, second=0, microsecond=0)
    if fired > now:
        fired -= timedelta(days=1)
    local = fired.astimezone(ZONE)
    deadline = local.replace(hour=6, minute=0, second=0, microsecond=0).astimezone(UTC)
    # of the two schedules, summer's and winter's, only the one on that night's deadline speaks
    if deadline.hour != hour:
        return None
    if published(night_of(deadline), deadline):
        return None
    return (f"Não houve publicação final entre as 02:00 e as 06:00 de {local.date()} "
            f"(Lisboa). [Ver as execuções]({ACTIONS}/workflows/nightly-release.yml)")


def main() -> None:
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
    message = alert(event, datetime.now(UTC), os.getenv("NIGHTLY_TRIGGER", ""))
    if not message:
        return
    card = {"type": "message", "attachments": [{
        "contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None,
        "content": {"type": "AdaptiveCard", "version": "1.4", "body": [
            {"type": "TextBlock", "text": "OSS · Alerta de release nightly", "weight": "Bolder"},
            {"type": "TextBlock", "text": message, "wrap": True},
        ]},
    }]}
    (Path(os.environ["RUNNER_TEMP"]) / "card.json").write_text(json.dumps(card))
    with Path(os.environ["GITHUB_OUTPUT"]).open("a") as output:
        print("alert=true", file=output)


if __name__ == "__main__":
    main()
