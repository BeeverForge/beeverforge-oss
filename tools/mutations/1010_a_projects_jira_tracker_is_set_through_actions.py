"""#1010: a project's Jira tracker options are set through actions, with the forge and the tracker of
different kinds.

THE CLAIMS, each broken on purpose below:

  1. **The axes split**: `tracker` beside a GitHub address writes a GitHub forge (and so its CI)
     and a Jira tracker whose `repo` is not the code's; an update of a split project keeps its
     tracker, and seeds the forge from the forge.
  2. **Every refusal of the kind**: a tracker nobody implements, and the forge's own tracker's
     coordinates beside another kind.
  3. **Every refusal of the options**, one sentence, nothing written: nothing asked, a tracker that
     declares none, a key that would hold a credential, an unknown key, an empty value, a value
     with a credential's shape, a credential variable that is no name, a stage map that is not
     JSON, not an object, names a stage the core does not define or maps one to nothing, a queue
     that disagrees with `pickup_status`, and what the row refuses to be built from.
  3b. **The review of the first version**: a credential's shape, in a key, a value or a bare item,
      is refused before any sentence could quote it; an item is named by its place; `site` and
      `api_base` are plain https with a host, in the row and where the tracker is built; the
      project key is an upper-case key in the row and a safe one where the tracker is built; a
      stage map merges stage by stage, refuses two stages on one status, and a held map it cannot
      merge into.
  4. **A call that matches what is held writes nothing.**
  5. **`api_base` carries every REST call, `myself` too, and links stay on `site`** — asked through
     `rest_base()`, so a tracker built without its constructor still reaches its site.
  5b. **The second review**: `options` that are a `{` text but not JSON, or of another type, are
      refused; a JSON-object string is read; a null text option is empty; a list of names is held
      as the JSON list the tracker reads; a number, a boolean or an object is refused.
  6. **The command line maps onto the row.**

The guard under test is
`tests/test_a_projects_jira_tracker_is_set_through_actions_beside_a_github_forge.py`.
"""

TEST = "tests/test_a_projects_jira_tracker_is_set_through_actions_beside_a_github_forge.py"
CATALOG = "beeverforge/actions/catalog.py"
TRACKERS = "beeverforge/adapters/tracker/registry.py"
JIRA = "beeverforge/adapters/tracker/jira.py"
CLI = "beeverforge/cli.py"

