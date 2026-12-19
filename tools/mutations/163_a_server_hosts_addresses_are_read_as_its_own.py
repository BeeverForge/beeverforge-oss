"""#163 and #533, proven by breaking them: an address is read against this deployment's host."""

TEST = "tests/test_a_server_hosts_addresses_are_read_as_its_own.py"

HOST = "beeverforge/adapters/github_host.py"
FORGE = "beeverforge/adapters/forge/github.py"
BOARD = "beeverforge/adapters/tracker/github_project.py"

_PATH = ('    found = re.match(rf"(?:https?://)?{re.escape(host())}/(.*)", address or "", '
         're.IGNORECASE)')

MUTATIONS = [
    ("only github.com's addresses are read, so a Server's red build is never repaired and its "
     "cards are never placed", HOST, _PATH,
     '    found = re.match(r"(?:https?://)?github\\.com/(.*)", address or "", re.IGNORECASE)'),
    ("any host is read as this one: another host's run number is run again here", HOST, _PATH,
     '    found = re.match(r"(?:https?://)?[^/]+/(.*)", address or "", re.IGNORECASE)'),
    ("a host is found anywhere in the address, so one that only looks like it is read", HOST, _PATH,
     '    found = re.search(rf"{re.escape(host())}/(.*)", address or "", re.IGNORECASE)'),
    ("a run's link is matched with its host still on it, so no run is ever found", FORGE,
     '_ACTIONS_RUN.match(github_host.path_here(str(row.get("url") or "")))',
     '_ACTIONS_RUN.match(str(row.get("url") or ""))'),
    ("a review check's run is matched with its host still on it, so it is never run again", FORGE,
     "_ACTIONS_RUN.match(github_host.path_here(link))", "_ACTIONS_RUN.match(link)"),
    ("a Server's pull request is read as the default repository's", FORGE,
     '        named = re.match(r"(?:https?://)?[^/\\s]+/([^/]+/[^/]+)/pull/", pr)\n',
     '        named = re.match(r"(?:https?://)?github\\.com/([^/]+/[^/]+)/pull/", pr)\n'),
    ("a delivered document links to github.com on a Server", FORGE,
     'f"https://{self._host()}/{self._repo_of_pr(pr)}/blob/',
     'f"https://github.com/{self._repo_of_pr(pr)}/blob/'),
    ("the refusal does not name the host it expected", BOARD,
     'is not an issue URL on {github_host.host()}, the "', 'is not a GitHub issue URL, the "'),
    ("the board reads an issue's address with github.com written in its own pattern", BOARD,
     '_re.match(r"([^/]+)/([^/]+)/issues/(\\d+)", github_host.path_here(issue_url))',
     '_re.search(r"github\\.com/([^/]+)/([^/]+)/issues/(\\d+)", issue_url)',
     TEST + "::test_no_tracker_adapter_names_github_com_in_an_address_it_reads_or_builds"),
    ("the declared checks are read from the default repository on a Server",
     "beeverforge/runtime/temporal/activities.py",
     '        named = _re.match(r"https?://[^/]+/([^/]+/[^/]+)/pull/", pr_url or "")\n',
     '        named = _re.search(r"github\\.com/([^/]+/[^/]+)/pull", pr_url or "")\n'),
]
