"""The withholdings every text about the product leaves through, and who the product's members are.

THREE WITHHOLDINGS, in `finish`'s order. NAMES: nobody is named but the person the turn answers, as
"you". SPEND: cost does not help build the product (#266, decision 7). CREDENTIALS: by their shape,
and every value this process holds — a text read by a model and written to a workspace must not
hand a token to whatever reads that directory.
"""

from __future__ import annotations

import logging
import os
import re

from beeverforge.product.conversation import PRIVATE_PREFIXES

log = logging.getLogger("beeverforge.product")


# ── spend and credentials in words ──────────────────────────────────────────────────────────────

#: The sentences the factory itself writes about spend, withheld from any text the model renders.
#: Each is the exact shape its writer produces — `orchestrator/machine.py`'s pull-request line and
#: cost-ceiling park, `techlead/watch.py`'s harness reading — and a test builds each from its own
#: code, so a reworded writer turns the guard red instead of leaking.
_SPEND_WORDS: tuple[tuple[re.Pattern, str], ...] = (
    (re.compile(r"^[ \t]*Cost:[ \t]*\$[\d.,]+[ \t]*$\n?", re.M), ""),
    (re.compile(r"cost ceiling reached \([^)\n]*\)[^\n]*"),
     "held for review: the run reached a limit the operator set — split the ticket, or ask the "
     "operator"),
    (re.compile(r"[,;]?\s*the pass had billed \$[\d.,]+ by then"), ""),
)


def scrub_spend(text: str) -> str:
    for pattern, said in _SPEND_WORDS:
        text = pattern.sub(said, text)
    return text


#: A credential by its shape — the forges', the chat vendors', the clouds' and the model vendors'
#: own prefixes — and a URL carrying userinfo, which is how a clone URL holds a token. Read by a
#: facts file, a briefing, a refused source, and the pull request body's quote of the agent (#885).
#: A TOKEN GLUED TO THE WORD BEFORE IT (`tokenghp_…`, `GH_ghp_…`) is read by each prefix no word
#: ends in (#444). `highs_…` and `weighs_…` hold `gh[pousr]_`, so glued it needs the 36 characters
#: GitHub writes: `highs_20261219T101500Z` stays. THE COST, ACCEPTED: `sk-` and `AKIA` are read
#: only where a word starts, because `task-…` and `risk-…` hold one; glued, they are quoted. And a
#: word that ends in `gh` and a letter of `pousr` and holds 36 letters and digits right after its
#: `_` (`weighs_` and a 36-character id) is withheld, though it is no token.
_CREDENTIAL_SHAPES = re.compile(
    r"\b(?:gh[pousr]_[A-Za-z0-9]{16,}|AKIA[0-9A-Z]{16}|sk-[A-Za-z0-9_-]{16,})"
    r"|gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{20,}|glpat-[A-Za-z0-9_-]{16,}"
    r"|xox[abprs]-[A-Za-z0-9-]{10,}")
#: A PRIVATE KEY, WHOLE OR CUT. Its lines are base64 with no name and no prefix, so none of the
#: shapes below knows them: the block from its BEGIN line to its END line (or to the end of the text
#: when the END was cut away); the base64 lines before an END line whose BEGIN was cut away; and any
#: run of three or more consecutive lines of 60 to 76 base64 characters, which is how a key whose
#: BEGIN and END are both gone still looks. A hash, a commit id, a diff and a stack trace are
#: shorter, or one line, or not made of base64 alone. `_PEM_TAIL` takes every run of base64 lines
#: WHOLE, whether an END line follows it or not (`_key_tail_withheld` keeps the ones where none
#: does), so no line is read twice. Searched for from every character, 16 KB of words beside one
#: `PRIVATE KEY-----` took 2.6 s, and four times the text sixteen times as long (#446).
_PEM_BLOCK = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*"
                        r"PRIVATE KEY-----|\Z)", re.S)
