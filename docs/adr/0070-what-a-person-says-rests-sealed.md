# ADR 0070 — What a person says rests sealed, under a key of its conversation

- **Status:** **Accepted.** Built in five deliveries; until the last one, each place below is sealed
  only once its delivery is merged.
- **Date:** 2026-12-24
- **Relates to:** #16; ADR-0061 (a role is a session with tools).

## Context

What a person writes to a role, and what the role answers, rested readable in eight places: the record
of the conversation, the engine's history, the search index, the record of searches, the harness's
session files, the files written while a turn is answered, the files people send, and the distillates
in the context repository. Whoever opened the disk, a backup, the engine's database or the engine's
page read a private conversation. Deleting a conversation removed it from some of those places and
left it in others.

## Decision

1. **A key per conversation, under a key of the installation.** A conversation gets its own key when
   its first line is written. That key rests wrapped by the installation's key, in a folder of its own.
   **Deleting a conversation deletes its key**: what was sealed with it can no longer be read, wherever
   a copy of it lies.
2. **The installation's key is looked for in this order.** A secret of a vault the operator names (the
   first one supported is Azure Key Vault, read at start with the machine's own identity). Else the
   secret store the installation already uses. Else the factory makes one at its first start, in a
   file of its own, and says at every start and in `doctor` that the key rests on the same disk as what
   it seals. An installation with no key configured is therefore sealed too, and starts.
3. **Sealing is the default, and it has one switch.** With the switch off, text is written as before.
   Reading understands both forms, always, so a line written before this decision and one written
   after it are read by the same code. The switch exists for one reason: a version older than this
   decision cannot read a sealed line, so an installation that has written sealed cannot go back to
   an older version. The upgrade note says so.
4. **Place by place.**

   | Where the text rested readable | What is done |
   |---|---|
   | The record of what was said | Each line's text is sealed with its conversation's key. Who said it, when, and in which conversation stay readable. |
   | A conversation's running summary | Sealed the same way. |
   | The engine | What a person said and what the role answered enter the engine already sealed with the conversation's key. Every other payload is sealed with a key derived from the installation's, so the engine's database and its page show nothing readable. What is already in the engine stays as it is until its time there ends. |
   | The search index | The lines of a conversation are no longer items of the index, and neither are their vectors. Looking inside a conversation opens its record and searches it then. Distillates and what the role remembers stay in the index. |
   | The record of searches | Keeps what was found, not the words that were searched for. |
   | The harness's session | Between two messages its files rest packed and sealed with the conversation's key. They are open only while the role answers, and then in memory. |
   | Files written while a turn is answered | In memory only, except the record of what the role's tools already did in that turn: it rests on disk, sealed line by line, so that a turn run again after a crash does not act twice. |
   | Files people send | Sealed with the conversation's key. The same file sent in two conversations is kept twice. |
   | Distillates in the context repository, and what the role remembers of people | Accepted as they are: paraphrase, with names withheld. Deleting a private conversation removes its distillate from the repository; the repository's history keeps it, and the person is told so. |
   | What is already written | One command seals it and removes the readable copies, with a count before and after. |

5. **What a conversation asked the factory to make is not the conversation.** A requirement, a card,
   a notice that carries the person's question: these are the work, read by whoever does it. They are
   outside this decision.

## What is not protected

Said to whoever installs, in the installation's own documents:

- Whoever holds the running machine **and** the installation's key reads everything. No design avoids
  that; only keeping the two with different people does.
- The text still goes to the model's provider when the role answers.
- Losing the installation's key loses every conversation. A copy of it is kept somewhere else.
- A backup that holds both the sealed text and the folder of keys still opens a deleted conversation,
  until that backup is gone. The keys rest in a folder of their own so that they can be backed up
  apart, with a short life.

## How it is proved

A room and a private conversation, each with a planted phrase. The phrase is searched for in the
installation's state, the engine's database, the harness's folders and the temporary folders: it is
found nowhere readable. The private conversation is deleted: nothing of it opens, from a copy of the
data either. A deterministic test in the suite, on the one-machine installation.

## Deliveries

Each is useful alone, and each is a pull request.

1. The keys; the record, the running summary and the files people send.
2. The engine.
3. The search index and the record of searches.
4. The harness's session and the files of a turn.
5. The command for what already exists, and the proof.

## Consequences

- The role's recall across conversations rests on distillates and on what it remembers, no longer on
  every line ever said. Search quality is measured before and after (#1302).
- Whoever diagnoses the factory no longer reads a conversation in the engine's page or in the database:
  they read ids, times and outcomes.
- One more thing to keep safe: the installation's key.
