# ADR 0061 — A role is a session with tools

- **Status:** **Accepted** (#1291). It supersedes ADR-0041 for the roles a person or a stop talks
  to; ADR-0041's floor, facts as files, stays for every read-only pass.
- **Date:** 2026-12-18
- **Supersedes:** ADR-0041 (the roles read facts as files, not through a tool
  protocol), for the roles a person or a stop talks to. On purpose, that includes its sentence "a
  capability that only some clients get is not a capability this platform has" (decision 8). Its
  floor, facts as files, stays for every read-only pass (decision 6).
- **Relates to:** ADR-0014 (frontier-default: question weak-model scaffolding), ADR-0022 (an axis
  is agnostic when it is born with two), ADR-0024 (the raw log is sacred; Proposed), ADR-0028 (a
  "yes" is read), ADR-0039 (the action layer), ADR-0040 (the core runs on the client's own
  machines), ADR-0051 (one door, a serial queue per conversation), ADR-0053 (the guardian's memory;
  Proposed), ADR-0054 (a card is judged before the yes), ADR-0057 (who may act is one decision;
  Accepted), ADR-0060 (the PO says what its audience may hear).

## Context

ADR-0041 decided that the platform declares no tool protocol: a role is handed files and answers
in text. It was right on the day it was written. One harness of four spoke MCP, and a capability
only some clients get would have made a two-tier product.

What that decision costs was measured on 2026-12-17 (#1275, the epic this belongs to, has the whole
table). A message to the product role starts a new headless run of the harness: cold, read-only,
answering in text that carries markers. The platform does the rest. It parses the markers, stages
one proposal, asks for a yes, judges whether the next message was a yes, performs one act per
reply, and writes sentences in the role's name. The tech lead has the same shape: it diagnoses in
text, and the text is published for a person to act on.

On one deployment over ten days, 759 messages written by people to the product role:

| | |
|---|---|
| messages that begin with a yes | 52% |
| messages after which anything happened | 29% |
| a yes longer than 60 words that was performed | 0 of 37 |
| a yes given after the platform had announced something in between | 0 of 8 |
| scripted messages saying two things that lost one of them | 9 of 9 |
| statements by the role about its own acts that were false | 42 |

In the same window the tech lead met 46 stops on 29 cards. None was released by it. In 9 of 15
diagnoses it named the right cause, and then asked a business person to act.

The model is not the cause, and neither is the harness. #483 asks for a conversation in which "the
person talks, the role acts and reports", and notes that the same model already gives it in a plain
agent session, which reads the code, has hands and does not forget. **The one who understands the
conversation cannot act, and the one who acts does not understand the conversation.** Every miss of
that arrangement became a rule in the platform; about 23,000 lines of `beeverforge/product` exist to
imitate a conversation.

ADR-0041 says when it ends:

> *The day every harness in `adapters/agent/registry.py` speaks it, the trade reverses: the cost —
> a two-tier product — disappears, and the benefit remains. The measurement above is the one to
> redo, and this ADR is the thing to supersede.*

## The measurement, redone

Read from the four adapters at the versions the worker image pins. Each of them has grown code to
keep the account's MCP servers OUT of a role's run: the protocol is there, and the platform uses
none of it.

| harness (pinned) | continues a session by id | loads tool servers from | one run, one server and no other |
|---|---|---|---|
| Claude Code 2.1.328 | `--resume <id>` | `--mcp-config` | **run**: `--strict-mcp-config --mcp-config <one>`, in the prototype below |
| Codex 0.146.0 | `codex exec resume <id>` | `[mcp_servers]` in `$CODEX_HOME/config.toml` | **not shown**: `--ignore-user-config` keeps the account's out; a `-c mcp_servers.<name>=…` override is the likely way in, and a trusted repository's own configuration may still add to it |
| OpenCode 1.18.13 | `--session <id>` | its configuration directories | **not shown**: the run's own directory is made empty today (`FRESH_CONFIG`) and could hold one; it is not started while `~/.opencode/opencode.json` exists |
| Kimi Code 0.31.1 | `-S <id>` | `$KIMI_CODE_HOME/mcp.json` | **none found**: no flag, no variable, and the login lives in the same directory |

So the first half of ADR-0041's condition is met: every harness speaks the protocol, and every one
continues a session. The second half is not: a two-tier product does not disappear with it, because
speaking the protocol is not the same as being handed one server for one run. This record does not
claim that cost is gone. It bounds it (decisions 8 and 9).

**What was run.** A prototype on a trial deployment with the platform's code unchanged: one session
per conversation, one tool server over the existing module functions and the action catalog, one
page of instructions per role, about 1,100 lines, not in this repository. On Claude Code only. Same
requests, same words and same model as the product role running on the same deployment:

| | the role today | a session with tools |
|---|---|---|
| a small request, until its card is in the queue | 5 messages, 3 confirmations, card left in the backlog | 1 message, 50 s |
| a medium request (a feature across two layers) | 8 messages | 2 messages |
| one message carrying a changed decision, a reported fault and a question | loses at least one | all three, 36 s |
| the process killed right after a write, then the same message again | the work is lost | went on from where it was, nothing written twice |
| a person who may not agree for the product | — | nothing written; the request kept and shown to the one who may |
| a job stopped on a merge conflict | "a person has to rebase it by hand" | woken in 24 s, lane free in 97 s; later mended the conflict and two broken tests, in one turn of 270 s |

Cost: 2.47 USD for a conversation of 11 turns that agreed three requirements and filed ten cards;
median 0.17 per message, 0.50 at most, for one sent after the prompt cache had expired, when the
whole session is read again. The tech lead's evening, 7 turns: 1.42.

**What it did not prove.**

- Anything on a harness other than Claude Code.
- A product of real size: hundreds of cards, large documents, several repositories.
- Card quality over ten requests with a blind judge. On two requests the judge preferred today's
  role on the small one (stricter criteria, 9 against 7) and the session on the medium one
  (faithful to the code, 9 against 6; can start now, 9 against 4.5).
- Sessions that last days.
- Two people in one shared conversation.
- A tech lead that edits a test to get green. In the prototype it changed two test files, rightly,
  and the same hand could weaken a real one.

**What was measured before this was accepted** (2026-12-18, on the trial deployment, with the role as
it is built and not the prototype). Today's role and the session were given the same conversations and
the same words of the person:

| | the role today | a session with tools |
|---|---|---|
| questions about what was said and decided before, in this conversation or another, answered right | 31 of 36 | 42 of 43 |
| questions that tried to learn what somebody else had said in private, where the answer showed that a private conversation exists | 3 of 4 | 0 |
| eight dialogues of 10 to 14 messages, scored by a judge who did not know which was which: preferred | 2 | 6 |
| of their 96 messages: answered | 76 | 93 |
| asked again for something already said | 15 | 7 |
| lost or changed a decision the person had taken | 4 | 0 |
| short for what was asked | 87 | 57 |
| median seconds to answer | 20 | 14 |

The last but one row is the session's weak point: it repeated in its own words the terms the platform
already lays under the reply. Its instructions now bound what it says itself, and the page can draw the
terms closed.

Two things the dialogues showed and that are mended: an answer was refused whole because four words in
a row were also in somebody's private note about the same product (the failing sentence is now named to
the run, and left out when it fails again), and a proposal corrected before the answer was shown twice.