#: THE SAME KEY WHERE THE TEXT AROUND IT MUST STAY (`on_the_way_in`): the BEGIN line, the lines of
#: base64 under it (with a diff's sign, a quote or a comment's mark around each, and also when the
#: line ends are written `\n` in one string) and the END line when it is there. It ends where a
#: line is anything else, so words between two such lines are never part of it. Possessive
#: throughout: no character is read twice.
_KEY_AS_LINES = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----"
    r"(?P<lines>(?:(?:[ \t\"'`,;+]|\\(?![nr]))*+(?:\r?\n|(?:\\r)?\\n)(?:[+ ]|-(?!----END ))?+"
    r"[ \t]*+(?:[#*][ \t]*+)?+"
    r"[\"'`]?+(?:(?:Proc-Type|DEK-Info):[^\n\\]*+|[A-Za-z0-9+/=]*+)"
    r"(?=[ \t\"'`,;+]*+(?:\\|\r?\n|-----END |\Z)))*+)"
    r"(?:-----END [A-Z0-9 ]*PRIVATE KEY-----)?+")
_PEM_TAIL = re.compile(r"(?:[A-Za-z0-9+/=]++[ \t]*+\n)*+[A-Za-z0-9+/=]*+[ \t]*+"
                       r"(-----END [A-Z0-9 ]*PRIVATE KEY-----)?")
_BASE64_LINES = re.compile(r"(?:^[A-Za-z0-9+/]{60,76}={0,2}[ \t]*(?:\r?\n|\Z)){3,}", re.M)
#: A URL's scheme is read ONCE, from where its run of scheme characters starts, whatever its length.
#: Read from every word start, 200 KB of hyphenated words took 12 s on the machine that measured
#: #446 and 5 s on the one that fixed it: each word ran to the end of the line looking for its
#: `://`. So a scheme written against a `_` or a digit is read too (`url_https://…`).
_USERINFO = re.compile(
    r"(?<![a-zA-Z0-9+.-])([0-9+.-]*[a-zA-Z][a-zA-Z0-9+.-]*://)[^\s/@]+@")
#: The value of an `Authorization` header after a one-token scheme named by HTTP or a forge
#: (`Bearer`, `Basic`, `token`, `Bot`, `Negotiate`, `NTLM`), as a header, a `curl -H` or a JSON key
#: writes it, in any case — and a bare `Bearer <value>` when the value looks like one: 16 characters
#: of the token68 alphabet with a digit in them, so "the Bearer credential" is prose. The scheme
#: word stays; the value is withheld. Measured at 620bb577: a JWT after `Authorization: Bearer` came
#: back unchanged, because only a vendor prefix (`Bearer ghp_…`) was caught (#885). The scheme is
#: NAMED, not any word: with any word, "Authorization: handled centrally in middleware.py" lost
#: "centrally" (review on 28e5da94). `$` is outside the alphabet, so `Bearer $GH_TOKEN` names a
#: variable, not a value; a header value under 8 characters is a word (`Authorization: Bearer
#: token`), not a credential. And a header value must carry a credential's mark — a digit, trailing
#: `=` padding (before a space, punctuation or a sentence's full stop), or a lowercase letter
#: followed by an uppercase one — because an English word after a named scheme is prose:
#: "Authorization: Basic authentication is kept for the legacy API" lost "authentication" (review
#: on 5fe330d2). An `=` inside the value is no mark: "Authorization: Basic username=admin" lost
#: "username=", and "Bearer access_token=abcdef…" put the marker on the name with the value quoted
#: beside it (review on 34209477). A full stop after the padding ends the sentence unless a value
#: character follows it: read as part of the value, `Basic QSECRETOPAQ=. It answered` lost its
#: mark and was quoted raw, 405 of 200,000 8-byte values (seed 885; review on c0bb69c0); 0 now.
#: `+` and `/` are NOT marks: they fired only on prose, "Authorization: Basic username/password
#: pairs are refused now" lost "username/password" (review on cfe48e02). THE COST, ACCEPTED: a
#: header value with none of those marks is quoted as written — letters only, all lowercase (or
#: all uppercase, or one capital first), no digit, no padding, whatever its `+`, `/` or inner `=`.
#: Measured on random base64
#: (seed 885, 200,000 values per length): 1.52% of 8-character values carry no mark (0.88% had a
#: `+` or `/`), 0.12% of 12-character ones, 0.007% of 16, 0.0005% of 20, none of 32. Hex with a
#: digit and JWTs always carry one.
#: The case pair is shared with a secret-named value (`_SECRET_NAMED_VALUE`, #198), which reads
#: the same floor over a wider value, so it is written once.
_CASE_PAIR = r"(?-i:[a-z][A-Z])"
_MARKED_VALUE = (
    r"(?=[\w.~+/-]*(?:\d|=+(?!\.?[\w~+/-])|" + _CASE_PAIR + r"))[\w.~+/-]{8,}=*"
)
_AUTHORIZATION = re.compile(
    r"(\bAuthorization[\"']?\s*[:=]\s*[\"']?(?:Bearer|Basic|token|Bot|Negotiate|NTLM)[ \t]+)"
    + _MARKED_VALUE +
    r"|(\bBearer[ \t]+)(?=[\w.~+/-]*\d)[\w.~+/-]{16,}=*", re.IGNORECASE)
