# ADR 0068 — Nothing is put around the dialogue

- **Status:** **Accepted.** What still stands around it is being taken out.
- **Date:** 2026-12-20
- **Relates to:** ADR-0061 (a role is a session with tools), ADR-0066 (the talk is free, the act is
  deterministic), ADR-0067 (every act is a tool call).

## Decision

1. The product owner and the tech lead are the harness talking. They have three things of ours:
   **instructions, actions and memory**. Nothing else.
2. Understanding the person, choosing the words, the language, the tone and the length is the model's. No
   code of ours adds to an answer, corrects it, cuts it or watches it.
3. How a role talks is influenced in one way only: the instructions of its agent. If it answers badly, that
   is the harness's, and nothing is built around it. We are not builders of a harness.
4. There are no buttons and no summaries of the platform in the conversation: the person answers in natural
   language, and the role calls the tool.
5. The number of lines of code around the roles can only go down.
