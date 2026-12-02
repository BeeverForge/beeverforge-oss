"""#740 — `box prove` asks the harness one question on a box that runs an image too.

The container box's proof used to stop at "the {route} route is complete" once the route's
variables were present inside the box. Measured in #740: harness 2.1.309 in the image refused a
`claude setup-token` token under an organisation requirement from its own settings, the proof
said PROVEN, and the first job parked as `agent auth failed`. A variable's presence does not show
the harness accepts it; only an answer does.

WHAT IS PROVEN HERE:

  · a box that runs an image is asked one question, after the route check;
  · a credential the harness refuses fails the proof with the harness's own words, and the remedy
    is about the credential this box carries, not a sign-in on this machine;
  · a vendor or network failure of that question stays advisory;
  · a route already shown missing is not asked — that finding already names the cause.
"""

from __future__ import annotations

import pytest

_REFUSED = ("not signed in — Unable to verify organization for the current authentication token. "
            "This machine requires organization 0000-uuid but the token could not be validated.")


def _probes(**over):
    """A container box whose image stations are green and whose route is complete inside it."""
    from beeverforge.box_prove import Probes

    base = dict(
        honours_image=True,
        resolve_digest=lambda img: "sha256:" + "a" * 64,
        image_platform=lambda img: ("linux", "arm64", "glibc"),
        toolbox_stamp=lambda: {"variant": "linux-arm64-glibc", "harnesses": ["claude"]},
        contract=lambda img: {},
        run_in_box=lambda cmd: (0, ""),
        harness_reachable=lambda: (True, "200"),
        setup_commands=list,
        validate_commands=lambda: {"test": "true"},
        harness_name=lambda: "claude",
        env_in_box=lambda names: {n: "x" for n in names},
        harness_answers=lambda: (True, "READY", ""),
    )
    base.update(over)
    return Probes(**base)


def _answer(proof):
    return next(f for f in proof.findings if f.check == "harness answer")


def test_a_box_that_runs_an_image_asks_the_harness_after_the_route_check():
    from beeverforge.box_prove import prove

    calls = []

    def _answers():
        calls.append(1)
        return True, "READY", ""

    proof = prove("myapp", "an-image", _probes(harness_answers=_answers))

    assert calls == [1]
    checks = [f.check for f in proof.findings]
    assert "harness answer" in checks
    assert checks.index("harness auth") < checks.index("harness answer")
    answer = _answer(proof)
    assert answer.ok and "READY" in answer.message
    assert proof.ok, [f.message for f in proof.findings if not f.ok]


def test_a_credential_the_harness_refuses_fails_the_proof_with_its_own_words():
    from beeverforge.box_prove import prove

    proof = prove("myapp", "an-image", _probes(harness_answers=lambda: (False, _REFUSED, "auth")))

    assert not proof.ok
    failures = proof.failures()
    refused = [f for f in failures if "Unable to verify organization" in f.message]
    assert refused and refused[0].check == "harness answer"
    assert not any("route is complete" in f.message for f in failures)
    assert "sign in" not in refused[0].remedy
    assert "die on the same line" in refused[0].remedy


@pytest.mark.parametrize("cause,detail", [
    ("", "API Error: 529 overloaded_error"),
    ("rate_limit", "the harness is rate limited (resets 2026-09-11T22:00) — usage limit reached"),
])
def test_a_vendor_or_network_failure_stays_advisory_on_a_box_that_runs_an_image(cause, detail):
    from beeverforge.box_prove import prove

    proof = prove("myapp", "an-image", _probes(harness_answers=lambda: (False, detail, cause)))

    answer = _answer(proof)
    assert not answer.ok and answer.advisory
    assert answer in proof.advisories()
    assert answer not in proof.failures()
    assert proof.ok, [f.message for f in proof.failures()]


def test_a_route_missing_its_variables_is_not_asked_on_a_box_that_runs_an_image():
    from beeverforge.box_prove import prove

    calls = []

    def _answers():
        calls.append(1)
        return True, "READY", ""

    proof = prove("myapp", "an-image", _probes(env_in_box=lambda names: {},
                                                harness_answers=_answers))

    assert calls == []
    route = next(f for f in proof.findings if f.check == "harness auth")
    assert not route.ok
    assert not any(f.check == "harness answer" for f in proof.findings)
