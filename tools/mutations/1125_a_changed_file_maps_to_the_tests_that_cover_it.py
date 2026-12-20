"""Proven by breaking it — the map from a changed file to the tests that cover it (#1125, #1124).

One map for an agent's own test runs and for the check of a repair. It may choose too much. What it
must never do is answer for a file it cannot place, or read what is not the project's own text.
"""

TEST = "tests/test_a_changed_file_maps_to_the_tests_that_cover_it.py"

M = "beeverforge/orchestrator/scoped_tests.py"

MUTATIONS = [
    ("a file that is not Python is passed over", M,
     "            return None\n        modules = ",
     "            continue\n        modules = "),
    ("a `conftest.py` is placed like a module", M,
     ' or posixpath.basename(path) == "conftest.py":', ":"),
    ("a module no test names is passed over", M,
     "        elif not covering:\n            return None\n", ""),
    ("nothing left to run is an answer", M,
     "    return sorted(chosen) or None\n", "    return sorted(chosen)\n"),
    ("a relative import is not read", M,
     "above = package[:len(package) - node.level + 1] if node.level else []", "above = []"),
    ("a name taken from a package is not read", M,
     '{base} | {f"{base}.{alias.name}" for alias in node.names}', "{base}"),
    ("a name in a string is not read", M,
     "                names.add(node.value)\n", "                pass\n"),
    ("a test named for the file does not cover it", M,
     " | tests.named_for(path)\n", "\n"),
    ("a changed test does not cover itself", M,
     "            covering |= {path} & set(tests.files)\n", "            pass\n"),
    ("a package is covered by its own name alone", M,
     "            if names is None or any(n == m or n.startswith(m + \".\") for n in names",
     "            if names is None or any(n == m for n in names"),
    ("a lone name of the standard library is taken for the project's", M,
     "    return endings - set(_STANDARD)\n", "    return endings\n"),
    ("a test that does not parse covers nothing", M,
     "            if names is None or any(", "            if names is not None and any("),
    ("a link is read", M,
     "        if not stat.S_ISREG(held.st_mode) or held.st_size > _MOST_BYTES:\n",
     "        if held.st_size > _MOST_BYTES:\n"),
    ("a file of any length is read", M,
     "_MOST_BYTES = 2_000_000\n", "_MOST_BYTES = 2_000_000_000\n"),
    ("a file that is not read covers nothing", M,
     "            if text is not None and not any(", "            if not text or not any("),
    ("a virtual environment is read", M,
     '                          and not os.path.exists(os.path.join(folder, d, "pyvenv.cfg")))',
     "                          )"),
    ("the docstring sends an unplaceable file to the whole suite", M,
     "file names) has no answer, None; the plugin then refuses the run with `no test file is "
     "known to\ncover ...` and runs nothing.",
     "file names) has no answer, None, and the caller runs everything."),
]
