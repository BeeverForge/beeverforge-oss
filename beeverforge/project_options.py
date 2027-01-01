"""The option keys a project's box exposes to the verbs that set them (#213).

`box.image` keeps its own verb (`project_set_box_image`, #569); every other field of `BoxConfig`
is set through `project_set_box_options`. The tuple is declared here so the action validates
against the same set the setup-guide guard reads, and a new box field added to the model is a
one-line change in this file too.
"""

from __future__ import annotations

#: The `BoxConfig` fields `project_set_box_options` writes.
BOX_OPTION_FIELDS: tuple[str, ...] = (
    "env", "cache_volume", "network", "cpus", "memory", "privileges",
    "pull_credential", "pull_username", "setup_identity_env", "feeds",
)

#: What `box.privileges` takes; the first is what an unset one means.
BOX_PRIVILEGES: tuple[str, ...] = ("reduced", "docker")

#: The axis prefix `project_add`'s `options` items may name.
PROJECT_AXES: tuple[str, ...] = ("tracker", "forge", "box")