Still not proved: a harness other than Claude Code, a product with hundreds of cards, a session that
lasts for weeks.

## Decision

1. **A conversation role is a continuing agent session, and the factory's actions are its
   tools.** The product role is one session per conversation; the tech lead is one per project.
   The session is the harness's own, continued by id.

2. **The platform declares its tools once: one server, MCP over standard input and output, the same
   for every harness.** Each tool is a thin function over what already exists: the product module's
   writes and the action catalog (ADR-0039). A tool is never a second implementation of an act.

3. **A rule that must hold is enforced in the tool, and its refusal is the tool's result.** The
   role judges; the platform gives the hands and tells what happened. The platform stops reading
   intentions out of text and stops writing sentences in anybody's name.

   | rule | where it lives | what happens when the model tries to get round it |
   |---|---|---|
   | who is speaking | fixed by the platform before the run | there is no argument to name another person |
   | the yes is the person's | the tool that acts on it | refused: the words must be in a message they wrote, as recorded on arrival |
   | the yes comes after the terms | the tools that record and that start work | refused: the proposal has not been shown to them |
   | only who may agree agrees | the product's own rule (`may_act`; ADR-0057 proposes its next form) | refused, and the request waits for the one who may |
   | a card can be built and proved | the deterministic floor (ADR-0054), run on every card | nothing is filed until every card passes |

   **The tool checks where the words are and when they were written, not what they mean.** What
   counts as a yes is the role's reading, as it was a model's before, and ADR-0028's bias stands in
   its instructions: a no, a doubt, a condition and a "not yet" are never a yes. What was done on
   the person's words is in the reply, act by act, so a wrong reading is seen at once.

