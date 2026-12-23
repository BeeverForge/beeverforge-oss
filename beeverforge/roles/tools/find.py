"""The tool `find` of the product role (ADR-0067): what the role reads of it, what it does,
whether it is done at once or shown first (`door.KINDS`), and its code."""

from __future__ import annotations

from beeverforge.roles.product_memory_tools import (
    read_conversation,
    search_conversations,
    what_was_done,
)
from beeverforge.roles.product_tools import search
from beeverforge.roles.tool import NUMBER, TEXT, TEXTS, YES_OR_NO, Tool, arguments, said  # noqa: F401

PARTS = (
    Tool("search", "Search what the product holds (documents, requirements, cards) by meaning "
                   "and by exact terms, when there are too many to open. Read the hits before "
                   "you rely on them.",
         arguments({"text": TEXT, "limit": NUMBER}, ["text"]), search),
    Tool("search_conversations",
         "Look up what was SAID about something, in everything this conversation may read: all of "
         "this conversation from its first day (you were handed only its latest part), this "
         "person's own earlier conversations, the project's room and the shared ones, with what "
         "other people asked there. Use it BEFORE you say \"I do not remember\", \"you did not "
         "tell me\", or ask something the person may have answered before, and when they say "
         "\"as I told you\", \"like last time\" or name a thing from earlier. Each hit gives the "
         "date, who spoke, where, and a handle for `find`. Words and meaning both "
         "count; narrow by `since` / `until` (2026-11-30) and `by` (`person` or `you`). It writes "
         "nothing.",
         arguments({
             "text": said(TEXT, "what to look for, in the words the person would use"),
             "since": said(TEXT, "only what was said from this day or moment on, e.g. 2026-11-01"),
             "until": said(TEXT, "only what was said up to the end of this day, e.g. 2026-11-30"),
             "by": said(TEXT, "`person` for what people said, `you` for what you said; leave out "
                              "for both"),
             "limit": NUMBER}, []), search_conversations),
    Tool("what_was_done",
         "What was DONE in a time, counted, from the receipts under the replies: \"everything I "
         "asked you today\", \"what changed this week\". With `since` and `until` as in "
         "`search_conversations`. For what people ASKED, `search_conversations` with no `text` "
         "and a `since` lists every line. Count from these lists, never from what you "
         "remember. It writes nothing.",
         arguments({"since": said(TEXT, "from this day or moment on, e.g. 2026-12-20"),
                    "until": said(TEXT, "up to the end of this day")}, []), what_was_done),
    Tool("read_conversation",
         "Read a stretch of one conversation whole, as it was said, not an excerpt: the lines "
         "around a hit (`around` = its `at`), just before a moment (`before`), just after one "
         "(`after`), or the newest when none is given. Whole lines, paged: the answer says how to "
         "ask for the lines before and after. A handle that is not one you may read is answered "
         "as one that does not exist. It writes nothing.",
         arguments({
             "handle": said(TEXT, "the handle a hit gave, exactly"),
             "around": said(TEXT, "the `at` of a hit: the lines on both sides of it"),
             "before": said(TEXT, "a moment: the lines just before it"),
             "after": said(TEXT, "a moment: the lines just after it"),
             "lines": NUMBER}, ["handle"]), read_conversation),
)

#: What the role reads of it: its name, what it is for, and for each `do` the tool it calls
#: and what it says. The first word of each is how a product owner thinks of it.
GROUP = ('find', 'Look up what the product holds and what people said.', {
    'documents': ('search', 'documents, requirements and cards by meaning and exact words'),
    'said': ('search_conversations', 'what people said, by meaning and exact words; with no '
                                     'words, every line of a time or of a speaker'),
    'done': ('what_was_done', 'what was done in a time, counted, from the receipts'),
    'conversation': ('read_conversation', 'a conversation or a passage of it, whole'),
})
