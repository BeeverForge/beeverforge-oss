"""Send the prepared Adaptive Card without exposing the signed Teams URL."""

import os
import re
import subprocess
from pathlib import Path


def send(directory: Path, subject: str) -> None:
    # No redirects or retries. Never include a signed URL or a response in diagnostics.
    webhook = os.environ.get("NIGHTLY_TEAMS_WEBHOOK", "")
    if not re.fullmatch(r"https://[^\s\"\\]+", webhook):
        raise SystemExit("Configure NIGHTLY_TEAMS_WEBHOOK")
    sent = subprocess.run(
        ["curl", "--disable", "--globoff", "--silent", "--max-time", "20", "--config", "-",
         "--header", "Content-Type: application/json", "--data-binary", "@card.json",
         "--output", os.devnull, "--write-out", "%{http_code}"],
        cwd=directory, input=f'url = "{webhook}"\n', capture_output=True, text=True)
    if sent.returncode or not re.fullmatch(r"2\d\d", sent.stdout):
        raise SystemExit(f"Teams did not accept {subject}")


if __name__ == "__main__":
    send(Path(os.environ["RUNNER_TEMP"]), "the OSS nightly alert")
