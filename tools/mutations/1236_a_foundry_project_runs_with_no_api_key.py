"""A Claude Code project on Foundry runs with no API key (#1236), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/1236_a_foundry_project_runs_with_no_api_key.py
(never under `timeout`: a run killed mid-cut leaves a mutant in the tree.)

The worker mints an Entra ID token for the Foundry audience from its machine's identity or its `az`
login, and hands a box that token for one pass. The claims, each a group of rows:

  1. the token is the Foundry audience's, asked of the platform identity first (with no proxy, the
     metadata header and the user-assigned identity's client id) and of the login second, and held
     and renewed ahead of its expiry;
  2. only a project that NAMES the token is handed one, and a value the operator supplies or a name
     the store refuses is never replaced by a minted token: in the container box, in the worktree
     box and when a remote box is launched, which launches nothing when no identity answers;
  3. a pass never outlives its token, says so at its wall, and says nothing when it ends on its own;
  4. the box is handed no variable the machine's identity is read from, and no other project's
     worktree box receives the token;
  5. the doctor asks whether a box reaches the identity of a project that chose it, and proves the
     token the worker mints (or says why it cannot), and a Foundry worker with no key is not a
     worker with no credential;
  6. the route says which credential it takes, carries the token's name only for a project that
     chose it, and the proofs name the credential and the repair of each refusal.
"""

TEST = "tests/test_a_foundry_project_runs_with_no_api_key.py"
ROUTE_TEST = "tests/test_the_route_reports_the_foundry_credential_in_use.py"
DENY_TEST = "tests/test_the_environment_carries_the_products_name.py"

FOUNDRY = "beeverforge/adapters/credential/foundry.py"
CONTAINER = "beeverforge/adapters/sandbox/container.py"
WORKTREE = "beeverforge/adapters/sandbox/worktree.py"
CREDENTIALS = "beeverforge/credentials.py"
CLAUDE = "beeverforge/adapters/agent/claude_code.py"
DOCTOR = "beeverforge/doctor.py"
ROUTES = "beeverforge/adapters/agent/routes.py"
PROVE = "beeverforge/box_prove.py"
READINESS = "beeverforge/onboarding/readiness.py"
REGISTRY = "beeverforge/adapters/agent/registry.py"
PREFLIGHT = "beeverforge/preflight.py"

