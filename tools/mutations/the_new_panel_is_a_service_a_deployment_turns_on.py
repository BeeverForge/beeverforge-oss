"""BeeverForge/beeverforge-panel#9: the new panel is the compose service `panel`, off until a
deployment turns it on, pinned by digest, and the release names the digest it was tested with. The
core, the service called `panel` before it, is `core`, in a container of a name of its own, and a
re-run of `init` rewrites the old one.

Run:  .venv/bin/python tools/mutate.py tools/mutations/the_new_panel_is_a_service_a_deployment_turns_on.py

One cut per property. The cuts marked LIVE are read by the module that pulls the pinned image and
serves through it, so they go red only where a Docker daemon answers; without one that module
skips, and the runner reports the cut as surviving. The other cuts need nothing but Python.
"""

TEST = "tests/test_the_new_panel_is_a_service_a_deployment_turns_on.py"

COMPOSE = "docker-compose.yml"
EXAMPLE = ".env.compose.example"
LIVE = "tests/test_the_panel_image_the_compose_file_pins_answers_in_front_of_the_core.py"
IMAGES = "tests/test_every_image_the_compose_file_names_is_one_the_release_builds.py"
PAGE = "tests/test_a_release_page_tells_how_to_install_what_it_is.py"
RERUN = "tests/test_a_re_run_keeps_every_value_the_file_holds.py"
FORGET = "tests/test_a_project_is_forgotten_in_one_command.py"
DEPLOYMENT = "beeverforge/onboarding/deployment.py"
REHEARSAL = "tests/test_main_is_released_every_night.py"

