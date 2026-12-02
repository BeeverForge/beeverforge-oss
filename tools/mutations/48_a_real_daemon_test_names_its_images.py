"""#48: a real-daemon test whose image cannot be had skips, naming the image.

Rows 1-4 cut the shared probe in `tests/one_live_preview.py`; 5-6 cut the two tests (each stops
naming its image, so it runs `docker run` on a machine without it); 7-8 cut the guard over
`_real_daemon_tests()` and the debian test's place in it. Each reads `N failed`.
"""

TEST = "tests/test_a_real_daemon_test_skips_naming_the_image_it_cannot_have.py"
LIVE = "tests/one_live_preview.py"
CI = "tests/test_ci_runs_every_test_exactly_once.py"
REACHES = "tests/test_a_preview_reaches_nothing_of_the_host.py"
INSTALL = "tests/test_the_end_to_end_install_is_a_script_the_suite_can_run.py"

MUTATIONS = [
    ("an image the daemon has is pulled anyway", LIVE,
     "        if run([\"docker\", \"image\", \"inspect\", image], env=env, timeout=60).returncode == 0:\n"
     "            continue\n", ""),
    ("a pull that fails no longer names the image", LIVE,
     "            return f\"`{image}` could not be pulled on this daemon: {_tail(pulled)}\"",
     "            return f\"an image could not be pulled on this daemon: {_tail(pulled)}\""),
    ("under TEST_REQUIRE_DOCKER a missing image skips instead of failing", LIVE,
     "        pytest.fail(probe.why)\n", "        pytest.skip(probe.why)\n"),
    ("the probe is asked again on every call", LIVE,
     "    if images not in _ASKED:\n", "    if True:\n"),
    ("the reaches-nothing test no longer asks for its image", REACHES,
     "    require_images(compose.UTILITY_IMAGE)\n", ""),
    ("the install-container test no longer asks for its image", INSTALL,
     "    require_images(CONTAINER_IMAGE)\n", ""),
    ("the image guard accepts a real-daemon test that names none", CI,
     "and node.name in daemon and not module_names and not _names_its_images(node))",
     "and False)", CI),
    ("the guard no longer sees the install-container test as a real-daemon test", CI,
     " or \"_HAS_DOCKER_DAEMON\" in ast.unparse(d))", ")", CI),
]
