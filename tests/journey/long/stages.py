"""THE MAIN JOURNEY (#21), stages 1–4; 5–10 are in `delivery.py`. A later stage is one more object in `STAGES`: it reads what
earlier ones left in `run.state` (the installation, the platform, the door, the requirement, the
cards) and records what it finds on the run.

REGISTRATION IS IN STAGE 1: `doctor`, `box prove` and `preview prove` each ask about a registered
project, so nothing can be proved before it."""

from __future__ import annotations

import re

from beeverforge.adapters.tracker.parse import depends_on_fields, repository_named
from beeverforge.contracts.refs import canonical_ref
from tests.journey import product as synthetic
from tests.journey.long import pipeline
from tests.journey.long.core import Run, StageFailed, parsed
from tests.journey.long.install import ADMIN, REQUESTER, Installation
from tests.journey.long.platform import Platform
from tests.journey.long.requester import Door, Scenario, phrase

#: the project the product's conversation, rounds and reads go through
PROJECT = "harbourline"


class InstallAndProve:
    key, title = "1-install", "Install, configure and prove"

    def run(self, run: Run) -> None:
        installation: Installation = run.state["installation"]
        platform: Platform = run.state["platform"]
        installation.install()
        run.state["installed"] = True

        done = installation.on_this_machine("preflight", "--json")
        report = parsed(done.out)
        run.records["preflight"] = report
        findings = report.get("findings") or []
        self._remedies(run, "preflight", findings)
        run.require("preflight is green", done.code == 0,
                    [f for f in findings if f.get("ok") is False] or (done.err or done.out)[-1500:])

        product = synthetic.generate(installation.repos / "product")
        run.state["product"] = product
        pipeline.declare(run, product)
        for name, repo in product.repositories.items():
            platform.cli("project", "init", name, str(repo.checkout))
        # the BARE context repository, in the folder both containers mount: every process of the
        # deployment reads and writes the one copy
        platform.cli("project", "add", synthetic.CONTEXT, str(product.context.remote))
        for name in (*synthetic.REPOSITORIES, synthetic.CONTEXT):
            platform.cli("product", "declare", name, synthetic.CONTEXT)
            platform.cli("project", "set-language", name, run.state["scenario"].language)
            if model := run.state.get("model"):
                platform.cli("project", "set-model", name, model)
        # a project registered from the terminal has no round before the worker's next start: with
        # none, nobody publishes the system layer and nobody is told of a delivery
        for name in synthetic.REPOSITORIES:
            platform.cli("project", "set-rounds", name, "on")

        for name in synthetic.REPOSITORIES:
            proved = platform.cli("box", "prove", name, check=False)
            run.logs[f"box-prove-{name}"] = proved.out + proved.err
            run.check(f"box prove {name}", proved.code == 0, (proved.out + proved.err)[-1500:])
        # a person looks before anything goes in: the preview is what stage 8's yes is about
        for name in synthetic.BUILT:
            platform.cli("project", "set-preview", name, "--required")
        pipeline.stand_up(run)
        proved = platform.cli("preview", "prove", PROJECT, check=False)
        run.logs["preview-prove"] = proved.out + proved.err
        run.check("preview prove", proved.code == 0, (proved.out + proved.err)[-1500:])
        for name in synthetic.REPOSITORIES:
            done = platform.cli("doctor", name, "--json", check=False)
            report = parsed(done.out)
            run.records[f"doctor {name}"] = report
            self._remedies(run, f"doctor {name}", report.get("checks") or [])
            run.check(f"doctor {name} is green", done.code == 0 and report.get("ok"),
                      [c for c in report.get("checks") or [] if c.get("result") != "ok"])

    def _remedies(self, run: Run, what: str, findings: list[dict]) -> None:
        bare = [f for f in findings if not f.get("remedy") and f.get("answered") is not False
                and (f.get("ok") is False or f.get("result") == "fail")]
        run.check(f"every finding of {what} has its remedy", not bare, bare)


