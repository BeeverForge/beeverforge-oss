"""The doctor fails a project no job can clone, proven by letting each case pass again (#937).

Run:  .venv/bin/python tools/mutate.py \\
          tools/mutations/937_the_doctor_sees_a_repository_that_is_not_there.py
"""

TEST = "tests/test_the_doctor_sees_a_repository_that_is_not_there.py"
DOCTOR = "beeverforge/doctor.py"
FAILS = TEST + "::test_a_path_no_job_can_clone_fails_with_the_path_and_the_remedy"
URL = TEST + "::test_a_clone_url_is_not_reported_as_missing_and_is_not_printed"
CONTAINER = TEST + "::test_a_container_warns_about_a_repository_in_its_own_layer"

MUTATIONS = [
    ("THE DEFECT ITSELF: the line is never printed", DOCTOR,
     "    if probes.repo_path:\n", "    if False:\n", FAILS),
    ("the real probes do not ask", DOCTOR,
     "        repo_path=lambda: repo_path_line(project),\n", "", FAILS),
    ("a directory is enough, whether or not git can clone it", DOCTOR,
     "    if not gitowner.is_repository(path):\n", "    if not path.exists():\n", FAILS),
    ("a missing path is called one that is no repository", DOCTOR,
     'if path.exists() else "does not exist")', 'if True else "does not exist")', FAILS),
    ("a clone URL is looked for on this machine", DOCTOR,
     "    if looks_like_a_clone_url(raw):\n        return Finding(\"repo_path\"",
     "    if False:\n        return Finding(\"repo_path\"", URL),
    ("the container's own layer is not mentioned", DOCTOR,
     "if contained and not _on_a_mount(path, mounts) else", "if False else", CONTAINER),
    ("a repository on a volume is warned about", DOCTOR,
     "if contained and not _on_a_mount(path, mounts) else", "if contained else", CONTAINER),
    ("a machine that is no container is warned about", DOCTOR,
     "if contained and not _on_a_mount(path, mounts) else",
     "if not _on_a_mount(path, mounts) else", CONTAINER),
    ("a mount point is compared as text, not as a path", DOCTOR,
     "real.is_relative_to(point) for point", "str(real).startswith(point) for point", CONTAINER),
    ("a table that cannot be read is a warning", DOCTOR,
     '        log.debug("could not read %s (%s)", mounts, exc)\n        return True\n',
     '        log.debug("could not read %s (%s)", mounts, exc)\n        return False\n', CONTAINER),
    ("a mount point with a space in it is not recognised", DOCTOR,
     "lambda m: chr(int(m[1], 8))", "lambda m: m[0]",
     TEST + "::test_a_mount_point_with_a_space_is_read"),
    ("a product with no code yet is told its repository is missing", DOCTOR,
     'NEEDS_THE_CODE = frozenset({"repo_path", "manifest",',
     'NEEDS_THE_CODE = frozenset({"manifest",',
     TEST + "::test_a_product_that_started_before_its_code_gets_no_such_line"),
]