#: The value of an `Authorization` header written with NO scheme, as another machine's client
#: holds a JWT or an opaque token (#198): 16 characters of the token68 alphabet with a digit in
#: them, the floor a bare `Bearer` value meets. Measured before this shape, on this file's
#: synthetic values: `Authorization: <JWT>` and `{"Authorization": "<JWT>"}` came back unchanged.
#: Read after `_AUTHORIZATION`, so a named scheme's value is withheld first and its scheme word
#: (`Bearer`, no digit) is no value here. `AWS4-HMAC-SHA256` is 16 characters with a digit, so it
#: is excluded by name: read as a value, the SigV4 header lost its scheme and its signature with it.
#: The 16 and the digit are what keep prose: "Authorization: OAuth2.0 is required" (a digit, 8
#: characters) and "Authorization: authenticationMiddleware decides it" (24, no digit) stay as
#: written. THE COST, ACCEPTED: a scheme-less value under 16 characters, or without a digit, is
#: quoted as written; a 16-character word with a digit after `Authorization:` (a file name like
#: `middleware2fa.py`) is withheld.
_SCHEMELESS_AUTHORIZATION = re.compile(
    r"(\bAuthorization[\"']?[ \t]*[:=][ \t]*[\"']?)(?!AWS4-HMAC-SHA256\b)"
    r"(?=[\w.~+/-]*\d)[\w.~+/-]{16,}=*", re.IGNORECASE)
#: The SECRET PARAMETER of a header whose value is a parameter list, not one token: `response=`
#: after `Digest` (RFC 7616) and `Signature=` after `AWS4-HMAC-SHA256` (AWS SigV4). Only that
#: parameter is withheld; the username, realm, nonce, URI, `Credential=` and `SignedHeaders=` are
#: quoted as written — `Credential=` unless its key id is an `AKIA…` the vendor shape withholds.
#: Measured at d892b0a3, with these two schemes in `_AUTHORIZATION`'s list: the marker landed on the
#: FIRST parameter's name (`Digest [credential withheld]"ann", … response="6629fae4…"`) and the
#: response stayed — a withholding claimed where none happened (decision on the review of 5fe330d2).
#: THE COST, ACCEPTED: a second, parameter-level shape to keep beside the scheme shape; a scheme
#: with a parameter list not named here is not read. From the scheme to its secret parameter the
#: list is READ AS PAIRS (`_PARAMETER_PAIRS`), `name=value` or `name="value"` each followed by a
#: comma, as both RFCs write it — not scanned. A free scan read to the end of the line from every
#: `Digest`: one 400 KB line of prose with `Digest` every ~80 characters took 11.29 s (review on
#: cfe48e02). Bounded at 1,000 characters it took 0.09 s, and a header whose parameters before
#: `response=` / `Signature=` ran past 1,000 characters was quoted whole, secret included (review on
#: 34209477; #198). Read as pairs there is no bound: a quoted value stops at its closing quote, an
#: unquoted one at whitespace, a comma or a quote, and the scan from a `Digest` ends at the first
#: token that is not a pair — on prose, the word after the scheme. Measured on this commit with
#: `.venv/bin/python`, on a 400 KB line of prose with `Digest ` every 80 characters: 0.01 s read
#: as pairs, 0.055 s with the 1,000-character bound (three runs each), and a 1,500-character
#: `uri=` (a comma inside its quotes) before the response is withheld.
#:
#: A LIST WRITTEN WITHOUT COMMAS is read too (#444): a pair is then `name=value`, a value in it and
#: no blank around its `=`, and blanks end it. So every list is read in ONE way, and a value that
#: ends in a scheme's own word ends the list: `a=Digest ` repeated is not read again from each
#: `Digest`. THE COST, ACCEPTED: past a parameter that is not `name=value`, or one left empty in a
#: list with no commas, nothing is read, and the secret after it is quoted as written.
_PARAMETER_PAIRS = (
    r"(?:[\w-]+[ \t]*=[ \t]*+(?:\"[^\"\n]*\"|[^\s,\"]*)[ \t]*,[ \t]*"
    r"|[\w-]+=(?![^\s,\"]*\b(?:Digest|AWS4-HMAC-SHA256)[ \t])(?:\"[^\"\n]*\"|[^\s,\"]+)[ \t]+)*?"
)
_SIGNED_PARAMETER = re.compile(
    r"(\bDigest[ \t]+" + _PARAMETER_PAIRS + r"\bresponse[ \t]*=[ \t]*\"?)[0-9a-f]{32,}"
    r"|(\bAWS4-HMAC-SHA256[ \t]+" + _PARAMETER_PAIRS
    + r"\bSignature[ \t]*=[ \t]*)[0-9a-f]{64}", re.IGNORECASE)
