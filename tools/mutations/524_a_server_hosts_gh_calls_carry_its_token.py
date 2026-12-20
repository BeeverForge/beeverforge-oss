"""#524 and #151, proven by breaking them: one module says which GitHub this is, and every adapter
asks it.

WHAT THIS PLAN CANNOT SEE: what a real GitHub Enterprise Server answers. The claims are about the
host, the address and the variable each call is made with.
"""

TEST = "tests/test_a_server_hosts_gh_calls_carry_its_token.py"

HOST = "beeverforge/adapters/github_host.py"
APP = "beeverforge/adapters/github_app.py"
FORGE = "beeverforge/adapters/forge/github.py"
TRACKER = "beeverforge/adapters/tracker/github.py"
BOARD = "beeverforge/adapters/tracker/github_project.py"
SETUP = "beeverforge/adapters/tracker/github_board_setup.py"
OBSERVER = "beeverforge/adapters/environment/github_actions.py"

MUTATIONS = [
    # ── the one answer ──────────────────────────────────────────────────────────────────────────
    ("a Server's token is handed over as `GH_TOKEN` again, which `gh` does not read there", HOST,
     '    return "GH_ENTERPRISE_TOKEN" if is_server() else "GH_TOKEN"',
     '    return "GH_TOKEN"'),
    ("...and the reverse: github.com's is handed over under the Server's name", HOST,
     '    return "GH_ENTERPRISE_TOKEN" if is_server() else "GH_TOKEN"',
     '    return "GH_ENTERPRISE_TOKEN"'),
    ("a Server's token is ALSO in `GH_TOKEN`, so a call naming github.com carries it there", HOST,
     "        env[token_variable()] = token\n",
     '        env[token_variable()] = env["GH_TOKEN"] = token\n'),
    ("`gh` is not told the host that only `GITHUB_HOST` names", HOST,
     '        env["GH_HOST"] = host()\n', "        pass\n"),
    ("github.com's environment gains a variable it never had", HOST,
     "    if host() != PUBLIC:\n", "    if True:\n"),
    ("a tenant of ghe.com is taken for a Server", HOST,
     '_HOSTED = (".github.com", ".ghe.com", ".localhost")',
     '_HOSTED = (".github.com", ".localhost")'),
    ("`GITHUB_HOST` stops being read", HOST,
     '    for name in ("GH_HOST", "GITHUB_HOST"):', '    for name in ("GH_HOST",):'),
    ("a name under github.com is a host of its own", HOST,
     '            return PUBLIC if named.endswith("." + PUBLIC) else named',
     "            return named"),
    ("every API call goes to api.<host>, which a Server does not serve", HOST,
     '    return f"https://{host()}/api/v3" if is_server() else f"https://api.{host()}"',
     '    return f"https://api.{host()}"'),

    # ── the App ─────────────────────────────────────────────────────────────────────────────────
    ("the App is asked at api.github.com whatever the host", APP,
     '    return f"{github_host.api_base()}/app/installations/{installation_id}"',
     '    return f"https://api.github.com/app/installations/{installation_id}"'),
    ("the doctor's remedy names api.github.com on a Server", "beeverforge/registry.py",
     'f"and that this machine reaches {api_address()} ',
     'f"and that this machine reaches api.github.com '),

    # ── each place `gh` starts ──────────────────────────────────────────────────────────────────
    ("the forge spells the variable itself again", FORGE,
     "        return github_host.gh_env(self.token)\n",
     '        import os\n        return {**os.environ, "GH_TOKEN": self.token}\n'),
    ("the tracker spells the variable itself again", TRACKER,
     "        return github_host.gh_env(self.token)\n",
     '        import os\n        return {**os.environ, "GH_TOKEN": self.token}\n'),
    ("the board's calls run on the machine's own login", BOARD,
     "                           env=github_host.gh_env(token))\n    except FileNotFoundError:\n"
     "        raise",
     "                           env=github_host.gh_env(None))\n    except FileNotFoundError:\n"
     "        raise"),
    ("the board's second try as `@me` runs on the machine's own login", BOARD,
     "timeout=60, env=github_host.gh_env(token))", "timeout=60, env=github_host.gh_env(None))"),
    ("the board's creation runs on the machine's own login", SETUP,
     "env=github_host.gh_env(token))", "env=github_host.gh_env(None))"),
    ("the CI observer runs on the machine's own login", OBSERVER,
     "github_host.gh_env(self.token)", "github_host.gh_env(None)"),
    ("the person's login is asked of github.com whatever `GITHUB_HOST` names", FORGE,
     "timeout=15,\n                              env=github_host.gh_env(None))", "timeout=15)"),

    # ── where else the token goes ───────────────────────────────────────────────────────────────
    ("the push carries the Server's token to github.com", FORGE,
     "{self.token}@{self._host()}/{self.repo}.git", "{self.token}@github.com/{self.repo}.git"),
    ("a board on a Server is created with github.com's token", SETUP,
     "    variable = github_host.token_variable()\n", '    variable = "GH_TOKEN"\n'),
    ("a refused token is sent to github.com's settings page", SETUP,
     '                f"{github_host.host()}/settings/tokens with scopes',
     '                f"github.com/settings/tokens with scopes'),
    ("an agent's workspace holds the Server's push credential",
     "beeverforge/adapters/sandbox/worktree.py",
     '    "GH_ENTERPRISE_TOKEN",\n    "GITHUB_ENTERPRISE_TOKEN",\n', ""),
    ("a preview may be handed it", "beeverforge/contracts/project.py",
     '                      "GH_ENTERPRISE_TOKEN", "GITHUB_ENTERPRISE_TOKEN",\n', ""),
]
