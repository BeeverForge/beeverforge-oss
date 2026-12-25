"""THE CANDIDATE, INSTALLED BY ITS OWN `install.sh` INTO A FOLDER, A COMPOSE PROJECT AND PORTS OF
THE RUN'S OWN, and taken down to exactly what the run started.

A TAG is installed as the release page says: that release's `install.sh`, assets and images. A
COMMIT has no release, so its images are built here and its `install.sh` runs unmodified with its
two network reads answered from the commit: `curl` of a release asset gets the file the release
job's own script assembles from that commit, and `docker pull` of an image built here does nothing.

WHAT KEEPS AN EXISTING INSTALLATION OUT OF REACH: a compose project name, ports, work, repository
and HOME folders of the run's own; an override for the two names `docker-compose.yml` fixes
(`beeverforge-core` and the toolbox volume); and an environment built from nothing, because a
variable of the operator's shell would win over the installation's own file."""

from __future__ import annotations

import json
import os
import re
import secrets
import shlex
import shutil
import stat
from pathlib import Path

from tests.journey.long.core import Run, StageFailed

REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
RELEASES = "https://github.com/BeeverForge/beeverforge-oss/releases"
REGISTRY = "ghcr.io/beeverforge"
BUILT = ("base", "worker", "sandbox", "cli")
#: the agent's credential, as the person running the journey hands it: exactly one of these
CREDENTIALS = {"JOURNEY_CLAUDE_CODE_OAUTH_TOKEN": ("CLAUDE_CODE_OAUTH_TOKEN", "subscription"),
               "JOURNEY_ANTHROPIC_API_KEY": ("ANTHROPIC_API_KEY", "api_key")}
#: what of the operator's shell the installation's commands may see
KEPT_ENVIRONMENT = ("PATH", "DOCKER_HOST", "DOCKER_CONTEXT", "DOCKER_CONFIG", "LANG", "LC_ALL",
                    "TMPDIR", "SSL_CERT_FILE")
REQUESTER, ADMIN = "ana", "rui"
#: the operator's central guidelines: an empty folder named as theirs is a finding of `doctor`
GUIDELINE = """# How we work

Say in the pull request what changed and why. Add a test for every behaviour that changes.
"""
#: seconds each call of the clean-up may take at most, inside `core.CLEANUP_SECONDS` for all
LOGS_WITHIN, STACK_WITHIN, DOCKER_WITHIN = 60, 420, 120
_SECRET_NAME = re.compile(r"^(?!#).*(TOKEN|SECRET|PASSWORD|API_KEY|KEY_CONTENT|_PAT$)")


class Refused(Exception):
    """The run cannot start; nothing was touched."""


def credential(environ: dict[str, str]) -> tuple[str, str, str]:
    """`(variable the installation reads, value, --claude-auth)`."""
    given = [name for name in CREDENTIALS if (environ.get(name) or "").strip()]
    if len(given) != 1:
        raise Refused("set exactly one of " + " or ".join(CREDENTIALS)
                      + " to the credential the agent will spend on")
    variable, auth = CREDENTIALS[given[0]]
    return variable, environ[given[0]].strip(), auth


def set_env(path: Path, values: dict[str, str]) -> None:
    """Each of `values` in the env file, over the line it has or appended; readable by us alone."""
    lines = [line for line in path.read_text().splitlines()
             if line.split("=", 1)[0].strip() not in values]
    path.write_text("\n".join([*lines, *(f"{k}={v}" for k, v in values.items())]) + "\n")
    path.chmod(0o600)


