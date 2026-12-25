"""THE SYNTHETIC PRODUCT'S OWN CI AND CD, which the platform only observes: the local forge runs
none, so what a hosted forge's pipeline would do on a merge and on a release tag, the run does.

A manifest declares where each environment answers. The platform's worker probes it (`ci: none`,
health only), so the worker is joined to each environment's network and asks the web service by its
container name; a person opens it on a loopback port."""

from __future__ import annotations

import importlib.util

from tests.journey import product as synthetic
from tests.journey.long.core import Run

#: seconds the take-down of one environment may take, inside `core.CLEANUP_SECONDS` for all
TAKE_DOWN_WITHIN = 180
#: the manifest's name of an environment → the product's
STAGE_NAMES = {"staging": "staging", "prod": "production"}


def compose_project(product: synthetic.Product, environment: str) -> str:
    """As the product's `deploy.py` names it, asked of that file itself."""
    spec = importlib.util.spec_from_file_location(
        "harbourline_deploy", product.context.checkout / "deploy" / "deploy.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.compose_project(environment, product.root / "environments")


def declare(run: Run, product: synthetic.Product) -> None:
    """Staging and production in the manifests of what is deployed, before the platform reads them,
    with a merge the platform makes itself once nothing holds it."""
    ports = {env: run.world.free_port() for env in synthetic.ENVIRONMENTS}
    run.state["ports"] = ports
    lines = ["merge_policy: auto", "environments:"]
    for stage, environment in STAGE_NAMES.items():
        lines += [f"  {stage}:",
                  f"    health_url: http://{compose_project(product, environment)}-web-1:3000/version",
                  f"    url: http://localhost:{ports[environment]}"]
    for name in synthetic.BUILT:
        repo = product.repository(name)
        manifest = repo.checkout / ".beeverforge" / "project.yaml"
        manifest.write_text(manifest.read_text().rstrip("\n") + "\n" + "\n".join(lines) + "\n")
        synthetic.git(repo.checkout, "commit", "-qam", f"{name}: where it is deployed")
        synthetic.git(repo.checkout, "push", "-q", "origin", "main")


def stand_up(run: Run) -> None:
    """Both environments as the product starts, so there is something to probe at the first merge."""
    installation, product = run.state["installation"], run.state["product"]
    worker = installation.compose("ps", "-q", "worker").out.strip()
    for environment in synthetic.ENVIRONMENTS:
        run.remaining()
        run.state.setdefault("environments", []).append(environment)
        product.deploy(environment, web_port=run.state["ports"][environment])
        installation.command(["docker", "network", "connect",
                              f"{compose_project(product, environment)}_default", worker])


def deploy(run: Run, environment: str, commits: dict[str, str]) -> None:
    run.remaining()
    run.state["product"].deploy(environment, commits, web_port=run.state["ports"][environment])


def take_down(run: Run) -> None:
    for environment in run.state.get("environments", []):
        try:
            run.state["product"].take_down(environment, timeout=run.within(TAKE_DOWN_WITHIN))
        except BaseException as exc:  # noqa: BLE001 — the other one is still taken down
            run.left_behind.append(f"{environment}: {exc}")
