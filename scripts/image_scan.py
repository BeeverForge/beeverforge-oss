"""Judge a Trivy JSON report of the sandbox image.

    trivy image --format json --ignore-unfixed --severity CRITICAL,HIGH -o report.json <image>
    python scripts/image_scan.py report.json [--accepted docker/accepted-findings.txt]

Each finding that stops the release is one line with its remedy, and an annotation of the run under
GitHub Actions. Exit 0: no fixable CRITICAL, and every fixable HIGH is listed with its reason. Exit 1: findings.
Exit 2: the report or the list could not be read — unknown is never a pass.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_ACCEPTED = ROOT / "docker" / "accepted-findings.txt"
TAKE = ("take the fix: a distribution package's is in the next build (re-run the job), a pinned "
        "tool's or a Python package's is a change under docker/")
REMEDY = {"CRITICAL": f"{TAKE}. A CRITICAL is never accepted",
          "HIGH": f"{TAKE}; or, when it cannot be taken, list it in docker/accepted-findings.txt "
                  "with the reason"}


Accepted = dict[tuple[str, str], str]


def parse_accepted(text: str) -> Accepted:
    """`<id> <package>@<installed version>  <reason>` per line; a line without all three is refused."""
    accepted: Accepted = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        words = line.split(None, 2)
        if len(words) < 3 or "@" not in words[1][1:]:
            raise ValueError(f"line {number}: {words[0]} needs `<package>@<version>` and a reason")
        accepted[words[0], words[1]] = words[2]
    return accepted


def verdict(report: dict, accepted: Accepted) -> list[str]:
    """One line per finding that stops the release."""
    problems: list[str] = []
    for result in report.get("Results") or []:
        for vuln in result.get("Vulnerabilities") or []:
            if not vuln.get("FixedVersion"):
                continue
            ident, severity = vuln.get("VulnerabilityID", "?"), vuln.get("Severity")
            package = f"{vuln.get('PkgName')}@{vuln.get('InstalledVersion')}"
            if severity == "CRITICAL" or (severity == "HIGH" and (ident, package) not in accepted):
                fixed = vuln["FixedVersion"]
                where = vuln.get("PkgPath") or result.get("Target")
                problems.append(f"{severity} {ident} in {package}, {where} (fixed in {fixed}): "
                                f"{REMEDY[severity]}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report")
    parser.add_argument("--accepted", default=str(DEFAULT_ACCEPTED))
    args = parser.parse_args(argv)
    try:
        report = json.loads(pathlib.Path(args.report).read_text())
        # Trivy exits 0 with `Results: null` for an image it recognised nothing in; a clean one still
        # lists what it read
        if not report.get("Results"):
            raise ValueError("Trivy read nothing in the image: its report has no results, not even "
                             "the distribution's packages. Check that the image named is the sandbox")
        accepted = parse_accepted(pathlib.Path(args.accepted).read_text())
    except (OSError, ValueError) as error:
        print(f"image_scan: cannot judge the image: {error}", file=sys.stderr)
        return 2
    problems = verdict(report, accepted)
    for problem in problems:
        print(problem)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            line = problem.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
            print(f"::error title=The sandbox image has a flaw that has a fix::{line}")
    print(f"image_scan: {len(problems)} finding(s) stop the release")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
