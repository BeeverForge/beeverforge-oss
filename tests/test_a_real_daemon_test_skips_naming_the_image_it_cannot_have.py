"""#48 — a real-daemon test whose image cannot be had here skips, naming the image.

CONTRIBUTING: anything outside the clone makes a test SKIP at run time. Two tests ran real
containers under only a daemon check and failed at `docker run` on a machine that could not pull
`alpine:3` or `debian:12-slim` (rate-limited, air-gapped). They now ask `require_images` first, the
one probe every real-daemon test shares (`tests/one_live_preview.py`); where `TEST_REQUIRE_DOCKER`
is set (CI's integration job) they fail with the same sentence instead of skipping. No daemon is
needed here: docker is a fake that answers what a machine without the image answers.
"""

from __future__ import annotations

import subprocess

import pytest

from beeverforge.adapters.preview import compose
from tests import one_live_preview as live
from tests import (
    test_a_preview_reaches_nothing_of_the_host as reaches_nothing,
)
from tests import (
    test_the_end_to_end_install_is_a_script_the_suite_can_run as install,
)


class Docker:
    """A daemon that has `have` loaded and can pull `pullable`; every call is kept."""

    def __init__(self, have=(), pullable=()):
        self.have, self.pullable, self.calls = set(have), set(pullable), []

    def __call__(self, argv, *, env=None, timeout=60):
        self.calls.append(list(argv))
        verb, image = argv[1:3], argv[-1]
        if verb == ["image", "ls"]:
            return subprocess.CompletedProcess(argv, 0, "\n".join(sorted(self.have)), "")
        if verb == ["image", "inspect"]:
            return subprocess.CompletedProcess(argv, 0 if image in self.have else 1, "", "")
        if argv[1] == "pull":
            if image in self.pullable:
                self.have.add(image)
                return subprocess.CompletedProcess(argv, 0, "", "")
            return subprocess.CompletedProcess(argv, 1, "", "toomanyrequests: rate limit")
        if verb == ["image", "rm"]:
            return subprocess.CompletedProcess(argv, 0, "", "")
        raise AssertionError(f"a test of the probe ran `{argv}`")


@pytest.fixture
def daemon(monkeypatch):
    fake = Docker()
    monkeypatch.setattr(live, "_docker", fake)
    monkeypatch.setattr(live, "_ASKED", {})
    monkeypatch.delenv("TEST_REQUIRE_DOCKER", raising=False)
    return fake


TESTS = [
    pytest.param(reaches_nothing.test_on_a_real_engine_a_unit_network_reaches_nothing_of_the_host,
                 compose.UTILITY_IMAGE, id="reaches-nothing"),
    pytest.param(install.test_the_container_the_job_builds_has_docker_and_no_python,
                 install.CONTAINER_IMAGE, id="install-container"),
]


# ── the shared probe ───────────────────────────────────────────────────────────────────────────

def test_images_the_daemon_has_are_not_pulled():
    fake = Docker(have={"alpine:3"})

    probe = live.images_can_be_had(("alpine:3",), fake)

    assert probe.ok and not any(c[1] == "pull" for c in fake.calls)


def test_only_the_missing_image_is_pulled_and_is_reported_as_brought():
    fake = Docker(have={"alpine:3"}, pullable={"debian:12-slim"})

    probe = live.images_can_be_had(("alpine:3", "debian:12-slim"), fake)

    assert probe.ok and probe.brought == {"debian:12-slim"}
    assert [c for c in fake.calls if c[1] == "pull"] == [["docker", "pull", "debian:12-slim"]]


def test_an_image_that_cannot_be_pulled_is_named_in_the_sentence():
    probe = live.images_can_be_had(("alpine:3",), Docker())

    assert not probe.ok and "`alpine:3` could not be pulled" in probe.why
    assert "rate limit" in probe.why


def test_a_docker_that_cannot_be_run_says_which_images_it_was_asked_for():
    def broken(argv, *, env=None, timeout=60):
        raise FileNotFoundError("docker")

    probe = live.images_can_be_had(("alpine:3",), broken)

    assert not probe.ok and "alpine:3" in probe.why


def test_the_s1_probe_pulls_through_the_same_helper(monkeypatch):
    asked = []
    monkeypatch.setattr(live, "_pull_the_missing", lambda images, run, env: asked.append(images)
                        or "`postgres:16` could not be pulled on this daemon: x")

    probe = live.probe_the_s1_build(Docker())

    assert not probe.ok and asked == [(live.PULLED, *live.BUILT_FROM.values())]


def test_asking_for_no_image_is_refused(daemon):
    with pytest.raises(ValueError, match="no image"):
        live.require_images()


def test_the_daemon_is_asked_once_per_set_of_images(daemon):
    for _ in range(2):
        with pytest.raises(pytest.skip.Exception):
            live.require_images("alpine:3")

    assert sum(1 for c in daemon.calls if c[1:3] == ["image", "inspect"]) == 1


# ── the two tests ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("real_test, image", TESTS)
def test_without_the_image_and_without_the_switch_the_test_skips_naming_it(daemon, real_test,
                                                                          image):
    with pytest.raises(pytest.skip.Exception) as caught:
        real_test()

    assert f"`{image}` could not be pulled" in str(caught.value)
    assert not any(c[1] == "run" for c in daemon.calls), "a container was run without its image"


@pytest.mark.parametrize("real_test, image", TESTS)
def test_under_the_switch_a_missing_image_fails_the_test_with_the_same_sentence(
        daemon, monkeypatch, real_test, image):
    monkeypatch.setenv("TEST_REQUIRE_DOCKER", "1")

    # a skip passes through `pytest.raises(Failed)` and is reported skipped, in a green run
    with pytest.raises((pytest.fail.Exception, pytest.skip.Exception)) as caught:
        real_test()

    assert caught.type is pytest.fail.Exception, "the switch is set and the test skipped"
    assert f"`{image}` could not be pulled" in str(caught.value)
