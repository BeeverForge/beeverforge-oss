"""Every git call the core makes that reaches a remote pins the transports it may use (#143,
slice 1), proven by breaking it.

Run:  .venv/bin/python tools/mutate.py tools/mutations/143_a_remote_git_call_pins_its_transports.py

The claims, each a row:

  1. the pin refuses ext, fd and http by name, so a machine's `protocol.<name>.allow=always`
     cannot widen it, and lets https, ssh and file through;
  2. the core's own remote calls carry it (the cache's probe and clone, the preview's head read,
     and the review workspace's fetch);
  3. the guard sees every shape a remote call is written in, and `subcommand` reads past the pin;
  4. an error's text reads without the pin, so a log line keeps the command.
"""

TEST = "tests/test_a_remote_git_call_uses_only_https_ssh_and_file.py"
PIN = "beeverforge/gitpin.py"
CACHE = "beeverforge/runtime/repo_cache.py"
DEMAND = "beeverforge/preview/demand.py"
PREVIEW = "beeverforge/adapters/preview/compose.py"
PIPELINE = "beeverforge/knowledge/pipeline.py"
WORKTREE = "beeverforge/adapters/sandbox/worktree.py"

MUTATIONS = [
    # 1. the pin itself
    ("the pin sets only the default, which a machine's per-transport setting overrides", PIN,
     '    *(w for name in REFUSED for w in ("-c", f"protocol.{name}.allow=never")),\n',
     ""),
    ("ext is no longer named, so a machine that allows it runs the remote's command", PIN,
     'REFUSED = ("ext", "fd", "http", "git", "ftp", "ftps")',
     'REFUSED = ("fd", "http", "git", "ftp", "ftps")'),
    ("plain http is allowed beside https", PIN,
     'ALLOWED = ("https", "ssh")\nREFUSED = ("ext", "fd", "http", "git", "ftp", "ftps")',
     'ALLOWED = ("https", "ssh", "http")\nREFUSED = ("ext", "fd", "git", "ftp", "ftps")'),
    ("the pin forgets file, and a clone of the cache directory is refused", PIN,
     '    "-c", "protocol.file.allow=user",\n', ''),
    ("file is always allowed, including in recursive submodule clones", PIN,
     '"protocol.file.allow=user"', '"protocol.file.allow=always"'),
    ("the pin goes after the subcommand, where `clone -c` writes the new repository's config", PIN,
     '    return ["git", *PIN, *args]', '    return ["git", *args[:1], *PIN, *args[1:]]'),

    # 2. the core's calls
    ("the cache's remote probe reads the machine's transports again", CACHE,
     # RE-PINNED 2026-11-25: a repository on this machine is served as its owner
     # RE-PINNED (#744): the call carries the cleared credential helper as its env
     '            rc, out = _git(gitpin.pinned(["ls-remote", "--symref", *served, "--", clone_url,\n'
     '                                          "HEAD"]), env=gitcredential.forge_env(clone_url))',
     '            rc, out = _git(["ls-remote", "--symref", *served, "--", clone_url, "HEAD"],\n'
     '                           env=gitcredential.forge_env(clone_url))'),
    ("the preview's head read reads the machine's transports again", DEMAND,
     # RE-PINNED 2026-12-02 (#733): the read names the side that serves a person's repository
     '            return subprocess.run(gitpin.argv(["ls-remote", "--heads", *served, "--", remote,\n'
     '                                               f"refs/heads/{branch}"]),',
     '            return subprocess.run(["git", "ls-remote", "--heads", *served, "--", remote,\n'
     '                                   f"refs/heads/{branch}"],'),
    ("the review workspace's fetch reads the machine's transports again", WORKTREE,
     # RE-PINNED (#91): the review's fetch now runs under the cache key's lock, one indent deeper
     '                rc, said = _run(gitpin.argv(["-C", str(repo_path), "fetch", "--",\n'
     '                                             remote_url or "origin",\n'
     # RE-PINNED (#744): the fetch carries the cleared credential helper as its env
     '                                             f"+{branch}:refs/remotes/origin/{branch}"]),\n'
     '                                timeout=180, env=gitcredential.forge_env(remote_url))',
     '                rc, said = _run(["git", "-C", str(repo_path), "fetch", "--",\n'
     '                                  remote_url or "origin",\n'
     '                                  f"+{branch}:refs/remotes/origin/{branch}"], timeout=180,\n'
     '                                env=gitcredential.forge_env(remote_url))',
     TEST + "::test_the_review_workspaces_fetch_never_runs_an_ext_remote"),

    # 3. the guard and subcommand
    ("the guard reads lists and never a call's own arguments", TEST,
     "        elif isinstance(node, ast.Call) and not _is_wrapper(node):\n"
     "            items = node.args\n",
     ""),
    ("the guard only sees a subcommand at the start", TEST,
     'for i, word in enumerate(words))', 'for i, word in enumerate(words[:1]))'),
    ("the guard skips calls that begin with git option pairs", TEST,
     'None, "git", "-C", "-c", "remote", *REMOTE',
     'None, "git", "remote", *REMOTE'),
    ("the guard does not see `remote set-url`", TEST,
     ' or words[i:i + 2] == ["remote", "set-url"]',
     ""),
    ("`subcommand` stops at the pin's first `-c`", PIN,
     '    while i < len(words) and words[i] in ("-c", "-C"):',
     '    while i < len(words) and words[i] == "-C":'),

    # 4. the pin in an error's text
    ("an error's text keeps the pin, and the log line loses the command", PIN,
     '    return text.replace(listed, "").replace(spoken, "")',
     "    return text"),
    ("a preview timeout names the pin instead of the command", PREVIEW,
     "command = gitpin.without_pin(' '.join(argv)).split()[:3]",
     "command = list(argv[:3])"),
    ("a knowledge timeout names the pin instead of the command", PIPELINE,
     "return 1, _redact(gitpin.without_pin(str(exc)))",
     "return 1, _redact(str(exc))"),
]