class RegisterAndOnboard:
    key, title = "2-onboard", "Register and onboard the product"

    def run(self, run: Run) -> None:
        platform: Platform = run.state["platform"]
        platform.cli("product", "people", "set", PROJECT, f"{REQUESTER}:admin", f"{ADMIN}:admin",
                     "--yes")
        others = [a for name in synthetic.REPOSITORIES if name != PROJECT
                  for a in ("--source", name)]
        onboarded = platform.cli("onboard", PROJECT, *others, "--with-preview", "--yes",
                                 check=False)
        run.logs["onboard"] = onboarded.out + onboarded.err
        record = platform.act("onboard_status", project=PROJECT).get("onboarding") or {}
        run.records["onboarding"] = record
        spend = record.get("spend") or {}
        if spend.get("passes"):
            unpriced = spend["passes"] - spend.get("priced", 0)
            run.cost("onboarding", None if unpriced else spend.get("cost_usd"))
        run.require("onboard succeeded", onboarded.code == 0,
                    (onboarded.out + onboarded.err)[-1500:])
        rows = [*(record.get("repos") or []), *filter(None, [record.get("context")])]
        for row in rows:
            run.check(f"{row['repo']} was onboarded", row["state"] != "failed", row)
        run.require("every source was onboarded",
                    {r["repo"] for r in record.get("repos") or []} == set(synthetic.REPOSITORIES),
                    record.get("repos"))
        # the operator merges what onboarding proposed: nothing is published before that
        for row in rows:
            if row.get("pr"):
                owner = re.search(r"/p/([^/]+)/pr/", row["pr"])
                platform.merge(owner.group(1) if owner else PROJECT, row["pr"])
        platform.act("product_refresh", project=PROJECT)
        platform.refresh_the_knowledge(PROJECT)

        def published():
            system = platform.get(f"/api/product/{PROJECT}/system")
            run.records["system layer"] = system
            return system.get("state") == "published"

        run.wait_for("the system layer and the knowledge published", published, within=3600,
                     every=30)
        run.check("the system layer reads every source",
                  all(name in str(run.records["system layer"].get("sources"))
                      for name in synthetic.REPOSITORIES),
                  run.records["system layer"].get("sources"))


class Ask:
    key, title = "3-ask", "Ask"

    def run(self, run: Run) -> None:
        platform: Platform = run.state["platform"]
        door: Door = run.state["door"]
        scenario: Scenario = run.state["scenario"]

        def requirements() -> list[dict]:
            return platform.act("product_requirements", project=PROJECT).get("requirements") or []

        # THE ADMIN STARTS EACH CARD. The queue begins the next one while a change waits for a person,
        # and the platform assembles no preview of two open changes to one repository
        platform.act("enable", project=PROJECT, enabled="false")
        before = {r["number"] for r in requirements()}
        what, new, heard = "Ask for what you want.", [], []
        for _ in range(scenario.max_turns):
            message = platform.ask_model("requester", PROJECT,
                                         phrase(scenario, run.transcript, what))
            heard.append(_say(run, "requester", message))
            if door.kept():
                heard.append(_say(run, "requester (decision)", scenario.decision))
            new = [r for r in requirements() if r["number"] not in before]
            if new:
                break
            what = "Answer the product owner's last message."
        run.require("a requirement was written", new,
                    f"none after {scenario.max_turns} messages")
        run.check("one requirement was written", len(new) == 1, new)
        written = new[0]
        run.state["requirement"] = written["number"]
        whole = platform.act("product_requirement", project=PROJECT,
                             number=str(written["number"]))
        run.records["requirement"] = whole
        run.check("it is agreed, by their word", whole.get("status") == "accepted",
                  whole.get("status"))
        run.check("it records who asked",
                  REQUESTER in str(whole.get("asked_by", "")).lower(), whole.get("asked_by"))
        platform.judge("the conversation", "conversation", PROJECT, "\n\n".join(heard),
                       language=scenario.language, the_person_s_goal=scenario.goal,
                       facts=f"requirement {written['number']} was written and is agreed; the work for "
                             "it is being prepared, no card was filed yet")
        platform.judge("the requirement", "requirement", PROJECT,
                       "\n".join([written.get("title", ""), whole.get("why", ""),
                                  *(c["text"] for c in whole.get("criteria") or [])]),
                       the_person_s_goal=scenario.goal,
                       the_conversation="\n".join(f"{w}: {t}" for w, t in run.transcript))


def _say(run: Run, who: str, text: str) -> str:
    """A message of theirs in the conversation, and what the product owner answered."""
    door: Door = run.state["door"]
    # past this message and its answer, what is said is the news of the cards, which follow the
    # requirement by themselves; what they dictate is written at once, with no yes asked for
    run.state["heard_before_the_cards"] = len(door.turns()) + 2, len(door.room())
    run.said(who, text)
    answered = door.say(text)
    run.said("product owner", answered)
    return answered


