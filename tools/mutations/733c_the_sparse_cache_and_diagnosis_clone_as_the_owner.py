"""The tech lead's diagnosis and the sparse cache get a checkout of a repository another user
owns, when the platform is root (#733), proven by breaking each.

Run:  .venv/bin/python tools/mutate.py \
          tools/mutations/733c_the_sparse_cache_and_diagnosis_clone_as_the_owner.py

The claims, each with its rows:

  1. the sparse cache holds one served side for the whole sync: its ls-remote and its clone name
     it, and its later fetches of blobs find it in the environment, never in `.git/config`;
  2. the diagnosis and the conversation clone with the served side;
  3. a failed tech-lead clone logs git's own words, not cut before the reason.
"""

TEST = "tests/test_the_sparse_cache_and_the_diagnosis_clone_as_the_owner.py"
CACHE = "beeverforge/runtime/repo_cache.py"
SERVES = f"{TEST}::test_the_sparse_cache_serves_a_repository_owned_by_another_user"
CLONES = f"{TEST}::test_the_diagnosis_gets_a_checkout_of_a_repository_owned_by_another_user"
SAYS = f"{TEST}::test_a_failed_tech_lead_clone_logs_gits_reason_whole"

MUTATIONS = [
    # 1. the sparse cache
    ("the sparse cache names no served side", CACHE,
     "        with gitowner.upload_pack(public) as option:",
     '        with __import__("contextlib").nullcontext([]) as option:',
     SERVES),
    ("the sparse cache's later fetches are not served", CACHE,
     "            if option:\n                auth = {**auth, **gitcredential.appended(",
     "            if False:\n                auth = {**auth, **gitcredential.appended(",
     SERVES),
    ("the served command handed to git is empty", "beeverforge/gitowner.py",
     '    return option[0].partition("=")[2] if option else ""',
     '    return ""',
     SERVES),
    ("the sparse cache's clone names no served side", CACHE,
     '"--no-checkout", *option,',
     '"--no-checkout",',
     SERVES),
    ("the sparse cache's ls-remote names no served side", CACHE,
     '["ls-remote", "--symref", *served, "--", public, *patterns]',
     '["ls-remote", "--symref", "--", public, *patterns]',
     SERVES),
    ("the served command is written into the master's config", CACHE,
     '            if not self._checkout(master, "HEAD", auth, clean):',
     '            _git_out(["config", "remote.origin.uploadpack",\n'
     '                      gitowner.served_command(option)], master, clean)\n'
     '            if not self._checkout(master, "HEAD", auth, clean):',
     SERVES),
    # 2. the tech lead's clones
    ("the tech lead's clone names no served side", "beeverforge/techlead/diagnosis.py",
     '["clone", "--no-local", "--depth", "1", *served,',
     '["clone", "--no-local", "--depth", "1",',
     CLONES),
    ("the conversation clones its own way again, with no served side",
     "beeverforge/techlead/conversation.py",
     "        _clone(url, tmp)\n",
     '        subprocess.run(gitpin.argv(["clone", "--no-local", "--depth", "1", "--", url,\n'
     '                                    str(tmp)]), check=True, capture_output=True,\n'
     "                       timeout=120)\n",
     CLONES),
    # 3. git's words, whole
    ("the tech lead's failed clone says no words of git's", "beeverforge/techlead/diagnosis.py",
     "raise RuntimeError(f\"git clone exited {done.returncode}: {said or 'it said nothing'}\")",
     'raise RuntimeError(f"git clone exited {done.returncode}")',
     SAYS),
    ("the diagnosis's log is cut at 120 characters", "beeverforge/techlead/diagnosis.py",
     "token,\n                             limit=_CLONE_FAILURE_MOST))",
     "token))",
     SAYS),
    ("the conversation's log is cut at 120 characters", "beeverforge/techlead/conversation.py",
     "token,\n                             limit=_CLONE_FAILURE_MOST))",
     "token))",
     SAYS),
]
