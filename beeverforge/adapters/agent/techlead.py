"""The tech-lead and the sizer, for ANY harness.

These four roles — pre-flight sizing, a parked decision's briefing, an impediment diagnosis, and a
Slack answer — were hand-written inside the Claude adapter. They differ from one another only in
their prompt, and from harness to harness in nothing at all: each is "run this read-only prompt
against a checkout and give me the text".

So they live here once, over `agent.ask()` (see roles.py). A new harness gets the sizer and the
whole of ADR-0015 by implementing that one primitive — which is what makes a Claude-free
deployment possible instead of a deployment that quietly loses its tech-lead.

The prompt bodies still come from `org_defaults/roles/*.md`, unchanged: the platform's opinion
about HOW a tech lead should behave is not an adapter's business.
"""

from __future__ import annotations

from beeverforge.adapters.agent.base import (
    _DECLARED,
    AgentContext,
    InlinedDocument,
    _brief_nonce,
    _notice,
    _unread,
    as_it_can_deliver,
    delivery_section,
    effort_budget_section,
    fit_documents,
    is_project_guideline,
    numbered_criterion,
    other_repositories_section,
    product_section,
    published_section,
    said_since_section,
    say_what_was_left_out,
    unread_waits_section,
    waits_section,
)
from beeverforge.adapters.agent.roles import role_prompt
from beeverforge.adapters.sandbox.base import SandboxAdapter, Workspace
from beeverforge.contracts import AgentRunResult
from beeverforge.util.room import elastic, joined

_SIZER_FALLBACK = (
    "Judge whether this ticket is one small, testable change; output a fenced json verdict "
    "(fit|split|unclear)."
)
_COORDINATOR_FALLBACK = (
    "You are a tech lead. Briefly advise (json: summary/recommend/rationale) on this parked "
    "decision:"
)
_TECHLEAD_FALLBACK = (
    "You are the project's tech lead. A job PARKED on an impediment and needs a human. "
    "Investigate against the repo, verify every claim (including any prior human comment — say so "
    "if it's wrong), and output your diagnosis as a fenced json block with keys: headline, "
    "what_happened, why, correction (optional), recommendation, alternatives (optional)."
)
_CHAT_PROMPT = (
    "You are the project's tech lead, answering a teammate's question in a chat. Be concise, "
    "concrete, plain-language — no preamble, no fenced JSON, no markdown headers (this renders as "
    "a chat message). The repository is checked out at the workspace root: use your read tools to "
    "VERIFY before you answer. If you don't know or can't tell from what's available, say so "
    "plainly rather than guessing."
)


class HarnessTechLead:
    """The judging roles, delegated to whichever harness a project configured.

    Wraps a coding adapter rather than subclassing it: the tech-lead axis is deliberately
    SEPARATE from the executor axis (a project can write with one harness and judge with another),
    so this composes an adapter it does not own."""

    #: it is handed a prompt whole, and asks what the harness it wraps delivers (`_ask`)
    hands_over = True

    def __init__(self, agent) -> None:
        self.agent = agent
        self.name = getattr(agent, "name", type(agent).__name__)

    def _ask(self, sandbox, workspace, prompt: str, phase: str) -> AgentRunResult:
        return self.agent.ask(sandbox=sandbox, workspace=workspace,
                              prompt=as_it_can_deliver(self.agent, prompt), phase=phase)

    def size(
        self, *, sandbox: SandboxAdapter, workspace: Workspace, context: AgentContext
    ) -> AgentRunResult:
        """The SIZER (ADR-0013 D2): INVEST judgment on the ticket text plus a blast-radius
        estimate over the checkout. Its verdict gates the whole pipeline, which is why the
        tech-lead axis exists separately from the executor's."""
        role = role_prompt("sizer", size_rule=bool(context.size_rule)) or _SIZER_FALLBACK
        prompt = elastic(lambda most: f"{role}\n\n{_ticket_text(context, most=most)}")
        return self._ask(sandbox, workspace, prompt, "size")

    def advise(
        self, *, sandbox: SandboxAdapter, workspace: Workspace, situation: str
    ) -> AgentRunResult:
        """The COORDINATOR on a parked decision: a humanized briefing + a recommended option."""
        role = role_prompt("coordinator") or _COORDINATOR_FALLBACK
        return self._ask(sandbox, workspace, f"{role}\n\n## Situation\n{situation}", "advise")

    def diagnose(
        self, *, sandbox: SandboxAdapter, workspace: Workspace, situation: str
    ) -> AgentRunResult:
        """The TECH LEAD on an impediment (ADR-0015): investigate against the REAL checkout,
        verify every claim — including a prior human comment — and hand off a diagnosis."""
        role = role_prompt("techlead") or _TECHLEAD_FALLBACK
        return self._ask(sandbox, workspace, f"{role}\n\n## Situation\n{situation}", "diagnose")

    def chat(
        self, *, sandbox: SandboxAdapter, workspace: Workspace, question: str, context: str = ""
    ) -> AgentRunResult:
        """A teammate's free-text question in Slack (ADR-0015 v2) — prose back, no forced JSON."""
        prompt = joined(lambda question, context: (
            f"{_CHAT_PROMPT}\n\n## Question\n{question}"
            + (f"\n\n## Current factory state\n{context}" if context else "")
        ), question, context)
        return self._ask(sandbox, workspace, prompt, "chat")


