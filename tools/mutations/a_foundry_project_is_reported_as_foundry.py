"""The Foundry route (#245), and the ways it goes back to being `anthropic`.

THE DEFECT. `CLAUDE_CODE_USE_FOUNDRY` was read by nobody, so a Foundry project fell to the last
branch: the worker proved `api.anthropic.com` and the panel showed an Anthropic subscription.
"""

TEST = "tests/test_a_foundry_project_is_reported_as_foundry.py"

_R = "beeverforge/adapters/agent/routes.py"

MUTATIONS = [
    ("the worker stops reading the Foundry switch, so the project is `anthropic` again",
     _R, '        if _truthy(e.get("CLAUDE_CODE_USE_FOUNDRY")):',
     '        if False:'),

    ("the panel's scan forgets the Foundry switch, so a Foundry `box.env` renders `anthropic`",
     _R, ('    for var, route in (("CLAUDE_CODE_USE_FOUNDRY", "foundry"),\n'
          '                       ("CLAUDE_CODE_USE_BEDROCK", "bedrock"),'),
     '    for var, route in (("CLAUDE_CODE_USE_BEDROCK", "bedrock"),'),

    ("a falsey switch counts as Foundry because the truthiness test is dropped",
     _R, '        if _truthy(e.get("CLAUDE_CODE_USE_FOUNDRY")):',
     '        if "CLAUDE_CODE_USE_FOUNDRY" in e:'),

    ("the base URL is ignored, so a Foundry endpoint that is not the default host is not probed",
     _R, '            endpoint = base_url or (f"https://{resource}',
     '            endpoint = (f"https://{resource}'),

    ("the base URL no longer outranks the resource",
     _R, ('            endpoint = base_url or '
          '(f"https://{resource}.services.ai.azure.com" if resource else "")'),
     ('            endpoint = '
      '(f"https://{resource}.services.ai.azure.com" if resource else base_url)')),

    ("the endpoint is built on the wrong host",
     _R, 'services.ai.azure.com" if resource', 'openai.azure.com" if resource'),

    ("the route stops requiring the resource, so a box lacking it is not refused by name",
     _R, '                requires=(("CLAUDE_CODE_USE_FOUNDRY",),\n'
         '                          ("ANTHROPIC_FOUNDRY_RESOURCE", "ANTHROPIC_FOUNDRY_BASE_URL")),',
     '                requires=(("CLAUDE_CODE_USE_FOUNDRY",),),'),

    ("the route stops requiring the switch itself",
     _R, '                requires=(("CLAUDE_CODE_USE_FOUNDRY",),\n                          (',
     '                requires=(('),

    ("the API key becomes required, refusing a box that authenticates with Entra ID",
     _R, ('                          ("ANTHROPIC_FOUNDRY_RESOURCE", "ANTHROPIC_FOUNDRY_BASE_URL")),'
          '\n                optional=FOUNDRY_OPTIONAL,\n                unresolved'),
     ('                          ("ANTHROPIC_FOUNDRY_RESOURCE", "ANTHROPIC_FOUNDRY_BASE_URL"),\n'
      '                          ("ANTHROPIC_FOUNDRY_API_KEY",)),\n'
      '                optional=FOUNDRY_OPTIONAL,\n                unresolved')),

    ("an unresolvable endpoint is not reported as unresolved",
     _R, '                unresolved=() if endpoint else ("ANTHROPIC_FOUNDRY_RESOURCE",),',
     '                unresolved=(),'),

    ("the remedy stops saying Entra ID credentials are the alternative to a key",
     _R, 'without a key the box must hold Entra ID "\n                       "credentials instead',
     'without a key it fails "\n                       "'),
]
