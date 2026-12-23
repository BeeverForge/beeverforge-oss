"""A ROLE AS A SESSION WITH TOOLS (ADR-0061): the product role, and later the tech lead, as one
continuing agent session whose hands are the factory's own actions.

THE ROLE JUDGES; THE PLATFORM GIVES THE HANDS AND SAYS WHAT HAPPENED. On the classic path a message
starts a cold, read-only run whose text carries markers, and the platform parses them, stages one
proposal, asks for a yes, judges whether the next message was one, and writes sentences in the
role's name. Here the session calls a tool, the tool does it or refuses saying why, and the session
tells the person. A rule that must hold lives in the tool, where no wording gets round it.

    tool.py       what a tool is: what it does, what it takes, and what it answers
    protocol.py   the tool protocol (MCP), one line in and one line out, with no transport
    relay.py      the program the harness starts: it carries bytes to the platform and holds nothing
    hands.py      the platform's end: the tools of one turn, served on the turn's own thread
    desk.py       who is speaking, where, and what they really said; what was shown; what was done
    places.py     where a conversation's session and its records live

OFF UNLESS A PROJECT ASKS FOR IT. Nothing here runs for a project that did not choose a session.
"""