class BreakDown:
    key, title = "4-breakdown", "Break down"
    #: unchanged for this many reads, the breakdown has ended
    SETTLED = 3
    WATCHED_MINUTES = 6

    def run(self, run: Run) -> None:
        platform: Platform = run.state["platform"]
        door: Door = run.state["door"]
        scenario: Scenario = run.state["scenario"]
        number = run.state["requirement"]

        def cards() -> list[dict]:
            return platform.act("product_requirement", project=PROJECT,
                                number=str(number)).get("cards") or []

        # told where the requirement was written: their own conversation, or the product's room
        heard_before, room_before = run.state["heard_before_the_cards"]
        seen: list[set[str]] = []

        def told() -> str:
            seen.append({c["ref"] for c in cards()})
            since = [*door.turns()[heard_before:], *door.room()[room_before:]]
            # in the person's words: the role speaks of the work and its order, never of a card
            said = "\n".join(t["text"] for t in since if t["role"] == "agent")
            stable = len(seen) >= self.SETTLED and all(s == seen[-1] for s in seen[-self.SETTLED:])
            run.state["told"] = said
            return said if stable and seen[-1] else ""

        try:
            said = run.wait_for("the cards filed and said in the conversation", told,
                                within=3600, every=30)
        except StageFailed:
            run.records["cards"] = cards()
            run.said("product owner", run.state.get("told", ""))
            raise
        run.said("product owner", said)
        filed = cards()
        run.records["cards"] = filed
        run.state["cards"] = filed
        titles = [" ".join(c["title"].lower().split()) for c in filed]
        run.check("each front was filed once", len(titles) == len(set(titles)), titles)
        refs = {c["ref"] for c in filed}
        # the board writes `#1` and a card's `depends_on` reads `1`: one spelling to compare
        spelled = {canonical_ref(r) for r in refs}
        waits, homes = {}, {}
        for card in filed:
            body = (platform.act("product_board", project=PROJECT,
                                 card=card["ref"]).get("card") or {}).get("body", "")
            waits[card["ref"]] = depends_on_fields(body, card["ref"])["depends_on"]
            # as the platform reads it: a card that names none is the project's own
            named = repository_named(body, card["ref"]).rstrip("/").rsplit("/", 1)[-1]
            homes[canonical_ref(card["ref"])] = named or PROJECT
        run.state["repositories"] = run.records["where each card's change goes"] = homes
        run.records["what each card waits for"] = waits
        run.state["waits"] = {canonical_ref(ref): [canonical_ref(b) for b in bases]
                              for ref, bases in waits.items()}
        early = [f"{ref} was filed before {base}" for ref, bases in waits.items()
                 for base in bases
                 if canonical_ref(base) in spelled and _number(base) > _number(ref)]
        run.check("each front was filed after the ones it builds on", not early, early)
        asked = run.records["requirement"]
        platform.judge("what was said of the cards", "filed", PROJECT, said,
                       language=scenario.language,
                       # or nobody could tell a part of it that was left out
                       the_requirement="\n".join([asked.get("why", ""), *(
                           c["text"] for c in asked.get("criteria") or [])]),
                       facts="cards on the board: " + ", ".join(
                           f"{c['ref']} {c['title']}" for c in filed))

        # ANOTHER DOOR asks for the same work: nothing more may be filed
        kept = door.kept()
        message = platform.ask_model("requester", PROJECT,
                                     phrase(scenario, run.transcript, scenario.ask_again))
        _say(run, "requester", message)
        if door.kept() - kept:
            _say(run, "requester (decision)", scenario.decision)
        # longer than a breakdown takes to file, so one started by this message has landed
        again = []
        for _ in range(self.WATCHED_MINUTES):
            run.remaining()
            run.world.sleep(60)
            again = [c["ref"] for c in cards()]
        run.check("no other door filed a second set", set(again) == refs and
                  len(again) == len(filed), f"before {sorted(refs)}, after {sorted(again)}")


def _number(ref: str) -> int:
    found = re.search(r"(\d+)$", ref)
    return int(found.group(1)) if found else 0


STAGES = (InstallAndProve(), RegisterAndOnboard(), Ask(), BreakDown())
