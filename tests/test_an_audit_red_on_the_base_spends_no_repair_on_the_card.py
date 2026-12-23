# Only what other test files import from here; this file's own tests left in the cut of 2026-12-23.
from __future__ import annotations

OLD, NEW = "GHSA-aaaa-bbbb-cccc", "GHSA-dddd-eeee-ffff"


AUDIT = "npm audit --audit-level=high"


NPM = """#!/bin/sh
[ -f package-lock.json ] || {{ echo "npm error code ENOLOCK"; exit 1; }}
found=0
while read -r package advisory; do
  grep -q "\\"$package\\"" package-lock.json || continue
  i=0; while [ $i -lt {noise} ]; do echo "noise $i"; i=$((i+1)); done
  echo "$package  *"; echo "Severity: critical"
  echo "https://github.com/advisories/$advisory"; found=1
done < {known}
exit $found
"""