MUTATIONS = [
    # ── off until a deployment turns it on ───────────────────────────────────────────────────────
    ("as shipped, the new panel starts",
     COMPOSE,
     "      replicas: ${BEEVERFORGE_PANEL_REPLICAS:-0}",
     "      replicas: ${BEEVERFORGE_PANEL_REPLICAS:-1}"),

    ("as shipped, zero replicas still pull the image",
     COMPOSE,
     "    pull_policy: ${BEEVERFORGE_PANEL_PULL:-never}",
     "    pull_policy: ${BEEVERFORGE_PANEL_PULL:-missing}"),

    ("an older file that moved PANEL_PORT finds the core on 8787",
     COMPOSE,
     "${BEEVERFORGE_CORE_PORT:-${PANEL_PORT:-8787}}:8787",
     "${BEEVERFORGE_CORE_PORT:-8787}:8787"),

    ("turned on, the core keeps PANEL_PORT and the two collide",
     COMPOSE,
     "${BEEVERFORGE_CORE_PORT:-${PANEL_PORT:-8787}}:8787",
     "${PANEL_PORT:-8787}:8787"),

    ("the example's rows, uncommented, start nothing",
     EXAMPLE,
     "# BEEVERFORGE_PANEL_REPLICAS=1\n",
     "# BEEVERFORGE_PANEL_REPLICAS=0\n"),

    # ── wired to the core ────────────────────────────────────────────────────────────────────────
    ("the new panel looks for the core on a port it does not listen on",
     COMPOSE,
     "      BEEVERFORGE_CORE_URL: http://core:8787\n",
     "      BEEVERFORGE_CORE_URL: http://core:8788\n"),

    ("the new panel holds a preview domain of its own",
     COMPOSE,
     "      BEEVERFORGE_CORE_URL: http://core:8787\n"
     "      BEEVERFORGE_PREVIEW_DOMAIN: ${BEEVERFORGE_PREVIEW_DOMAIN:-preview.localhost}\n",
     "      BEEVERFORGE_CORE_URL: http://core:8787\n"
     "      BEEVERFORGE_PREVIEW_DOMAIN: ${BEEVERFORGE_PANEL_PREVIEW_DOMAIN:-preview.localhost}\n"),

    ("every row of .env.compose reaches a container that serves files",
     COMPOSE,
     "    depends_on: [core]\n",
     "    depends_on: [core]\n"
     "    env_file:\n"
     "      - path: .env.compose\n"
     "        required: false\n"),

    # ── the core's own name, and an upgrade across it ────────────────────────────────────────────
    ("the core keeps the container name it had as the service `panel`, which `up -d` refuses",
     COMPOSE,
     "    container_name: beeverforge-core\n",
     "    container_name: beeverforge-panel\n"),

    ("the new panel takes a fixed container name",
     COMPOSE,
     "    depends_on: [core]\n",
     "    depends_on: [core]\n    container_name: beeverforge-panel\n"),

    ("the worker joins previews to the core's old container",
     COMPOSE,
     "${BEEVERFORGE_PANEL_CONTAINER:-beeverforge-core}",
     "${BEEVERFORGE_PANEL_CONTAINER:-beeverforge-panel}"),

    ("a re-run carries the old default as if somebody had chosen it",
     DEPLOYMENT,
     "        if name not in never and not _a_former_default(name, row.group(2)):",
     "        if name not in never:",
     RERUN),

    ("a quoted old default is carried",
     DEPLOYMENT,
     "    if len(read) >= 2 and read[0] == read[-1] and read[0] in \"\\\"'\":",
     "    if False:",
     RERUN),

    ("the old default is rewritten in every row that holds it",
     DEPLOYMENT,
     "    return read in _FORMER_DEFAULTS.get(name, frozenset())",
     "    return read in {v for vs in _FORMER_DEFAULTS.values() for v in vs}",
     RERUN),

    ("`init` still writes the core's old container name",
     DEPLOYMENT,
     "BEEVERFORGE_PANEL_CONTAINER={CORE_CONTAINER}\n",
     "BEEVERFORGE_PANEL_CONTAINER=beeverforge-panel\n",
     RERUN),

    ("the forget command tells a person to restart the service that, as shipped, runs nothing",
     "beeverforge/product/forget.py",
     "(`docker compose restart worker core`)",
     "(`docker compose restart worker panel`)",
     FORGET + "::test_the_restart_it_names_restarts_the_processes_that_hold_the_copies"),

    ("the upgrade rehearsal counts the rename `init` makes as a value lost",
     "scripts/rehearse_upgrade.py",
     "        elif now[key] != value and not renamed(key, value, now[key]):",
     "        elif now[key] != value:",
     REHEARSAL),

    ("the upgrade rehearsal lets any change to a renamed row through",
     "scripts/rehearse_upgrade.py",
     "    return RENAMED.get(key, {}).get(was) == now",
     "    return key in RENAMED",
     REHEARSAL),

    ("the upgrade rehearsal allows a rename `init` does not make",
     "scripts/rehearse_upgrade.py",
     '    "BEEVERFORGE_PANEL_CONTAINER": {"beeverforge-panel": "beeverforge-core"},',
     '    "BEEVERFORGE_PANEL_CONTAINER": {"beeverforge-panel": "beeverforge-other"},',
     REHEARSAL),

    # ── pinned by digest, and the exception earned ───────────────────────────────────────────────
    ("the panel is named by a tag that can move",
     COMPOSE,
     "    image: ghcr.io/beeverforge/beeverforge-panel:v0.1.1@sha256:"
     "a250cb0e5d7d7c82a08daac666d4751756c9fc8f8b5a1d154b5b2dd297558ffc\n",
     "    image: ghcr.io/beeverforge/beeverforge-panel:v0.1.1\n",
     IMAGES),

    ("a digest-pinned reference reduces to `name:tag@sha256`",
     "tests/dockerfiles.py",
     '    return interpolate(reference).split("@", 1)[0].rsplit(":", 1)[0].rsplit("/", 1)[-1]',
     '    return interpolate(reference).rsplit(":", 1)[0].rsplit("/", 1)[-1]',
     IMAGES),

    # ── the release names the panel it was tested with ───────────────────────────────────────────
    ("the release page names no panel",
     "scripts/release-page-body.sh",
     "if [ -n \"$panel\" ]; then",
     "if false; then",
     PAGE),

    ("the release page keeps a copy of the reference instead of reading the file",
     "scripts/release-page-body.sh",
     "\"$compose\" | head -n 1)\n",
     "\"$compose\" | head -n 1)\n"
     "panel=ghcr.io/beeverforge/beeverforge-panel:v0.1.1@sha256:"
     "a250cb0e5d7d7c82a08daac666d4751756c9fc8f8b5a1d154b5b2dd297558ffc\n",
     PAGE),

    # ── LIVE: the image, as the compose file starts it ───────────────────────────────────────────
    ("LIVE: as shipped, a container of the new panel starts",
     COMPOSE,
     "      replicas: ${BEEVERFORGE_PANEL_REPLICAS:-0}",
     "      replicas: ${BEEVERFORGE_PANEL_REPLICAS:-1}",
     LIVE),

    ("LIVE: the new panel cannot reach the core",
     COMPOSE,
     "      BEEVERFORGE_CORE_URL: http://core:8787\n",
     "      BEEVERFORGE_CORE_URL: http://core:8788\n",
     LIVE),

    ("LIVE: a preview's host is answered with the panel's page",
     COMPOSE,
     "      BEEVERFORGE_CORE_URL: http://core:8787\n"
     "      BEEVERFORGE_PREVIEW_DOMAIN: ${BEEVERFORGE_PREVIEW_DOMAIN:-preview.localhost}\n",
     "      BEEVERFORGE_CORE_URL: http://core:8787\n"
     "      BEEVERFORGE_PREVIEW_DOMAIN: previews.example\n",
     LIVE),

    # v0.1.1's linux/amd64 manifest, read from its index on 2026-12-11: a real image, one platform's
    ("LIVE: the digest is one platform's manifest, not the index",
     COMPOSE,
     "@sha256:a250cb0e5d7d7c82a08daac666d4751756c9fc8f8b5a1d154b5b2dd297558ffc\n",
     "@sha256:fce8500a90c9b86314c5c4d1d0df849e1382ae95fd1bed96049f569e651ba8e8\n",
     LIVE),
]