def _ticket_text(context: AgentContext, *, most: int | None = None) -> str:
    """The ticket as the sizer needs to see it: the REQUEST, and the project's own guidelines it is
    judged and split under (#1008) — how large a card may be, what every story must state. It
    deliberately does not receive plans, knowledge maps, or the rest of the declared documents,
    which are about how the work is built.

    UNDER THE BRIEF'S OWN RULES (ADR-0056): `fit_documents` fills the operator's prompt budget in
    the brief's order, measured on this text whole; what does not fit, or is cut, is named by path
    in the brief's own notice, and the job's log says how many were left out. A project that
    declares no guideline gets the text it always got. `most` is the brief's (`fit_documents`)."""
    own = context.model_copy(update={
        "documents": [d for d in context.documents if is_project_guideline(d.source)]})
    fit = fit_documents(own, render=_rendered, most=most)
    if most is None:
        say_what_was_left_out(fit)
    return _rendered(own, fit.kept, fit.left_out, room=fit.room, spare=fit.spare)


def _rendered(context: AgentContext, kept: list[InlinedDocument],
              left_out: list[InlinedDocument], *, room: int | None = None,
              spare: int = 0) -> str:
    """The sizer's text with `kept` inlined and `left_out` named — the one the fit measures. `room`
    and `spare` are what the budget leaves for what people said (`said_since_section`)."""
    t = context.ticket
    parts = []
    if context.size_rule:
        # The project's own size rule (#1146) is the one declared text the sizer does receive, and
        # it comes first: it outranks the sizing wording of the role prompt above it.
        parts += ["## Size rule (binding — read this before any other sizing text)",
                  context.size_rule, ""]
    parts += [f"# Ticket {t.id}: {t.title}", "", "## Objective", t.objective]
    if t.acceptance_criteria and context.number_the_criteria:
        # NUMBERED AS THE PLATFORM COUNTS THEM (ready-before-the-lane): the rehearsal's plan says
        # "criterion N", and the platform verifies criterion N — a list of bullets was counted
        # differently by each when a criterion carried bullets of its own
        parts += ["", "## Acceptance criteria (numbered as the platform counts them)"] + [
            numbered_criterion(n, c.text) for n, c in enumerate(t.acceptance_criteria, start=1)]
    elif t.acceptance_criteria:
        parts += ["", "## Acceptance criteria"] + [c.bullet() for c in t.acceptance_criteria]
    if t.how_to_build:
        parts += ["", "## How to build it (the builder follows it; it is no criterion)"] + [
            f"- {x}" for x in t.how_to_build]
    if t.in_scope:
        parts += ["", "## In scope"] + [f"- {x}" for x in t.in_scope]
    if t.out_of_scope:
        parts += ["", "## Out of scope"] + [f"- {x}" for x in t.out_of_scope]
    if t.context:
        parts += ["", "## Context", t.context]
    # WHAT IT WAITS FOR, WHEN NOBODY DECIDED (#1025): asked in this call, never a second one
    parts += waits_section(context.waits_to_judge, context.waits_not_looked_up)
    # …AND WHICH CARDS IT MEANS, WHERE ITS WRITER LEFT WORDS THAT NAME NONE — in this call too
    parts += unread_waits_section(context, _brief_nonce(context, ""))
    # …AND WHAT THE BUILDER WILL BE LENT OF THE PRODUCT (ready-before-the-lane): the rehearsal plans
    # from exactly the builder's reach, so it is told where the documents are and the requirement
    # the card executes, as the builder's own brief tells it
    parts += product_section(context.product, _brief_nonce(context, ""))
    # …AND WHAT PEOPLE SAID ON THE CARD SINCE ITS LAST RUN ENDED — the instruction the builder's
    # brief carries: the rehearsal reads what the builder will, or it calls it missing
    parts += said_since_section(context.said_since, _brief_nonce(context, ""), room=room,
                                spare=spare)
    # …AND WHICH VERSION IT IS TO USE of what another repository published for it
    parts += published_section(context.published, _brief_nonce(context, ""))
    parts += other_repositories_section(context.other_repositories, _brief_nonce(context, ""))
    # …AND WHERE A CARD THAT DELIVERS DOCUMENTS WRITES THEM, as the builder's brief says it
    parts += delivery_section(context.delivery)
    # …AND THE PROJECT'S EFFORT BUDGET, the base the size buckets are shares of (#509)
    parts += effort_budget_section(context)
    # …AND THE PROJECT'S OWN GUIDELINES, as the brief carries them: the same words, the same notice
    declared = ["", "### Project guidelines", *(d.text for d in kept)] if kept else []
    declared += _notice(kept, left_out, context.prompt_budget)
    declared += _unread(context.guidelines_unread)
    if declared:
        parts += ["", f"## Declared by this project — {_DECLARED}", *declared]
    return "\n".join(parts)
