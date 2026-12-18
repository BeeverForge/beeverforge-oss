"""The step-up hook's guards, each broken once (#1230, part 1 of #42).

Run:  .venv/bin/python tools/mutate.py tools/mutations/1230_a_provider_can_ask_the_person_again.py

`ask_step_up` is the port's promise that a step-up is a result, never an exception and never a
guess: no hook is `None`, and everything else that is not a `StepUp` (a raise, `None`, `True`, a
dict) is `refused` with a reason. The two providers carry their own guards: the local row checks
the password against the people store, the OIDC row reads `auth_time` from a verified id_token of
the same person, and the login request can carry `max_age`.

Two cuts are left out on purpose, because the code fails closed without them and no test can
tell them apart: dropping `or not attempt` (an empty password then reaches the salted comparison,
which refuses it) and dropping the `claims` refusal in `OidcIdentity.step_up` (a refusal sentence
then reaches `_subject`, which raises, and the provider's own `except` refuses it).
"""

TEST = "tests/test_a_provider_can_ask_the_person_again.py"

BASE = "beeverforge/identity/base.py"
LOCAL = "beeverforge/identity/local.py"
OIDC = "beeverforge/identity/oidc.py"


def _t(name: str) -> str:
    return f"{TEST}::{name}"


NOT_A_STEP_UP = _t("test_a_hook_that_answers_anything_but_a_step_up_is_refused_never_taken_"
                   "for_absent")
RAISES = _t("test_a_hook_that_raises_is_refused_with_the_exception_named_never_approved")
ABSENT = _t("test_a_provider_without_step_up_still_works_and_the_hook_is_absent")

MUTATIONS = [
    # ── the port: ask_step_up ────────────────────────────────────────────────────────────────
    ("THE DEFECT of finding 1: a hook's None, True or dict is handed back unchecked", BASE,
     "    if not isinstance(got, StepUp):\n", "    if False:\n", NOT_A_STEP_UP),

    ("a hook's wrong answer is refused without naming what it was", BASE,
     'f"({type(got).__name__})", within=within)', '"", within=within)', NOT_A_STEP_UP),

    ("THE DEFECT of finding 2: a hook that raises escapes ask_step_up", BASE,
     "    except Exception as exc:  # a provider's failure is a refusal, never an approval\n",
     "    except ZeroDivisionError as exc:  # cut\n", RAISES),

    ("a hook that raises is approved", BASE,
     '        return refused(f"the identity provider could not check ({type(exc).__name__})",\n'
     "                       within=within)\n",
     '        return StepUp(SATISFIED, "", 0, within)\n', RAISES),

    ("a hook that raises is refused without naming the exception", BASE,
     'could not check ({type(exc).__name__})"', 'could not check"', RAISES),

    ("a provider with no hook is no longer told apart from a failing one", BASE,
     "    if hook is None:\n        return None\n", "", ABSENT),

    # ── the local row ────────────────────────────────────────────────────────────────────────
    ("a wrong password is accepted", LOCAL,
     "            if not _password_matches(attempt, person.password_hash):\n",
     "            if False:\n",
     _t("test_local_a_wrong_or_missing_password_is_refused_with_a_reason")),

    ("the store's salted comparison is swapped for a plain equality", LOCAL,
     "            if not _password_matches(attempt, person.password_hash):\n",
     "            if not hash_password(attempt) == person.password_hash:\n",
     _t("test_local_a_correct_password_is_satisfied")),

    ("an unknown person is satisfied", LOCAL,
     '                hash_password("x")  # burn the time a real check would, so these are not '
     'told apart\n                return refused("the password was not accepted", within=within)\n',
     '                hash_password("x")  # cut\n'
     '                return StepUp(SATISFIED, "", 0, within)\n',
     _t("test_local_an_unknown_person_is_refused_like_a_wrong_password")),

    ("a satisfied answer does not carry the moment of proof", LOCAL,
     'return StepUp(SATISFIED, "", int(self._now()), within)',
     'return StepUp(SATISFIED, "", 0, within)',
     _t("test_local_a_correct_password_is_satisfied")),

    ("a people store that fails raises out of the provider", LOCAL,
     "        except Exception as exc:\n"
     '            log.warning("the local identity provider could not re-check a person (%s)",\n',
     "        except ZeroDivisionError as exc:\n"
     '            log.warning("the local identity provider could not re-check a person (%s)",\n',
     _t("test_local_a_store_that_fails_is_refused_never_raised")),

    # ── the OIDC row ─────────────────────────────────────────────────────────────────────────
    ("another person's token satisfies the step-up", OIDC,
     "            if who is None or who.id != subject.id:\n", "            if who is None:\n",
     _t("test_oidc_no_auth_time_a_bad_token_or_another_person_is_refused")),

    ("an auth_time of True is read as a number", OIDC,
     "            if isinstance(auth_time, bool) or not isinstance(auth_time, int | float):\n",
     "            if not isinstance(auth_time, int | float):\n",
     _t("test_oidc_an_auth_time_that_is_not_a_number_or_in_the_future_is_refused")),

    ("an auth_time in the future is satisfied", OIDC,
     "            if auth_time > now + LEEWAY_SECONDS:\n", "            if False:\n",
     _t("test_oidc_an_auth_time_that_is_not_a_number_or_in_the_future_is_refused")),

    ("an auth_time older than the window is satisfied", OIDC,
     "            if now - auth_time > within:\n", "            if False:\n",
     _t("test_oidc_an_auth_time_older_than_the_window_is_expired")),

    ("a failure inside the OIDC check raises out of the provider", OIDC,
     "        except Exception as exc:\n"
     '            log.warning("the OIDC identity provider could not re-check a person (%s)",\n',
     "        except ZeroDivisionError as exc:\n"
     '            log.warning("the OIDC identity provider could not re-check a person (%s)",\n',
     _t("test_oidc_a_failure_inside_the_check_is_refused_never_raised")),

    ("the login request never carries max_age", OIDC,
     "        if max_age is not None:\n", "        if False:\n",
     _t("test_oidc_the_request_to_the_issuer_carries_max_age")),
]
