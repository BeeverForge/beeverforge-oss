"""The rehearsal box carries the credential of the route the harness really takes (#1235), proven by
breaking it.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/1235_the_rehearsal_box_carries_the_foundry_credential.py

`env rehearse` builds its box from the NAMES of the harness's route and nothing else. Two defects
left that list without the Foundry credential, and each alone failed the round at `agent`. The
claims, each a row:

  1. `BEEVERFORGE_HARNESS_ENDPOINT` replaces the endpoint and keeps the route: the names it
     requires, and the route's own name, so a gateway's URL is still carried;
  2. the host the operator declared is not "unresolved", and the remedy still says what the route
     needs inside the box;
  3. the Foundry route carries its key and its three model ids, as names that nothing demands;
  4. `_route_names` lists them, and reads a declared gateway as the gateway in both places;
  5. the `workspace` line reports as withheld only what `box.env` names and the box does not carry.
"""

TEST = "tests/test_the_rehearsal_box_carries_the_foundry_credential.py"

ROUTES = "beeverforge/adapters/agent/routes.py"
PROVE = "beeverforge/box_prove.py"
FIRSTRUN = "beeverforge/onboarding/firstrun.py"

MUTATIONS = [
    # 1. the override replaces the endpoint, not the route
    ("THE DEFECT: the override answers before the route is read, with no names", ROUTES,
     "    return _declared(route, override) if override else route\n",
     "    return AuthRoute(name=\"declared\", endpoint=override) if override else route\n"),
    ("a declared route forgets which route it replaced", ROUTES,
     "                   via=route.name)\n",
     "                   via=\"\")\n"),
    # 2. the host is declared; what the route needs is still said
    ("a declared route is still unresolved on the host the operator named", ROUTES,
     "endpoint=endpoint, unresolved=(), remedy=remedy,",
     "endpoint=endpoint, unresolved=route.unresolved, remedy=remedy,"),
    ("a declared route's remedy forgets what the route needs", ROUTES,
     "    if route.requires:\n        remedy += (",
     "    if False:\n        remedy += ("),
    # 3. the Foundry route carries what it does not demand
    ("the Foundry route carries nothing beyond what it requires", ROUTES,
     "                optional=FOUNDRY_OPTIONAL,\n",
     "                optional=(),\n"),
    ("the Foundry route does not carry its key", ROUTES,
     "FOUNDRY_OPTIONAL = (\"ANTHROPIC_FOUNDRY_API_KEY\", \"ANTHROPIC_DEFAULT_OPUS_MODEL\",\n",
     "FOUNDRY_OPTIONAL = (\"ANTHROPIC_DEFAULT_OPUS_MODEL\",\n"),
    ("the Foundry route does not carry its haiku model id", ROUTES,
     "\"ANTHROPIC_DEFAULT_SONNET_MODEL\", \"ANTHROPIC_DEFAULT_HAIKU_MODEL\")\n",
     "\"ANTHROPIC_DEFAULT_SONNET_MODEL\")\n"),
    # 4. the names the box is built from
    ("the box is built without the route's optional names", PROVE,
     "    names.extend(route.optional)\n",
     "    names.extend(())\n"),
    ("a declared gateway's URL is not carried", PROVE,
     "    if route.taken == \"gateway\":\n",
     "    if route.name == \"gateway\":\n"),
    ("a declared gateway's URL is not named when the box withholds it", PROVE,
     "    if route.taken == \"gateway\" and \"ANTHROPIC_BASE_URL\" not in held:\n",
     "    if route.name == \"gateway\" and \"ANTHROPIC_BASE_URL\" not in held:\n"),
    # 5. what the report calls withheld
    ("a name the box carries is reported as withheld", FIRSTRUN,
     "        withheld = tuple(n for n in self.p.client_box_env() if n not in carried)\n",
     "        withheld = tuple(self.p.client_box_env())\n"),
]