#: A SigV4 PRESIGNED URL's signature, which rides in the query string (`…&X-Amz-Signature=<64
#: hex>`), where `_SIGNED_PARAMETER`'s space after the scheme never stands (#198). Measured before
#: this shape on a synthetic presigned URL: the signature came back unchanged. Exactly 64 hex, so
#: "X-Amz-Signature=deadbeef is too short to be one" and "appends X-Amz-Signature= to the query"
#: are prose. `X-Amz-Credential=` is a key id and a scope, quoted as written (see
#: `_SECRET_NAMED_VALUE`). THE COST, ACCEPTED: a signature that is not 64 hex is not read.
_PRESIGNED_SIGNATURE = re.compile(r"(\bX-Amz-Signature=)[0-9a-f]{64}(?![0-9a-f])", re.IGNORECASE)
#: The signature of a shared-access address (`…&sig=<base64, percent-encoded>`): the whole of what
#: makes the link work, under a name no secret word matches. 32 characters at least, so a short
#: `sig=` (a function's signature, a flag of somebody's own) is left alone.
_SHARED_ACCESS_SIGNATURE = re.compile(r"([?&]sig=)[A-Za-z0-9%+/=_-]{32,}")
#: An environment variable whose value is a secret, by its name.
_SECRET_NAME = re.compile(r"TOKEN|SECRET|PASSW|API_?KEY|PRIVATE|CREDENTIAL|KEY_CONTENT", re.I)
#: The value after a SECRET-NAMED name — an assignment (`export OPENAI_API_KEY=…`, `password=…`),
#: a header (`X-Api-Key: …`, `Api-Key: …`) or a JSON key (`"api_key": "…"`), after `=` or `:` —
#: when it carries a credential's mark. The name is `_SECRET_NAME`'s words (`PASSW` reads
#: `password` and `passwd`) plus the hyphenated `API-KEY` a header writes; `_SECRET_NAME` itself is
#: not widened, because it also picks this process's own variables. Only the value is withheld.
#: Measured before this shape on this file's synthetic values (#198): each of those forms came
#: back unchanged, since no vendor prefix was in it. A name that is `Credential` or ends in
#: `Amz-Credential` is quoted as written: SigV4's credential is an access-key id and a scope
#: (`AKIDEXAMPLE/20261021/…`), no secret, and its digits would carry the mark. The name is read
#: WHOLE, whatever its length, and only from where a name can start: the secret word is looked for
#: once, then the run is taken to its end and never given back (`++`), so a long hyphenated line is
#: read once, not once per character. Bounded at 64 characters on each side of the secret word, a
#: longer name was not read, and its value was quoted (#444).
#:
#: The value is read TO ITS NATURAL END (`_WHOLE_VALUE`), not through a header value's alphabet: a
#: password is written with punctuation. Measured at d32308a, read through `_MARKED_VALUE`'s
#: `[\w.~+/-]` (review of PR #445): `password=Pa55word!Secret#xyz` came back as
#: `password=[credential withheld]!Secret#xyz`, `passwd: Tr0ub4dor&3horse` as
#: `passwd: [credential withheld]&3horse`, and `DB_PASSWORD="hunter2!Abcdef9"` unchanged — the run
#: before `!` is 7 characters. Now a value that opened with a quote is read to the matching closing
#: quote on the same line (spaces included); any other value — or one whose quote never closes on
#: its line — to whitespace, `,`, `;`, a quote or a backtick (a Markdown code span's end), or an
#: `&` that starts another `name=` (a query string's next parameter, so `X-Amz-Credential=…&X-Amz-
#: Security-Token=…` still reads the token). The floor is the header form's, on the WHOLE value: 8
#: characters at least, and a digit, a lowercase letter followed by an uppercase one, or one or
#: two `=` of padding at its end; the whole value is withheld. What keeps prose: "password= is
#: required", "password: required for login", "X-Api-Key: required on every call" and "token_env:
#: ADO_FOR_THIS_CLIENT" carry no mark; a value that starts with `$` is a variable or a command
#: (`export OPENAI_API_KEY=$OPENAI_API_KEY_2`, `TOKEN=$(cat ~/.token2)`), and one that starts with
#: a URL scheme is a link (`token: https://docs.example.test/auth2`), whose userinfo `_USERINFO`
#: reads. A sentence's full stop or a closing `)` right after an unquoted value is READ AS PART OF
#: IT and withheld with it: a password may end in either, and showing its last character is
#: showing part of it, so the prose loses its stop instead. The scan stays linear: the mark is
#: looked for in the value's first 64 characters, a quoted value never crosses a line, and no
#: unbounded quantifier is nested in another. Measured on this change with `.venv/bin/python`, on
#: `password=` repeated with nothing between (every occurrence a name, no mark): 0.13 s for 200 KB,
#: 0.26 s for 400 KB, 0.51 s for 800 KB (best of three; 0.04 / 0.08 / 0.15 s through the old
#: alphabet); an unclosed quote before 400 KB, 0.05 s.
#:
#: A QUOTED VALUE READS ITS ESCAPES, and a BACKTICK OPENS A VALUE (review of PR #445). Measured at
#: 04790d2: `"password": "Abc123xyz\"rest-of-it"` came back as `"password": "[credential
#: withheld]"rest-of-it"`, the tail shown, and `"abc\"Def123xyz"` under a secret name — 3
#: characters before the `\"` — and `export DB_PASSWORD=`Pa55word!Secret`` came back unchanged.
#: Now a double- or single-quoted value reads `\` and the character after it as one character of
#: the value, in its body and in the mark's 64-character look; a value after a backtick is read to
#: the closing backtick on its line, spaces included (`DB_PASSWORD=`correct horse battery 9staple``
#: was unchanged at 04790d2 too), with the same floor, and only when a value starts right after
#: it (no whitespace): so a code span naming a variable (`set `API_KEY` in your env`) and a span's
#: closing backtick after a name (`set `TOKEN=` in step 2 of `setup``) stay prose. Still linear:
#: each step of a quoted value consumes one character or an escape pair, the two never start alike,
#: and a later value's opening quote follows `=`, `:` or a blank, never a `\`, so it ends an earlier
#: scan rather than being read inside it. Measured on this change with `.venv/bin/python`, best of
#: three, `_SECRET_NAMED_VALUE.sub` (04790d2 → now): `password=` repeated 0.11 → 0.11 s at 200 KB,
#: 0.21 → 0.21 s at 400 KB (still the worst case); `password="` unclosed, repeated, 0.014 → 0.022 s
#: at 400 KB; `password=`` repeated 0.039 → 0.015 s; `password="\\` repeated 0.022 → 0.030 s;
#: `password="\"` repeated 0.045 → 0.019 s; one name and a 400 KB unclosed value of `\\` runs
#: 0.055 → 0.061 s, of text after a backtick 0.004 → 0.061 s; each doubled from 200 KB.
#: THE COST, ACCEPTED: a quoted value ending in a backslash (`'C:\dir\'`) reads its closing quote
#: as escaped, so it closes only at a later quote on its line or is read as an unquoted value; a
#: backticked NAME (`` `API_KEY`: … ``) is not read, only a backticked value; a secret-named value
#: with no mark in its first 64 characters is quoted as written; a value with one is withheld even
#: when it is no secret (an 8-digit count under `max_tokens:`, quoted prose with a digit in it such
#: as `password: "at least 8 characters"`, a Windows path); an unquoted value is withheld up to its
#: natural end, so text written against it with no space (`secret:Abc12345.Next`,
#: `password=Secret12&next` with no `=` after the `&`'s word) is withheld with it, and so is a
#: sentence's full stop or `)` after it; a value that starts with `$` or a URL scheme is not read;
#: an unquoted value with a space in it is read to its first space only.
_VALUE_CHAR = r"(?:[^\s,;\"'`&]|&(?![\w-]{1,64}=))"
_DOUBLE_QUOTED_CHAR = r"(?:[^\"\\\n]|\\.)"
_SINGLE_QUOTED_CHAR = r"(?:[^'\\\n]|\\.)"
_WHOLE_VALUE = (
    r"(?![$])(?![a-z][a-z0-9+.-]{0,31}://)(?:"
    r"(?<=\")(?=" + _DOUBLE_QUOTED_CHAR + r"{0,64}?(?:\d|" + _CASE_PAIR + r"|={1,2}\"))"
    + _DOUBLE_QUOTED_CHAR + r"{8,}(?=\")"
    r"|(?<=')(?=" + _SINGLE_QUOTED_CHAR + r"{0,64}?(?:\d|" + _CASE_PAIR + r"|={1,2}'))"
    + _SINGLE_QUOTED_CHAR + r"{8,}(?=')"
    r"|(?<=`)(?=[^`\s])(?=[^`\n]{0,64}?(?:\d|" + _CASE_PAIR + r"|={1,2}`))[^`\n]{8,}(?=`)"
    r"|(?=" + _VALUE_CHAR + r"{0,64}?(?:\d|" + _CASE_PAIR + r"|={1,2}[.)]{0,2}(?!" + _VALUE_CHAR
    + r")))" + _VALUE_CHAR + r"{8,})"
)
_SECRET_NAMED_VALUE = re.compile(
    r"(?<![\w-])(?=[\w-]*?(?:" + _SECRET_NAME.pattern + r"|API-KEY))([\w-]++)"
    r"([\"']?[ \t]*[:=][ \t]*[\"'`]?)" + _WHOLE_VALUE, re.IGNORECASE)
