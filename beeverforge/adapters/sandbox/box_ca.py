"""The extra root certificates this deployment's boxes trust (`BEEVERFORGE_BOX_CA_FILE`).

A box trusts the roots baked into its image. A deployment whose harness or `setup:` reaches a
service signed by a private CA names ONE PEM file of certificates on its worker, and every local box
a job or a box proof starts has it mounted read-only, whatever image it runs. It is a fact about the
deployment's network, so it is read from the worker's environment and from nowhere a project or a
repository can write.

THE FILE IS CHECKED WHERE IT IS ABOUT TO BE USED, and nothing of it is ever repeated: no sentence
here carries a byte of the file, nor the setting's value (a person can paste the PEM itself, or a
key, where the path belongs). A file holding a private key is refused: what is mounted is readable
by code an agent wrote.

BESIDE THE IMAGE'S ROOTS, NEVER IN THEIR PLACE. `NODE_EXTRA_CA_CERTS` adds to node's own roots, so
it can name the mounted file. The other variables REPLACE a client's roots with what they name, so
each is given a bundle made in the box, at its start, of the roots it would have read plus the extra
ones (`_SCRIPT`). The bundle lives in the box's `/tmp`: not in the clone, the toolbox or an image.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

#: The setting. Read on the worker alone.
ENV_VAR = "BEEVERFORGE_BOX_CA_FILE"

#: Where the file is mounted in the box: beside the toolbox, never inside it.
MOUNT = "/opt/beeverforge-ca/extra-ca.pem"

#: Every variable a TLS stack in that box might be told to load extra roots from. Each belongs to a
#: different runtime — node's, python-requests', curl's, git's — and a box can carry several at
#: once, which is exactly how one of them stays broken while the others are fine.
TRUST_VARS = ("NODE_EXTRA_CA_CERTS", "SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE",
              "GIT_SSL_CAINFO")

#: The largest file taken for a list of roots: a whole public trust store is a few hundred KB.
_MAX_BYTES = 4 * 1024 * 1024

_BLOCK = re.compile(rb"-----BEGIN ([^\r\n]*?)-----")

#: Run in the box, as its own user, with the names `box.env` already handed it as arguments. It
#: prints one line a variable and nothing of any file.
#:
#: The system bundle is the first of the places the usual families keep it: Debian, Ubuntu and
#: Alpine; RHEL and Fedora (two spellings); SUSE; and the OpenSSL default.
_SCRIPT = f"""
extra={MOUNT}
[ -f "$extra" ] && [ -r "$extra" ] || exit 3
command -v grep >/dev/null && command -v cat >/dev/null && command -v mkdir >/dev/null || exit 5
system=
for f in /etc/ssl/certs/ca-certificates.crt /etc/pki/tls/certs/ca-bundle.crt \\
    /etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem /etc/ssl/ca-bundle.pem /etc/ssl/cert.pem; do
  if grep -q 'BEGIN CERTIFICATE' "$f" 2>/dev/null; then system=$f; break; fi
done
dir=/tmp/beeverforge-ca
for name in {" ".join(TRUST_VARS)}; do
  case " $* " in *" $name "*) echo "BOXCA kept $name"; continue ;; esac
  eval "own=\\${{$name:-}}"
  if [ -n "$own" ]; then
    grep -q 'BEGIN CERTIFICATE' "$own" 2>/dev/null || {{ echo "BOXCA broken $name"; continue; }}
    base=$own
  elif [ "$name" = NODE_EXTRA_CA_CERTS ]; then echo "BOXCA set $name $extra"; continue
  elif [ -n "$system" ]; then base=$system
  else echo "BOXCA nobundle $name"; continue
  fi
  mkdir -p "$dir" && {{ cat "$base" && echo && cat "$extra"; }} > "$dir/$name.pem" || exit 4
  echo "BOXCA set $name $dir/$name.pem"
