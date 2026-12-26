"""THE MAIN JOURNEY (#21), stages 5–10: the cards stage 4 filed become a change in two
repositories, a preview the requester opens, two passes they ask for, their yes, staging,
production, and an end state that agrees with itself.

The operator starts the cards and the requester does the rest through the product's own buttons
(`Door.act`). What is asserted is read from the platform's readers, the forge and the running
services."""

from __future__ import annotations

import json
import re

from beeverforge.techlead.voice import NARRATION
from tests.journey import product as synthetic
from tests.journey.long import pipeline, stages
from tests.journey.long.core import Run, StageFailed
from tests.journey.long.install import ADMIN, REQUESTER
from tests.journey.long.invariants import heard, owe
from tests.journey.long.platform import Platform
from tests.journey.long.requester import Door, PanelDoor
from tests.journey.long.stages import PROJECT

#: a job that is here waits on nothing this journey does: the stage ends now. `paused` is not here:
#: a rate limit's pause ends by itself, inside the time the stage has or not at all
STOPPED = ("on_hold", "needs_refinement", "blocked", "failed", "skipped")
#: a job's pass, its merge, its promotion
PASS_WITHIN, BUILD_WITHIN, SOON = 5400, 2400, 1800


def jobs(run: Run) -> dict[str, dict]:
    """The product's jobs as the engine answers them, by card."""
    platform: Platform = run.state["platform"]
    read = platform.get("/api/temporal/jobs")
    if not read.get("connected"):
        raise StageFailed(f"the engine was not read: {read.get('error')}")
    return {str(j["issue"]): j for j in read.get("jobs") or [] if j.get("project") == PROJECT}


def at(run: Run, issue: str, states: tuple[str, ...]) -> dict | None:
    """The card's job once it is in one of `states`."""
    job = jobs(run).get(issue)
    if job and job.get("state") in states:
        return job
    if job and job.get("state") in STOPPED:
        run.records[f"job {issue}"] = job
        run.refused(f"the job of card {issue}", str((job.get("action") or {}).get("note") or ""))
        raise StageFailed(f"card {issue}'s job stopped at {job['state']}: {job.get('action')}")
    return None


def forge(run: Run) -> dict[str, dict]:
    """Each change's pull request: `{head, status, repo}`."""
    platform: Platform = run.state["platform"]
    return platform.pull_requests([(PROJECT, c["pr"]) for c in run.state["changes"]])


def journal(run: Run, issue: str) -> list[dict]:
    """The whole journal of a card's job, kept for the report."""
    platform: Platform = run.state["platform"]
    run.records[f"events {issue}"] = events = platform.get(f"/api/jobs/{PROJECT}/{issue}/events")
    return events


def heads(run: Run) -> dict[str, str]:
    """Repository → the head of the change waiting in it: the wave holds one per repository."""
    read = forge(run)
    return {c["repo"]: read[c["pr"]]["head"] for c in run.state["wave"]}


def waves(cards: list[str], repositories: dict[str, str],
          waits: dict[str, list[str]]) -> list[list[str]]:
    """The cards in number order, cut so that no cut holds two of one repository: the platform
    assembles no preview of two open changes to one repository (`preview/steps.py::materialise`),
    so a later card of a repository is started once the earlier one is merged. None is cut before
    a card it builds on: that one has at least an open change when it starts."""
    cut: list[list[str]] = []
    seen: dict[str, int] = {}
    placed: dict[str, int] = {}
    for issue in sorted(cards, key=stages._number):
        nth = max([seen.get(repositories[issue], -1) + 1,
                   *(placed[base] for base in waits.get(issue, []) if base in placed)])
        placed[issue] = seen[repositories[issue]] = nth
        while nth >= len(cut):
            cut.append([])
        cut[nth].append(issue)
    return cut


def card_view(run: Run, issue: str) -> dict:
    door: Door = run.state["door"]
    view = door.act("product_board", card=issue)[1].get("card") or {}
    # NOT THE BRIEF THE BUILDER WORKS FROM: the body and the criteria name the project's own code,
    # its exceptions too, and that is no failure of the platform's shown to a person
    said = {key: {k: v for k, v in part.items() if k != "criteria"} if isinstance(part, dict) else part
            for key, part in view.items() if key != "body"}
    run.state.setdefault("shown", []).append((f"card {issue}", json.dumps(said, ensure_ascii=False)))
    if note := (view.get("accept") or {}).get("note") or (view.get("adjust") or {}).get("note"):
        run.refused(f"card {issue}", note)
    return view