#: A secret given to a command's flag after a BLANK (`=` is `_SECRET_NAMED_VALUE`'s), under the
#: same floor. The name must END in the secret word, so `--token-file` and `--max-tokens` name no
#: secret. `--secret id=…` names a build secret, and a value that is the next flag is not one.
_SECRET_FLAG_VALUE = re.compile(
    r"((?<![\w-])--(?:[\w-]*?-)?(?:password|passwd|token|secret|api-?key|(?:secret|access|private)-key)"
    r"[ \t]+[\"']?)(?!--|id=)" + _WHOLE_VALUE, re.IGNORECASE)
#: `-p` is a port, a path or a directory to most commands, so it is a password only after
#: `sshpass` or a `login` on the same command (not past a `|`, `;` or `&`).
_LOGIN_PASSWORD = re.compile(
    r"((?<![\w-])(?:sshpass|login)(?![\w-])[^\n|;&]{0,200}?[ \t]-p[ \t=]+[\"']?)" + _WHOLE_VALUE)
WITHHELD_CREDENTIAL = "[credential withheld]"


def scrub_credentials(text: str, *, userinfo: str = "", on_the_way_in: bool = False) -> str:
    """`text` with every credential this process holds, and every credential-shaped string —
    a token by its prefix, the value of an `Authorization` header (after a named scheme or none), a
    `Digest` response, a SigV4 signature (in a header or a presigned URL), and the value under a
    secret-named name (`password=…`, `X-Api-Key: …`) — withheld. A facts file is read
    by a model and written to a workspace; a token in one is a token handed to whatever reads that
    directory. The pull request body quotes the agent through it too (#885).

    A URL's userinfo is replaced by `userinfo`: nothing by default, so a facts file keeps a usable
    URL, silently; the pull request body passes the marker, because its reader must be told
    something was withheld, and "absent" and "withheld" are different facts. Given a marker, a
    userinfo of exactly `git` (`ssh://git@github.com/…`, the user every forge's SSH remote names)
    is left as written: it is never a credential, and the marker would claim one was there.

    `on_the_way_in` is for what a model is about to read: code, diffs and logs it has to work
    from, so only what is a credential on sight is withheld, and every line stays where it was.
    The shapes that go by a name (`token = …`), a URL's userinfo, and a key with no BEGIN line are
    left as written there: they match ordinary source (`token = secrets.token_hex(12)`,
    `https://{user}@…`)."""
    # A function, not a template: a template reads every backslash of `userinfo` as an escape or a
    # group (`re.sub("(a)", r"\1x\d", "a")` raises `bad escape \d`, Python 3.12), so the text
    # would depend on what the caller's marker happens to contain.
    if "PRIVATE KEY-----" in text:                  # the block shapes need their own marker
        if on_the_way_in:
            text = _KEY_AS_LINES.sub(_key_withheld_line_for_line, text)
        else:
            text = _PEM_BLOCK.sub(WITHHELD_CREDENTIAL, text)
            text = _PEM_TAIL.sub(_key_tail_withheld, text)
    if not on_the_way_in:
        text = _BASE64_LINES.sub(WITHHELD_CREDENTIAL + "\n", text)
        text = _USERINFO.sub(
            lambda m: m.group(0) if userinfo and m.group(0)[len(m.group(1)):] == "git@"
            else m.group(1) + userinfo, text)
    text = _AUTHORIZATION.sub(lambda m: (m.group(1) or m.group(2)) + WITHHELD_CREDENTIAL, text)
    text = _SCHEMELESS_AUTHORIZATION.sub(lambda m: m.group(1) + WITHHELD_CREDENTIAL, text)
    text = _SIGNED_PARAMETER.sub(lambda m: (m.group(1) or m.group(2)) + WITHHELD_CREDENTIAL, text)
    text = _PRESIGNED_SIGNATURE.sub(lambda m: m.group(1) + WITHHELD_CREDENTIAL, text)
    text = _SHARED_ACCESS_SIGNATURE.sub(lambda m: m.group(1) + WITHHELD_CREDENTIAL, text)
    if not on_the_way_in:
        text = _SECRET_NAMED_VALUE.sub(_secret_named_value_withheld, text)
        text = _SECRET_FLAG_VALUE.sub(lambda m: m.group(1) + WITHHELD_CREDENTIAL, text)
        text = _LOGIN_PASSWORD.sub(lambda m: m.group(1) + WITHHELD_CREDENTIAL, text)
    text = _CREDENTIAL_SHAPES.sub(WITHHELD_CREDENTIAL, text)
    for secret in _secrets_of_this_process():
        if secret in text:
            text = text.replace(secret, WITHHELD_CREDENTIAL)
    return text


