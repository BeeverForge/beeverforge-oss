"""The gate overlay tightens the floor and never loosens it (#185), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \\
      tools/mutations/185_the_gate_overlay_tightens_the_floor_and_never_loosens_it.py
"""

TEST = "tests/test_the_gate_overlay_tightens_the_floor_and_never_loosens_it.py"

_OVERLAY = "beeverforge/policy/gate_overlay.py"
_PRESETS = "beeverforge/policy/presets.py"
_MANIFEST = "beeverforge/contracts/manifest.py"
_CLI = "beeverforge/cli.py"
_DOCTOR = "beeverforge/doctor.py"

MUTATIONS = [
    ("the overlay is read and then not merged into the floor",
     _PRESETS,
     "    return gate_overlay.merge_into(base)\n",
     "    return base\n"),
    ("an added gate is filed under its bare role instead of deployment.<role>",
     _OVERLAY,
     '        gates[f"{PREFIX}{role}"] = gate\n',
     '        gates[role] = gate\n'),
    ("a refused overlay falls back to the shipped floor instead of None",
     _OVERLAY,
     '    if resolved.status == "refused":\n        return None\n',
     '    if resolved.status == "refused":\n        return base\n'),
    ("a baseline role may replace its shipped command",
     _OVERLAY,
     '            changed = sorted(k for k in entry if k != "advisory")\n',
     "            changed = []\n"),
    ("a baseline role may keep advisory true as if it were a promotion",
     _OVERLAY,
     '            if entry.get("advisory") is not False:\n',
     "            if False:\n"),
    ("the overlay may drop a shipped protected path instead of adding to it",
     _OVERLAY,
     '            merged["protected_paths"] = [*current_paths,\n'
     '                                         *(p for p in overlay.protected_paths\n'
     '                                           if p not in current_paths)]\n',
     '            merged["protected_paths"] = list(overlay.protected_paths)\n'),
    ("the overlay accepts keys outside validate and protected_paths",
     _OVERLAY,
     '    extra = sorted(str(k) for k in raw if k not in ("validate", "protected_paths"))\n',
     "    extra = []\n"),
    ("a gates.yaml linking out of the overlay directory is read anyway",
     _OVERLAY,
     "    if candidate == resolved or not candidate.is_relative_to(resolved):\n",
     "    if False:\n"),
    ("group or other write bits on the overlay are accepted",
     _OVERLAY,
     "    if mode & _WRITE_BITS:\n",
     "    if False:\n"),
    ("a bundle with a wrong digest is unpacked as if verified",
     _OVERLAY,
     "    if not hmac.compare_digest(actual, digest):\n",
     "    if False:\n"),
    ("a bundle member with an absolute or parent path is accepted",
     _OVERLAY,
     '        if pure.is_absolute() or any(part == ".." for part in pure.parts):\n',
     "        if False:\n"),
    ("a verified bundle is fetched again instead of served from the digest cache",
     _OVERLAY,
     "    if _cache_entry_verified(cached, digest):\n        return cached\n",
     "    if False:\n        return cached\n"),
    ("a cached bundle is trusted without its verification marker",
     _OVERLAY,
     "    if _cache_entry_verified(cached, digest):\n",
     "    if (cached / FILE).is_file():\n"),
    ("a project may declare a deployment.<role> gate itself",
     _MANIFEST,
     "    if reserved:\n",
     "    if False:\n"),
    ("a refused overlay does not stop a CLI command before it runs",
     _CLI,
     '    if state.status == "refused":\n',
     "    if False:\n"),
    ("the doctor reports a refused overlay as a passing line",
     _DOCTOR,
     '    if answer.status == "refused":\n',
     "    if False:\n"),
    ("the gate overlay reads the process environment from a kernel module",
     _OVERLAY,
     "    reference = environ.deployment_setting(ENV_VAR)\n"
     "    kind = environ.deployment_setting(KIND_VAR).lower()\n",
     '    reference = (os.environ.get(ENV_VAR) or "").strip()\n'
     '    kind = (os.environ.get(KIND_VAR) or "").strip().lower()\n',
     "tests/test_kernel_names_no_vendor.py::test_the_kernel_reads_no_environment"),
]
