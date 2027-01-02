"""The option keys a project's box exposes to the verbs that set them (#213).

`box.image` keeps its own verb (`project_set_box_image`, #569); every other field of `BoxConfig`
is set through `project_set_box_options`. The tuple is declared here so the action validates
against the same set the setup-guide guard reads, and a new box field added to the model is a
one-line change in this file too.
"""

from __future__ import annotations

import re

#: The `BoxConfig` fields `project_set_box_options` writes.
BOX_OPTION_FIELDS: tuple[str, ...] = (
    "env", "cache_volume", "network", "cpus", "memory", "privileges",
    "pull_credential", "pull_username", "setup_identity_env", "feeds",
)

#: What `box.privileges` takes; the first is what an unset one means.
BOX_PRIVILEGES: tuple[str, ...] = ("reduced", "docker")

#: What `sudo` says under `no-new-privileges`, and what the kernel has a program say that lacks one.
_A_PRIVILEGE_REFUSED = re.compile(r'"no new privileges" flag is set|Operation not permitted')


def what_gives_the_privileges_back(output: str, *, privileges: str | None) -> str:
    """The sentence that names the switch, for a `setup:` whose output says a privilege was
    refused; "" for any other. Said by the job, the proof and the rehearsal alike. `privileges` is
    how the box started, and only one that started with few of them is told. THE COMMAND COMES
    FIRST: the line that says why a pickup is held keeps the front of a remedy."""
    if privileges != BOX_PRIVILEGES[0] or not _A_PRIVILEGE_REFUSED.search(output or ""):
        return ""
    return ("`beeverforge project set-box-options <name> privileges=docker` starts the box with "
            "Docker's own defaults: the output says a privilege was refused, and a box starts with "
            "few of them")


#: The axis prefix `project_add`'s `options` items may name.
PROJECT_AXES: tuple[str, ...] = ("tracker", "forge", "box")
