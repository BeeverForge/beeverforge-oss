"""#738: the command line and the panel read only the working directory's `.env` and the operator
file, never a `.env` in a directory above the installed package or above the working directory.

A bare `load_dotenv()` asks python-dotenv's `find_dotenv()` for the file, and with its default
`usecwd=False` that walks up from the CALLING MODULE'S directory — the package — to the root. A
clone at `~/work/<deployment>/beeverforge-oss` then loaded `~/work/.env`, another project's file,
and a `doctor` check passed only because of a credential that belonged to someone else.

THE REPRODUCTION, IN PROCESS. dotenv picks the first frame whose `co_filename` is not its own and
exists on disk, then walks up from that file's directory. `_relocated` gives the real function —
same body, same module globals — a `co_filename` inside a temp tree, so a walk-up starts there
exactly as it would from a clone inside a larger workspace. With the fix nothing walks up, so the
relocation changes nothing.

ABOVE THE WORKING DIRECTORY TOO. `load_dotenv(find_dotenv(usecwd=True))`, the other fix the issue
suggested, starts the same walk at the working directory instead: run from `~/work/<deployment>`,
it still reads `~/work/.env`. In the two tests with the working directory BELOW the other project's
`.env`, the package sits where no `.env` is above it, so only a search that starts at the working
directory reaches that file, and a bare `load_dotenv()` does not.
"""

import os
import types

from beeverforge import cli
from beeverforge.api import app


def _relocated(func, file_path):
    """`func`'s own code and globals, under an on-disk filename at `file_path`."""
    file_path.parent.mkdir(parents=True, exist_ok=True)
    file_path.write_text("")
    return types.FunctionType(func.__code__.replace(co_filename=str(file_path)), func.__globals__)


def _isolated(monkeypatch, tmp_path, cwd, *names):
    """cwd is `cwd`, HOME is an empty dir of its own, and none of `names` is set beforehand."""
    cwd.mkdir(parents=True, exist_ok=True)
    monkeypatch.chdir(cwd)
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    for name in (*names, "PYTHON_DOTENV_DISABLED"):
        monkeypatch.delenv(name, raising=False)
    return home


def _a_env_above_a_package(tmp_path, module):
    """The issue's layout: `tmp/a/.env` holds another project's token, two levels above a clone at
    `tmp/a/b/beeverforge-oss`."""
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / ".env").write_text("JIRA_API_TOKEN=not-mine\n")
    return tmp_path / "a" / "b" / "beeverforge-oss" / "beeverforge" / module


def test_a_env_above_the_package_is_never_read(monkeypatch, tmp_path):
    _isolated(monkeypatch, tmp_path, tmp_path / "elsewhere", "JIRA_API_TOKEN")
    load = _relocated(cli._load_environment, _a_env_above_a_package(tmp_path, "cli.py"))

    load()

    assert "JIRA_API_TOKEN" not in os.environ, os.environ.get("JIRA_API_TOKEN")


def test_the_panel_reads_no_env_above_the_package(monkeypatch, tmp_path):
    _isolated(monkeypatch, tmp_path, tmp_path / "elsewhere", "JIRA_API_TOKEN")
    load = _relocated(app._load_environment, _a_env_above_a_package(tmp_path, "api/app.py"))

    load()

    assert "JIRA_API_TOKEN" not in os.environ, os.environ.get("JIRA_API_TOKEN")


def _a_env_above_the_working_directory(tmp_path):
    """`tmp/work/.env` holds another project's token, one level above the working directory
    `tmp/work/deployment`, which has no `.env` of its own."""
    (tmp_path / "work").mkdir()
    (tmp_path / "work" / ".env").write_text("JIRA_API_TOKEN=not-mine\n")
    return tmp_path / "work" / "deployment"


def test_a_env_above_the_working_directory_is_never_read(monkeypatch, tmp_path):
    _isolated(monkeypatch, tmp_path, _a_env_above_the_working_directory(tmp_path), "JIRA_API_TOKEN")
    # Installed outside `tmp/work`: no `.env` is above the package, only above the working directory.
    load = _relocated(cli._load_environment, tmp_path / "site-packages" / "beeverforge" / "cli.py")

    load()

    assert "JIRA_API_TOKEN" not in os.environ, os.environ.get("JIRA_API_TOKEN")


def test_the_panel_reads_no_env_above_the_working_directory(monkeypatch, tmp_path):
    _isolated(monkeypatch, tmp_path, _a_env_above_the_working_directory(tmp_path), "JIRA_API_TOKEN")
    load = _relocated(app._load_environment,
                      tmp_path / "site-packages" / "beeverforge" / "api" / "app.py")

    load()

    assert "JIRA_API_TOKEN" not in os.environ, os.environ.get("JIRA_API_TOKEN")


def test_the_working_directorys_env_is_read_and_wins_over_the_operator_file(
        monkeypatch, tmp_path):
    proj = tmp_path / "proj"
    home = _isolated(monkeypatch, tmp_path, proj, "BEEVERFORGE_738_FROM_CWD", "BEEVERFORGE_738_BOTH")
    (proj / ".env").write_text("BEEVERFORGE_738_FROM_CWD=cwd\nBEEVERFORGE_738_BOTH=cwd\n")
    (home / ".beeverforge").mkdir()
    (home / ".beeverforge" / "env").write_text("BEEVERFORGE_738_BOTH=operator\n")
    # Run from the checkout root, the real layout: the package sits under the working directory.
    load = _relocated(cli._load_environment, proj / "beeverforge" / "cli.py")

    load()

    assert os.environ.get("BEEVERFORGE_738_FROM_CWD") == "cwd"
    assert os.environ.get("BEEVERFORGE_738_BOTH") == "cwd"


def test_the_operator_file_is_still_read(monkeypatch, tmp_path):
    proj = tmp_path / "proj"
    home = _isolated(monkeypatch, tmp_path, proj, "BEEVERFORGE_738_FROM_OPERATOR")
    (home / ".beeverforge").mkdir()
    (home / ".beeverforge" / "env").write_text("BEEVERFORGE_738_FROM_OPERATOR=operator\n")
    load = _relocated(cli._load_environment, proj / "beeverforge" / "cli.py")

    load()

    assert os.environ.get("BEEVERFORGE_738_FROM_OPERATOR") == "operator"


def test_the_panel_reads_the_working_directorys_env(monkeypatch, tmp_path):
    proj = tmp_path / "proj"
    _isolated(monkeypatch, tmp_path, proj, "BEEVERFORGE_738_FROM_CWD")
    (proj / ".env").write_text("BEEVERFORGE_738_FROM_CWD=cwd\n")
    load = _relocated(app._load_environment, proj / "beeverforge" / "api" / "app.py")

    load()

    assert os.environ.get("BEEVERFORGE_738_FROM_CWD") == "cwd"