MUTATIONS = [
    # ── 1. the axes split ──────────────────────────────────────────────────────────────────────
    ("the forge is not spelled beside a tracker of another kind, so it falls back to the tracker",
     CATALOG,
     '    out["forge"] = ProviderRef(kind=forge.kind, repo=forge.repo,',
     '    out["_forge"] = ProviderRef(kind=forge.kind, repo=forge.repo,'),

    ("the tracker of another kind is given the code's repository as its own", CATALOG,
     '    out["tracker"] = ProviderRef(kind=kind, repo=None,',
     '    out["tracker"] = ProviderRef(kind=kind, repo=forge.repo,'),

    ("an update of a split project that names no tracker brings it back to the forge", CATALOG,
     '        wanted = tracker or (held.tracker.kind if held.tracker.kind != held_forge.kind else "")',
     '        wanted = tracker'),

    ("an update asks the held tracker's kind for the forge's", CATALOG,
     '        chosen = provider or ("" if moved else held_forge.kind)',
     '        chosen = provider or ("" if moved else held.tracker.kind)'),

    ("an update seeds the forge's repository from the tracker's", CATALOG,
     '                else held_forge.repo or held.tracker.repo or "")',
     '                else held.tracker.repo or "")'),

    # ── 2. the kind's refusals ──────────────────────────────────────────────────────────────────
    ("a tracker kind nobody implements is written", CATALOG,
     "    if tracker_row(kind) is None:\n        raise _Refusal(",
     "    if False:\n        raise _Refusal("),

    ("the forge's own tracker's coordinates are written beside another kind", CATALOG,
     "    given = [k for k, v in coordinates.items() if v]\n    if given:",
     "    given = [k for k, v in coordinates.items() if v]\n    if False:"),

    # ── 3. the options' refusals ────────────────────────────────────────────────────────────────
    ("a call with no option is answered as done", CATALOG,
     "    if not asked:\n        return no(\"say at least one in `options`, as key=value\")\n"
     "    held = dict(found.tracker.options or {})",
     "    if False:\n        return no(\"say at least one in `options`, as key=value\")\n"
     "    held = dict(found.tracker.options or {})"),

    ("a tracker that declares no options is told its key is unknown instead", CATALOG,
     "    if not accepted:\n        raise ValueError(f\"the {kind} {axis} declares no options "
     "this action sets\")",
     "    if False:\n        raise ValueError(f\"the {kind} {axis} declares no options "
     "this action sets\")"),

    ("a key that would hold a credential is let through to the unknown-key refusal", CATALOG,
     '        if key != "token_env" and _CREDENTIAL_KEY.search(key):',
     '        if False:'),

    ("a key the tracker does not read is written", CATALOG,
     "        if key not in accepted:\n            raise ValueError(f\"{key!r} is not an option "
     "the {kind} {axis} reads (it reads \"",
     "        if False:\n            raise ValueError(f\"{key!r} is not an option "
     "the {kind} {axis} reads (it reads \""),

    ("an empty value is written", CATALOG,
     "    if not text:\n        raise ValueError(f\"{key!r} is empty",
     "    if False:\n        raise ValueError(f\"{key!r} is empty"),

    ("a value with a credential's shape reaches the sentences that could quote it", CATALOG,
     "        if _A_CREDENTIAL.search(said):\n"
     "            raise ValueError(f\"the value given for {key!r} has the shape of a credential, and \"\n"
     "                             f\"the registry never holds one — keep it in the environment or the \"\n"
     "                             f\"credential store and name it with token_env\")\n"
     "    if not accepted:",
     "        if False:\n"
     "            raise ValueError(f\"the value given for {key!r} has the shape of a credential, and \"\n"
     "                             f\"the registry never holds one — keep it in the environment or the \"\n"
     "                             f\"credential store and name it with token_env\")\n"
     "    if not accepted:"),

    ("an option's name with a credential's shape reaches the unknown-key refusal, which quotes it",
     CATALOG,
     "        if _A_CREDENTIAL.search(key):\n"
     "            raise ValueError(\"an option's name has the shape of a credential, and the registry \"\n"
     "                             \"never holds one — keep it in the environment or the credential \"\n"
     "                             \"store and name it with token_env\")\n"
     "        if _A_CREDENTIAL.search(said):\n"
     "            raise ValueError(f\"the value given for {key!r} has the shape of a credential, and \"\n"
     "                             f\"the registry never holds one — keep it in the environment or the \"\n"
     "                             f\"credential store and name it with token_env\")\n"
     "    if not accepted:",
     "        if False:\n"
     "            raise ValueError(\"an option's name has the shape of a credential, and the registry \"\n"
     "                             \"never holds one — keep it in the environment or the credential \"\n"
     "                             \"store and name it with token_env\")\n"
     "        if _A_CREDENTIAL.search(said):\n"
     "            raise ValueError(f\"the value given for {key!r} has the shape of a credential, and \"\n"
     "                             f\"the registry never holds one — keep it in the environment or the \"\n"
     "                             f\"credential store and name it with token_env\")\n"
     "    if not accepted:"),

    ("a bare item with a credential's shape is quoted back as not key=value", CATALOG,
     "                if _A_CREDENTIAL.search(item):",
     "                if False:"),

    ("an item that is not key=value is repeated back instead of named by its place", CATALOG,
     '                raise ValueError(f"item {place} in `options` is not key=value")',
     '                raise ValueError(f"{item!r} in `options` is not key=value")'),

    ("an address is not held to its shape", CATALOG,
     '    if shape == "url" and (why := _url_refused(key, text)):',
     '    if False and (why := _url_refused(key, text)):'),

    ("an address of any scheme, or none, is accepted", CATALOG,
     '    if parts is None or parts.scheme != "https" or not parts.hostname:',
     '    if parts is None or not parts.hostname:'),

    ("an address with no host is accepted", CATALOG,
     '    if parts is None or parts.scheme != "https" or not parts.hostname:',
     '    if parts is None or parts.scheme != "https":'),

    ("an address carrying user-info is accepted", CATALOG,
     "    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:",
     "    if parts.query or parts.fragment:"),

    ("an address carrying a query is accepted", CATALOG,
     "    if parts.username is not None or parts.password is not None or parts.query or parts.fragment:",
     "    if parts.username is not None or parts.password is not None:"),

    ("the Jira row declares its addresses as text", TRACKERS,
     '    "site": "url", "api_base": "url", "email": "text", "project_key": "key",',
     '    "site": "text", "api_base": "text", "email": "text", "project_key": "key",'),

    ("a project key is not held to its shape", CATALOG,
     '    if shape == "key" and not _AN_UPPER_KEY.fullmatch(text):',
     '    if False:'),

    ("the Jira row declares its project key as text", TRACKERS,
     '"email": "text", "project_key": "key",',
     '"email": "text", "project_key": "text",'),

    ("the tracker is built on an address the credential would leave by in clear", JIRA,
     "            if why := _address_refused(address):",
     "            if False:"),

    ("the tracker is built on an http address", JIRA,
     '    if parts.scheme.lower() != "https":',
     '    if parts.scheme.lower() not in ("https", "http"):'),

    ("the tracker is built on an address carrying user-info", JIRA,
     '    if "@" in parts.netloc:',
     '    if False:'),

    ("the tracker is built on a project key that ends its JQL", JIRA,
     "        if project_key and not _A_SAFE_KEY.fullmatch(str(project_key)):",
     "        if False:"),

    ("a stage map replaces the held one instead of merging into it", CATALOG,
     "    merged = {**held, **asked}",
     "    merged = dict(asked)"),

    ("two stages on one status are written", CATALOG,
     "        if other:\n            raise ValueError(f\"{stage!r} and {other!r} cannot both be the status",
     "        if False:\n            raise ValueError(f\"{stage!r} and {other!r} cannot both be the status"),

    ("a held stage map that cannot be merged into is overwritten", CATALOG,
     "    if not isinstance(obj, dict):\n        raise ValueError(f\"the project's `{key}` is not",
     "    if False:\n        raise ValueError(f\"the project's `{key}` is not"),

    ("a credential variable that is no name is written", CATALOG,
     '    if shape == "credential" and not (_A_VARIABLE.fullmatch(text)',
     '    if False and not (_A_VARIABLE.fullmatch(text)'),

    ("a stage map that is not JSON is read as an empty one", CATALOG,
     "        except ValueError:\n            raise ValueError(f\"`{key}` is not JSON — it is an object "
     "of stage: status, e.g. \"\n                             f'{{\"todo\": \"To Do\"}}') from None",
     "        except ValueError:\n            obj = {}"),

    ("a stage map that is not an object is not refused by name", CATALOG,
     "    if not isinstance(obj, dict):\n        raise ValueError(f\"`{key}` is not an object",
     "    if False:\n        raise ValueError(f\"`{key}` is not an object"),

    ("a stage the core does not define is written", CATALOG,
     "        if stage not in BOARD_ORDER:\n            raise ValueError(f\"{stage!r} in `{key}`",
     "        if False:\n            raise ValueError(f\"{stage!r} in `{key}`"),

    ("a stage mapped to no status is written", CATALOG,
     "        if not isinstance(named, str) or not named.strip():",
     "        if False:"),

    ("a queue that disagrees with the held pickup_status is written", CATALOG,
     "        if todo and todo.casefold() != queue.casefold():",
     "        if False:"),

    ("the row is not built from the options it would hold, so an unbalanced scope_jql is written",
     CATALOG,
     "        build_tracker(trial)\n    except ValueError as exc:",
     "        pass\n    except ValueError as exc:"),

    # ── 4. a call that matches what is held ─────────────────────────────────────────────────────
    ("a call that matches what is held says it changed something and writes", CATALOG,
     "    changed = bool(differing)\n"
     "    diff = {f\"tracker.options.{k}\": {\"from\": held.get(k), \"to\": v}\n"
     "            for k, v in sorted(differing.items())}",
     "    changed = True\n"
     "    diff = {f\"tracker.options.{k}\": {\"from\": held.get(k), \"to\": v}\n"
     "            for k, v in sorted(differing.items())}"),

    # ── 5. api_base ─────────────────────────────────────────────────────────────────────────────
    ("api_base is not an option the Jira row declares", TRACKERS,
     '    "site": "url", "api_base": "url", "email": "text",',
     '    "site": "url", "email": "text",'),

    ("the Jira row does not hand api_base to the tracker", TRACKERS,
     '        api_base=options.get("api_base", ""),',
     '        api_base="",'),

    ("a REST call goes to the site whatever api_base says", JIRA,
     "        url = f\"{self.rest_base()}/rest/{api.strip('/')}/{path.lstrip('/')}\"",
     "        url = f\"{self.site}/rest/{api.strip('/')}/{path.lstrip('/')}\""),

    ("the account check goes to the site whatever api_base says", JIRA,
     '        req = urllib.request.Request(f"{self.rest_base()}/rest/api/3/myself",',
     '        req = urllib.request.Request(f"{self.site}/rest/api/3/myself",'),

    ("a browse link is built on api_base", JIRA,
     '        return f"{self.site}/browse/{key}" if key else ""',
     '        return f"{self.api_base}/browse/{key}" if key else ""'),

    ("a tracker built without its constructor has no REST base", JIRA,
     '        return str(getattr(self, "api_base", "") or "").rstrip("/") or self.site',
     '        return str(self.api_base).rstrip("/") or self.site'),

    ("an unset api_base sends REST calls to no host", JIRA,
     '        return str(getattr(self, "api_base", "") or "").rstrip("/") or self.site',
     '        return str(getattr(self, "api_base", "") or "").rstrip("/")'),

    # ── 5b. the shapes of `options` and of a text option ────────────────────────────────────────
    ("a `{` text that is not JSON is read as one key=value item", CATALOG,
     '                except ValueError:\n                    raise ValueError("`options` is not a JSON object") from None',
     '                except ValueError:\n                    pass'),

    ("a JSON-object string is read as one key=value item", CATALOG,
     "                    return _options_asked(json.loads(text,"
     " object_pairs_hook=_no_repeated_keys))",
     "                    json.loads(text, object_pairs_hook=_no_repeated_keys)"),

    ("options of another type are read as no items", CATALOG,
     '            raise ValueError("`options` is a mapping, a JSON object or key=value items")',
     "            items = []"),

    ("a null option is held as the word None", CATALOG,
     '    if value is None:\n        value = ""\n    if isinstance(value, list | tuple)',
     '    if value is None:\n        value = "None"\n    if isinstance(value, list | tuple)'),

    ("a list of names is refused, not held as the JSON list the tracker reads", CATALOG,
     "        value = json.dumps(list(value), ensure_ascii=False)",
     "        pass"),

    ("a number, a boolean or an object is held as its text", CATALOG,
     "    if not isinstance(value, str):\n        raise ValueError(f\"`{key}` is text, or a list of names",
     "    if not isinstance(value, str):\n        value = str(value)\n    if False:\n        raise ValueError(f\"`{key}` is text, or a list of names"),

    # ── 6. the command line ─────────────────────────────────────────────────────────────────────
    ("the command hands the row only its first option", CLI,
     '    outcome = _perform("project_set_tracker_options", project=name, options=list(options),\n'
     '                       dry_run=dry_run)',
     '    outcome = _perform("project_set_tracker_options", project=name,\n'
     '                       options=list(options)[:1], dry_run=dry_run)'),
]