def start(run: Run, cards: list[str]) -> None:
    """The admin starts each card and its pull request is waited for; they are the wave."""
    platform: Platform = run.state["platform"]
    admin = PanelDoor(run, run.state["installation"], PROJECT, who=ADMIN)
    changes, wave = run.state["changes"], []
    run.state["wave"] = wave
    for issue in cards:
        repo = run.state["repositories"][issue]
        # a later card may build on one that is not in yet: the admin starts it anyway, so the
        # changes of both repositories wait together and one preview holds them
        beyond = {"force": "yes"} if changes else {}
        run.wait_for(f"a place for card {issue}",
                     lambda issue=issue, beyond=beyond: admin.start(issue, **beyond),
                     within=SOON, every=30)
        job = run.wait_for(f"card {issue}'s pull request waiting on a person",
                           lambda issue=issue: at(run, issue, ("awaiting_your_merge",)),
                           within=PASS_WITHIN, every=30)
        pr = (job.get("action") or {}).get("pr_url") or job.get("pr_url") or ""
        run.require(f"card {issue} opened a pull request", f"/p/{PROJECT}/pr/" in pr, job)
        found = platform.pull_requests([(PROJECT, pr)])[pr]["repo"]
        run.require(f"card {issue}'s pull request is in its repository", found == repo,
                    f"{pr} is in {found}, where the card says {repo}")
        change = {"issue": issue, "repo": repo, "pr": pr}
        changes.append(change)
        wave.append(change)
        events = journal(run, issue)
        run.check(f"card {issue} ran in the box",
                  any("box image" in e.get("message", "") for e in events), events[-5:])
        run.check(f"card {issue}'s tests ran and passed",
                  any(e.get("kind") == "validation"
                      and e.get("message", "").startswith("test: PASS") for e in events),
                  [e for e in events if e.get("kind") == "validation"])


class Start:
    key, title = "5-start", "Start the work"

    def run(self, run: Run) -> None:
        repositories = run.state["repositories"]
        # BEFORE ANYTHING IS SPENT. What the preview and the environments are not built from, this
        # journey can neither try nor see deployed; and the requirement is delivered only with
        # every one of its cards, so such a card cannot be left out either
        elsewhere = {i: r for i, r in repositories.items() if r not in synthetic.BUILT}
        run.require("this journey can drive the breakdown: every card is in a repository the "
                    "preview is built from", not elsewhere,
                    "; ".join(f"card {i} is in {r}" for i, r in elsewhere.items())
                    + f"; it drives {' and '.join(synthetic.BUILT)} alone")
        run.require("this journey can drive the breakdown: it has a card in each repository the "
                    "preview is built from", set(synthetic.BUILT) <= set(repositories.values()),
                    repositories)
        run.state["changes"] = []
        first, *run.state["later"] = waves(list(repositories), repositories,
                                            run.state["waits"])
        start(run, first)


def preview(run: Run) -> dict:
    """The preview of the change as the card shows it to the requester, up and built from the head
    of every pull request. A preview behind a head is rebuilt, once per set of heads, with the
    button the card has."""
    platform: Platform = run.state["platform"]
    door: Door = run.state["door"]
    issue = run.state["wave"][0]["issue"]
    wanted = heads(run)

    def up():
        body = platform.get(f"/api/preview/{PROJECT}/{issue}", who=REQUESTER)
        run.records["preview"] = body
        if body.get("state") == "failed":
            run.refused("the preview", str(body.get("why") or ""))
            raise StageFailed(f"the preview failed: {body.get('why')}")
        built = body.get("commits") or {}
        current = all(built.get(repo) == head for repo, head in wanted.items())
        if body.get("live") and current:
            return body
        if (body.get("state") in ("live", "offered", "ended") and not current
                and run.state.get("rebuilt") != wanted):
            run.state["rebuilt"] = wanted
            door.rebuild(body["unit"])
        return None

    return run.wait_for("a preview of the changes at their heads", up, within=BUILD_WITHIN,
                        every=30)


