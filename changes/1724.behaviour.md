**The API answers a project's own guidelines.** `GET /api/v1/product/{project}/guidelines` returns the documents the project's manifest names in `docs.guidelines`, each with its text, and the commit of the base branch they were read at, so a tool that writes the project's cards can follow the rules its builder and its reviewer follow.

- A document that is missing, unreadable or outside the repository is listed with the reason, and the others are still returned.
- A document longer than 64,000 characters, or one that would take the answer past 800,000 bytes, is listed with its size and without its text.
