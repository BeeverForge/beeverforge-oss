"""The option keys a project's box exposes to the verbs that set them, and what a verb may not
write into one (#213).

`box.image` keeps its own verb (`project_set_box_image`, #569); every other field of `BoxConfig`
is set through `project_set_box_options`. The tuple is declared here so the action validates
against the same set the setup-guide guard reads, and a new box field added to the model is a
one-line change in this file too.

WHAT A VERB REFUSES AND THE FILE NEVER DID. Until these verbs, only somebody with a shell on the
worker wrote a `box:` block. A row is reached from the panel, and the box runs code an agent wrote:
a factory credential named in `env`, a host path mounted as a cache, or the host's own network
would each hand that code the factory. A block written in the file by hand still loads.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping

from beeverforge.contracts.project import PREVIEW_ENV_DENIED, PREVIEW_ENV_DENIED_HARNESS

#: The `BoxConfig` fields `project_set_box_options` writes.
BOX_OPTION_FIELDS: tuple[str, ...] = (
    "env", "cache_volume", "network", "cpus", "memory", "feeds",
    "pull_credential", "pull_username", "setup_identity_env",
)

#: The axis prefix `project_add`'s `options` items may name.
PROJECT_AXES: tuple[str, ...] = ("tracker", "forge", "box")

#: The factory's own settings and secrets, under the product's name, its former one and the
#: engine's. A harness's names are the box's to receive: the agent reaches its model with them.
_THE_FACTORYS = ("BEEVERFORGE_", "OPENFACTORY_", "TEMPORAL_")
#: The model's credentials a box is meant to be handed: the harness's, and the AWS set a Bedrock
#: route signs in with (`BoxConfig.env`).
_THE_MODELS = frozenset({*PREVIEW_ENV_DENIED_HARNESS, "AWS_ACCESS_KEY_ID",
                         "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"})
#: What lets code BE the machine the worker runs on, where a key would name one account.
_THE_MACHINES = frozenset({
    "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI", "AWS_CONTAINER_CREDENTIALS_FULL_URI",
    "AWS_WEB_IDENTITY_TOKEN_FILE", "AZURE_FEDERATED_TOKEN_FILE", "IDENTITY_ENDPOINT",
    "IDENTITY_HEADER", "IDENTITY_SERVER_THUMBPRINT", "MSI_ENDPOINT", "MSI_SECRET",
})

#: A docker object's own name: no path, no `container:<id>`, no `name=…,opt=…`.
_DOCKER_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")
#: The stack's own volumes and network (`docker-compose.yml`), with or without the prefix compose
#: gives them: the registry and the stored secrets are in the first, and an engine that asks
#: nobody who they are answers on the network.
_THE_STACKS_VOLUMES = ("temporal_db", "beeverforge_state", "beeverforge_toolbox",
                       "beeverforge_repos", "beeverforge_logs", "openfactory_state",
                       "openfactory_toolbox", "openfactory_repos", "openfactory_logs")
_THE_STACKS_NETWORKS = ("beeverforge_default", "openfactory_default")
_A_SIZE = re.compile(r"\d+(\.\d+)?([kmgt]i?)?b?", re.IGNORECASE)
_A_NUMBER = re.compile(r"\d+(\.\d+)?")


def _the_variable(reference: str) -> str:
    """The variable a credential reference stands for: `env:NAME` is `NAME`, and a stored name is
    read as the variable a secret file is commonly named after."""
    scheme, colon, name = reference.strip().partition(":")
    return (name if scheme == "env" else name.upper().replace("-", "_")) if colon else scheme


def credentials_named(entries: Iterable[object]) -> set[str]:
    """Every credential reference registry entries name, as written and at any depth: each
    `*token_env`. A bare name and its `env:` spelling are one."""
    found: set[str] = set()

    def walk(node: object) -> None:
        if isinstance(node, Mapping):
            for key, value in node.items():
                if str(key).endswith("token_env") and isinstance(value, str) and value.strip():
                    found.add(value.strip().removeprefix("env:"))
                else:
                    walk(value)
        elif isinstance(node, list | tuple):
            for item in node:
                walk(item)

    for entry in entries:
        walk(entry)
    return found


def box_env_refused(name: str, credentials: Iterable[str]) -> str:
    """Why a verb may not hand a box the variable `name`, or "". `credentials` are the references
    the registry names (`credentials_named`)."""
    if name in set(credentials):
        return "a forge, tracker or channel credential this registry names"
    if name in _THE_MODELS:
        return ""
    if name.startswith(_THE_FACTORYS) or name in PREVIEW_ENV_DENIED:
        return "a credential or a setting of the factory's own"
    if name in _THE_MACHINES:
        return "what lets code act as the machine the factory runs on"
    return ""


def pull_credential_refused(reference: str, credentials: Iterable[str]) -> str:
    """Why `reference` may not be the secret an image is pulled with, or "": it is handed to the
    registry the image names, and that host is an option of the project's too."""
    named = reference.strip().removeprefix("env:")
    variable = _the_variable(reference)
    if named in set(credentials):
        return "it is a forge, tracker or channel credential this registry names"
    if variable in _THE_MODELS or box_env_refused(variable, ()):
        return "it is a credential of the factory's own, and a pull hands it to the image's host"
    return ""


def box_option_refused(key: str, text: str) -> str:
    """Why `text` may not be the box's `network`, `cache_volume`, `cpus` or `memory`, or ""."""
    if key == "network":
        if text == "host" or not _DOCKER_NAME.fullmatch(text):
            return ("`network` is the name of a docker network, never the host's own or another "
                    "container's: the box runs code an agent wrote")
        if text in _THE_STACKS_NETWORKS:
            return "`network` may not be the factory's own network, where its engine answers"
    if key == "cache_volume":
        if not _DOCKER_NAME.fullmatch(text):
            return ("`cache_volume` is the name of a docker volume, never a path of the host's: "
                    "the box runs code an agent wrote")
        if text.endswith(_THE_STACKS_VOLUMES):
            return "`cache_volume` may not be one of the factory's own volumes"
    if key == "cpus" and not (_A_NUMBER.fullmatch(text) and float(text) > 0):
        return "`cpus` is a number above zero, e.g. 4 or 1.5"
    if key == "memory" and not (_A_SIZE.fullmatch(text) and text.strip("0.")[:1].isdigit()):
        return "`memory` is a size above zero, e.g. 8g or 512m"
    return ""