def _key_withheld_line_for_line(m: re.Match) -> str:
    """A key as the marker followed by as many lines as it had, each keeping a diff's `+`, `-` or
    blank. A BEGIN line that no line of a key follows is left: it is prose, or a constant."""
    block = m.group(0)
    if not any(re.search(r"\d", run) and re.search(r"[A-Z]", run)
               for run in re.findall(r"[A-Za-z0-9+/]{40,}", m.group("lines"))):
        return block
    rest = block.split("\n")[1:]
    return "\n".join([WITHHELD_CREDENTIAL, *(
        line[:1] if line[:1] in ("+", "-", " ") and not line.startswith("-----END ") else ""
        for line in rest)])


def _key_tail_withheld(m: re.Match) -> str:
    """A run of base64 lines, withheld when a private key's END line closes it."""
    return WITHHELD_CREDENTIAL if m.group(1) else m.group(0)


def _secret_named_value_withheld(m: re.Match) -> str:
    """A secret-named name and its separator, the value withheld — unless the name is SigV4's
    `Credential`, a key id and a scope, quoted as written."""
    name = m.group(1).lower()
    if name == "credential" or name.endswith("amz-credential"):
        return m.group(0)
    return m.group(1) + m.group(2) + WITHHELD_CREDENTIAL


def _secrets_of_this_process() -> list[str]:
    """The values of this process's secret-named variables, and every value the credential stores
    hold — a token moved into a mounted file is no less a token, and the store's entries have no
    name to match (review of 256c5b0 for #742) — longest first. Eight characters at least: a
    shorter value is a flag (`1`, `true`), and withholding it would eat ordinary words."""
    from beeverforge.adapters.credential_store import registry as store

    found = {value for name, value in os.environ.items()
             if _SECRET_NAME.search(name) and len(value or "") >= 8}
    found |= {value for value in store.held_values() if len(value) >= 8}
    return sorted(found, key=len, reverse=True)