class Installation:
    def __init__(self, run: Run, folder: Path, environ: dict[str, str]) -> None:
        self.run = run
        self.root = folder.resolve()
        self.credential = credential(environ)
        run.secrets.add(self.credential[1])
        self.name = f"bfj-{secrets.token_hex(4)}"
        self.dir = self.root / "install"
        self.repos = self.root / "repos"
        self.tokens = {who: secrets.token_urlsafe(24) for who in (REQUESTER, ADMIN)}
        run.secrets.update(self.tokens.values())
        ports = {name: run.world.free_port() for name in
                 ("PANEL_PORT", "BEEVERFORGE_CORE_PORT", "TEMPORAL_PORT", "TEMPORAL_UI_PORT")}
        self.url = f"http://localhost:{ports['PANEL_PORT']}"
        home = environ.get("HOME", "")
        self.env = {k: environ[k] for k in KEPT_ENVIRONMENT if environ.get(k)}
        # the docker CLI's own folder, where its context and plugins are, while HOME moves
        self.env.setdefault("DOCKER_CONFIG", os.path.join(home, ".docker"))
        self.env |= {
            "HOME": str(self.root / "home"), "XDG_DATA_HOME": str(self.root / "data"),
            "COMPOSE_PROJECT_NAME": self.name,
            "BEEVERFORGE_WORK_DIR": str(self.root / "work"),
            "BEEVERFORGE_REPOS_DIR": str(self.repos),
            "BEEVERFORGE_GUIDELINES_DIR": str(self.root / "guidelines"),
            **{k: str(v) for k, v in ports.items()}}
        #: the images this run built, which are the only ones it removes
        self.built: list[str] = []
        #: the tag of the images it runs, known once `install.sh` is handed one
        self.version = ""

    # ── commands ──
    def command(self, argv: list[str], *, cwd: Path | None = None, env: dict | None = None,
                stdin: str | None = None, timeout: float | None = None, check: bool = True):
        self.run.commands.append(" ".join(argv[:-1] + [argv[-1][:200]]))
        if self.run.cleanup_until is not None:
            timeout = self.run.within(timeout or DOCKER_WITHIN)
        done = self.run.world.run(argv, env=env or self.env, cwd=str(cwd or self.root),
                                  stdin=stdin,
                                  timeout=timeout or self.run.remaining())
        if check and done.code:
            raise StageFailed(f"{shlex.join(argv[:6])} exited {done.code}: "
                              f"{(done.err or done.out)[-1500:]}")
        return done

    def compose(self, *args: str, **more):
        return self.command(["docker", "compose", "--env-file", ".env.compose", *args],
                            cwd=self.dir, **more)

    def on_this_machine(self, *args: str):
        """`beeverforge <args>` about THIS MACHINE: from the CLI image, as this user, in the
        installation's folder, which is how `install.sh` runs it (`_cli`). The worker is not where
        to ask: neither that folder nor its `.env.compose` is mounted there."""
        image, work = f"{REGISTRY}/beeverforge-cli:{self.version}", self.env["BEEVERFORGE_WORK_DIR"]
        run = ["docker", "run", "--rm", "-u", f"{os.getuid()}:{os.getgid()}"]
        endpoint = self.command(["docker", "context", "inspect", "--format",
                                 "{{.Endpoints.docker.Host}}"], check=False).out.strip()
        if endpoint and not endpoint.startswith("unix://"):
            reach = ["-e", f"DOCKER_HOST={endpoint}"]
        else:
            socket = endpoint.removeprefix("unix://") or "/var/run/docker.sock"
            reach = ["-v", f"{socket}:/var/run/docker.sock"]
            # the group the socket has IN a container, which on Docker Desktop is not the host's
            group = self.command([*run, *reach, "--entrypoint", "stat", image, "-c", "%g",
                                  "/var/run/docker.sock"], check=False).out.strip()
            reach += ["--group-add", group] if group.isdigit() else []
        return self.command([*run, *reach, "-v", f"{self.dir}:/out", "-v", f"{work}:{work}",
                             "-e", f"BEEVERFORGE_WORK_DIR={work}",
                             "-e", f"BEEVERFORGE_VERSION={self.version}", image, *args],
                            check=False)

    # ── installing ──
    def install(self) -> None:
        for folder in ("home", "data", "work", "repos", "guidelines", "install"):
            (self.root / folder).mkdir(parents=True, exist_ok=True)
        (self.root / "guidelines" / "how-we-work.md").write_text(GUIDELINE)
        (self.dir / "docker-compose.override.yml").write_text(self.override())
        tag = self.run.candidate
        if re.fullmatch(r"v\d+\.\d+\.\d+(-[0-9A-Za-z.]+)?", tag):
            installer, version, env = self.root / "install.sh", tag, self.env
            self.command(["curl", "-fsSL", f"{RELEASES}/download/{tag}/install.sh",
                          "-o", str(installer)])
        else:
            installer, version, env = self._from_a_commit(tag)
        self.version = version
        said = self.command(
            ["sh", str(installer), "--dir", str(self.dir), "--version", version, "--no-run", "--",
             "--forge", "local", "--tracker", "local", "--harness", "claude_code",
             "--claude-auth", self.credential[2], "--channel", "panel", "--panel-local"], env=env)
        self.run.logs["install"] = said.out + said.err
        written = self.dir / ".env.compose"
        if not written.exists():
            raise StageFailed("install.sh finished and wrote no .env.compose")
        set_env(written, {
            self.credential[0]: self.credential[1],
            "BEEVERFORGE_WORK_DIR": self.env["BEEVERFORGE_WORK_DIR"],
            "BEEVERFORGE_REPOS_DIR": self.env["BEEVERFORGE_REPOS_DIR"],
            "BEEVERFORGE_GUIDELINES_DIR": self.env["BEEVERFORGE_GUIDELINES_DIR"],
            "PANEL_PORT": self.env["PANEL_PORT"], "BEEVERFORGE_PANEL_URL": self.url,
            "BEEVERFORGE_PANEL_TOKENS": f"{self.tokens[ADMIN]}:{ADMIN}:Rui",
            "BEEVERFORGE_PRODUCT_TOKENS": f"{self.tokens[REQUESTER]}:{REQUESTER}:Ana"})
        # what `init` generated for this deployment is withheld from the report too
        for line in written.read_text().splitlines():
            name, _, value = line.partition("=")
            if value.strip() and _SECRET_NAME.search(name):
                self.run.secrets.add(value.strip().strip('"'))
        self.compose("up", "-d")

        def answers() -> bool:
            try:
                return self.run.world.http("GET", f"{self.url}/healthz", timeout=10)[0] == 200
            except OSError:
                return False

        self.run.wait_for("the panel answering", answers, within=900, every=5)

    def override(self) -> str:
        core = f"{self.name}-core"
        return (f"services:\n  core:\n    container_name: {core}\n  worker:\n    environment:\n"
                f"      BEEVERFORGE_PANEL_CONTAINER: {core}\n"
                f"      BEEVERFORGE_TOOLBOX_VOLUME: {self.name}_beeverforge_toolbox\n")

    def _from_a_commit(self, asked: str) -> tuple[Path, str, dict[str, str]]:
        """Build the commit and return its own installer, the version it installs, and the
        environment in which its two network reads are answered from here."""
        sha = self.command(["git", "rev-parse", "--verify", f"{asked}^{{commit}}"],
                           cwd=REPOSITORY_ROOT).out.strip()
        version = f"journey-{sha[:12]}-{self.name[4:]}"
        source, assets, shims = (self.root / n for n in ("source", "assets", "shims"))
        for folder in (source, assets, shims):
            folder.mkdir()
        self.command(["git", "archive", "--format=tar", "-o", str(self.root / "source.tar"), sha],
                     cwd=REPOSITORY_ROOT)
        self.command(["tar", "-xf", str(self.root / "source.tar"), "-C", str(source)])
        # recorded before the build, so a half-built candidate is removed too
        self.built = [f"{REGISTRY}/beeverforge-{name}:{version}" for name in BUILT]
        self.command(["docker", "compose", "--profile", "build", "build"], cwd=source,
                     env=self.env | {"BEEVERFORGE_VERSION": version})
        self.command(["sh", "scripts/collect-release-assets.sh", str(assets)], cwd=source)
        write_shims(shims, assets, version, shutil.which("curl", path=self.env.get("PATH")),
                    shutil.which("docker", path=self.env.get("PATH")))
        env = self.env | {"PATH": f"{shims}{os.pathsep}{self.env.get('PATH', '')}"}
        self.run.notes.append(
            f"The candidate is the commit {sha}: its images were built on this machine and its own "
            f"install.sh was given its release assets and images from that build, not from a "
            f"published release.")
        return source / "install.sh", version, env

    # ── taking down ──
    def down(self) -> None:
        """What the run started, and nothing else. Every step is tried; what fails is said."""
        for what, step in (("the logs", self._logs), ("the stack", self._stack),
                           ("boxes and previews", self._leftovers), ("the images", self._images),
                           ("the credential file", self._forget)):
            try:
                step()
            except BaseException as exc:  # noqa: BLE001 — the next step still runs
                self.run.left_behind.append(f"{what}: {exc}")

    def _logs(self) -> None:
        if (self.dir / "docker-compose.yml").exists() and (self.dir / ".env.compose").exists():
            done = self.compose("logs", "--no-color", "--tail", "5000", timeout=LOGS_WITHIN,
                                check=False)
            self.run.logs["compose"] = done.out + done.err

    def _stack(self) -> None:
        if (self.dir / "docker-compose.yml").exists() and (self.dir / ".env.compose").exists():
            self.compose("down", "-v", "--remove-orphans", timeout=STACK_WITHIN)

    def _docker(self, *args: str, check: bool = False):
        return self.command(["docker", *args], timeout=DOCKER_WITHIN, check=check)

    def _leftovers(self) -> None:
        """The worker starts boxes and previews on the host's daemon, outside the stack. Ours are
        those that are of our compose project, or mount or were composed from the run's folder."""
        ids = self._docker("ps", "-aq", check=True).out.split()
        if not ids:
            return
        inspected = json.loads(self._docker("inspect", *ids).out or "[]")
        ours, projects = [], set()
        for one in inspected:
            labels = (one.get("Config") or {}).get("Labels") or {}
            project = labels.get("com.docker.compose.project", "")
            places = [m.get("Source", "") for m in one.get("Mounts") or []]
            places.append(labels.get("com.docker.compose.project.working_dir", ""))
            if project == self.name or any(f"{self.root}/" in place for place in places):
                ours.append(one["Id"])
                if project and project != self.name:
                    projects.add(project)
        if ours:
            self._docker("rm", "-f", "-v", *ours, check=True)
        for project in sorted(projects):
            label = f"label=com.docker.compose.project={project}"
            for kind in ("network", "volume"):
                found = self._docker(kind, "ls", "-q", "--filter", label, check=True).out.split()
                if found:
                    self._docker(kind, "rm", *found, check=True)
            # the preview's edge network is created beside its compose project, not by it
            edge = f"{project}-edge"
            if self._docker("network", "ls", "-q", "--filter", f"name=^{edge}$", check=True).out.strip():
                self._docker("network", "rm", edge, check=True)

    def _images(self) -> None:
        # a build that failed left some of them unmade; one that is here and stays is said
        here = [image for image in self.built
                if self._docker("image", "ls", "-q", image, check=True).out.strip()]
        if here:
            self._docker("image", "rm", *here, check=True)

    def _forget(self) -> None:
        (self.dir / ".env.compose").unlink(missing_ok=True)


def write_shims(folder: Path, assets: Path, version: str, curl: str | None,
                docker: str | None) -> None:
    """A `curl` that serves `version`'s release assets from `assets`, and a `docker` whose `pull`
    of an image of `version` does nothing. Everything else goes to the real ones."""
    if not curl or not docker:
        raise StageFailed("curl and docker must be on PATH")
    base = f"{RELEASES}/download/{version}/"
    for name, body in {
        "curl": f"""url=""; out=""; previous=""
for argument in "$@"; do
    case "$argument" in {shlex.quote(base)}*) url="$argument" ;; esac
    [ "$previous" = "-o" ] && out="$argument"
    previous="$argument"
done
[ -n "$url" ] && exec cp {shlex.quote(str(assets))}/"${{url##*/}}" "$out"
exec {shlex.quote(curl)} "$@"
""",
        "docker": f"""if [ "$1" = pull ]; then
    for argument in "$@"; do
        case "$argument" in {REGISTRY}/*:{version}) exit 0 ;; esac
    done
fi
exec {shlex.quote(docker)} "$@"
""",
    }.items():
        path = folder / name
        path.write_text("#!/bin/sh\n" + body)
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
