"""#1299: every capability an adapter declares is held by a contract test, on each forge.

A declaration is a promise the core acts on, so each one names the test that drives the real adapter
against a fake with the shape of its vendor's API: `gh` for GitHub, the REST client for Azure DevOps,
the file and git itself for a local repository. A capability declared with no test here turns this
file red, and so does a test that is renamed, removed, emptied, rewritten to assert a constant, or
rewritten to drive a double instead of the real adapter, while the declaration stays.
"""

from __future__ import annotations

import ast
import importlib
import inspect
import re
from pathlib import Path

import pytest

from beeverforge.adapters.forge.azure_devops import AzureReposForge
from beeverforge.adapters.forge.github import GitHubForge
from beeverforge.adapters.forge.local import LocalForge
from beeverforge.contracts.forge_capabilities import CAPABILITIES
from tests.the_tree_read_once import parsed, per_module

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent

GATES = "test_the_doctor_names_the_gates_only_a_person_settles"
HEADS = "test_every_forge_answers_the_head_commits_check_in_the_same_words"
PINNED = "test_the_head_commits_check_is_read_from_the_forge"
CHECKS = "test_a_required_review_check_is_repaired_from_its_findings"
RERUN = "test_rerunning_failed_jobs_is_a_capability_a_forge_declares"
RERUN_CHECK = "test_a_review_checks_repair_is_ci_and_waits_for_its_verdict"
PAGE = "test_the_loop_tells_the_truth"
RERUN_ADO = "test_a_failed_build_on_azure_devops_is_run_again_before_the_card_parks"
COMMENTS = "test_a_reviewers_comments_reach_the_pass"
THREADS = "test_a_review_thread_is_answered_through_the_forge"
ENDED = "test_a_hold_at_the_merge_names_its_pull_request"
CLAIM = "test_a_card_is_claimed_once_on_every_forge"
UNCLAIM = "test_a_claim_is_released_on_every_forge"
FILES = "test_a_delivered_document_is_announced_as_filed_at_its_file"
DEPLOY = "test_a_merged_change_is_delivered_by_a_later_green_deploy"
RUN = "test_confirmed_after_the_merge_looks_inside_the_run"
EVIDENCE = "test_the_evidence_that_a_cards_tests_pass_is_given_with_its_run"
RECORD = "test_every_forge_yields_the_same_change_request_and_release_fields"
CREATE = "test_create_repository_survives_an_app_token"
CREATE_ADO = "test_a_context_repository_is_creatable_on_azure_too"
CREATE_LOCAL = "test_the_context_repository_exists_on_this_runtime"
CERTIFY = "test_certify_reads_the_forge"
CHECKED = "test_a_merge_is_of_the_commit_that_was_checked"

