"""What the release runs on the sandbox image before it publishes it.

    python scripts/scan_sandbox_image.py <image> <report-dir> [<toolbox image>]

Three steps, all of them run even when one fails, so the report is always kept:
  1. `trivy image` writes `<report-dir>/sandbox-image-trivy.json` (fixable CRITICAL/HIGH only);
  2. `scripts/image_scan.py` judges it against `docker/accepted-findings.txt`;
  3. `scripts/check_sandbox_image.py` starts each tool in the image and compares the pins,
     the toolbox's agent CLIs too when its image is given.

Exit 0: all three passed. Exit 1: a finding or a tool stops the release. Exit 2: unusable arguments,
or trivy itself failed — an image that could not be scanned is unknown, never a pass.
"""

from __future__ import annotations

import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
REPORT_NAME = "sandbox-image-trivy.json"
TIMEOUT_SECONDS = 1800  # a scan of a multi-hundred-MB image; bounded, never open-ended


def _run(command: list[str]) -> int:
    try:
        return subprocess.run(command, timeout=TIMEOUT_SECONDS, check=False).returncode
    except (OSError, subprocess.TimeoutExpired) as error:
        print(f"scan_sandbox_image: {command[0]} could not run: {error}", file=sys.stderr)
        return 2


def main(argv: list[str]) -> int:
    if len(argv) not in (2, 3):
        print(__doc__, file=sys.stderr)
        return 2
    image, directory = argv[0], pathlib.Path(argv[1])
    try:
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        print(f"scan_sandbox_image: cannot keep the report in {directory}: {error}",
              file=sys.stderr)
        return 2
    report = directory / REPORT_NAME
    scanned = _run(["trivy", "image", "--image-src", "docker", "--format", "json", "--ignore-unfixed",
                    "--severity", "CRITICAL,HIGH", "--output", str(report), image])
    if scanned != 0 or not report.is_file():
        print(f"scan_sandbox_image: trivy produced no report (exit {scanned})", file=sys.stderr)
        judged = 2
    else:
        judged = _run([sys.executable, "-I", str(HERE / "image_scan.py"), str(report)])
    tools = _run([sys.executable, "-I", str(HERE / "check_sandbox_image.py"), image,
                  *(["--toolbox", argv[2]] if len(argv) == 3 else [])])
    if judged == 2:  # no report, or one that cannot be read: unknown
        return 2
    return 0 if judged == 0 and tools == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
