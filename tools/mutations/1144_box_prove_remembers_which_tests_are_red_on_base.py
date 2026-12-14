"""#1144, proven by breaking it — `box prove` remembers which tests are red on the base.

THE CLAIMS (each cut below must turn a test red):

  1. A stored set is read only for the commit it was measured at, by its FULL id, so a short and a
     full id of one commit match (`full_commit`, `normalised_commit`, `resolved_commit`).
  2. It is kept per gate, under the gate's name, command and directory — never one merged set —
     and a gate with no entry is rerun.
  3. Only a blocking gate decides whether a set can be stored.
  4. A run that measured nothing leaves the earlier set as it was, but never across an image.
  5. A set measured in another image is not read.
  6. A damaged or absent field reads as absent, and the comparison then reruns.
  7. The card's base is resolved on the HOST, in the clone at `ws.host_path` — on the container box
     `ws.path` is `/work` inside the box — and never in the orchestrator's own directory.

Run: `python tools/mutate.py tools/mutations/1144_box_prove_remembers_which_tests_are_red_on_base.py`
"""

TEST = "tests/test_box_prove_remembers_which_tests_are_red_on_base.py"
PROVE = "beeverforge/box_prove.py"
BASE = "beeverforge/orchestrator/base_red.py"

MUTATIONS = [
    ("a stored set is read for any commit, not only the one it was measured at",
     BASE,
     "proof.red_gates is None or proof.red_commit != commit:",
     "proof.red_gates is None:"),

    ("a set measured in another image is read for this one",
     BASE,
     "        if proof.red_image != box_prove.current_image(proof):\n            return None\n",
     ""),

    ("a short commit id is not resolved, so it never matches the stored full one",
     BASE,
     "    if not _SHORT_SHA.fullmatch(got) or cwd is None or not Path(cwd).is_dir():\n"
     "        return \"\"\n",
     "    return \"\"\n"),

    ("a short commit id with no host checkout is resolved in the process's own directory",
     BASE,
     "    if not _SHORT_SHA.fullmatch(got) or cwd is None or not Path(cwd).is_dir():\n",
     "    if not _SHORT_SHA.fullmatch(got):\n"),

    ("a full commit id is compared with its case as written",
     BASE,
     "    got = (text or \"\").strip().lower()\n    return got if _FULL_SHA",
     "    got = (text or \"\").strip()\n    return got if _FULL_SHA"),

    ("the lookup ignores the gate: any gate's entry answers for the failing one",
     BASE,
     "        entry = stored.get(gate_key(gate.name, gate.command)) if stored is not None else None\n",
     "        entry = (set().union(*stored.values()) if stored else None) "
     "if stored is not None else None\n"),

    ("a gate with no stored entry is read as an empty one instead of rerun",
     BASE,
     "        if entry is not None:\n            on_base = {t for t in tests if test_id(*t) in entry}\n",
     "        if stored is not None:\n"
     "            on_base = {t for t in tests if test_id(*t) in (entry or ())}\n"),

    # NO CUT FOR THE DIRECTORY IN THE KEY: `workdir_of(command)` is a function of the command, so
    # dropping it from `gate_key` changes no key that the command did not already change.

    ("the gate key forgets the gate's name",
     BASE,
     "    return json.dumps([name, command, workdir_of(command)])",
     "    return json.dumps([command, workdir_of(command)])"),

    ("an advisory gate that names no test stops the sets being stored",
     PROVE,
     "        blocking = name not in advisory  # an advisory gate never decides, run or not\n",
     "        blocking = True\n"),

    ("a gate that fails without naming tests leaves the set known",
     PROVE,
     "            else:\n                red_known = False\n",
     "            else:\n                pass\n"),

    ("a passing gate is stored with no entry, so it is rerun instead of read as green",
     PROVE,
     "            if blocking:\n                red[gate_key(name, cmd)] = []\n            continue\n",
     "            continue\n"),

    ("the set is stored with a commit that is not a full id",
     PROVE,
     "        commit = normalised_commit(p.base_commit())\n",
     "        commit = (p.base_commit() or \"\").strip()\n"),

    ("a probe that raises while reading the commit crashes the proof",
     PROVE,
     "    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:\n"
     "        # unknown commit is \"not measured\", never a crash\n",
     "    except KeyError as exc:\n        # unknown commit is \"not measured\", never a crash\n"),

    ("the commit is stored without being resolved by git",
     PROVE,
     "        return resolved_commit(said if isinstance(said, str) else \"\", _in_box)\n",
     "        return said if isinstance(said, str) else \"\"\n"),

    ("a failed run no longer keeps the earlier set",
     PROVE,
     "        if red_gates is None:\n            red_gates, red_commit, red_image = _stored_red_set(path)\n",
     "        if False:\n            red_gates, red_commit, red_image = _stored_red_set(path)\n"),

    ("a failed run in another image carries the earlier set across",
     PROVE,
     "            if red_image != proof.digest:\n",
     "            if False:\n"),

    ("the image the set was measured in is not recorded",
     PROVE,
     "        proof.red_gates, proof.red_commit, proof.red_image = gates, commit, proof.digest\n",
     "        proof.red_gates, proof.red_commit, proof.red_image = gates, commit, \"\"\n"),

    ("a damaged stored set is read as a set",
     PROVE,
     "            and isinstance(commit, str) and commit and isinstance(image, str)):\n",
     "            and isinstance(commit, str)):\n"),

    ("a stored set with no commit is accepted",
     PROVE,
     "isinstance(commit, str) and commit and isinstance(image, str)):",
     "isinstance(image, str)):"),

    ("a base named by branch only is never resolved in the host checkout",
     "beeverforge/orchestrator/machine.py",
     "        pin = ref if getattr(ws, \"base_commit\", None) else "
     "base_red.resolve_in_checkout(ref, host)\n",
     "        pin = ref\n"),

    # 2026-12-14: THE HOST PATH (#1144 review N2). On the container box `ws.path` is `/work`.
    ("the host reads the checkout at the box's own path, not at the host clone",
     "beeverforge/orchestrator/machine.py",
     "        host = getattr(ws, \"host_path\", None) or getattr(ws, \"path\", None)\n",
     "        host = getattr(ws, \"path\", None)\n"),

    ("the box's own path is preferred to the host clone",
     "beeverforge/orchestrator/machine.py",
     "        host = getattr(ws, \"host_path\", None) or getattr(ws, \"path\", None)\n",
     "        host = getattr(ws, \"path\", None) or getattr(ws, \"host_path\", None)\n"),

    ("a branch base is resolved at the box's own path",
     "beeverforge/orchestrator/machine.py",
     "base_red.resolve_in_checkout(ref, host)\n",
     "base_red.resolve_in_checkout(ref, getattr(ws, \"path\", None))\n"),

    ("a short base id is resolved at the box's own path",
     "beeverforge/orchestrator/machine.py",
     "pin, cwd=host))\n",
     "pin, cwd=getattr(ws, \"path\", None)))\n"),

    ("a branch that does not resolve is taken as the proven commit",
     BASE,
     "    return normalised_commit(done.stdout) if done.returncode == 0 else \"\"\n\n\n"
     "def stored_red_set(",
     "    return normalised_commit(done.stdout) or normalised_commit(\"a\" * 40)\n\n\n"
     "def stored_red_set("),
]