_CUTS = [
    # 1. the token
    ("the identity is asked for another audience", FOUNDRY,
     'query = {"api-version": IMDS_API_VERSION, "resource": AUDIENCE}',
     'query = {"api-version": IMDS_API_VERSION, "resource": "https://cognitiveservices.azure.com"}'),
    ("the login is asked for another resource", FOUNDRY,
     '["az", "account", "get-access-token", "--resource", AUDIENCE, "-o", "json"]',
     '["az", "account", "get-access-token", "--resource", "https://management.azure.com", '
     '"-o", "json"]'),
    ("the identity's request goes through the worker's proxy", FOUNDRY,
     "opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))",
     "opener = urllib.request.build_opener()"),
    ("the identity's request carries no metadata header", FOUNDRY,
     'headers={"Metadata": "true"})',
     "headers={})"),
    ("a user-assigned identity is never named", FOUNDRY,
     "    if client_id:\n        query[\"client_id\"] = client_id\n",
     "    if False:\n        query[\"client_id\"] = client_id\n"),
    ("the client id is never read from the environment", FOUNDRY,
     'client_id = (os.environ.get(CLIENT_ID_ENV) or "").strip()',
     'client_id = ""'),
    ("the login is asked before the identity", FOUNDRY,
     "for source, mint in ((IDENTITY, lambda: _identity_mint(client_id)), (LOGIN, _login_mint)):",
     "for source, mint in ((LOGIN, _login_mint), (IDENTITY, lambda: _identity_mint(client_id))):"),
    ("a login's token with no expiry is held for ever", FOUNDRY,
     "    return token, expires or _expiry_in(token)\n\n\ndef _expiry_in",
     "    return token, expires or 1e18\n\n\ndef _expiry_in"),
    ("an identity's token with no expiry is held for ever", FOUNDRY,
     "    return token, expires or _expiry_in(token)\n\n\ndef _login_mint",
     "    return token, expires or 1e18\n\n\ndef _login_mint"),
    ("a token is held until it expires, with no margin", FOUNDRY,
     "_HELD = ShortLivedToken(lambda: _mint(), margin=MARGIN_SECONDS)",
     "_HELD = ShortLivedToken(lambda: _mint(), margin=0)"),
    ("a failed login is read as a token", FOUNDRY,
     '    if done.returncode != 0:\n        log.debug("`az account get-access-token` exited %s", '
     'done.returncode)\n        return None\n',
     ""),
    ("the token's expiry is never read", FOUNDRY,
     "    parts = (token or \"\").split(\".\")\n    if len(parts) != 3:\n        return None\n",
     "    return None\n    parts = (token or \"\").split(\".\")\n"),
    ("a machine that answered nothing is asked again at every command", FOUNDRY,
     "    if time.time() < _FAILED_AT + RETRY_SECONDS:\n        return None\n",
     ""),
    ("a machine that answered nothing is never asked again", FOUNDRY,
     "    if time.time() < _FAILED_AT + RETRY_SECONDS:\n        return None\n",
     "    if _FAILED_AT:\n        return None\n"),
    ("a machine that answered nothing is not remembered", FOUNDRY,
     "    _FAILED_AT = time.time()\n    return None\n",
     "    return None\n"),
    ("the source that answered is not remembered", FOUNDRY,
     "            _SOURCE = source\n",
     "            pass\n"),

    # 2. only a project that names the token is handed one
    ("the container box hands a minted token to a project that did not name it", CONTAINER,
     "        if (foundry.AUTH_TOKEN_ENV in self.extra_env and "
     "foundry.AUTH_TOKEN_ENV not in seen\n",
     "        if (foundry.AUTH_TOKEN_ENV not in seen\n"),
    ("the container box mints over a token the operator supplies", CONTAINER,
     "        if (foundry.AUTH_TOKEN_ENV in self.extra_env and "
     "foundry.AUTH_TOKEN_ENV not in seen\n",
     "        if (foundry.AUTH_TOKEN_ENV in self.extra_env\n"),
    ("the container box mints for a name the store refuses", CONTAINER,
     "                and not lookup(foundry.AUTH_TOKEN_ENV).refused\n"
     "                and (minted := foundry.token())):\n            seen[",
     "                and (minted := foundry.token())):\n            seen["),
    ("the container box hands a blank token when the identity does not answer", CONTAINER,
     "                and (minted := foundry.token())):\n"
     "            seen[foundry.AUTH_TOKEN_ENV] = minted",
     "                and (minted := foundry.token() or \"\") is not None):\n"
     "            seen[foundry.AUTH_TOKEN_ENV] = minted"),
    ("the worktree box hands a minted token to a project that did not name it", WORKTREE,
     "        if (foundry.AUTH_TOKEN_ENV in kept and not env.get(foundry.AUTH_TOKEN_ENV)\n",
     "        if (not env.get(foundry.AUTH_TOKEN_ENV)\n"),
    ("the worktree box mints over a token the operator supplies", WORKTREE,
     "        if (foundry.AUTH_TOKEN_ENV in kept and not env.get(foundry.AUTH_TOKEN_ENV)\n",
     "        if (foundry.AUTH_TOKEN_ENV in kept\n"),
    ("the worktree box mints for a name the store refuses", WORKTREE,
     "                and not lookup(foundry.AUTH_TOKEN_ENV).refused\n"
     "                and (minted := foundry.token())):\n            env[",
     "                and (minted := foundry.token())):\n            env["),
    ("a remote box is launched for a project that did not name the token", CREDENTIALS,
     "    if not foundry.chosen(names):\n        return {}\n",
     "    if False:\n        return {}\n"),
    ("a remote box is handed a minted token over the operator's own", CREDENTIALS,
     "    if held.value or held.refused:\n        return {}\n",
     "    if held.refused:\n        return {}\n"),
    ("a remote box is handed a minted token over a name the store refuses", CREDENTIALS,
     "    if held.value or held.refused:\n        return {}\n",
     "    if held.value:\n        return {}\n"),
    ("a remote box is launched with no credential when no identity answers", CREDENTIALS,
     "    minted = foundry.token()\n    if not minted:\n        raise CredentialUnavailable(",
     "    minted = foundry.token()\n    if False:\n        raise CredentialUnavailable("),
    ("a remote box's launch credentials leave out the Foundry token", CREDENTIALS,
     "    out.update(_foundry_token_for(project))\n",
     ""),
    ("a project that names the token and the key is handed the key's route", FOUNDRY,
     "    return AUTH_TOKEN_ENV in set(names or ())",
     "    return False"),

    # 3. a pass never outlives its token
    ("a pass is not bounded by the token it carries", CONTAINER,
     "        timeout, bound = foundry.bound_pass(timeout, passing.get(foundry.AUTH_TOKEN_ENV))\n",
     "        bound = \"\"\n"),
    ("the worktree box does not bound a pass by its token", WORKTREE,
     "        timeout, bound = foundry.bound_pass(timeout, env.get(foundry.AUTH_TOKEN_ENV))\n",
     "        bound = \"\"\n"),
    ("a pass is bounded to the whole of the token's life", FOUNDRY,
     "    room = max(left - SAFETY_SECONDS, min(left, MIN_PASS_SECONDS))\n",
     "    room = left\n"),
    ("a token with no readable expiry bounds the pass at two minutes", FOUNDRY,
     "    left = int(exp - time.time()) if exp is not None else 0\n",
     "    left = int(exp - time.time()) if exp is not None else 120\n"),
    ("a spent token bounds the pass to what it had", FOUNDRY,
     "    if left <= 0 or room >= timeout:\n",
     "    if room >= timeout:\n"),
    ("a pass shorter than the token's life is cut anyway", FOUNDRY,
     "    if left <= 0 or room >= timeout:\n",
     "    if left <= 0:\n"),
    ("a token nearly spent is held to a pass it cannot finish", FOUNDRY,
     "    room = max(left - SAFETY_SECONDS, min(left, MIN_PASS_SECONDS))\n",
     "    room = left - SAFETY_SECONDS\n"),
    ("a token nearly spent is given a pass longer than it has left", FOUNDRY,
     "    room = max(left - SAFETY_SECONDS, min(left, MIN_PASS_SECONDS))\n",
     "    room = max(left - SAFETY_SECONDS, MIN_PASS_SECONDS)\n"),
    ("the wall's sentence is added to a pass that ended on its own", FOUNDRY,
     "    return (rc, f\"{note}\\n{out}\") if note and timed_out(rc, out) else result\n",
     "    return (rc, f\"{note}\\n{out}\") if note else result\n"),
    ("the wall says nothing about the token", FOUNDRY,
     "    return (rc, f\"{note}\\n{out}\") if note and timed_out(rc, out) else result\n",
     "    return result\n"),
    ("the container box does not say whose wall it was", CONTAINER,
     "            return foundry.said_at_the_wall(run_and_stream(\n"
     "                proc, command=command, timeout=timeout, buffer=self._output, "
     "on_output=on_output,\n"
     "                clean=handed.withhold if handed else None,\n"
     "                end=(lambda: self._end(started)) if started is not None else None,\n"
     "            ), bound)\n",
     "            return run_and_stream(\n"
     "                proc, command=command, timeout=timeout, buffer=self._output, "
     "on_output=on_output,\n"
     "                clean=handed.withhold if handed else None,\n            )\n"),

    # 3b. a pass the token cut is the token's, and goes on
    ("a pass the token cut is read as the four-hour wall", CLAUDE,
     "        if timed_out(rc, out) and foundry.ended_at_the_token(out):\n",
     "        if False:\n"),
    ("every wall is read as the token's", CLAUDE,
     "        if timed_out(rc, out) and foundry.ended_at_the_token(out):\n",
     "        if timed_out(rc, out):\n"),
    ("a pass the token cut is not continued", CLAUDE,
     "            if res.summary.startswith(foundry.TOKEN_WALL) and token_laps < _TOKEN_LAPS:\n",
     "            if False:\n"),
    ("a pass the token keeps cutting is continued for ever", CLAUDE,
     "            if res.summary.startswith(foundry.TOKEN_WALL) and token_laps < _TOKEN_LAPS:\n",
     "            if res.summary.startswith(foundry.TOKEN_WALL):\n"),
    ("a pass the token cut starts over instead of continuing its session", CLAUDE,
     "                resume_session = res.resume_handle or resume_session\n"
     "                logs.announce(\n                    log,\n"
     "                    f\"BEEVERFORGE_FOUNDRY_TOKEN:",
     "                logs.announce(\n                    log,\n"
     "                    f\"BEEVERFORGE_FOUNDRY_TOKEN:"),
    ("a pass the token cut says it is stuck", CLAUDE,
     '"ok": False, "pause_reason": None, "retry_at": None,\n        "summary": (f"{foundry.TOKEN_WALL}',
     '"ok": False, "pause_reason": None, "retry_at": None,\n        "summary": (f"The agent hit the 4h wall-clock wall and is stuck: {foundry.TOKEN_WALL}'),
    ("the marker is looked for anywhere in the output", FOUNDRY,
     '    return (out or "").startswith(TOKEN_WALL)\n',
     '    return TOKEN_WALL in (out or "")\n'),
    ("the API's own 403 is not a credential stop", CLAUDE,
     '    r"api error:? ?403\\b|"\n',
     '    r"xx403xx|"\n'),
    ("any 403 is a credential stop", CLAUDE,
     '    r"api error:? ?403\\b|"\n',
     '    r"\\b403\\b|"\n'),
    ("any permission denied is a credential stop", CLAUDE,
     '    r"api error:? ?403\\b|"\n',
     '    r"api error:? ?403\\b|permission ?denied|"\n'),
    ("a project that does not name the switch is on the route", CLAUDE,
     '    if mine is not None and "CLAUDE_CODE_USE_FOUNDRY" not in mine:\n        return None\n',
     ""),
    ("a project is handed a credential it did not name", CLAUDE,
     "        if (mine is None or name in mine) and settings.get(name):\n",
     "        if settings.get(name):\n"),
    ("a project that names neither is on a credential", CLAUDE,
     "    if mine is not None and foundry.AUTH_TOKEN_ENV not in mine:\n        return None\n",
     ""),
    ("the doctor asks about the worker and not the project's box", DOCTOR,
     '        reading = harness_provider_credential(\n'
     '            kind, settings, getattr(getattr(project, "box", None), "env", None) or ()) or reading\n',
     '        reading = harness_provider_credential(kind, settings) or reading\n'),
    # 4. the box is handed no identity
    # 4b. a box of a project that chose the identity is cut off from the metadata endpoint
    ("the doctor's green line says nothing of the judging roles", DOCTOR,
     '                 if _chose_foundry_identity(project) else "")\n',
     '                 if False else "")\n'),
    ("the doctor says it of every project", DOCTOR,
     '                 if _chose_foundry_identity(project) else "")\n',
     '                 if True else "")\n'),
    ("a box on the host's network is cut off, in the host's routing table", CONTAINER,
     '    if mode == "host" or mode.startswith("container:"):\n',
     '    if mode.startswith("container:"):\n'),
    ("a box on another container's network is cut off in that container", CONTAINER,
     '    if mode == "host" or mode.startswith("container:"):\n',
     '    if mode == "host":\n'),
    ("the box's network is never asked of the daemon", CONTAINER,
     "    if rc != 0 or (shared := a_namespace_that_is_not_the_boxs_own(mode)):\n",
     "    if False:\n"),
    ("a box whose network cannot be read is cut off on a guess", CONTAINER,
     "    if rc != 0 or (shared := a_namespace_that_is_not_the_boxs_own(mode)):\n",
     "    if (shared := a_namespace_that_is_not_the_boxs_own(mode)):\n"),
    ("a project that chose the identity is given a network that is not its own", CONTAINER,
     "        if foundry.chosen(extra_env) and (shared := a_namespace_that_is_not_the_boxs_own(network)):\n",
     "        if False:\n"),
    ("a project that kept the key is refused the host network", CONTAINER,
     "        if foundry.chosen(extra_env) and (shared := a_namespace_that_is_not_the_boxs_own(network)):\n",
     "        if (shared := a_namespace_that_is_not_the_boxs_own(network)):\n"),
    ("the doctor starts a probe in the host's network namespace", CONTAINER,
     "    if shared := a_namespace_that_is_not_the_boxs_own(network):\n        return 1, (",
     "    if False:\n        return 1, ("),
    ("the cut gives the box's own container the capability", CONTAINER,
     '"--cap-drop", "ALL", "--cap-add", "NET_ADMIN",\n                     "--security-opt", "no-new-privileges",\n'
     '                     UTILITY_IMAGE, "ip", "route", "add", "blackhole",',
     '"--cap-drop", "ALL", "--cap-add", "NET_ADMIN",\n                     "--security-opt", "no-new-privileges",\n'
     '                     UTILITY_IMAGE, "ip", "route", "add", "unreachable",'),
    ("the cut is made in a network of its own, not the box's", CONTAINER,
     'f"container:{cname}",\n                     "--cap-drop", "ALL", "--cap-add", "NET_ADMIN",',
     '"bridge",\n                     "--cap-drop", "ALL", "--cap-add", "NET_ADMIN",'),
    ("the cut covers a whole network, not the one address", CONTAINER,
     'f"{address}/32"])',
     '"169.254.0.0/16"])'),
    ("a cut that failed says nothing", CONTAINER,
     "    if rc == 0:\n        return \"\"\n    why = ",
     "    if True:\n        return \"\"\n    why = "),
    ("a project that chose the identity is not cut off", CONTAINER,
     "        if foundry.chosen(self.extra_env):\n            if refusal := cut_off_from_the_metadata_endpoint(cname):\n",
     "        if False:\n            if refusal := cut_off_from_the_metadata_endpoint(cname):\n"),
    ("every project's box is cut off", CONTAINER,
     "        if foundry.chosen(self.extra_env):\n            if refusal := cut_off_from_the_metadata_endpoint(cname):\n",
     "        if True:\n            if refusal := cut_off_from_the_metadata_endpoint(cname):\n"),
    ("a box that could not be cut off is left running", CONTAINER,
     "                _host([\"docker\", \"rm\", \"-f\", cname])\n                shutil.rmtree(host_clone, ignore_errors=True)\n                raise RuntimeError(refusal)\n",
     "                shutil.rmtree(host_clone, ignore_errors=True)\n                raise RuntimeError(refusal)\n"),
    ("a box that could not be cut off starts anyway", CONTAINER,
     "                raise RuntimeError(refusal)\n        # THE WRITE IS CHECKED",
     "                pass\n        # THE WRITE IS CHECKED"),
    ("the probe does not cut the box off before it asks", CONTAINER,
     "        if said := cut_off_from_the_metadata_endpoint(probe, address=address):\n            return 1, said\n",
     ""),
    ("a probe that could not cut off is read as a measurement", CONTAINER,
     "            return 1, said\n",
     "            pass\n"),
    ("the probe is never stopped", CONTAINER,
     "    finally:\n        _host([\"docker\", \"kill\", probe])\n",
     "    finally:\n        pass\n"),
    ("the doctor measures a Foundry box on the plain network", DOCTOR,
     "        reached, detail = (metadata_reached(network, cut_off=True)\n"
     "                           if _chose_foundry_identity(project) else metadata_reached(network))",
     "        reached, detail = metadata_reached(network)"),
    ("the doctor measures every box as one cut off", DOCTOR,
     "        reached, detail = (metadata_reached(network, cut_off=True)\n"
     "                           if _chose_foundry_identity(project) else metadata_reached(network))",
     "        reached, detail = metadata_reached(network, cut_off=True)"),
    ("the worktree box keeps the variables a machine's identity is read from", WORKTREE,
     "    env = {name: value for name, value in env.items() if name not in _AZURE_IDENTITY_VARS}",
     "    env = {name: value for name, value in env.items() if True}"),
    ("another project's worktree box receives the token", WORKTREE,
     '    "ANTHROPIC_FOUNDRY_AUTH_TOKEN": "an Entra ID token for Foundry: the worker holds or mints '
     'one "\n                                    "for the projects that name it (#1236), and no '
     'other project "\n                                    "runs as that identity",\n',
     ""),

    # 5. the doctor, and a worker with no key
    ("the doctor does not ask whether a box reaches the identity a Foundry project chose", DOCTOR,
     "    return _axis_declares_a_machine_identity(project) or _chose_foundry_identity(project)\n",
     "    return _axis_declares_a_machine_identity(project)\n"),
    ("the doctor asks it of every project", DOCTOR,
     "    return _axis_declares_a_machine_identity(project) or _chose_foundry_identity(project)\n",
     "    return True\n"),
    ("the doctor names no guide for a Foundry project", DOCTOR,
     '("docs/setup/foundry.md", _chose_foundry_identity(project))) if on)\n        otherwise',
     '("", False)) if on)\n        otherwise'),
    ("the doctor does not say how a Foundry project avoids the identity", DOCTOR,
     '("name ANTHROPIC_FOUNDRY_API_KEY in `box.env` instead of ANTHROPIC_FOUNDRY_AUTH_TOKEN",\n'
     '             _chose_foundry_identity(project))) if on)',
     '("", False)) if on)'),
    ("the doctor never mints for the project that chose the identity", DOCTOR,
     '        if name == "CLAUDE_CODE_USE_FOUNDRY":\n'
     '            return _foundry_identity_answers()\n',
     ""),
    ("the doctor passes a project whose identity does not answer", DOCTOR,
     "        minted = foundry.token()\n        if not minted:\n            return (False,\n",
     "        minted = foundry.token()\n        if False:\n            return (False,\n"),
    ("the doctor does not say how long the token has left", DOCTOR,
     "with {max(int(left // 60), 0)} min left",
     "with {0} min left"),
    ("a Foundry worker with a key is reported as having none", CLAUDE,
     '    if switch in ("", "0", "false", "no"):\n        return None\n',
     '    if True:\n        return None\n'),
    ("an off switch is read as Foundry", CLAUDE,
     '    if switch in ("", "0", "false", "no"):\n        return None\n',
     '    if switch in ("",):\n        return None\n'),
    ("the key is preferred to the token", CLAUDE,
     "    for name in (foundry.AUTH_TOKEN_ENV, foundry.API_KEY_ENV):\n",
     "    for name in (foundry.API_KEY_ENV, foundry.AUTH_TOKEN_ENV):\n"),
    ("a Foundry worker with neither is reported as having none", CLAUDE,
     '    return ("CLAUDE_CODE_USE_FOUNDRY",\n',
     '    return ("",\n'),
    ("the registry never asks the provider switch", REGISTRY,
     "    read = HARNESS_PROVIDER_CREDENTIALS.get(kind)\n"
     "    return read(settings, named) if read else None\n",
     "    read = HARNESS_PROVIDER_CREDENTIALS.get(kind)\n    return None\n"),
    ("the registry asks the claude switch of every harness", REGISTRY,
     "    read = HARNESS_PROVIDER_CREDENTIALS.get(kind)\n",
     "    read = HARNESS_PROVIDER_CREDENTIALS[\"claude_code\"]\n"),
    ("the doctor does not read what the harness runs on", DOCTOR,
     '            kind, settings, getattr(getattr(project, "box", None), "env", None) or ()) or reading\n',
     "            kind, settings, ()) and reading\n"),
    ("the preflight does not read what the harness runs on", PREFLIGHT,
     "    reading = harness_provider_credential(kind, settings) or reading\n",
     "    reading = reading\n"),
]

