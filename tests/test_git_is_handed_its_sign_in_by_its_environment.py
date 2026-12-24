"""Git is handed its sign-in by its environment, by every call the platform makes to its forge: one
door (`gitcredential.signed`), the plain address in what git keeps, and the forge of the address
answered and no other host."""

from __future__ import annotations

import ast
import os
import subprocess
from pathlib import Path

import pytest

from beeverforge import gitcredential, gitpin
from tests import test_744_a_platform_credential_never_asks_the_operators_helper as first
from tests import test_744_every_credentialed_host_call_clears_the_helper as every
from tests import the_git_bed
from tests.test_a_remote_git_call_uses_only_https_ssh_and_file import _is_remote, _is_wrapper
from tests.the_tree_read_once import could_say, parsed, source_text

ROOT = Path(__file__).resolve().parents[1]
git_bed = the_git_bed.git_bed
helper = first.helper
forge = first.forge
served = every.served
SECRET = first.SECRET
CARD = the_git_bed.CARD_BRANCH

PLAIN = "https://forge.example/acme/web.git"
SIGNED = f"https://x-access-token:{SECRET}@forge.example/acme/web.git"


def _git(env, *args: str, said: str = "") -> str:
    done = subprocess.run(["git", *args], input=said, capture_output=True, text=True, check=False,
                          env={**env, "GIT_TERMINAL_PROMPT": "0", "GIT_ASKPASS": "true"})
    return done.stdout


# ── the door ────────────────────────────────────────────────────────────────────────────────────

def test_git_reads_its_sign_in_from_its_environment_for_that_host_and_no_other():
    argv, env = gitcredential.signed(["git", "fetch", "--", SIGNED, "main"])

    assert argv == ["git", "fetch", "--", PLAIN, "main"]
    asked = "protocol=https\nhost={}\npath=acme/web.git\n\n"
    told = _git(env, "credential", "fill", said=asked.format("forge.example"))
    assert "username=x-access-token\n" in told and f"password={SECRET}\n" in told
    for other in ("elsewhere.example", "forge.example:8443", "forge.example.net"):
        assert SECRET not in _git(env, "credential", "fill", said=asked.format(other))


def test_a_name_and_a_word_are_read_as_an_address_writes_them():
    _, env = gitcredential.signed(["git", "ls-remote", "https://an%20org:a%2Fb%25c@h.example/r"])

    told = _git(env, "credential", "fill", said="protocol=https\nhost=h.example\n\n")

    assert "username=an org\n" in told and "password=a/b%c\n" in told


def test_a_name_with_no_word_is_answered_alone():
    _, env = gitcredential.signed(["git", "ls-remote", "https://org@h.example/r"])

    done = subprocess.run(["sh", "-c", env["GIT_CONFIG_VALUE_1"][1:] + " get"], env=env,
                          capture_output=True, text=True, check=True)

    assert done.stdout == "username=org\n"


def test_a_persons_rewrite_of_the_host_does_not_move_the_platforms_call(tmp_path, monkeypatch,
                                                                        git_bed):
    config = tmp_path / "gitconfig"
    config.write_text('[url "git@forge.example:"]\n\tinsteadOf = https://forge.example/\n'
                      '[url "ssh://push.example/"]\n\tpushInsteadOf = https://forge.example/\n')
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    argv, env = gitcredential.signed(["git", "push", "--", SIGNED])
    repo = str(the_git_bed.a_card_repository(git_bed, tmp_path / "repo"))
    _git(os.environ, "-C", repo, "remote", "add", "o", argv[-1])
    reached = ("-C", repo, "remote", "get-url")

    assert _git(os.environ, *reached, "o") == "git@forge.example:acme/web.git\n"
    assert _git(os.environ, *reached, "--push", "o") == "ssh://push.example/acme/web.git\n"
    assert _git(env, *reached, "o") == _git(env, *reached, "--push", "o") == f"{PLAIN}\n"


@pytest.mark.parametrize("argv", [
    ["git", "fetch", "--", "origin"], ["git", "fetch", "--", PLAIN], ["git", "log", "/srv/a@b"],
])
def test_a_call_that_reaches_no_forge_is_the_one_it_was(argv):
    assert gitcredential.signed(argv) == (argv, None)
    assert gitcredential.signed(argv, {"A": "b"}) == (argv, {"A": "b"})


def test_a_push_to_origin_is_signed_in_to_the_address_it_was_cloned_from():
    argv, env = gitcredential.signed(["git", "push", "--", "origin", "main"], forge=SIGNED)

    assert argv == ["git", "push", "--", "origin", "main"]
    assert env[gitcredential.WORD_VARIABLE] == SECRET


@pytest.mark.parametrize("kept", ["ssh://git@forge.example/acme/web.git",
                                  f"see {SIGNED} for it", f"{SIGNED} is where it was"])
def test_what_is_not_an_address_to_sign_in_to_is_left_as_written(kept):
    assert gitcredential.signed(["git", "commit", "-m", kept])[0][-1] == kept


