"""A deployment names one PEM file of extra root certificates (`BEEVERFORGE_BOX_CA_FILE`), and every
box a job or a box proof starts trusts them beside the image's own roots, whatever its image.

WHAT WAS MISSING. A box trusted what was baked into its image, and the one way to add a root worked
only when this repository built the image. A deployment whose gateway or HTTPS service is signed by
a private CA could not run a published box image, or a project's own, against it.

The rows with no daemon read the command lines the box issues. The rows on a real daemon start real
boxes, as a job does, against a TLS server here whose certificate a throwaway CA signed.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import ipaddress
import logging
import os
import ssl
import subprocess
import threading
import uuid
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
import test_box_prove
import test_walking_skeleton as skeleton
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from beeverforge import box_prove, doctor, factory
from beeverforge.adapters.sandbox import box_ca, container
from beeverforge.adapters.sandbox.registry import build_sandbox
from beeverforge.contracts import Manifest
from beeverforge.contracts.project import BoxConfig, Project, ProviderRef
from beeverforge.onboarding import firstrun
from beeverforge.runtime.temporal import worker
from tests.one_live_preview import Probe, _docker_and_compose, require_images, required
from tests.pinned_probes import a_fully_pinned_probe_set

repo = skeleton.repo
_POPEN = subprocess.Popen

SETTING = "BEEVERFORGE_BOX_CA_FILE"
MOUNTED = "/opt/beeverforge-ca/extra-ca.pem"
NODE = "NODE_EXTRA_CA_CERTS"
REPLACING = ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE", "GIT_SSL_CAINFO")
BUNDLES = "/tmp/beeverforge-ca"


# ── a throwaway CA ───────────────────────────────────────────────────────────────────────────────

def _pem(certificate: x509.Certificate) -> bytes:
    return certificate.public_bytes(serialization.Encoding.PEM)


def _key_pem(key) -> bytes:
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                             serialization.NoEncryption())


def _certificate(name: str, key, *, issuer=None, issuer_key=None, ca: bool, ip: str = ""):
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    now = dt.datetime.now(dt.UTC)
    signer = issuer_key or key
    usage = dict.fromkeys(("digital_signature", "content_commitment", "key_encipherment",
                           "data_encipherment", "key_agreement", "key_cert_sign", "crl_sign",
                           "encipher_only", "decipher_only"), False)
    usage.update(dict.fromkeys(("key_cert_sign", "crl_sign") if ca else ("digital_signature",),
                               True))
    builder = (x509.CertificateBuilder()
               .subject_name(subject)
               .issuer_name(issuer.subject if issuer else subject)
               .public_key(key.public_key())
               .serial_number(x509.random_serial_number())
               .not_valid_before(now - dt.timedelta(days=1))
               .not_valid_after(now + dt.timedelta(days=2))
               .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
               .add_extension(x509.KeyUsage(**usage), critical=True)
               .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), False)
               .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(
                   signer.public_key()), False))
    if ip:
        builder = builder.add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ip))]), False)
    return builder.sign(signer, hashes.SHA256())


@pytest.fixture
def authority(tmp_path) -> SimpleNamespace:
    """A CA of this test alone: its certificate in a file, and a server certificate it signed."""
    ca_key, leaf_key = (ec.generate_private_key(ec.SECP256R1()) for _ in range(2))
    ca = _certificate("throwaway root", ca_key, ca=True)
    leaf = _certificate("127.0.0.1", leaf_key, issuer=ca, issuer_key=ca_key, ca=False,
                        ip="127.0.0.1")
    root = tmp_path / "root.pem"
    root.write_bytes(_pem(ca))
    root.chmod(0o644)
    chain, key = tmp_path / "leaf.pem", tmp_path / "leaf.key"
    chain.write_bytes(_pem(leaf))
    key.write_bytes(_key_pem(leaf_key))
    return SimpleNamespace(file=root, pem=_pem(ca), key_pem=_key_pem(ca_key), chain=chain, key=key)


@pytest.fixture(autouse=True)
def _no_setting(monkeypatch, tmp_path):
    monkeypatch.delenv(SETTING, raising=False)
    monkeypatch.delenv("BEEVERFORGE_TOOLBOX_VOLUME", raising=False)
    monkeypatch.delenv("BEEVERFORGE_WORK_DIR", raising=False)
    # A PROOFS DIRECTORY OF ITS OWN: two tests that prove the same made-up project at the same
    # time, in two workers of one run, would refuse each other at the proof's lock
    monkeypatch.setenv("BEEVERFORGE_PROOFS", str(tmp_path / "proofs"))


@pytest.fixture
def named(monkeypatch, authority) -> Path:
    monkeypatch.setenv(SETTING, str(authority.file))
    return authority.file


# ── a daemon that only listens ───────────────────────────────────────────────────────────────────

class _Daemon:
    """`container._host` and the box's `docker exec`, answering as a daemon would and keeping what
    was asked."""

    def __init__(self, monkeypatch, *, script=(0, "")) -> None:
        self.asked: list[list[str]] = []
        self.commands: list[list[str]] = []
        self.script = script
        def popen(argv, **kw):
            self.commands.append(list(argv))
            return _POPEN(["true"], **kw)

        monkeypatch.setattr(container, "_host", self)
        monkeypatch.setattr(container, "_materialize_workspace", lambda **_kw: None)
        monkeypatch.setattr(container.subprocess, "Popen", popen)

    def __call__(self, argv, timeout=container._HOST_TIMEOUT, env=None):
        self.asked.append(list(argv))
        if argv[:2] == ["docker", "inspect"]:
            return 1, ""                       # no leftover wears the box's name
        if argv[:2] == ["docker", "exec"] and "sh" in argv:
            rc, out = self.script
            kept = argv[argv.index("sh", argv.index("-c")) + 1:]
            lines = [f"BOXCA kept {n}" for n in kept]
            lines += [f"BOXCA set {n} {MOUNTED if n == NODE else f'{BUNDLES}/{n}.pem'}"
                      for n in (NODE, *REPLACING) if n not in kept]
            return rc, out or "\n".join(lines)
        return 0, ""

    def run_command(self) -> list[str]:
        [run] = [a for a in self.asked if a[:3] == ["docker", "run", "-d"]]
        return run


def _mount_of(run: list[str]) -> list[str]:
    return [run[i + 1] for i, word in enumerate(run) if word == "--mount"]


def _env_of(argv: list[str]) -> list[str]:
    return [argv[i + 1] for i, word in enumerate(argv) if word == "-e"]


def _project(repo: str = "/repo", **box) -> Project:
    return Project(name="acme", repo_path=str(repo),
                   tracker=ProviderRef(kind="github", repo="acme/widgets"),
                   forge=ProviderRef(kind="github", repo="acme/widgets"),
                   box=BoxConfig(**box))


def _a_jobs_box(repo, monkeypatch):
    """The box of the runner a job is given."""
    monkeypatch.setattr(factory, "resolve_repo_path", lambda *_a, **_kw: repo)
    monkeypatch.setattr("beeverforge.loader.load_manifest",
                        lambda *_a, **_kw: Manifest(validate={"test": "true"}))
    runner = factory.build_runner(_project(repo, image="registry.example/ci:1"), "#1",
                                  sandbox="container", image="registry.example/ci:1",
                                  review=False)
    return runner.sandbox


def _through_a_jobs_box(repo, monkeypatch) -> _Daemon:
    daemon = _Daemon(monkeypatch)
    box = _a_jobs_box(repo, monkeypatch)
    ws = box.prepare(repo_path=repo, base_branch="main", branch="beeverforge/1")
    box.run(workspace=ws, command="true", timeout=60)
    return daemon


def _through_a_proofs_box(repo, monkeypatch) -> _Daemon:
    daemon = _Daemon(monkeypatch)
    project = _project(repo, image="registry.example/ci:1")
    with box_prove.box_probes(project, "registry.example/ci:1", repo_path=repo,
                              manifest=Manifest(version=1, base_branch="main"), key="acme",
                              sandbox="container", start_from="main") as probes:
        probes.run_in_box("true")
    return daemon


BOXES = pytest.mark.parametrize("through", [_through_a_jobs_box, _through_a_proofs_box],
                                ids=["job", "proof"])


# ── criterion 1: every box a job or a proof starts ───────────────────────────────────────────────

@BOXES
def test_the_box_has_the_file_mounted_read_only_and_node_is_told_it(through, repo, named,
                                                                    monkeypatch):
    daemon = through(repo, monkeypatch)

    assert _mount_of(daemon.run_command()) == [
        f"type=bind,source={named},target={MOUNTED},readonly"]
    [command] = daemon.commands
    assert f"{NODE}={MOUNTED}" in _env_of(command)
    assert {f"{n}={BUNDLES}/{n}.pem" for n in REPLACING} <= set(_env_of(command))


def test_the_rehearsals_box_is_handed_the_file_too(repo, named, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    daemon = _Daemon(monkeypatch)
    probes = firstrun.probes_for(_project(repo))

    probes.build_box().prepare(repo_path=repo, base_branch="main", branch="beeverforge/1")

    assert _mount_of(daemon.run_command()) == [
        f"type=bind,source={named},target={MOUNTED},readonly"]


@pytest.mark.parametrize("kind, why", [("fargate", "another machine"), ("worktree", "no image")])
def test_the_doctor_says_plainly_when_this_deployments_box_is_not_handed_the_file(
        kind, why, named, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", kind)

    line = _doctor_line()

    assert line.ok and "NOT handed" in line.message and why in line.message
    assert SETTING in line.note


def test_the_proof_of_a_box_that_mounts_nothing_says_so(repo, named, monkeypatch):
    monkeypatch.setattr(factory, "resolve_repo_path", lambda *_a, **_kw: repo)
    with box_prove.box_probes(_project(repo), "", repo_path=repo,
                              manifest=Manifest(version=1, base_branch="main"), key="acme",
                              sandbox="worktree", start_from="main") as probes:
        trusted, message, remedy = probes.extra_ca()

    assert not trusted and SETTING in message and "not handed" in message and remedy


def test_the_proof_records_what_it_could_not_give_as_a_warning_and_not_a_failure():
    probes = test_box_prove._probes(
        extra_ca=lambda: (False, "SSL_CERT_FILE left as `box.env` sets it", "do this"))

    proof = box_prove.prove("acme", "img", probes)

    [finding] = [f for f in proof.findings if f.check == "extra CA"]
    assert finding.advisory and not finding.ok and finding not in proof.failures()


def test_a_box_that_cannot_be_given_the_certificates_is_not_left_running(repo, named, monkeypatch):
    daemon = _Daemon(monkeypatch, script=(3, "unused"))
    box = build_sandbox("container", image="img", project="acme", ca_file=str(named))

    with pytest.raises(RuntimeError) as refused:
        box.prepare(repo_path=repo, base_branch="main", branch="beeverforge/1")

    assert SETTING in str(refused.value) and "read" in str(refused.value)
    assert daemon.asked[-1][:3] == ["docker", "rm", "-f"]


# ── criterion 4: unset, nothing changed ──────────────────────────────────────────────────────────

def _without_the_clone(argv: list[str]) -> list[str]:
    return ["<clone>" if word.endswith(":/workspace") else word for word in argv]


@BOXES
def test_unset_the_box_is_asked_for_exactly_what_it_was_before(through, repo, authority,
                                                               monkeypatch):
    unset = through(repo, monkeypatch)
    monkeypatch.setenv(SETTING, "   ")
    blank = through(repo, monkeypatch)
    monkeypatch.setenv(SETTING, str(authority.file))
    on = through(repo, monkeypatch)

    # the run with the setting on, less what the setting alone adds
    run = list(on.run_command())
    at = run.index("--mount")
    del run[at:at + 2]
    command = list(on.commands[0])
    for flag in [f"{NODE}={MOUNTED}", *(f"{n}={BUNDLES}/{n}.pem" for n in REPLACING)]:
        at = command.index(flag)
        del command[at - 1:at + 1]

    for off in (unset, blank):
        assert _without_the_clone(off.run_command()) == _without_the_clone(run)
        assert off.commands == [command]
        assert len(off.asked) == len(on.asked) - 1, "a command was issued for a setting nobody set"


def test_unset_the_deployment_adds_no_knob(repo):
    assert "ca_file" not in factory.box_knobs(_project(repo))


# ── criterion 5: a file no box may be handed ─────────────────────────────────────────────────────

MARK = "do-not-repeat-7f3a"


def _bad(kind: str, authority, where: Path) -> str:
    """The value the setting holds, for one way of being wrong."""
    if kind == "relative":
        return "certs/root.pem"
    if kind == "missing":
        return str(where / "nowhere.pem")
    if kind == "directory":
        return str(where)
    if kind == "comma":
        return f"{where}/a,b.pem"
    body = {
        "oversized": b"",
        "empty": b"",
        "not PEM": MARK.encode(),
        "binary": authority.pem + b"\xff\xfe" + MARK.encode(),
        "private key": authority.key_pem,
        "certificate and key": authority.pem + authority.key_pem,
        "another block": authority.pem + f"-----BEGIN {MARK}-----\n".encode(),
        "broken certificate": (f"-----BEGIN CERTIFICATE-----\n{MARK}\n"
                               "-----END CERTIFICATE-----\n").encode(),
        "cut short": authority.pem + b"-----BEGIN CERTIFICATE-----\nMIIB",
    }[kind]
    if kind == "oversized":
        # a good certificate, then comment until the file is over the limit: only its size is wrong
        body = authority.pem + b"#" * box_ca._MAX_BYTES
    file = where / "bad.pem"
    file.write_bytes(body)
    return str(file)


WRONG = ["relative", "missing", "directory", "comma", "empty", "not PEM", "binary",
         "private key", "certificate and key", "another block", "broken certificate", "cut short", "oversized"]


def _says_the_setting_and_nothing_of_the_file(said: str, authority) -> None:
    assert SETTING in said
    assert MARK not in said
    for pem in (authority.pem, authority.key_pem):
        assert not any(line in said for line in pem.decode().splitlines()[1:-1])


@pytest.mark.parametrize("kind", WRONG)
def test_no_box_is_started_with_a_file_it_may_not_be_handed(kind, authority, repo, tmp_path,
                                                            monkeypatch, caplog):
    monkeypatch.setenv(SETTING, _bad(kind, authority, tmp_path))
    daemon = _Daemon(monkeypatch)
    box = _a_jobs_box(repo, monkeypatch)

    with caplog.at_level(logging.DEBUG), pytest.raises(RuntimeError) as refused:
        box.prepare(repo_path=repo, base_branch="main", branch="beeverforge/1")

    assert daemon.asked == [], "docker was asked something for a box that must not exist"
    _says_the_setting_and_nothing_of_the_file(str(refused.value) + caplog.text, authority)


def _doctor_line() -> doctor.Finding:
    probes = a_fully_pinned_probe_set(box_ca=doctor._box_ca_state)
    [line] = [f for f in doctor.diagnose(probes).findings if f.check == "box_ca"]
    return line


@pytest.mark.parametrize("kind", WRONG)
def test_the_doctor_names_the_setting_and_nothing_of_the_file(kind, authority, tmp_path,
                                                              monkeypatch):
    monkeypatch.setenv(SETTING, _bad(kind, authority, tmp_path))

    line = _doctor_line()

    assert not line.ok and line.remedy
    _says_the_setting_and_nothing_of_the_file(line.message + line.remedy, authority)


@pytest.mark.parametrize("kind", ["missing", "private key"])
def test_the_worker_does_not_start_with_such_a_file(kind, authority, tmp_path, monkeypatch,
                                                    caplog):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv(SETTING, _bad(kind, authority, tmp_path))
    # whatever comes after the check is not this test's: a worker that gets there has started
    monkeypatch.setattr("beeverforge.registry.seed_registry",
                        lambda: pytest.fail("the worker went on to start"))

    with caplog.at_level(logging.DEBUG), pytest.raises(SystemExit) as stopped:
        asyncio.run(worker.main())

    _says_the_setting_and_nothing_of_the_file(str(stopped.value) + caplog.text, authority)


def test_the_doctor_counts_a_good_file_and_says_nothing_when_unset(named, monkeypatch):
    monkeypatch.setenv("BEEVERFORGE_SANDBOX", "container")
    line = _doctor_line()
    assert line.ok and "1 certificate" in line.message

    monkeypatch.delenv(SETTING)
    probes = a_fully_pinned_probe_set(box_ca=doctor._box_ca_state)
    assert not [f for f in doctor.diagnose(probes).findings if f.check == "box_ca"]


# ── real boxes: criteria 2, 3 and 6 ──────────────────────────────────────────────────────────────

ALPINE, DEBIAN = "alpine:3", "debian:12-slim"
RECIPES = {
    "alpine": (ALPINE, "RUN apk add --no-cache git curl nodejs py3-requests ca-certificates\n"),
    "debian": (DEBIAN, "RUN apt-get update && apt-get install -y --no-install-recommends git curl "
                       "nodejs python3-requests ca-certificates && rm -rf /var/lib/apt/lists/*\n"),
}


def _on_a_daemon(test):
    for mark in (pytest.mark.slow, pytest.mark.xdist_group("docker"),
                 pytest.mark.skipif(not _docker_and_compose(), reason="needs a Docker daemon")):
        test = mark(test)
    return test


@pytest.fixture(scope="module")
def images():
    """Box images built for this module and removed after it: `images(base, dockerfile_lines)`."""
    built: dict[tuple[str, str], str] = {}

    def build(base: str, lines: str) -> str:
        require_images(base)
        if (base, lines) not in built:
            tag = f"beeverforge-box-ca:{uuid.uuid4().hex[:8]}"
            done = subprocess.run(["docker", "build", "-q", "-t", tag, "-"], capture_output=True,
                                  text=True, input=f"FROM {base}\n{lines}", timeout=600)
            required(Probe(ok=done.returncode == 0,
                           why=f"a box image could not be built from `{base}` on this daemon: "
                               f"{done.stderr.strip()[-300:]}"))
            built[(base, lines)] = tag
        return built[(base, lines)]

    yield build
    if built:
        subprocess.run(["docker", "rmi", "-f", *built.values()], capture_output=True)


@pytest.fixture
def boxes(repo):
    """Start a real box as a job does (on the host's network, to reach the server here), and
    remove every one afterwards: `boxes(image, ca_file, **knobs)` answers `run(command)`."""
    started: list = []

    def start(image: str, ca_file: Path | None, **knobs):
        box = build_sandbox("container", image=image, project=f"ca-{uuid.uuid4().hex[:8]}",
                            network="host", ca_file=str(ca_file) if ca_file else None, **knobs)
        ws = box.prepare(repo_path=repo, base_branch="main", branch="beeverforge/1")
        started.append((box, ws))

        def run(command: str) -> tuple[int, str]:
            return box.run(workspace=ws, command=command, timeout=120)

        run.box = box
        return run

    yield start
    for box, ws in started:
        box.cleanup(workspace=ws)


@pytest.fixture
def server(authority, tmp_path):
    """An HTTPS server here whose certificate the throwaway CA signed, serving a git repository."""
    served = tmp_path / "served"
    served.mkdir()
    (served / "index.html").write_text("here\n")
    bare = served / "repo.git"
    subprocess.run(["git", "init", "--bare", "-q", "-b", "main", str(bare)], check=True)
    subprocess.run(["git", "-C", str(tmp_path / "repo"), "push", "-q", str(bare), "main"],
                   check=True)
    subprocess.run(["git", "-C", str(bare), "update-server-info"], check=True)
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(authority.chain, authority.key)

    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, *_args):
            pass

    class Server(ThreadingHTTPServer):
        def handle_error(self, request, client_address):
            pass                                  # a refused handshake is what is being tested

        def get_request(self):
            sock, addr = super().get_request()
            return tls.wrap_socket(sock, server_side=True, do_handshake_on_connect=False), addr

    httpd = Server(("127.0.0.1", 0), partial(Quiet, directory=str(served)))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"https://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()
    httpd.server_close()
    thread.join(30)


def _clients(url: str) -> dict[str, str]:
    node = ("require('https').get(process.argv[1], r => { r.resume(); "
            "process.exit(r.statusCode === 200 ? 0 : 1) }).on('error', e => "
            "{ console.error(e.code); process.exit(2) })")
    return {
        "node": f'node -e "{node}" {url}/index.html',
        "requests": f"python3 -c \"import requests; requests.get('{url}/index.html', "
                    "timeout=30).raise_for_status()\"",
        "curl": f"curl -sS --max-time 30 -o /dev/null {url}/index.html",
        "git": f"git ls-remote {url}/repo.git",
    }


@_on_a_daemon
@pytest.mark.parametrize("family", sorted(RECIPES))
def test_node_requests_curl_and_git_reach_the_server_with_the_setting_and_not_without(
        family, images, boxes, server, authority):
    image = images(*RECIPES[family])
    with_it, without = boxes(image, authority.file), boxes(image, None)

    for client, command in _clients(server).items():
        rc, out = with_it(command)
        assert rc == 0, f"{client} with the setting: {out}"
        rc, out = without(command)
        assert rc != 0 and "not found" not in out, f"{client} without the setting: {rc} {out}"
        assert any(w in out.lower() for w in ("certificate", "ssl", "self_signed", "verify")), out


COUNT = "grep -c 'BEGIN CERTIFICATE'"


def _values(run) -> dict[str, str]:
    rc, out = run("; ".join(f'echo "{n}=${n}"' for n in (NODE, *REPLACING)))
    assert rc == 0, out
    return dict(line.split("=", 1) for line in out.splitlines() if "=" in line)


@_on_a_daemon
@pytest.mark.parametrize("family", sorted(RECIPES))
def test_the_bundle_holds_the_images_roots_and_the_extra_one(family, images, boxes, authority):
    run = boxes(images(*RECIPES[family]), authority.file)
    system = int(run(f"{COUNT} /etc/ssl/certs/ca-certificates.crt")[1].strip())

    values = _values(run)

    assert values.pop(NODE) == MOUNTED
    assert system > 10
    for name, path in values.items():
        assert path == f"{BUNDLES}/{name}.pem"
        assert int(run(f"{COUNT} {path}")[1].strip()) == system + 1, name
    assert run(f"echo x >> {MOUNTED}")[0] != 0, "the mounted file can be written"


#: Every place the usual families keep the system bundle.
BUNDLE_PLACES = ("/etc/ssl/certs/ca-certificates.crt",             # Debian, Ubuntu, Alpine
                 "/etc/pki/tls/certs/ca-bundle.crt",               # RHEL, Fedora
                 "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",  # RHEL, Fedora
                 "/etc/ssl/ca-bundle.pem",                         # SUSE
                 "/etc/ssl/cert.pem")                              # the OpenSSL default


@_on_a_daemon
@pytest.mark.parametrize("place", BUNDLE_PLACES)
def test_a_system_bundle_is_found_in_each_place_a_family_keeps_it(place, images, boxes,
                                                                 authority):
    # the image is left with its bundle in this one place and in no other
    image = images(ALPINE, "RUN apk add --no-cache git ca-certificates "
                           "&& cp /etc/ssl/certs/ca-certificates.crt /root/roots "
                           f"&& rm -f {' '.join(BUNDLE_PLACES)} "
                           f"&& mkdir -p {os.path.dirname(place)} && mv /root/roots {place}\n")
    run = boxes(image, authority.file)
    system = int(run(f"{COUNT} {place}")[1].strip())

    rc, out = run(f"{COUNT} $SSL_CERT_FILE")

    assert system > 10
    assert rc == 0 and int(out.strip()) == system + 1, out


@_on_a_daemon
def test_an_image_with_no_system_bundle_is_given_node_alone_and_says_so(images, boxes, authority):
    image = images(ALPINE, "RUN apk add --no-cache git && rm -rf /etc/ssl/certs/* "
                           "/etc/ssl/cert.pem /etc/ssl1.1/cert.pem\n")
    run = boxes(image, authority.file)

    assert _values(run) == {NODE: MOUNTED, **dict.fromkeys(REPLACING, "")}
    assert run.box.trust.no_bundle == REPLACING


@_on_a_daemon
def test_a_file_the_image_names_keeps_its_roots_and_gains_the_extra_one(images, boxes, authority):
    own = _pem(_certificate("the image's own", ec.generate_private_key(ec.SECP256R1()), ca=True))
    lines = (f"RUN apk add --no-cache git ca-certificates && printf '%b' "
             f"'{own.decode().replace(chr(10), chr(92) + 'n')}' > /etc/own.pem\n"
             f"ENV {NODE}=/etc/own.pem REQUESTS_CA_BUNDLE=/etc/own.pem "
             f"CURL_CA_BUNDLE=/etc/nowhere.pem\n")
    run = boxes(images(ALPINE, lines), authority.file)

    values = _values(run)

    for name in (NODE, "REQUESTS_CA_BUNDLE"):
        assert values[name] == f"{BUNDLES}/{name}.pem"
        assert int(run(f"{COUNT} {values[name]}")[1].strip()) == 2, name
    assert values["CURL_CA_BUNDLE"] == "/etc/nowhere.pem", "a broken setting was hidden"
    assert run.box.trust.broken == ("CURL_CA_BUNDLE",)


@_on_a_daemon
def test_what_box_env_sets_is_left_as_the_project_set_it(images, boxes, authority, monkeypatch):
    monkeypatch.setenv("SSL_CERT_FILE", "/workspace/README.md")
    monkeypatch.setenv(NODE, "/etc/the-projects.pem")
    run = boxes(images(*RECIPES["alpine"]), authority.file, extra_env=("SSL_CERT_FILE", NODE))

    values = _values(run)

    assert values["SSL_CERT_FILE"] == "/workspace/README.md"
    assert values[NODE] == "/etc/the-projects.pem"
    assert values["CURL_CA_BUNDLE"] == f"{BUNDLES}/CURL_CA_BUNDLE.pem"
    assert run.box.trust.kept == (NODE, "SSL_CERT_FILE")


@_on_a_daemon
def test_a_box_whose_user_cannot_read_the_file_is_refused_by_name(images, boxes, authority,
                                                                  tmp_path, monkeypatch):
    # another user, in the group a shared work directory lets into the clone
    monkeypatch.setenv("BEEVERFORGE_WORK_DIR", str(tmp_path / "work"))
    image = images(ALPINE, "RUN apk add --no-cache git && adduser -D -u 4321 other\n"
                           f"USER 4321:{os.getgid()}\nENV HOME=/home/other\n")
    authority.file.chmod(0o600)

    with pytest.raises(RuntimeError) as refused:
        boxes(image, authority.file)

    assert SETTING in str(refused.value) and "readable" in str(refused.value)


@_on_a_daemon
def test_the_proofs_trust_check_counts_what_each_variable_holds(images, named, repo, monkeypatch):
    image = images(*RECIPES["alpine"])
    project = _project(repo, image=image)
    monkeypatch.setattr(factory, "resolve_repo_path", lambda *_a, **_kw: repo)

    with box_prove.box_probes(project, image, repo_path=repo,
                              manifest=Manifest(version=1, base_branch="main"),
                              key=f"ca-{uuid.uuid4().hex[:8]}", sandbox="container",
                              start_from="main") as probes:
        counted = probes.trust_files()
        system = int(probes.run_in_box(f"{COUNT} /etc/ssl/certs/ca-certificates.crt")[1].strip())
        trusted, message, _remedy = probes.extra_ca()

    assert counted == {NODE: 1, **dict.fromkeys(REPLACING, system + 1)}
    assert trusted and NODE in message and SETTING in message


#: One way a variable of the box is left not trusting the extra roots: what the image is, what
#: `box.env` names, the variables it leaves, and a fragment of what the proof says to do about it.
LEFT_UNTRUSTED = {
    "kept": ("RUN apk add --no-cache git ca-certificates\n", ("SSL_CERT_FILE",),
             ("SSL_CERT_FILE",), "`box.env`"),
    "broken": ("RUN apk add --no-cache git ca-certificates\n"
               "ENV CURL_CA_BUNDLE=/etc/nowhere.pem\n", (), ("CURL_CA_BUNDLE",), "in the image"),
    "no bundle": ("RUN apk add --no-cache git && rm -rf /etc/ssl/certs/* /etc/ssl/cert.pem "
                  "/etc/ssl1.1/cert.pem\n", (), REPLACING, "CA certificates package"),
}


@_on_a_daemon
@pytest.mark.parametrize("why", sorted(LEFT_UNTRUSTED))
def test_the_proof_warns_and_says_what_to_do_when_a_client_will_not_trust_the_roots(
        why, images, named, repo, monkeypatch):
    lines, handed, left, remedy = LEFT_UNTRUSTED[why]
    image = images(ALPINE, lines)
    for name in handed:
        monkeypatch.setenv(name, "/workspace/README.md")
    project = _project(repo, image=image, env=list(handed))
    monkeypatch.setattr(factory, "resolve_repo_path", lambda *_a, **_kw: repo)

    with box_prove.box_probes(project, image, repo_path=repo,
                              manifest=Manifest(version=1, base_branch="main"),
                              key=f"ca-{uuid.uuid4().hex[:8]}", sandbox="container",
                              start_from="main") as probes:
        proof = box_prove.prove("acme", "img", test_box_prove._probes(extra_ca=probes.extra_ca))

    [finding] = [f for f in proof.findings if f.check == "extra CA"]
    assert not finding.ok and finding.advisory
    assert all(name in finding.message for name in left), finding.message
    assert remedy in finding.remedy, finding.remedy