#: Rows 6 and `env check`: killed by the route's own test file (a 5th element names it).
_ROUTE_CUTS = [
    ("a project that names the token is not on the identity", ROUTES,
     "    if foundry.AUTH_TOKEN_ENV in named or (project is None and held(foundry.AUTH_TOKEN_ENV)):\n",
     "    if False:\n"),
    ("a route with no project ignores the worker's own token", ROUTES,
     "or (project is None and held(foundry.AUTH_TOKEN_ENV)):",
     "or False:"),
    ("a project that names the key is not on a key", ROUTES,
     "    if foundry.API_KEY_ENV in named or (project is None and held(foundry.API_KEY_ENV)):\n",
     "    if project is None and held(foundry.API_KEY_ENV):\n"),
    ("a key only the worker holds is the project's key", ROUTES,
     "    if foundry.API_KEY_ENV in named or (project is None and held(foundry.API_KEY_ENV)):\n",
     "    if foundry.API_KEY_ENV in named or held(foundry.API_KEY_ENV):\n"),
    ("the token is preferred less than the key", ROUTES,
     "    if foundry.AUTH_TOKEN_ENV in named or (project is None and held(foundry.AUTH_TOKEN_ENV)):\n"
     "        return \"entra\"\n    if foundry.API_KEY_ENV in named or (project is None and held(foundry.API_KEY_ENV)):\n"
     "        return \"key\"\n",
     "    if foundry.API_KEY_ENV in named or (project is None and held(foundry.API_KEY_ENV)):\n        return \"key\"\n"
     "    if foundry.AUTH_TOKEN_ENV in named or (project is None and held(foundry.AUTH_TOKEN_ENV)):\n"
     "        return \"entra\"\n"),
    ("the token's name is carried for a key project", ROUTES,
     '    if credential == "entra":\n        return replace(route, credential=credential,\n',
     '    if True:\n        return replace(route, credential=credential,\n'),
    ("the token's name is not carried for the project that chose it", ROUTES,
     "                       optional=(*route.optional, foundry.AUTH_TOKEN_ENV))\n",
     "                       optional=route.optional)\n"),
    ("a project that has not chosen the identity is not told how", ROUTES,
     '    return replace(route, credential=credential,\n'
     '                   remedy=route.remedy + f". Or name {foundry.AUTH_TOKEN_ENV} to have the '
     'worker "\n',
     '    return replace(route, credential=credential,\n'
     '                   remedy=route.remedy + f"{foundry.AUTH_TOKEN_ENV}: the worker "\n'),
    ("the route does not say which credential it takes", ROUTES,
     "        return replace(route, credential=credential,\n"
     "                       optional=(*route.optional, foundry.AUTH_TOKEN_ENV))\n",
     "        return replace(route,\n"
     "                       optional=(*route.optional, foundry.AUTH_TOKEN_ENV))\n"),
    ("a route that is not entra is not told which credential it takes", ROUTES,
     "    return replace(route, credential=credential,\n                   remedy=",
     "    return replace(route,\n                   remedy="),
    ("the proof does not say which credential the route is complete with", PROVE,
     '"harness auth", True, f"the {route.name} route is complete{_credential_said(route)}"))',
     '"harness auth", True, f"the {route.name} route is complete"))'),
    ("the proof passes a box that was to be handed a token and holds none", PROVE,
     "    elif _token_not_handed(route, present):\n",
     "    elif False:\n"),
    ("the proof asks for a token of a key project", PROVE,
     '    return (getattr(route, "credential", "") == "entra"\n',
     '    return (getattr(route, "credential", "") != ""\n'),
    ("the proof gives a key project the roles' remedy", PROVE,
     '    if route.credential == "key":\n        return ("the resource refused',
     '    if route.credential == "never":\n        return ("the resource refused'),
    ("the proof gives every refusal the token's remedy", PROVE,
     '    if route.credential != "entra":\n        return ""\n',
     ""),
    ("a 403 is not read as a missing role", PROVE,
     '("403", "forbidden", "permission denied", "permissiondenied",',
     '("forbidden", "permission denied", "permissiondenied",'),
    ("a refusal that says forbidden is not read as a missing role", PROVE,
     '("403", "forbidden", "permission denied", "permissiondenied",',
     '("403", "permission denied", "permissiondenied",'),
    ("a refusal that says permission denied is not read as a missing role", PROVE,
     '"permission denied", "permissiondenied",\n',
     '"permissiondenied",\n'),
    ("a refusal that says PermissionDenied is not read as a missing role", PROVE,
     '"permission denied", "permissiondenied",\n',
     '"permission denied",\n'),
    ("a refusal that says authorization failed is not read as a missing role", PROVE,
     '"authorization failed", "authorizationfailed")):',
     '"authorizationfailed")):'),
    ("a refusal that says AuthorizationFailed is not read as a missing role", PROVE,
     '"authorization failed", "authorizationfailed")):',
     '"authorization failed")):'),
    ("the harness's refusal never reaches the remedy", PROVE,
     "            sign_in = _answer_auth_remedy(p, route, asked[1])\n",
     "            sign_in = _answer_auth_remedy(p, route)\n"),
    ("a box with no named credential is not said to hold its own", PROVE,
     '        "ambient": " — it signs in with the Entra ID credentials the box itself holds: '
     '`box.env` "\n                   "names neither a key nor the token",\n',
     ""),

    # env check: a name the worker mints is not "not set"
    ("`env check` calls a minted name not set", READINESS,
     "    if foundry.AUTH_TOKEN_ENV in absent and p.foundry_token is not None:\n",
     "    if False:\n"),
    ("`env check` passes a name nothing can mint", READINESS,
     "            absent.remove(foundry.AUTH_TOKEN_ENV)\n            unmintable = True\n",
     "            absent.remove(foundry.AUTH_TOKEN_ENV)\n"),
    ("`env check` does not say what minted the name", READINESS,
     "            minted_from = foundry.source()\n",
     ""),
    ("`env check` asks the identity for every unset name", READINESS,
     "    if foundry.AUTH_TOKEN_ENV in absent and p.foundry_token is not None:\n",
     "    if absent and p.foundry_token is not None:\n"),
]

MUTATIONS = [*_CUTS, *((*row, ROUTE_TEST) for row in _ROUTE_CUTS)]
