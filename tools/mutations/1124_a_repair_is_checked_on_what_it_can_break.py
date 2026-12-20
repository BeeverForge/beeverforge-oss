"""Proven by breaking it — a repair is checked on few tests, and the whole gates decide (#1124).

  1. After a repair the gate runs the failed tests and those of the changed files, and no more.
  2. A green there is no verdict: the whole gates run once, and their red goes back to a repair.
  3. What cannot be told runs everything: a file with no place in the map, a command that cannot be
     rewritten, a gate that names no test.
  4. The command keeps the gate's own options and stays inside the gate's own tests.
  5. The default budget is five.
  6. The card's note names the failed test even when pytest prints long explanations on CI.
"""

TEST = "tests/test_a_repair_is_checked_on_what_it_can_break.py"

MACHINE = "beeverforge/orchestrator/machine.py"
MANIFEST = "beeverforge/contracts/manifest.py"
GATE = "beeverforge/orchestrator/scoped_gate.py"

MUTATIONS = [
    # ── 1: what runs after a repair ───────────────────────────────────────────────────────────
    ("every repair is followed by the whole suite, as it was", MACHINE,
     "        scoped, got = self._what_a_repair_can_change(ws, compared), []\n",
     "        scoped, got = None, []\n"),
    ("the tests of the changed files are not run", MACHINE,
     "failed=last.failed[name], covering=covering,", "failed=last.failed[name], covering=[],"),
    ("the failed tests are not run", MACHINE,
     "failed=last.failed[name], covering=covering,", "failed=(), covering=covering,"),
    ("the files of the whole change are asked about, not the repair's", MACHINE,
     'f"{last.head} HEAD --")', 'f"{getattr(ws, \'base_commit\', None)} HEAD --")'),
    ("the gates that stay green are run in the scoped check", MACHINE,
     "            if scoped is not None and name not in scoped:\n                continue\n", ""),
    ("the agent is not told the run was of some tests", MACHINE,
     'return f", on {len(v.ran_only)} of its tests and test files" if v.ran_only else ""',
     'return ""'),

    # ── 2: the verdict ────────────────────────────────────────────────────────────────────────
    ("a green scoped check is the verdict", MACHINE,
     "            if known and not _never_ran(got) and all(named.values()):\n",
     "            if (known or not red) and not _never_ran(got) and all(named.values()):\n"),
    ("a red the whole gates never saw spends the repairs", MACHINE,
     "                     if not v.ran_only or named[v.name] & self._whole_run.failed[v.name]]\n",
     "                     ]\n"),
    ("red only on what the base fails too ends on the scoped check", MACHINE,
     "                if not needs and not (again and again.settled):\n",
     "                if True:\n"),
    ("a scoped run is taken for a whole one", MACHINE,
     "        if scoped is None:\n            self._whole_run = ",
     "        if True:\n            self._whole_run = "),

    # ── 3: it fails closed ────────────────────────────────────────────────────────────────────
    ("a file the map cannot place is passed over", MACHINE,
     "            if rc != 0 or covering is None:\n                return None\n",
     "            covering = covering or []\n"),
    ("a check of few tests the box cannot run fails the job", MACHINE,
     "            except Exception as exc:  # it only ever saves time",
     "            except ZeroDivisionError as exc:  # it only ever saves time"),
    ("a map that raises parks the job", MACHINE,
     "        except Exception as exc:  # unknown is \"run everything\", as before this existed\n",
     "        except KeyError as exc:\n"),
    ("a gate with no scoped form is left out of the check", MACHINE,
     "        return scoped if all(scoped[name] for name in last.failed) else None\n",
     "        return scoped\n"),
    ("a gate that runs no pytest is run twice", MACHINE,
     "                  if base_red.runner_of(v.command)}\n        if not failed or not all",
     "                  if base_red.runner_of(v.command)}\n        if not all"),

    # ── 4: the command ────────────────────────────────────────────────────────────────────────
    ("what follows the pytest is run with the tests' names", GATE,
     "    if _EXPANDS.search(after):\n", "    if False:\n"),
    ("a gate that leaves the tree is rewritten", GATE,
     "    if where is None or len(found) != 1:\n", "    if len(found) != 1:\n"),
    ("the second pytest of a command is not seen", GATE,
     "len(found) != 1:\n", "not found:\n"),
    ("an option nobody knows is guessed at", GATE,
     '[nrpmkWo].+)", word)):\n            return None\n',
     '[nrpmkWo].+)", word)):\n            pass\n'),
    ("the gate's own paths stay beside the tests", GATE,
     "            paths.append(posixpath.normpath(word))\n",
     "            paths.append(posixpath.normpath(word))\n            options.append(word)\n"),
    ("a test outside the gate's paths is run", GATE,
     "    files = {f for f in files if _inside(f, within)}\n", ""),
    ("the project's test paths are not read", GATE,
     "    within = paths or _testpaths(configured)\n", "    within = paths\n"),
    ("a config above the gate's folder is not read", GATE,
     "    configured = _configuration(*folders)\n",
     "    configured = _configuration(folder)\n"),
    ("a config that is not a plain file is passed over", GATE,
     "            if os.path.lexists(folder / name) and text is None:\n"
     "                return None\n",
     "            if False:\n"
     "                return None\n"),
    ("test paths that cannot be read are none", GATE,
     "        except (tomllib.TOMLDecodeError, configparser.Error, AttributeError):\n"
     "            return None\n",
     "        except (tomllib.TOMLDecodeError, configparser.Error, AttributeError):\n"
     "            return []\n"),
    ("a few tests are asked for the coverage of all", GATE,
     '        options.append("--no-cov")', '        pass'),
    ("the gate's own coverage options are kept", GATE,
     '        if not word.startswith(("--cov", "--no-cov")):\n', "        if True:\n"),
    ("a parameter set is named as the gate printed it", GATE,
     "{name.partition('[')[0]}", "{name}"),
    ("a test whose file is gone is named", GATE,
     "if file not in files and (folder / file).is_file()})", "if file not in files})"),
    ("a test the base fails too is run", GATE,
     "    left_out = set(not_owed)\n", "    left_out = set()\n"),
    ("a folder's gate is given the paths of the root", GATE,
     '    files = {posixpath.relpath(f, where or ".") for f in covering\n',
     "    files = {f for f in covering\n"),
    ("no length is too long", GATE,
     " if len(whole) <= _LONGEST else None", ""),

    # ── 5: the budget ─────────────────────────────────────────────────────────────────────────
    ("the pipeline ceiling still counts two repairs while the manifest allows five",
     "beeverforge/adapters/sandbox/timeouts.py", "_REPAIRS = 5\n", "_REPAIRS = 2\n",
     "tests/test_one_attempt_of_a_job_works_at_a_time.py::"
     "test_the_ceiling_is_the_sum_of_the_walls_the_run_really_gives_its_steps"),
    ("the default budget is two", MANIFEST,
     "repair_max_attempts: int = Field(5, ge=0, le=10)",
     "repair_max_attempts: int = Field(2, ge=0, le=10)"),

    # ── 6: the note names the failed test ────────────────────────────────────────────────────
    ("the room for the note's tail drops the line that names the failed test", MACHINE,
     "    room = _GATE_TAIL_CHARS - len(lines)\n"
     "    while len(lines) > 1 and sum(len(ln) for ln in lines) > room:\n"
     "        widest = max(range(len(lines)), key=lambda i: len(lines[i]))\n"
     "        lines[widest] = lines[widest][:-1]\n",
     "    while len(lines) > 1 and sum(len(ln) + 1 for ln in lines) > _GATE_TAIL_CHARS:\n"
     "        lines.pop(0)\n"),
]
