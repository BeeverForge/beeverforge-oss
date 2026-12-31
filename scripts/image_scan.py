"""Judge a Trivy JSON report of the sandbox image (BOSS-140).

    trivy image --format json --ignore-unfixed --severity CRITICAL,HIGH -o report.json <image>
    python scripts/image_scan.py report.json [--accepted docker/accepted-findings.txt]

Exit 0: no fixable CRITICAL, and every fixable HIGH is listed with its reason. Exit 1: findings.
Exit 2: the report or the list could not be read — unknown is never a pass.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DEFAULT_ACCEPTED = ROOT / "docker" / "accepted-findings.txt"


def parse_accepted(text: str) -> dict[str, str]:
    """`id  reason` per line; comments and blanks skipped; an entry with no reason is refused."""
    accepted: dict[str, str] = {}
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        ident, _, reason = line.partition(" ")
        if not reason.strip():
            raise ValueError(f"line {number}: {ident} is listed without a reason")
        accepted[ident] = reason.strip()
    return accepted


def verdict(report: dict, accepted: dict[str, str]) -> list[str]:
    """One line per finding that stops the release."""
    problems: list[str] = []
    for result in report.get("Results") or []:
        for vuln in result.get("Vulnerabilities") or []:
            if not vuln.get("FixedVersion"):
                continue
            ident, severity = vuln.get("VulnerabilityID", "?"), vuln.get("Severity")
            if severity == "CRITICAL" or (severity == "HIGH" and ident not in accepted):
                package = f"{vuln.get('PkgName')} {vuln.get('InstalledVersion')}"
                fixed = vuln["FixedVersion"]
                problems.append(f"{severity} {ident} in {package} (fixed in {fixed})")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report")
    parser.add_argument("--accepted", default=str(DEFAULT_ACCEPTED))
    args = parser.parse_args(argv)
    try:
        report = json.loads(pathlib.Path(args.report).read_text())
        accepted = parse_accepted(pathlib.Path(args.accepted).read_text())
    except (OSError, ValueError) as error:
        print(f"image_scan: cannot judge the image: {error}", file=sys.stderr)
        return 2
    problems = verdict(report, accepted)
    for problem in problems:
        print(problem)
    print(f"image_scan: {len(problems)} finding(s) stop the release")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