HELD: dict[type, dict[str, tuple[tuple[str, str, str, tuple[str, ...]], ...]]] = {
    GitHubForge: {
        "merge_gates": ((
            GATES, "test_github_lists_the_rules_about_the_pull_request_and_only_those",
            "rules/branches/",
            ("required_status_checks", "parameters", "required_approving_review_count")),),
        "named_check": ((
            HEADS, "test_github_answers_each_state_of_the_named_check_on_the_head",
            "/statuses", ("context", "state", "check_runs")),),
        "pinned_merge": ((
            CHECKED, "test_github_reads_the_mergeability_and_the_head_it_was_read_on_in_one_query",
            "mergeStateStatus,headRefOid", ("mergeStateStatus", "headRefOid")),
            (PINNED, "test_the_head_is_read_on_its_own",
             "headRefOid", ("headRefOid", "not a sha")),
            (PINNED, "test_a_pinned_merge_tells_github_the_head_it_must_still_be",
             "--match-head-commit", ("--admin", "--squash", "merge"))),
        "check_findings": ((
            CHECKS, "test_the_adapter_reads_the_recorded_answer_as_it_reads_the_fakes",
            "headRefOid", ("comments", "author", "body")),),
        "rerun_failed": ((
            RERUN, "test_github_reruns_the_failed_jobs_of_the_runs_its_red_required_checks_link_to",
            "--failed", ("bucket", "workflow", "link")),),
        "rerun_check": ((
            RERUN_CHECK, "test_the_declared_workflow_is_dispatched_with_the_pull_requests_number",
            "workflow", ("review.yml", "--repo", "pr=2")),
            (RERUN_CHECK, "test_without_a_declared_workflow_the_run_its_status_links_to_is_re_run",
             "rerun", ("link", "--repo", "4242"))),
        "review_comments": ((
            COMMENTS, "test_github_lists_the_unresolved_threads_and_never_the_platforms_own",
            "reviewThreads", ("isResolved", "author", "viewerDidAuthor")),),
        "answer_threads": ((
            THREADS, "test_a_reply_is_left_on_the_thread_and_repeating_it_leaves_one",
            "addPullRequestReviewThreadReply", ("isResolved", "comments", "viewerDidAuthor")),
            (THREADS, "test_a_thread_is_resolved_and_resolving_it_again_is_done",
             "resolveReviewThread", ("isResolved", "thread", "comments"))),
        "pr_ended_by": ((
            ENDED, "test_github_names_who_merged_a_pull_request",
            "mergedBy", ("mergedBy", "login")),),
        "claims": ((
            CLAIM, "test_a_github_claim_creates_the_claim_ref_at_an_annotated_tag_naming_the_holder",
            "git/refs", ("object", "sha", "type")),
            (CLAIM, "test_a_github_claim_is_read_back_and_an_absent_one_is_none",
             "git/ref/", ("ref", "object", "sha"))),
        "release_claims": ((
            UNCLAIM, "test_a_github_release_is_a_compare_and_delete_of_the_claims_own_object",
            "updateRefs", ("clientMutationId", "beforeOid", "name")),
            (UNCLAIM, "test_a_deployment_lists_the_claims_held_in_a_repository",
             "git/matching-refs/", ("ref", "object", "sha"))),
        "changed_files": ((
            FILES, "test_github_says_which_files_a_change_touched_and_where_each_is_read",
            "pulls/", ("filename", "status", "previous_filename")),),
        "file_link": ((
            FILES, "test_github_says_which_files_a_change_touched_and_where_each_is_read",
            "pulls/", ("filename", "status", "previous_filename")),),
        "deploy_history": ((
            DEPLOY, "test_github_lists_the_runs_and_answers_ancestry_by_compare",
            "databaseId", ("headSha", "conclusion", "createdAt")),),
        "run_contents": ((
            RUN, "test_github_lists_a_runs_artefacts_and_reads_the_names_inside_one",
            "actions/runs/", ("artifacts", "total_count", "size_in_bytes")),),
        "test_run": ((
            EVIDENCE, "test_github_gives_the_tests_a_run_published_as_a_report",
            "actions/runs", ("head_sha", "conclusion", "html_url")),),
        "change_requests": ((
            RECORD, "test_github_yields_each_merged_change_request_from_one_graphql_page",
            "pullRequests", ("mergedAt", "updatedAt", "pageInfo")),),
        "releases": ((
            RECORD, "test_github_yields_each_cut_release_with_its_version",
            "releases", ("tagName", "isDraft", "publishedAt")),),
        "create_repository": ((
            CREATE, "test_an_organisation_owner_falls_back_to_REST_and_creates",
            "orgs/", ("name", "Organization", "repo view")),),
        "branch_protection": ((
            CERTIFY, "test_github_reads_a_branch_its_rulesets_protect",
            "rules/branches/", ("protected", "protection", "enabled")),),
        "credential_permissions": ((
            CERTIFY, "test_a_classic_token_s_scopes_are_read_off_the_response_header",
            "rate_limit", ("X-Oauth-Scopes", "read:org", "workflow")),),
        "published_releases": ((
            CERTIFY, "test_github_lists_the_published_releases_and_leaves_out_drafts_and_candidates",
            "releases?per_page=100", ("tag_name", "draft", "prerelease")),),
    },
    AzureReposForge: {
        "merge_gates": ((
            GATES, "test_ado_lists_this_branchs_policies_typed_the_way_the_watch_will_meet_them",
            "policy/configurations", ("isBlocking", "scope", "matchKind")),),
        "pinned_merge": ((
            CHECKED, "test_azure_devops_reads_the_mergeability_and_the_head_at_that_commit",
            "mergeStatus", ("mergeStatus", "lastMergeSourceCommit", "commitId")),
            (CHECKED, "test_azure_devops_reads_the_head_commit_of_the_pull_request",
             "lastMergeSourceCommit", ("commitId", "lastMergeSourceCommit")),
            (CHECKED, "test_azure_devops_pins_a_force_merge_to_the_checked_commit",
             "lastMergeSourceCommit", ("commitId", "completed", "bypassPolicy", "bypassReason"))),
        "rerun_failed": ((
            RERUN_ADO, "test_only_the_builds_whose_log_was_read_are_requeued_and_the_rest_are_left",
            "policy/evaluations", ("isBlocking", "configuration", "evaluationId")),),
        "review_comments": ((
            COMMENTS, "test_azure_lists_the_active_threads_and_never_the_platforms_own",
            "/threads", ("isDeleted", "threadContext", "commentType")),),
        "pr_ended_by": ((
            ENDED, "test_azure_devops_names_who_completed_or_abandoned_a_pull_request",
            "git/pullrequests/", ("closedBy", "displayName", "autoCompleteSetBy")),),
        "claims": ((
            CLAIM, "test_an_azure_claim_creates_the_ref_with_an_old_object_id_of_zeroes",
            "/pushes", ("refUpdates", "oldObjectId", "commits")),
            (CLAIM, "test_an_azure_claim_of_a_card_reads_its_own_ref_not_a_longer_one",
             "/refs", ("objectId", "filter", "value"))),
        "release_claims": ((
            UNCLAIM, "test_an_azure_release_names_the_claims_own_commit_as_the_old_object",
            "/refs", ("oldObjectId", "newObjectId", "updateStatus")),
            (UNCLAIM, "test_a_deployment_lists_the_claims_held_in_a_repository",
             "/refs", ("oldObjectId", "newObjectId", "updateStatus"))),
        "changed_files": ((
            FILES, "test_azure_repos_says_which_files_a_change_touched_and_where_each_is_read",
            "diffs/commits", ("changeType", "item", "isFolder")),),
        "file_link": ((
            FILES, "test_azure_repos_says_which_files_a_change_touched_and_where_each_is_read",
            "diffs/commits", ("changeType", "item", "isFolder")),),
        "deploy_history": ((
            DEPLOY, "test_azure_devops_lists_the_builds_and_answers_ancestry_by_the_commit_diff",
            "diffs/commits", ("behindCount", "aheadCount", "commonCommit")),),
        "run_contents": ((
            RUN, "test_azure_devops_lists_a_builds_artefacts_and_reads_the_names_inside_each_kind",
            "/artifacts", ("resource", "PipelineArtifact", "itemType")),),
        "test_run": ((
            EVIDENCE, "test_azure_devops_gives_a_builds_tests_with_their_results",
            "test/runs", ("automatedTestName", "outcome", "testCaseTitle")),),
        "change_requests": ((
            RECORD, "test_azure_yields_each_completed_pull_request_a_page_at_a_time",
            "/pullrequests", ("pullRequestId", "closedDate", "description")),),
        "create_repository": ((
            CREATE_ADO, "test_it_creates_in_the_adapters_own_project_and_says_it_created",
            "projects/", ("name", "project", "id")),),
        "branch_protection": ((
            CERTIFY, "test_azure_reads_a_branch_its_policies_protect",
            "policy/configurations", ("isBlocking", "isEnabled", "isDeleted")),),
    },
    LocalForge: {
        "merge_gates": ((
            GATES, "test_the_local_forge_was_asked_and_has_none",
            "merge_gates", ("main", "board.db")),),
        "pinned_merge": ((
            CHECKED, "test_the_local_forge_reads_the_head_and_its_mergeability_at_that_commit",
            "rev-parse", ("rev-parse", "card")),
            (CHECKED, "test_the_local_forge_reads_the_head_commit_of_its_pull_request",
             "rev-parse", ("rev-parse", "card")),
            (CHECKED, "test_the_local_forge_pins_a_force_merge_to_the_checked_commit",
             "rev-parse", ("rev-parse", "card"))),
        "pr_history": ((
            PAGE, "test_the_review_events_reach_the_page",
            "review_pr", ("approve", "looks right", "events")),
            (PAGE, "test_the_forges_own_refusal_is_what_the_page_shows",
             "mergeable_state", ("refused", "app.py", "pr"))),
        "claims": ((
            CLAIM, "test_a_local_claim_is_a_unique_insert",
            "claim", ("board.db", "deploy-a", "run-a1")),),
        "release_claims": ((
            UNCLAIM, "test_a_local_release_names_the_holder_in_its_delete",
            "unclaim", ("board.db", "deploy-a", "run-a1")),
            (UNCLAIM, "test_a_deployment_lists_the_claims_held_in_a_repository",
             "claims", ("deployment", "run", "card"))),
        "changed_files": ((
            FILES, "test_the_local_forge_says_which_files_a_change_touched_from_git",
            "git", ("main", "work", "changed")),),
        "deploy_history": ((
            DEPLOY, "test_the_local_forge_answers_ancestry_from_git_and_runs_nothing",
            "git", ("rev-parse", "HEAD", "main")),),
        "create_repository": ((
            CREATE_LOCAL, "test_the_context_repository_is_made_AND_SEEDED",
            "init", ("product: myapp", "sources:", "main:.beeverforge/product.yaml")),),
    },
}


