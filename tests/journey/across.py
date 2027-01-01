"""WHAT NO LEG MAY SHOW, read at the end of each one whatever its story: nothing a person was told
holds a traceback or the name of a Python exception, and the worker and the engine wrote no error
that is not expected here, with the reason."""

from __future__ import annotations

import builtins
import re

_BUILT_IN = sorted(name for name, value in vars(builtins).items()
                   if isinstance(value, type) and issubclass(value, BaseException)
                   and value is not Warning)    # a word people use
#: a traceback, a built-in exception by its name, or a class named as one
EXCEPTION = re.compile(r"Traceback \(most recent call last\)"
                       rf"|\b(?:{'|'.join(_BUILT_IN)})\b"
                       r"|\b[A-Z][a-z]\w*(?:Error|Exception)\b")

#: the lines a process writes to say something failed: the platform's and the libraries' log at
#: ERROR or CRITICAL, the engine's, and what Python writes by itself about what nobody caught
ERROR = re.compile(r"^\S+Z\s+(?:ERROR|CRITICAL)\s"
                   r"|\blevel=(?:ERROR|FATAL|error|fatal)\b"
                   r'|"level":"(?:error|fatal)"'
                   r"|^Error: "
                   r"|^Exception (?:in thread|ignored)")
_COLOUR = re.compile(r"\x1b\[[0-9;]*m")

#: (pattern, why it is expected). Short, and each entry says its reason: a line that looks like a
#: defect of the platform is not entered here, it is mended.
EXPECTED: tuple[tuple[str, str], ...] = (
    (r'msg="unable to add metrics baggage to gRPC trailer"',
     "Temporal's own dev server says it of its own metrics, on some runs; nothing of the "
     "platform's is in that call and no work is affected"),
    (r'msg="ContextMetadataInterceptor: Failed to set trailer" '
     r'error="rpc error: code = Internal desc = transport: SendHeader called multiple times" '
     r'fullMethod=/temporal\.server\.api\.historyservice\.v1\.HistoryService/QueryWorkflow(?!\S)',
     "Temporal's own server says it when the one asking a query gives up just as the answer is "
     "ready: the call is already over, nobody reads that trailer and no work is affected"),
)

#: AN OPEN DEFECT OF THE PLATFORM, NOT AN EXPECTED SENTENCE: the passage is set aside so that the
#: rest of what a person was told is still read. Mend it, and take the entry out.
KNOWN_DEFECTS: tuple[tuple[str, str], ...] = ()

#: the output of the project's own checks, which a card's comment quotes as evidence: an indented
#: block that holds the command line it came from. What it names is the project's, not the factory's.
_QUOTED = re.compile(r"(?:^ {4}.*\n)*^ {4}\$ .*(?:\n(?: {4}.*)?$)*", re.M)


def told_an_exception(said: list[str]) -> list[str]:
    """Of the texts people were told, the passage of each one that names an exception."""
    found = []
    for text in said:
        text = _QUOTED.sub("", text)
        for pattern, _why in KNOWN_DEFECTS:
            text = re.sub(pattern, "", text)
        if hit := EXCEPTION.search(text):
            found.append(text[max(0, hit.start() - 120):hit.end() + 120])
    return found


def unexpected_errors(said: dict[str, str]) -> list[str]:
    """The error lines of what each process wrote, by its name, that no entry of `EXPECTED`
    covers."""
    found = []
    for who, text in said.items():
        for line in text.splitlines():
            line = _COLOUR.sub("", line)
            if ERROR.search(line) and not any(re.search(p, line) for p, _why in EXPECTED):
                found.append(f"{who}: {line[:400]}")
    return found