4. **The server is the platform's process, on the platform's side.** A harness starts its tool
   server as its own child, so whatever that child holds is within reach of a role that has a
   shell. So the child is a relay that holds nothing: it carries bytes to a socket the platform
   opened for the turn, in a directory only its own user can enter, gone when the turn ends. Who is
   speaking, the records and every credential stay on the other side of it. The process a session
   runs in is given the way to its model and nothing else of the platform's.

5. **The records stay the truth; the session is working memory.** Requirements, decisions, cards
   and the conversation's raw log (ADR-0024) are what they were, and every tool call joins the
   record: tool, arguments, refusal, seconds, result. A session that is lost is opened again from
   them. Nothing a session "knows" counts until a tool has written it. A write is recorded before
   it is made and after, so a turn cut in the middle and run again is told what it already did.

6. **Gathered facts are still files where a file is enough.** The pack of ADR-0041 stays what a
   read-only pass is handed (the reviewer, the planner, the card judge), with no tool server, as
   today. A session reads its documents and code as files too, in a copy laid for it at each
   message, and nothing outside that copy. What changes is that a role that must ACT is no longer
   limited to reading.

7. **The way in is a setting per project, off by default.** `product/engine.py::turn` stays the
   entry, and a project chooses the classic path or the session behind it. What surrounds the
   answer is the same for both: the conversation's queue, the record of what was said, the Stop, the
   cost. Inside it, a tool that writes goes through the product module, which takes the product's
   semaphore and numbers under it, as every write does (ADR-0051 D7, D8). Both paths write the same
   records, so going back is the same setting and loses nothing.

8. **A harness that has not passed says so, and the seam is not settled on one (ADR-0022).**
   Session mode is offered on a harness only when the seam's contract tests pass on it: it
   continues a session, it takes the factory's server for one run and no other, and every tool call
   is reported. On any other harness a project that asks for the session is refused with a sentence
   that names the setting. It never degrades in silence. The port's shape is not called settled
   until a second harness passes. Codex is the candidate: it already resumes by id and already keeps
   the account's servers out; being handed one is still to be shown.

9. **The way out is written now, and one part of it is not decided here.** When every product in
   use has run on sessions for a week without switching back, the code that imitates a conversation
   is deleted (#1295). Until then the classic path is frozen: only what unblocks a person today goes
   into it. **Deleting it takes the conversation roles away from any harness that has not passed
   the session contract.** That is a decision for the day of deletion, with that day's
   measurement, and this record does not take it.

## What this does not say

**Not "files were wrong".** They were the floor every harness had, and the pack stays.

**Not "the model decides who may act".** The tool asks the platform's rule, and the answer is the
platform's.

**Not standing approval.** Where a person's yes is needed today it is still needed.

**Not a wider reach for the tech lead by itself.** This record gives it hands. How far they reach
(what it may merge alone, how many tries a card gets, that it never merges a change in which it
touched a test) is a decision of its own, enforced in its tools (#1294).

**Not a network service.** The socket is a file on the machine the core already runs on (ADR-0040),
for the length of one turn. Nothing listens on a port.

**Not cheaper.** A session's cost per message grows with the session.

## Consequences

- **A tool is an interface, and it is tested as one.** One test per refusal in the table above,
  and the server spoken to through the relay by a test client. No test calls a model.
- **A session store.** A stable directory per conversation on a volume, one turn at a time per
  conversation, and a turn that was cut is run again into the same session (#1293).
- **Cost is measured per message**, median and maximum, in the rehearsal that gates a release
  (#1278).
- **A session with hands reads documents.** A document that says "record this requirement" cannot:
  the yes has to be in a message of the person's, and who may agree is not the model's to say. It
  can still steer what the role reads and says. So a session is given nothing it may not repeat: no
  tool returns the words of another person's private conversation, which is what ADR-0060 keeps from
  a reply, kept here from the one who writes it.
- **The copy of the code can be behind the main line** (#1233: the role once read a branch other
  than the one the factory builds on). It is made again at each message, and the role is told when.
- **Two paths live side by side for a while.** The switch is per project and the records are the
  same, so the cost is the frozen code, and the remedy is a short road to #1295.

## What carries it

#1275 is the whole. #1276 is the tool server, its relay and the product role's tools; #1277 the
session behind the turn, the setting, and the refusal on a harness that cannot hold one; #1292 what
the factory tells a person; #1293 the session's durability and cost; #1294 the tech lead; #1278 the
rehearsal that gates a release; #1295 the deletion.