def test_a_persons_own_origin_that_names_its_user_is_answered_by_their_helper():
    named, held = ["git", "push", "--", "https://org@h.example/r"], ["git", "push", "--", SIGNED]

    assert gitcredential.signed(named, {"A": "b"}, theirs=True) == (named, {"A": "b"})
    assert gitcredential.signed(held, {"A": "b"}, theirs=True)[0][-1] == PLAIN


# ── the entry points the other two files do not drive ───────────────────────────────────────────

def test_the_tip_of_a_held_cards_branch(helper, served):
    from beeverforge.runtime.ready import tip_time_of

    assert tip_time_of(served, CARD)


def test_a_persons_mend_of_a_branch(helper, served):
    from types import SimpleNamespace

    from beeverforge.orchestrator import a_persons_mend

    bot = SimpleNamespace(name="bot", email="bot@factory.invalid", login="bot")
    assert a_persons_mend.find(served, CARD, "main", bot) is not None


def test_the_tech_leads_bench(helper, served, tmp_path, git_bed):
    from beeverforge.roles import techlead_tools as tools

    bench = the_git_bed.a_card_repository(git_bed, tmp_path / "bench")
    work = tools.Work(bench=bench, kept=bench / ".git")

    code, said = tools._git(work, *gitpin.pinned(
        ["fetch", "-q", "--", served, "+refs/heads/main:refs/heads/base"]), secret=served)

    assert not code, said


@pytest.mark.parametrize("box", ["worktree", "container"])
def test_a_boxs_push_and_the_tip_it_keeps(helper, served, tmp_path, git_bed, box):
    from beeverforge.adapters.sandbox import container, host_push, worktree

    repo = the_git_bed.a_card_repository(git_bed, tmp_path / "work")
    doors = dict(git_dir=repo / ".git", branch=CARD, target=served, redact=str,
                 run=worktree._run if box == "worktree" else container._host)

    kept, _tip = host_push.keep_the_remote_tip(**doors)
    pushed = host_push.push_from_the_hosts_own_repository(**doors, lease=None)

    assert first._git(tmp_path, "ls-remote", "--", served, f"refs/heads/{kept}")
    assert pushed in first._git(tmp_path, "ls-remote", "--", served, f"refs/heads/{CARD}")


def test_the_repo_cache_brings_a_repository_up_and_again(helper, served, tmp_path):
    from beeverforge.runtime.repo_cache import RepoCache, SparseRepoCache

    for at, cache in enumerate((RepoCache, SparseRepoCache)):
        root = tmp_path / str(at)
        for _ in range(2):
            got = cache(root).sync("p", served, "main")
            assert got is not None and (got / "README.md").is_file()
        assert SECRET not in (got / ".git" / "config").read_text()


def test_the_declaration_is_pushed_to_the_origin_its_clone_left(helper, served, monkeypatch,
                                                                tmp_path):
    from types import SimpleNamespace

    from beeverforge.actions import catalog
    from beeverforge.product import onboard

    monkeypatch.setattr(onboard, "context_clone_url", lambda project, repo: served)
    monkeypatch.setattr(onboard, "context_forge", lambda project: every._Forge())
    monkeypatch.setattr(onboard, "plan", lambda project, root, sources=None, claims=None: SimpleNamespace(
        refusal="", already_correct=False, docs_repo="o/docs", requirements_dir="reqs",
        product_yaml="product: p\n", todo=[]))
    before = first._git(tmp_path, "ls-remote", "--heads", "--", served)

    catalog._the_declaration_step(SimpleNamespace(name="p", language="en"), "o/docs",
                                  tmp_path / "ctx", sources=[], write=True, made_now=False,
                                  shown={}, withhold=[])

    assert first._git(tmp_path, "ls-remote", "--heads", "--", served) != before


# ── the whole tree ──────────────────────────────────────────────────────────────────────────────

def _called(call: ast.Call) -> str:
    """The name `call` calls: `signed` for the door itself, else a function's or a method's own."""
    f = call.func
    if isinstance(f, ast.Name):
        return f.id
    whose = f.value.id if isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) else ""
    return f.attr if (whose, getattr(f, "attr", "")) == ("gitcredential", "signed") \
        or whose == "self" else ""


def _calls_of(node: ast.AST) -> set[str]:
    return {_called(n) for n in ast.walk(node) if isinstance(n, ast.Call)} - {""}


def _doors(tree: ast.AST, of_module=lambda module: set()) -> set[str]:
    """The functions of `tree` that sign in what they run, by calling the door or one that does,
    and the ones it takes from a module where they do."""
    calls = {n.name: _calls_of(n) for n in ast.walk(tree)
             if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)}
    doors = {"signed"}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("beeverforge"):
            theirs = of_module(node.module)
            doors |= {a.asname or a.name for a in node.names
                      if a.name in theirs and (a.asname or a.name) not in calls}
    while more := {name for name, called in calls.items() if called & doors} - doors:
        doors |= more
    return doors