@pytest.mark.parametrize("adapter", HELD, ids=lambda a: a.__name__)
def test_every_declared_capability_names_its_contract_test(adapter):
    assert set(HELD[adapter]) == adapter.capabilities
    assert set(HELD[adapter]) <= set(CAPABILITIES)


@pytest.mark.parametrize("adapter", HELD, ids=lambda a: a.__name__)
def test_the_test_it_names_is_there(adapter):
    gone, empty = [], []
    for name, tests in HELD[adapter].items():
        for file, test, _ask, _fields in tests:
            node = _tests_of(file).get(test)
            if node is None:
                gone.append(f"{name}: {file}::{test}")
            elif not _asserts_something_real(node):
                empty.append(f"{name}: {file}::{test}")
    assert not gone, "a named contract test is gone:\n  " + "\n  ".join(gone)
    assert not empty, ("a named contract test asserts nothing real — emptied or rewritten to a "
                       "constant:\n  " + "\n  ".join(empty))


@pytest.mark.parametrize("adapter", HELD, ids=lambda a: a.__name__)
def test_every_named_contract_test_drives_the_real_adapter(adapter):
    doubled = []
    for name, tests in HELD[adapter].items():
        for file, test, _ask, _fields in tests:
            if not _drives_the_real_adapter(file, test, adapter):
                doubled.append(f"{name}: {file}::{test}")
    assert not doubled, ("a named contract test builds no real adapter — a double would pass the "
                         "static call-and-assert check:\n  " + "\n  ".join(doubled))


