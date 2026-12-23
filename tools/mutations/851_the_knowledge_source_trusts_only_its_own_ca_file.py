"""The knowledge source trusts a CA file of its own, and every claim about that trust is cut.

Run:  .venv/bin/python tools/mutate.py \
      tools/mutations/851_the_knowledge_source_trusts_only_its_own_ca_file.py

What each row breaks, one at a time: the CA file reaches the row's context; the process's own roots
stay beside it; an unset setting still trusts what it did today; a missing/unreadable file, a file
with no certificate, a private key beside its certificate, and an oversized file are each refused
naming the setting; the row is built with the check, so the turn says so in one line; no other
client of the process trusts the file; and the doctor checks the file, trusts it in its health
probe, and names the file it trusts without its contents, on its green line and on a failed health
check.
"""

TEST = "tests/test_the_product_role_reads_beeverforge_knowledge_when_switched_on.py"
SERVICE = "beeverforge/adapters/knowledge_source/service.py"
DOCTOR = "beeverforge/doctor.py"

_TRUSTED = TEST + "::test_a_ca_file_is_trusted_for_the_knowledges_address_after_the_system_roots"
_REFUSED = (TEST + "::test_a_ca_file_that_cannot_be_used_is_refused_naming_the_setting_never_its_"
                   "contents")
_UNSET = TEST + "::test_unset_the_row_trusts_the_process_store_it_always_trusted"
_TURN = (TEST + "::test_a_refused_ca_file_leaves_the_turn_with_knowledge_off_and_one_line_naming_"
                 "the_setting")
_ALONE = TEST + "::test_the_forges_and_the_models_clients_refuse_a_certificate_the_ca_file_signed"
_DOCTOR_NAMES = TEST + "::test_the_doctor_names_the_ca_file_it_trusts_and_never_its_contents"
_DOCTOR_REFUSED = TEST + "::test_the_doctor_fails_the_line_for_a_refused_ca_file_naming_the_setting"
_DOCTOR_FAILED = TEST + "::test_the_doctor_names_the_ca_file_it_trusted_when_the_health_check_fails"

MUTATIONS = [
    # ── the row's own trust ─────────────────────────────────────────────────────────────────────
    ("the CA file is validated but not loaded into the row's trust store",
     SERVICE,
     '        context.load_verify_locations(cadata=pem.decode("ascii"))\n',
     "        pass\n",
     _TRUSTED),
    ("the CA file replaces the process's roots instead of standing after them",
     SERVICE,
     "    context = httpx.create_ssl_context(verify=True)\n",
     "    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)\n"
     "    context.verify_mode = ssl.CERT_REQUIRED\n"
     "    context.check_hostname = True\n",
     _TRUSTED),
    ("unset, the row still opens a CA file and refuses every turn",
     SERVICE,
     "    if not named:\n        return None\n",
     '    if named is None:\n        return None\n',
     _UNSET),

    # ── the file is read and checked when the row is built ──────────────────────────────────────
    ("a missing or unreadable CA file is treated as if unset",
     SERVICE,
     '    except OSError as exc:\n'
     '        raise NotAsked(f"{CA_FILE_ENV} names a file that cannot be read "\n'
     '                       f"({type(exc).__name__}): give a PEM file of CA certificates")'
     ' from None\n',
     "    except OSError as exc:\n        return None\n",
     _REFUSED),
    ("a file holding no certificate is accepted as a trust store",
     SERVICE,
     '    except (ssl.SSLError, UnicodeDecodeError, ValueError):\n'
     '        raise NotAsked(f"{CA_FILE_ENV} holds no certificate: give a PEM file of CA '
     'certificates"\n'
     '                       ) from None\n',
     "    except (ssl.SSLError, UnicodeDecodeError, ValueError):\n        return None\n",
     _REFUSED),
    ("a private key beside its certificate is trusted rather than refused",
     SERVICE,
     "    if _PRIVATE_KEY_PEM.search(pem):\n",
     "    if False and _PRIVATE_KEY_PEM.search(pem):\n",
     _REFUSED),
    ("a CA file larger than the row reads is not refused for its size",
     SERVICE,
     "    if len(pem) > MAX_CA_FILE_BYTES:\n"
     '        raise NotAsked(f"{CA_FILE_ENV} names a file larger than {MAX_CA_FILE_BYTES} bytes: '
     'give "\n'
     '                       f"a PEM file of CA certificates") from None\n',
     "    if len(pem) > MAX_CA_FILE_BYTES:\n        pass\n",
     _REFUSED),
    ("the row is built without reading the CA file, so the turn is not told",
     SERVICE,
     "        verify = _verify()\n        token_env = registry.token_env_of(project)\n",
     "        verify = None\n        token_env = registry.token_env_of(project)\n",
     _TURN),
    ("the row checks the CA file but gives its client the process default instead",
     SERVICE,
     "                                  verify=self._verify if self._verify is not None "
     "else True\n",
     "                                  verify=True\n",
     _TRUSTED),

    # ── no other client of the process trusts it ────────────────────────────────────────────────
    ("the CA file is made process-wide through SSL_CERT_FILE, so the forge and model trust it",
     SERVICE,
     "    context = httpx.create_ssl_context(verify=True)\n",
     '    os.environ["SSL_CERT_FILE"] = named\n'
     "    context = httpx.create_ssl_context(verify=True)\n",
     _ALONE),

    # ── the doctor ──────────────────────────────────────────────────────────────────────────────
    ("the doctor does not check the CA file and says green over a private key",
     DOCTOR,
     "    try:\n        verify = knowledge._verify()\n    except NotAsked as exc:\n"
     '        return (False, f"{name} is switched on, and {exc}",\n'
     '                f"fix {knowledge.CA_FILE_ENV}, or unset it")\n',
     "    verify = None\n",
     _DOCTOR_REFUSED),
    ("the doctor's health check ignores the CA file it names",
     DOCTOR,
     "                          verify=verify if verify is not None else True) as client:\n",
     "                          verify=True) as client:\n",
     _DOCTOR_NAMES),
    ("the doctor's line does not name the CA file it trusts",
     DOCTOR,
     '    trusted = (f"; it trusts the CA certificates in `{ca_file}` ({knowledge.CA_FILE_ENV})"\n'
     '               if ca_file else "")\n',
     '    trusted = ""\n',
     _DOCTOR_NAMES),
    ("the doctor's failed health check leaves the CA file and its setting out of the line and "
     "remedy",
     DOCTOR,
     '    if answered != 200:\n'
     '        return (False, f"{name} at {url} did not answer its health check ({answered})'
     '{trusted}",\n'
     '                f"check {knowledge.URL_ENV}, and that this machine may reach that address"\n'
     '                + (f", and that `{ca_file}` ({knowledge.CA_FILE_ENV}) signs its certificate"\n'
     '                   if ca_file else ""))\n',
     '    if answered != 200:\n'
     '        return (False, f"{name} at {url} did not answer its health check ({answered})",\n'
     '                f"check {knowledge.URL_ENV}, and that this machine may reach that address")\n',
     _DOCTOR_FAILED),
]