def _address(call: ast.Call) -> ast.AST | None:
    """What a pinned command reaches: the word after its `--`."""
    words = call.args[0].elts if call.args and isinstance(call.args[0], ast.List | ast.Tuple) else []
    at = next((i for i, w in enumerate(words) if isinstance(w, ast.Constant) and w.value == "--"),
              None)
    return words[at + 1] if at is not None and at + 1 < len(words) else None


def _names(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _reaches_a_door(function: ast.AST, kept: ast.stmt, doors: set[str]) -> bool:
    """Whether the command a statement of `function` keeps, under a name or in the steps of a loop,
    is handed to a door there."""
    if isinstance(kept, ast.For):
        held = _names(kept.target)
    else:
        held = {n for t in getattr(kept, "targets", []) for n in _names(t)}
    for loop in (n for n in ast.walk(function) if isinstance(n, ast.For)):
        if held & _names(loop.iter):
            held |= _names(loop.target)
    return any(held & _names(arg) for call in ast.walk(function)
               if isinstance(call, ast.Call) and _called(call) in doors for arg in call.args)


def _unsigned(tree: ast.AST, doors: set[str]) -> list[int]:
    """The lines of `tree` where a command that reaches an address goes to a runner that does not
    sign it in."""
    above = {child: node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found = []
    for call in (n for n in ast.walk(tree) if isinstance(n, ast.Call) and _is_wrapper(n)):
        words = [w.value if isinstance(w, ast.Constant) else None
                 for a in call.args if isinstance(a, ast.List | ast.Tuple) for w in a.elts]
        address = _address(call)
        # a name git keeps (`origin`, `.`), or the plain address with the environment beside it
        # (`repo_cache._credential_env`)
        if not _is_remote(words) or "set-url" in words or isinstance(address, ast.Constant) \
                or isinstance(address, ast.Name) and address.id == "public":
            continue
        at = above[call]
        while not isinstance(at, ast.Call | ast.stmt):
            at = above[at]
        if isinstance(at, ast.Call):
            signed = _called(at) in doors
        else:
            function = at
            while function in above and not isinstance(function,
                                                      ast.FunctionDef | ast.AsyncFunctionDef):
                function = above[function]
            signed = _reaches_a_door(function, at, doors)
        if not signed:
            found.append(call.lineno)
    return sorted(found)


def _of_the_tree(module: str, seen: dict[str, set[str]]) -> set[str]:
    path = ROOT / (module.replace(".", "/") + ".py")
    if module not in seen:
        seen[module] = set()
        if path.is_file() and could_say(source_text(path), r"gitcredential"):
            seen[module] = _doors(parsed(path), lambda m: _of_the_tree(m, seen))
    return seen[module]


@pytest.mark.whole_tree
def test_every_call_to_a_forge_is_signed_in_at_the_door():
    """THE NEXT ONE WRITTEN TOO: a command that reaches an address goes to a runner that signs it
    in, or the function it is written in does."""
    seen: dict[str, set[str]] = {}
    missing, read = [], 0
    for path in sorted((ROOT / "beeverforge").rglob("*.py")):
        # `host_fetch` is handed the plain address and the environment by `_reaching`; the local
        # flow copies between directories of this machine
        if path.name in ("gitpin.py", "host_fetch.py", "local_flow.py") or not could_say(source_text(path), r"gitpin"):
            continue
        read += 1
        doors = _doors(parsed(path), lambda m: _of_the_tree(m, seen))
        missing += [f"{path.relative_to(ROOT)}:{n}" for n in _unsigned(parsed(path), doors)]

    assert read > 20
    assert missing == [], f"not handed its sign-in by its environment: {missing}"


def test_the_guard_tells_a_signed_call_from_one_that_is_not():
    tree = ast.parse('''
def door(args):
    command, env = gitcredential.signed(args)
    subprocess.run(command, env=env)
def through(args):
    return door(args)
def other(args):
    subprocess.run(args)
def a(url):
    other(gitpin.argv(["fetch", "--", url]))
def b(url):
    subprocess.run(gitpin.argv(["clone", "--no-local", "--", url, d]), env=e)
def c(url):
    steps = (gitpin.argv(["init"]), gitpin.argv(["fetch", "--", url]))
    for step in steps:
        other(step)
def beside(url):
    tip = through(url)
    step = gitpin.argv(["fetch", "--", url])
    for command in (gitpin.argv(["init"]), gitpin.argv(["fetch", "--", url])):
        other(command)
    other(step)
def fine(url, public):
    through(*gitpin.pinned(["push", "--", url]))
    other(gitpin.argv(["fetch", "--", "origin"]))
    other(gitpin.argv(["fetch", "--", public]))
    other(gitpin.argv(["remote", "set-url", "--", "origin", url]))
def also_fine(url):
    clone = gitpin.argv(["clone", "--", url])
    command, env = gitcredential.signed(clone)
    steps = (gitpin.argv(["init"]), gitpin.argv(["fetch", "--", url]))
    for step in steps:
        command, env = gitcredential.signed(step, e)
    for step in (gitpin.argv(["fetch", "--", url]), ["log"]):
        through(step)
''')
    assert _unsigned(tree, _doors(tree)) == [10, 12, 14, 19, 20]