@pytest.mark.parametrize("adapter", HELD, ids=lambda a: a.__name__)
def test_every_named_contract_test_answers_in_the_vendors_words(adapter):
    adapter_file = _module_file(adapter.__module__)
    assert adapter_file is not None, adapter
    adapter_source = adapter_file.read_text(encoding="utf-8")
    wrong = []
    for name, tests in HELD[adapter].items():
        for file, test, ask, fields in tests:
            where = f"{name}: {file}::{test}"
            if not ask or len(fields) < 2:
                wrong.append(f"{where} names no vendor literal")
                continue
            nodes = _reachable(file, test)
            if not nodes:
                wrong.append(f"{where} is not there")
                continue
            said = _said_in(nodes)
            if ask not in said:
                wrong.append(f"{where} does not answer with {ask!r}")
            if ask not in adapter_source:
                wrong.append(f"{where} asks {ask!r}, which {adapter.__name__} does not")
            for field in fields:
                if field not in said:
                    wrong.append(f"{where} does not answer with {field!r}")
    assert not wrong, ("a named contract test does not answer in its vendor's words:\n  "
                       + "\n  ".join(wrong))


def test_every_adapter_of_this_tree_is_in_the_map():
    from beeverforge.adapters.forge.registry import FORGES

    rows = {_adapter_of(builder) for builder in FORGES.values()}
    assert set(HELD) == rows, "a forge was added or changed and no contract test is named for it"