def links(run: Run) -> list[str]:
    """Where the preview is opened from each card of the wave: one preview, a page for each card."""
    platform: Platform = run.state["platform"]
    read = [platform.get(f"/api/preview/{PROJECT}/{c['issue']}", who=REQUESTER)
            for c in run.state["wave"]]
    return [str(body.get("link") or "").rstrip("/") for body in read]


def open_it(run: Run, body: dict) -> None:
    """The requester opens it from the card, over HTTP: there is no browser here."""
    run.check("one preview holds the changes that wait",
              {c["pr"] for c in run.state["wave"]} <= set(body.get("pr_urls") or []), body)
    web = next((s for s in body.get("services") or [] if s.get("name") == "web"), None)
    run.require("the preview offers the web front end", web and web.get("url"), body)
    status, page = run.world.browse(web["url"], timeout=min(120, run.remaining()))
    run.check("the requester reaches the running web front end",
              status == 200 and "Harbourline" in page, f"{status}: {page[:500]}")


class Preview:
    key, title = "6-preview", "Preview"

    def run(self, run: Run) -> None:
        body = preview(run)
        open_it(run, body)
        owe(run, "that the preview is ready", links(run))


class Adjust:
    key, title = "7-adjust", "Adjust"

    def run(self, run: Run) -> None:
        door: Door = run.state["door"]
        scenario = run.state["scenario"]
        changes = run.state["wave"]
        # one pass on each card; both on the card that is alone in its wave
        for nth in range(2):
            change = changes[nth % len(changes)]
            issue, pr = change["issue"], change["pr"]
            instruction = scenario.adjustments[change["repo"]][nth // len(changes)]
            offered = card_view(run, issue).get("adjust") or {}
            run.require(f"card {issue} offers another pass", offered.get("offered"), offered)
            before, told = forge(run)[pr]["head"], len(journal(run, issue))
            run.said("requester", instruction)
            run.said("product owner", door.act("product_adjust", number=issue,
                                               instruction=instruction)[0])

            def passed(issue=issue, pr=pr, before=before, told=told, nth=nth):
                if not at(run, issue, ("awaiting_your_merge",)):
                    return False
                # THE JOURNAL BEFORE THE HEAD: a pass writes its `pr` line after its push, so a
                # line that is there with the head as it was is a pass that made no version
                since = journal(run, issue)[told:]
                if forge(run)[pr]["head"] != before:
                    return True
                if any(e.get("kind") == "pr" for e in since):
                    raise StageFailed(f"adjustment {nth + 1}: the pass ended and changed nothing: "
                                      + " / ".join(e.get("message", "") for e in since
                                                   if e.get("kind") in ("note", "pr")))
                return False

            run.wait_for(f"adjustment {nth + 1}: a new head waiting on a person", passed,
                         within=PASS_WITHIN, every=30)
            body = preview(run)
            open_it(run, body)
            owe(run, f"that adjustment {nth + 1} is ready to try", links(run))


#: THE ONE HOLD A YES DOES NOT LIFT THAT THIS JOURNEY ANSWERS: the change loosens the project's own
#: checks (`policy/loosened.py`), a test of its own that is skipped where a tool is missing being
#: one. The model decides how it writes its tests, so some runs meet it and some do not.
THE_TEAMS = tuple(said.split("{")[0] for said in NARRATION["merge.held.loosened"].values())


def merged_by_the_team(run: Run, issue: str, head: str) -> None:
    """The admin's merge, of the head the requester said yes to, where the platform keeps the merge
    for the team and says why. Any other reason for a yes that does not merge fails the stage."""
    note = str((jobs(run).get(issue, {}).get("action") or {}).get("note") or "")
    # what holds it is the first thing said after what the job waits for: named after another
    # reason, it is not what holds the merge
    held = note.partition(" — ")[2]
    run.require(f"card {issue}'s yes merges, or the team is told why the merge is theirs",
                held.startswith(THE_TEAMS), note or "nothing says why it does not merge")
    admin = PanelDoor(run, run.state["installation"], PROJECT, who=ADMIN)
    run.said("operator", f"merge card {issue}")
    run.said("platform", admin.act("merge", issue=issue, head=head)[0])


def accept(run: Run) -> None:
    """The requester's yes on each card of the wave, and the merges that follow."""
    door: Door = run.state["door"]
    # WHAT THE LAST PREVIEW WAS BUILT FROM, not the forge's heads now: one that moved since is
    # a head nobody tried
    tried = run.records["preview"]["commits"]
    for change in run.state["wave"]:
        issue = change["issue"]
        offered = card_view(run, issue).get("accept") or {}
        run.require(f"card {issue} offers the yes", offered.get("offered"), offered)
        run.require(f"card {issue}'s yes is about the head that was tried",
                  offered.get("head") == tried[change["repo"]],
                  f"{offered.get('head')} offered, {tried[change['repo']]} previewed")
        said, data = door.act("product_accept_change", number=issue, head=offered["head"])
        run.said("product owner", said)
        run.require(f"card {issue}'s yes is recorded",
                    data.get("head") == tried[change["repo"]], data)
        if not data.get("merging"):
            merged_by_the_team(run, issue, data["head"])
    run.wait_for("the pull requests merged",
                 lambda: all(forge(run)[c["pr"]]["status"] == "merged" for c in run.state["wave"]),
                 within=SOON, every=30)


class Accept:
    key, title = "8-accept-change", "Accept the change"

    def run(self, run: Run) -> None:
        accept(run)
        # the later cards of a repository, each on the earlier one that is now in
        for cards in run.state["later"]:
            start(run, cards)
            open_it(run, preview(run))
            accept(run)
        run.state["platform"].act("enable", project=PROJECT, enabled="true")


def _tagged(repo, commit: str) -> bool:
    return any(t.startswith("v") for t in
               synthetic.git(repo.checkout, "tag", "--points-at", commit).split())


class Release:
    key, title = "9-release", "Staging, then production"

    def run(self, run: Run) -> None:
        door: Door = run.state["door"]
        product: synthetic.Product = run.state["product"]
        changes = run.state["changes"]
        for change in changes:
            issue = change["issue"]
            run.wait_for(f"card {issue} waiting on the release",
                         lambda issue=issue: at(run, issue, ("awaiting_prod_approval",)),
                         within=SOON, every=30)
        merged = {name: product.repository(name).head("main") for name in synthetic.BUILT}
        run.records["merged"] = merged

        # the product's pipeline: what was merged goes to staging
        pipeline.deploy(run, "staging", merged)
        self._runs(run, "staging", merged)
        run.check("production waits for the requester",
                  product.running("production") != merged, product.running("production"))
        status, page = run.world.browse(product.record("staging")["urls"]["web"],
                                        timeout=min(120, run.remaining()))
        run.check("the requester can try staging", status == 200, f"{status}: {page[:300]}")

        # the news of the delivery is newer than this: the cards are named on the way here too
        run.state["answered"] = heard(run)
        for change in changes:
            run.said("requester (decision)", f"it worked: release card {change['issue']}")
            run.said("product owner",
                     door.act("product_release", issue=change["issue"], yes=True)[0])
        for change in changes:
            issue = change["issue"]
            run.wait_for(f"card {issue} delivered",
                         lambda issue=issue: at(run, issue, ("done", "merged")),
                         within=SOON, every=30)
        for name, commit in merged.items():
            run.check(f"the release tagged what {name} merged",
                      _tagged(product.repository(name), commit), commit)
        # …and on the release's tag, to production
        pipeline.deploy(run, "production", merged)
        self._runs(run, "production", merged)
        # said once, of the whole requirement, in the role's own words: they name no card, and the
        # question of the release, or a reminder of it, is not the news
        owe(run, "that it is delivered", [], judged="delivered")

    def _runs(self, run: Run, environment: str, merged: dict[str, str]) -> None:
        running = run.state["product"].running(environment)
        run.require(f"{environment} runs the merged commits", running == merged,
                    f"running {running}, merged {merged}")


#: pid 1 reaps its children; one left a zombie is one nothing waits for
ZOMBIES = """
import json, pathlib
found = []
for stat in pathlib.Path("/proc").glob("[0-9]*/stat"):
    try:
        said = stat.read_text()
    except OSError:
        continue
    if said.rsplit(")", 1)[1].split()[0] == "Z":
        found.append(said.split(")")[0] + ")")
print(json.dumps({"zombies": found}))
"""


def left_running(run: Run) -> list[str]:
    """Containers of the run's that no part of its installation accounts for: a box or a preview.
    The stack and the product's two environments are accounted for."""
    installation = run.state["installation"]
    product = run.state["product"]
    stays = {installation.name,
             *(pipeline.compose_project(product, e) for e in synthetic.ENVIRONMENTS)}
    ids = installation.command(["docker", "ps", "-q"]).out.split()
    if not ids:
        return []
    found = []
    for one in json.loads(installation.command(
            # one that ended since is answered with an error beside the others
            ["docker", "inspect", *ids], check=False).out or "[]"):
        labels = (one.get("Config") or {}).get("Labels") or {}
        project = labels.get("com.docker.compose.project", "")
        places = [m.get("Source", "") for m in one.get("Mounts") or []]
        places.append(labels.get("com.docker.compose.project.working_dir", ""))
        ours = (project.startswith(f"beeverforge-pv-{PROJECT}-")
                or any(f"{installation.root}/" in place for place in places))
        if ours and project not in stays:
            found.append(f"{one.get('Name', one['Id'])} ({project or 'no compose project'})")
    return found


class EndState:
    key, title = "10-end-state", "End state"
    #: the reaper takes a merged change's preview down on its own round
    CLEARED_WITHIN = 1800

    def run(self, run: Run) -> None:
        platform: Platform = run.state["platform"]
        changes = run.state["changes"]
        read = forge(run)
        engine = jobs(run)
        for change in changes:
            run.check(f"card {change['issue']}: the forge says merged",
                      read[change["pr"]]["status"] == "merged", read[change["pr"]])
            state = engine.get(change["issue"], {}).get("state", "done")
            run.check(f"card {change['issue']}: the engine says delivered",
                      state in ("done", "merged"), state)
            view = card_view(run, change["issue"])
            run.check(f"card {change['issue']}: the board says finished",
                      view.get("finished") or not view.get("open", True),
                      {k: view.get(k) for k in ("column", "state", "finished")})
        rules = platform.records(PROJECT, requirement_files(run))
        run.records["record rules"] = rules
        for rule, found in rules.items():
            run.check(f"board, record and engine: {rule}", not found["broken"], found["broken"])

        for name in synthetic.REPOSITORIES:
            done = platform.cli("doctor", name, "--json", check=False)
            report = stages.parsed(done.out)
            run.records[f"doctor {name} at the end"] = report
            run.check(f"doctor {name} is green", done.code == 0 and report.get("ok"),
                      [c for c in report.get("checks") or [] if c.get("result") != "ok"])

        def cleared():
            run.state["left"] = left_running(run)
            return not run.state["left"]

        try:
            run.wait_for("no box and no preview left running", cleared,
                         within=self.CLEARED_WITHIN, every=60)
        except StageFailed:
            run.check("no container is left unaccounted for", False, run.state.get("left"))
        for service in ("core", "worker"):
            zombies = platform.python(service, ZOMBIES, {})["zombies"]
            run.check(f"no zombie process in {service}", not zombies, zombies)
        self._certify(run, platform)

    def _certify(self, run: Run, platform: Platform) -> None:
        """The pack VALIDATES when `certify verify` reads it and its contents, schema and
        checksums hold. A threshold a scratch deployment does not meet is kept, not judged."""
        pack = "/tmp/journey-pack.tgz"
        written = platform.cli("certify", "deployment", "--partner", "journey", "--profile",
                               "light", "--practitioner", "Long Journey", "--yes", "--out", pack,
                               check=False)
        run.logs["certify-deployment"] = written.out + written.err
        run.require("certify deployment writes a pack", written.code == 0,
                    (written.out + written.err)[-1500:])
        verified = platform.cli("certify", "verify", pack, "--allow-unsigned", check=False)
        run.logs["certify-verify"] = verified.out + verified.err
        held = {name: re.findall(rf"^(\S) {name}\b", verified.out, re.M)
                for name in ("contents", "schema", "checksums")}
        run.check("the pack validates", verified.code in (0, 1)
                  and all(marks and set(marks) == {"✓"} for marks in held.values()),
                  (verified.out + verified.err)[-1500:])


def requirement_files(run: Run) -> dict[str, str]:
    """The context repository's requirements, as its forge holds them."""
    remote = run.state["product"].context.remote
    names = synthetic.git(remote, "ls-tree", "-r", "--name-only", "main", "requirements")
    return {n: synthetic.git(remote, "show", f"main:{n}") for n in names.splitlines()}


STAGES = (*stages.STAGES, Start(), Preview(), Adjust(), Accept(), Release(), EndState())
