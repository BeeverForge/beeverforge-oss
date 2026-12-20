"""What a second and a third lane would give, read from a repository's history (#1304, part b).

The guards are in tests/test_the_history_says_what_more_lanes_would_give.py: the script's filters
and first-parent read, the git helper's options, the arithmetic of the neighbouring share and of a
second and a third lane, the settings, the sentences in both languages, and the command and the
panel drawing one function's answer.
"""

TEST = "tests/test_the_history_says_what_more_lanes_would_give.py"

HISTORY = "beeverforge/observability/lane_history.py"
VOICE = "beeverforge/techlead/voice.py"
METRICS = "beeverforge/api/metrics_view.py"
PANEL = "beeverforge/api/panel.html"

MUTATIONS = [
    ("the first changed path of a change loses its first character", HISTORY,
     '            rest = rest[2:]',
     '            rest = rest[3:]'),
    ("a bot's change is counted as anybody else's", HISTORY,
     '        if not parents.strip() or BOT.search(author):',
     '        if not parents.strip():'),
    ("a change of more than forty files is counted", HISTORY,
     '        if 1 <= len(files) <= limits.max_files:',
     '        if 1 <= len(files):'),
    ("an empty change is kept", HISTORY,
     '        if 1 <= len(files) <= limits.max_files:',
     '        if len(files) <= limits.max_files:'),
    ("the history is not read along the first parent", HISTORY,
     '    out, why = _run(repo, ["log", rev, "--first-parent", "-m", "--name-only",',
     '    out, why = _run(repo, ["log", rev, "-m", "--name-only",'),
    ("a merge is left out as a change", HISTORY,
     '    out, why = _run(repo, ["log", rev, "--first-parent", "-m", "--name-only",',
     '    out, why = _run(repo, ["log", rev, "--no-merges", "--first-parent", "-m", '
     '"--name-only",'),
    ("an external diff program may run on the served repository", HISTORY,
     '                           "--no-renames", "--no-ext-diff", "--no-color", "-z",',
     '                           "--no-renames", "--no-color", "-z",'),
    ("the reading runs a git diff per change again", HISTORY,
     '        files = {path for path in rest.split("\\x00") if path}',
     '        diff, why = _run(repo, ["diff", "--name-only", "--no-renames", "--no-ext-diff", '
     '"-z",\n                                parents.split()[0], parents.split()[0]])\n'
     '        if diff is None:\n            return None, why\n'
     '        files = {path for path in diff.split("\\x00") if path}'),
    ("a failed read is called no commits from its words alone", HISTORY,
     '        if gitowner._no_commits_yet(repo, said):',
     '        if any(word in said for word in gitowner._UNBORN_WORDS):'),
    ("the reading takes whatever branch is checked out, not the base branch", HISTORY,
     '    rev = _base_revision(repo, branch)',
     '    rev = "HEAD"'),
    ("origin/HEAD's refs/remotes/origin/ target is not followed", HISTORY,
     '        for prefix in ("refs/remotes/origin/", "refs/heads/"):',
     '        for prefix in ("refs/heads/",):'),
    ("a named base branch takes a stale local branch over origin", HISTORY,
     '        if _ref_value(dirs, f"refs/remotes/origin/{branch}"):\n'
     '            return f"refs/remotes/origin/{branch}"\n'
     '        if _ref_value(dirs, f"refs/heads/{branch}"):\n'
     '            return f"refs/heads/{branch}"',
     '        if _ref_value(dirs, f"refs/heads/{branch}"):\n'
     '            return f"refs/heads/{branch}"\n'
     '        if _ref_value(dirs, f"refs/remotes/origin/{branch}"):\n'
     '            return f"refs/remotes/origin/{branch}"'),
    ("the extra hot paths are welded in English", HISTORY,
     '            named += _say("hot.more", language, n=len(hot_rows) - 3)',
     '            named += f" and {len(hot_rows) - 3} more"'),
    ("the hot share keeps a decimal point in Portuguese", HISTORY,
     '    return text.replace(".", ",") if (language or "").lower().startswith("pt") else text',
     '    return text'),
    ("the panel reads the repository again on every request", HISTORY,
     '    if hit is not None and now - hit[0] < READING_TTL_S:',
     '    if False:'),
    ("a project registered by clone URL is fetched from the panel", HISTORY,
     '            if looks_like_a_clone_url(raw):',
     '            if False:'),
    ("hooks are not turned off on the git read", HISTORY,
     '            options=[*gitpin.HOOKLESS, "-c", "core.quotePath=false"], timeout=GIT_TIMEOUT)',
     '            options=["-c", "core.quotePath=false"], timeout=GIT_TIMEOUT)'),
    ("a hot path must be changed in more than a tenth", HISTORY,
     '           if limits.hot_share > 0 and count >= limits.hot_share * n}',
     '           if limits.hot_share > 0 and count > limits.hot_share * n}'),
    ("the minimum of forty changes is off by one", HISTORY,
     '    if n < limits.min_changes:',
     '    if n <= limits.min_changes:'),
    ("the neighbouring pairs include only the next change", HISTORY,
     '    pairs = [(i, i + gap) for gap in (1, 2) for i in range(n - gap)]',
     '    pairs = [(i, i + gap) for gap in (1,) for i in range(n - gap)]'),
    ("a second lane's waits are not counted", HISTORY,
     '    second_waiting, second_changes = waits(ch, 1)',
     '    second_waiting, second_changes = 0, max(0, n - 1)'),
    ("a third lane waits only on the change just before it", HISTORY,
     '        return (sum(1 for i in range(2, n) if sets[i] & (sets[i - 1] | sets[i - 2])),',
     '        return (sum(1 for i in range(2, n) if sets[i] & sets[i - 1]),'),
    ("hot paths are not left out of the figure without them", HISTORY,
     '    without_hot = [files - hot for files in ch]',
     '    without_hot = [files for files in ch]'),
    ("a setting of the environment is ignored", HISTORY,
     '        changes=_int_setting(ENV_CHANGES, DEFAULT_CHANGES, low=1),',
     '        changes=DEFAULT_CHANGES,'),
    ("an unreadable history reads as readable", HISTORY,
     '    return {"project": name, "readable": False, "enough": False, "reason": "unread",',
     '    return {"project": name, "readable": True, "enough": False, "reason": "unread",'),
    ("the panel stops drawing the reading from history", PANEL,
     '  const h=a.lane_history, hs=(h&&h.said)||{}, hl=hs.labels||{};',
     '  const h=null, hs={}, hl={};'),
    ("the panel does not draw a short history as said", PANEL,
     '  const lane=!h?"":(h.readable===false||h.enough===false',
     '  const lane=!h?"":(h.readable===false||false'),
    ("the dashboard does not read the history the command reads", METRICS,
     '    history_reading = lane_history.reading(chosen or "", language=language)',
     '    history_reading = None'),
]