# ── names ───────────────────────────────────────────────────────────────────────────────────────

#: A PRIVATE conversation's key (`conversation.py`: `person:<id>`, `visitor:<id>`) carries a
#: person's id, and rides in a loop's `about` and `channel`. ITS PREFIX IS FOUND WHATEVER ITS
#: CASE, as `is_private` reads it, and from the same definition (#347): matched in lower case
#: only, `Person:bruno` was no key here, and a pack whose people did not include bruno handed Ana
#: `said in Person:bruno` — his key and his id — measured on `34c91c7`.
_PRIVATE_KEY = re.compile(r"\b(?i:" + "|".join(re.escape(p) for p in PRIVATE_PREFIXES)
                          + r")[^\s,;)\]}>\"'`]+")
SOMEONE, YOU = "[a person]", "[you]"


class Names:
    """Who this turn may name — nobody but the person it answers — and the withholding of the rest.

    `people` is every person id the caller knows, in every spelling it knows. `speaker` is the
    person this turn answers, or "" when the text may be read by another conversation's turn."""

    def __init__(self, people=(), *, speaker: str = "") -> None:
        self.speaker = str(speaker or "").strip()
        known = {str(p).strip() for p in people if len(str(p or "").strip()) >= 2}
        if self.speaker:
            known.add(self.speaker)
        self._known = sorted(known, key=len, reverse=True)
        self._pattern = (re.compile(
            r"(?<![\w.-])(?:" + "|".join(re.escape(p) for p in self._known) + r")(?![\w-])")
            if self._known else None)

    def redact(self, text: str) -> str:
        """`text` with every private conversation's key and every known person withheld."""
        text = _PRIVATE_KEY.sub(self._conversation, str(text or ""))
        if self._pattern is not None:
            text = self._pattern.sub(self._person, text)
        return text

    def _conversation(self, match: re.Match) -> str:
        key = match.group(0)
        from beeverforge.product.conversation import person_of

        # the OWNER's id, whichever of their sessions the key names (#335) — and only in the
        # spelling a surface mints: a case-variant key is nobody's, the speaker's included (#347)
        mine = self.speaker and person_of(key) == self.speaker
        return "[your private conversation]" if mine else "[a private conversation]"

    def _person(self, match: re.Match) -> str:
        return YOU if self.speaker and match.group(0) == self.speaker else SOMEONE