done
"""

#: What each exit of the script means, for the sentence a box that cannot be started says.
_EXITS = {
    3: "the box's user cannot read the mounted file: make it readable by everyone (a certificate "
       "is public)",
    4: "the bundle could not be written under /tmp in the box: make /tmp writable in the image",
    5: "the image has no grep, cat or mkdir to make the bundle with",
}


class BoxCaRefused(RuntimeError):
    """The file the setting names cannot be used. The message never holds any of it."""


@dataclass(frozen=True)
class Trust:
    """What a started box trusts: the value each variable is given on every command, and the
    variables left as they were, by why."""

    bundles: dict[str, str] = field(default_factory=dict)
    #: handed by `box.env`: the project's value stands
    kept: tuple[str, ...] = ()
    #: the image names a file that is not there or holds no certificate
    broken: tuple[str, ...] = ()
    #: unset, and the image has no system bundle to add to
    no_bundle: tuple[str, ...] = ()


def configured(env: Mapping[str, str] | None = None) -> str:
    """The path the worker was given, or "" when the setting is unset or blank."""
    return ((os.environ if env is None else env).get(ENV_VAR) or "").strip()


def knobs(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """`{"ca_file": <path>}` for a box of this deployment, or nothing."""
    path = configured(env)
    return {"ca_file": path} if path else {}


def _certificates(path: str) -> tuple[int, str]:
    """`(certificates, "")` for a file that may be mounted, else `(0, why not)`."""
    if not os.path.isabs(path):
        return 0, "is not an absolute path"
    if any(c in path for c in ',"\r\n'):
        return 0, "holds a comma, a quote or a line break, which a docker mount cannot carry"
    file = Path(path)
    try:
        if not file.exists():
            return 0, "names a file that is not there"
        if not file.is_file():
            return 0, "names something that is not a file"
        with file.open("rb") as handle:
            data = handle.read(_MAX_BYTES + 1)
    except (OSError, ValueError) as exc:
        return 0, f"names a file that cannot be read ({type(exc).__name__})"
    if not data.strip():
        return 0, "names an empty file"
    if len(data) > _MAX_BYTES:
        return 0, "names a file too large to be a list of certificates"
    if b"PRIVATE KEY" in data:
        return 0, "names a file that holds a private key: give it the certificates alone"
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return 0, "names a file that is not PEM text"
    blocks = _BLOCK.findall(data)
    if not blocks:
        return 0, "names a file with no PEM certificate in it"
    if any(label != b"CERTIFICATE" for label in blocks):
        return 0, "names a file with a PEM block that is not a certificate"
    from cryptography import x509

    try:
        read = x509.load_pem_x509_certificates(data)
    except Exception:  # noqa: BLE001 — the parser's words may quote the file, so none is kept
        read = []
    if len(read) != len(blocks):
        return 0, "names a file with a certificate that cannot be read"
    return len(blocks), ""


def problem(path: str) -> str:
    """Why `path` may not be mounted, in one sentence naming the setting, or "" when it may."""
    why = _certificates(path)[1]
    return f"{ENV_VAR} {why}" if why else ""


def count(path: str) -> int:
    """How many certificates a file that may be mounted holds; 0 when it may not."""
    return _certificates(path)[0]


def mount_args(path: str) -> list[str]:
    """`--mount`, not `-v`: a source the daemon's machine does not have is refused by `--mount`,
    where `-v` would make an empty directory there and mount it."""
    return ["--mount", f"type=bind,source={path},target={MOUNT},readonly"]


def script_args(handed: object) -> list[str]:
    """The command that makes the bundles in a started box; `handed` holds the names `box.env`
    passed into it."""
    return ["sh", "-c", _SCRIPT, "sh", *(name for name in TRUST_VARS if name in handed)]


def read(rc: int, out: str, *, box: str) -> Trust:
    """The script's answer, or `BoxCaRefused` when the box could not be given the certificates."""
    if rc != 0:
        why = _EXITS.get(rc) or f"the command that makes the bundle exited {rc}"
        raise BoxCaRefused(f"the box {box!r} could not be given the certificates {ENV_VAR} names: "
                           f"{why}")
    bundles: dict[str, str] = {}
    left: dict[str, list[str]] = {"kept": [], "broken": [], "nobundle": []}
    for line in out.splitlines():
        words = line.split()
        if len(words) < 3 or words[0] != "BOXCA" or words[2] not in TRUST_VARS:
            continue
        if words[1] == "set" and len(words) == 4:
            bundles[words[2]] = words[3]
        elif words[1] in left:
            left[words[1]].append(words[2])
    return Trust(bundles, tuple(left["kept"]), tuple(left["broken"]), tuple(left["nobundle"]))


def said(trust: Trust | None) -> tuple[bool, str, str]:
    """`(everything trusts them, message, remedy)` of a box proof run with the setting on.
    `trust` is None for a box that mounts nothing."""
    if trust is None:
        return (False, f"{ENV_VAR} is set and this box is not handed the file: its commands trust "
                       f"what the machine they run on trusts",
                "add the certificates to that machine's own trust store, or run the container box")
    parts, remedies = [], []
    if trust.bundles:
        parts.append(f"{', '.join(trust.bundles)} name the extra certificates of {ENV_VAR}")
    if trust.kept:
        parts.append(f"{', '.join(trust.kept)} left as `box.env` sets it")
        remedies.append("add the extra certificates to the file `box.env` names, or take the name "
                        "out of `box.env`")
    if trust.broken:
        parts.append(f"{', '.join(trust.broken)} left as the image sets it, naming no certificate")
        remedies.append("in the image, point it at a file that holds certificates, or unset it")
    if trust.no_bundle:
        parts.append(f"this image has no system certificate bundle to add to, so "
                     f"{', '.join(trust.no_bundle)} stay unset")
        remedies.append("install the image's CA certificates package")
    return not remedies, "; ".join(parts), "; ".join(remedies)