def _adapter_of(builder) -> type:
    """The adapter class a `FORGES` row builds, read off its source, so a row pointed at another
    adapter is not hidden by a map keyed by a class of the same size."""
    found = re.search(r"from (beeverforge\.adapters\.forge\.\w+) import (\w+)",
                      inspect.getsource(builder))
    assert found, f"cannot tell which adapter {builder.__name__} builds"
    return getattr(importlib.import_module(found.group(1)), found.group(2))


def _tests_of(file: str) -> dict[str, ast.FunctionDef | ast.AsyncFunctionDef]:
    return {node.name: node for node in ast.walk(parsed(TESTS / f"{file}.py"))
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)}


def _asserts_something_real(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """Whether the test calls something and asserts about a value, not only a constant: an
    emptied test or one rewritten to `assert True` is no longer a contract test."""
    asserted = [found.test for found in ast.walk(node) if isinstance(found, ast.Assert)]
    calls = any(isinstance(found, ast.Call) for found in ast.walk(node))
    return calls and any(
        any(isinstance(part, ast.Name | ast.Attribute | ast.Call | ast.Subscript)
            for part in ast.walk(test)) for test in asserted)


def _module_file(dotted: str) -> Path | None:
    base = ROOT / dotted.replace(".", "/")
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


@per_module
def _module(tree: ast.Module) -> dict:
    """The imports, top-level definitions and classes of one parsed test module."""
    imports: dict[str, list[tuple[str, str]]] = {}
    defs: dict[str, ast.AST] = {}
    classes: dict[str, ast.ClassDef] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name != "*":
                    imports.setdefault(alias.asname or alias.name, []).append(
                        (node.module or "", alias.name))
        elif isinstance(node, ast.Import):
            for alias in node.names:
                name = alias.asname or alias.name.split(".")[0]
                imports.setdefault(name, []).append(
                    (alias.name if alias.asname else alias.name.split(".")[0], ""))
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            defs[node.name] = node
            if isinstance(node, ast.ClassDef):
                classes[node.name] = node
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    defs[target.id] = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value:
            defs[node.target.id] = node.value
    return {"imports": imports, "defs": defs, "classes": classes}


def _is_the_adapter_class(path: Path, name: str, target: tuple[str, str], seen: set) -> bool:
    """Whether `name` in `path` is the adapter class or a subclass of it, through test-module
    imports and class bases — the real class, never a double."""
    key = ("class", path, name)
    if key in seen:
        return False
    seen.add(key)
    if _module_file(target[0]) == path and name == target[1]:
        return True
    node = _module(parsed(path))["classes"].get(name)
    if node is None:
        return False
    return any(isinstance(base, ast.Name) and _is_the_adapter_name(path, base.id, target, seen)
               for base in node.bases)


def _is_the_adapter_name(path: Path, name: str, target: tuple[str, str], seen: set) -> bool:
    """Whether `name` in `path` resolves to the adapter class or a subclass of it."""
    key = ("name", path, name)
    if key in seen:
        return False
    seen.add(key)
    info = _module(parsed(path))
    if name in info["classes"] and _is_the_adapter_class(path, name, target, seen):
        return True
    for dotted, attr in info["imports"].get(name, []):
        if dotted == target[0] and attr == target[1]:
            return True
        found = _module_file(dotted)
        if found is not None and attr and _is_the_adapter_class(found, attr, target, seen):
            return True
    return False


def _is_the_registry_builder(path: Path, name: str) -> bool:
    return any(dotted == "beeverforge.adapters.forge.registry" and attr == "build_forge"
               for dotted, attr in _module(parsed(path))["imports"].get(name, []))


def _definitions(path: Path, name: str, seen: set | None = None) -> list[tuple[Path, ast.AST]]:
    """The definitions a module-level name points to, following imports of other test modules."""
    seen = seen if seen is not None else set()
    key = (path, name)
    if key in seen:
        return []
    seen.add(key)
    info = _module(parsed(path))
    found = [(path, info["defs"][name])] if name in info["defs"] else []
    for dotted, attr in info["imports"].get(name, []):
        if not dotted.startswith("tests") or not attr:
            continue
        module = _module_file(dotted)
        if module is None:
            continue
        sub = _module(parsed(module))
        if attr in sub["defs"]:
            found.append((module, sub["defs"][attr]))
        else:
            found.extend(_definitions(module, attr, seen))
    return found


def _module_attribute_definitions(path: Path, alias: str, attr: str) -> list[tuple[Path, ast.AST]]:
    """The definitions an attribute of a test-module alias points to, such as `bed.RELEASES`."""
    out: list[tuple[Path, ast.AST]] = []
    for dotted, imported in _module(parsed(path))["imports"].get(alias, []):
        if not dotted.startswith("tests"):
            continue
        if imported:
            module = _module_file(f"{dotted}.{imported}")
        else:
            module = _module_file(dotted) or _module_file(f"tests.{dotted}")
        if module is None:
            continue
        sub = _module(parsed(module))
        if attr in sub["defs"]:
            out.append((module, sub["defs"][attr]))
        else:
            out.extend(_definitions(module, attr))
    return out


_REACHABLE: dict[tuple[str, str], list[tuple[Path, ast.AST, frozenset[str]]]] = {}


def _walk(file: str, test: str):
    """Every AST node reachable from the named test: its body, module-level helpers, fixtures
    (including `params=` values), and test-module imports, through names and attributes."""
    path = TESTS / f"{file}.py"
    node = next((found for found in parsed(path).body
                 if isinstance(found, ast.FunctionDef | ast.AsyncFunctionDef)
                 and found.name == test), None)
    if node is None:
        return
    stack: list[tuple[Path, ast.AST, frozenset[str]]] = [(path, node, frozenset())]
    seen: set[tuple[Path, int, frozenset[str]]] = set()
    while stack:
        where, current, scope = stack.pop()
        if (where, id(current), scope) in seen:
            continue
        seen.add((where, id(current), scope))
        yield where, current, scope
        if isinstance(current, ast.FunctionDef | ast.AsyncFunctionDef):
            if _is_fixture(current) or _is_test(current):
                params = current.args.posonlyargs + current.args.args + current.args.kwonlyargs
                for arg in params:
                    for source, dependency in _definitions(where, arg.arg):
                        if isinstance(dependency, ast.FunctionDef | ast.AsyncFunctionDef) \
                                and _is_fixture(dependency):
                            stack.append((source, dependency, frozenset()))
            for decorator in current.decorator_list:
                stack.append((where, decorator, scope))
            for default in list(current.args.defaults) + [d for d in current.args.kw_defaults if d]:
                stack.append((where, default, scope))
            for statement in current.body:
                stack.append((where, statement, _local_names(current)))
            continue
        if isinstance(current, ast.Name) and isinstance(current.ctx, ast.Load) \
                and current.id not in scope:
            for source, definition in _definitions(where, current.id):
                stack.append((source, definition, frozenset()))
        if isinstance(current, ast.Attribute) and isinstance(current.value, ast.Name) \
                and current.value.id not in scope:
            for source, definition in _module_attribute_definitions(
                    where, current.value.id, current.attr):
                stack.append((source, definition, frozenset()))
        for child in ast.iter_child_nodes(current):
            stack.append((where, child, scope))


def _reachable(file: str, test: str) -> list[tuple[Path, ast.AST, frozenset[str]]]:
    key = (file, test)
    if key not in _REACHABLE:
        _REACHABLE[key] = list(_walk(file, test))
    return _REACHABLE[key]


def _said_in(nodes: list[tuple[Path, ast.AST, frozenset[str]]]) -> str:
    """The words the reachable source carries: its string constants and the names it uses."""
    parts: list[str] = []
    for _where, node, _scope in nodes:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            parts.append(node.value)
        elif isinstance(node, ast.Name):
            parts.append(node.id)
        elif isinstance(node, ast.Attribute):
            parts.append(node.attr)
        elif isinstance(node, ast.arg):
            parts.append(node.arg)
        elif isinstance(node, ast.keyword) and node.arg:
            parts.append(node.arg)
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            parts.append(node.name)
    return "\n".join(parts)


def _is_a_kind(expr: ast.AST) -> bool:
    return (isinstance(expr, ast.Name) and expr.id == "kind") or (
        isinstance(expr, ast.Attribute) and expr.attr == "kind")


def _forge_kinds(nodes) -> set[str]:
    """The forge kinds the source names: `kind="…"`, `{"kind": "…"}`, or `….kind == "…"`."""
    kinds: set[str] = set()
    for node in nodes:
        if isinstance(node, ast.keyword) and node.arg == "kind" \
                and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            kinds.add(node.value.value)
        elif isinstance(node, ast.Dict):
            for key, value in zip(node.keys, node.values, strict=False):
                if isinstance(key, ast.Constant) and key.value == "kind" \
                        and isinstance(value, ast.Constant) and isinstance(value.value, str):
                    kinds.add(value.value)
        elif isinstance(node, ast.Compare):
            sides = [node.left, *node.comparators]
            for left, right in zip(sides, sides[1:], strict=False):
                if _is_a_kind(left) and isinstance(right, ast.Constant) \
                        and isinstance(right.value, str):
                    kinds.add(right.value)
                elif _is_a_kind(right) and isinstance(left, ast.Constant) \
                        and isinstance(left.value, str):
                    kinds.add(left.value)
    return kinds


def _target_kinds(target: type) -> set[str]:
    from beeverforge.adapters.forge.registry import FORGES

    return {kind for kind, builder in FORGES.items() if _adapter_of(builder) is target}


def _build_forge_builds(call: ast.Call, nodes, target: type) -> bool:
    """Whether this `build_forge` call names the kind that builds the target adapter."""
    kinds = _forge_kinds(ast.walk(call)) or _forge_kinds(node for _w, node, _s in nodes)
    return bool(kinds & _target_kinds(target))


def _is_fixture(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return any("fixture" in ast.unparse(d) for d in node.decorator_list)


def _is_test(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    return node.name.startswith("test_")


def _params_include_the_adapter(path: Path, expr: ast.expr, target: tuple[str, str],
                                depth: int = 0) -> bool:
    """Whether a fixture's `params=` expression yields the adapter class, following module
    assignments and test-module imports."""
    if depth > 6:
        return False
    if isinstance(expr, ast.Name):
        if _is_the_adapter_name(path, expr.id, target, set()):
            return True
        return any(isinstance(node, ast.expr) and _params_include_the_adapter(
            where, node, target, depth + 1) for where, node in _definitions(path, expr.id))
    if isinstance(expr, ast.Tuple | ast.List | ast.Set):
        return any(_params_include_the_adapter(path, e, target, depth + 1) for e in expr.elts)
    if isinstance(expr, ast.Starred):
        return _params_include_the_adapter(path, expr.value, target, depth + 1)
    if isinstance(expr, ast.Call):
        return any(_params_include_the_adapter(path, a, target, depth + 1) for a in expr.args) or any(
            _params_include_the_adapter(path, k.value, target, depth + 1) for k in expr.keywords)
    if isinstance(expr, ast.Lambda):
        return _params_include_the_adapter(path, expr.body, target, depth + 1)
    if isinstance(expr, ast.Dict):
        return any(v and _params_include_the_adapter(path, v, target, depth + 1)
                   for v in expr.values)
    if isinstance(expr, ast.Subscript):
        return (_params_include_the_adapter(path, expr.value, target, depth + 1)
                or _params_include_the_adapter(path, expr.slice, target, depth + 1))
    if isinstance(expr, ast.IfExp):
        return (_params_include_the_adapter(path, expr.body, target, depth + 1)
                or _params_include_the_adapter(path, expr.orelse, target, depth + 1))
    if isinstance(expr, ast.BinOp):
        return (_params_include_the_adapter(path, expr.left, target, depth + 1)
                or _params_include_the_adapter(path, expr.right, target, depth + 1))
    return False


def _fixture_instantiates_a_param(path: Path, node: ast.FunctionDef | ast.AsyncFunctionDef,
                                  target: tuple[str, str]) -> bool:
    for decorator in node.decorator_list:
        if isinstance(decorator, ast.Call) and "fixture" in ast.unparse(decorator.func):
            for keyword in decorator.keywords:
                if keyword.arg == "params" and _params_include_the_adapter(
                        path, keyword.value, target):
                    return any(isinstance(inner, ast.Call)
                               and isinstance(inner.func, ast.Attribute)
                               and inner.func.attr == "param" for inner in ast.walk(node))
    return False


def _local_names(node: ast.FunctionDef | ast.AsyncFunctionDef) -> frozenset[str]:
    """Names the function binds itself, so a Name there is not a module-level reference."""
    names = {a.arg for a in node.args.posonlyargs + node.args.args + node.args.kwonlyargs}
    if node.args.vararg:
        names.add(node.args.vararg.arg)
    if node.args.kwarg:
        names.add(node.args.kwarg.arg)
    for part in ast.walk(ast.Module(body=node.body, type_ignores=[])):
        if isinstance(part, ast.Name) and isinstance(part.ctx, ast.Store | ast.Del):
            names.add(part.id)
        elif isinstance(part, ast.ExceptHandler) and part.name:
            names.add(part.name)
    return frozenset(names)


def _drives_the_real_adapter(file: str, test: str, adapter: type) -> bool:
    """Whether the named test builds the real adapter (or a subclass, or the registry builds it
    for that adapter's kind) in its body, helpers, fixtures or parametrized fixture values — not
    only a double."""
    target = (adapter.__module__, adapter.__name__)
    nodes = _reachable(file, test)
    if not nodes:
        return False
    built = False
    for where, current, scope in nodes:
        if isinstance(current, ast.FunctionDef | ast.AsyncFunctionDef):
            if _is_fixture(current) and _fixture_instantiates_a_param(where, current, target):
                built = True
            continue
        if isinstance(current, ast.Call):
            func = current.func
            if isinstance(func, ast.Name) and func.id not in scope:
                if _is_the_adapter_name(where, func.id, target, set()):
                    built = True
                elif _is_the_registry_builder(where, func.id) \
                        and _build_forge_builds(current, nodes, adapter):
                    built = True
            elif isinstance(func, ast.Attribute) and func.attr == "__new__":
                if isinstance(func.value, ast.Name) and func.value.id not in scope \
                        and _is_the_adapter_name(where, func.value.id, target, set()):
                    built = True
                if any(isinstance(arg, ast.Name) and arg.id not in scope
                       and _is_the_adapter_name(where, arg.id, target, set())
                       for arg in current.args):
                    built = True
    return built