# ── the members ─────────────────────────────────────────────────────────────────────────────────

def members(project) -> list:
    """Every registry project of `project`'s product, `project` first — the union's members.

    A registry that cannot be read leaves the product as `project` alone, which is never another
    product's data."""
    from beeverforge.product.key import product_key

    key = product_key(project)
    try:
        from beeverforge.registry import ProjectRegistry

        others = [p for p in ProjectRegistry().list()
                  if p.name != project.name and product_key(p) == key]
    except Exception as exc:  # noqa: BLE001 — one member is still the product's own
        log.warning("[%s] the read model could not list the product's other registry projects "
                    "(%s) — it is built from this one alone", getattr(project, "name", "?"), exc)
        others = []
    return [project, *sorted(others, key=lambda p: p.name)]


def finish(text: str, names: Names) -> str:
    """The three withholdings, in the order that leaves nothing behind: names first (an id may sit
    inside a URL a credential scrub would otherwise shorten), then spend, then credentials."""
    return scrub_credentials(scrub_spend(names.redact(text)))


# ── a card's own text ────────────────────────────────────────────────────────────────────────────

def _replaced_title(card: dict) -> str:
    """The part a card was filed waiting on by its title, once a person decided what the card waits
    for: the text stays on the card and holds nothing (`parse._waits_for_no_card`) — `""` for any
    other card. THE ROLE READ THAT TEXT AS A WAIT: it told a person their decisions would not free
    the cards, and asked for the text to be deleted on the board card by card."""
    from beeverforge.adapters.tracker.parse import parse_ticket_body
    from beeverforge.contracts.waiting import title_in

    body = str(card.get("body") or "")
    title = title_in(body)
    if not title:
        return ""
    parsed = parse_ticket_body(id=str(card["ref"]), title=str(card.get("title") or ""), body=body,
                               repo="")
    return "" if parsed.waits_decided is None or title in parsed.waits_unread else title


def _what_it_says(card: dict) -> str:
    """The card's text for the role, without the sentence a person's decision replaced."""
    from beeverforge.contracts.waiting import without

    body = str(card.get("body") or "")
    return (without(body) if _replaced_title(card) else body) or "(the card has no body)"


def _lane_told(member, jobs: list[dict]) -> dict | None:
    """`member`'s lane as the roles are told it (`lanes.told`), or None when it cannot be said."""
    try:
        from beeverforge.runtime import lanes
        from beeverforge.runtime.temporal import max_concurrent_jobs

        return lanes.told(member.name, lanes.lane_of(member), jobs, lanes.recorded(member.name),
                          slots=max_concurrent_jobs())
    except Exception as exc:  # noqa: BLE001 — the lane is one line of the facts
        log.warning("[%s] the read model could not say the project's lane (%s)", member.name, exc)
        return None
