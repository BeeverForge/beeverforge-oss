"""The pip inherited from python:3.12-slim must be patched before it installs packages."""

import pytest
from packaging.version import Version

from tests import dockerfiles


@pytest.mark.parametrize("image", ["base-python", "cli", "worker"])
def test_the_first_install_updates_pip_before_installing_uv_or_the_app(image):
    """The sandbox inherits the base. Only the final stage ships in the CLI and worker."""
    _, _, commands = dockerfiles.stage_runs(dockerfiles.DOCKER / f"{image}.Dockerfile")[-1]
    first = next(cmd for cmd in commands if cmd[:2] == ["pip", "install"]
                 or cmd[:4] == ["python", "-m", "pip", "install"]
                 or cmd[:2] == ["sh", "docker/install-addons.sh"])
    assert "install" in first, first
    packages = [arg for arg in first[first.index("install") + 1:] if not arg.startswith("-")]
    assert len(packages) == 1 and packages[0].startswith("pip=="), first
    # GHSA-qwm4-qh6w-59xr; and the certifi, urllib3 and msgpack pip vendors, all fixed from 26.3
    assert Version(packages[0].removeprefix("pip==")) >= Version("26.3.1")
