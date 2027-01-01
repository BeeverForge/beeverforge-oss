"""A credential the implementing agent echoes never reaches the pull request: it is shown as
`[credential withheld]`, and the body says so (#885).

MEASURED AT 620bb577. Since #859 the pull request body ends with `## What the agent says it did`:
the executor's whole final message quoted (`_account_of` → `_quoted`) and one line per later pass
(`_pass_words`). Nothing between the agent's final message and the forge withheld a credential —
`orchestrator/machine.py` imported no scrub and called no `_redact` — so a token the agent pasted
from a log, a `curl` it ran, or a clone URL it printed was published on the forge.

The platform's own scrub, `product.model.scrub_credentials`, measured with `.venv/bin/python` at
620bb577 on the synthetic values these tests build, would not have been enough either:
- `ghp_…`, `github_pat_…`: withheld, `[credential withheld]` (`_CREDENTIAL_SHAPES`);
- `Authorization: Bearer <JWT>`, `-H "Authorization: token <40 hex>"`, `Bearer <32 characters>`:
  returned UNCHANGED — only a value carrying a known prefix (`Bearer ghp_…`) was caught;
- `postgres://app:<pw>@db:5432/app`, `https://x-access-token:<opaque>@github.com/o/r.git`,
  `[db](https://u:<pw>@host/x)`: the userinfo DROPPED SILENTLY (`postgres://db:5432/app`) — the
  secret gone, nothing saying so, which fails "the body says it was redacted".

Every guard drives the real `JobRunner.run` and reads the body the forge was handed, and every
absence is asserted on the raw body AND its CommonMark render: the source escapes `_`
(`ghp\\_…`), so a raw-text search misses a token the reader sees whole (lessons 4 and 9).

Synthetic credentials are built at run time, never written whole,
so that no secret scanner or push protection reads a literal in this file.
"""

from __future__ import annotations

import html as html_lib
import os
import re
from pathlib import Path

import pytest
import test_the_pull_request_says_what_the_card_says as card_says
import test_walking_skeleton as spine
from test_a_later_pass_adds_its_line_to_what_the_agent_says_it_did import PR, _pass_rows
from test_a_later_pass_adds_its_line_to_what_the_agent_says_it_did import _runner as _repairing
from test_a_later_pass_adds_its_line_to_what_the_agent_says_it_did import _Says as _Repairs
from test_what_the_agent_says_it_did_reaches_the_pull_request import (
    _names_read,
    _opened,
    _quoted_block,
    _Says,
    _section,
)

from beeverforge.contracts import AgentRunResult
from beeverforge.contracts.run import AGENT_PASS_WORDS_MAX
from beeverforge.orchestrator import machine
from beeverforge.product import model
from beeverforge.product.model import WITHHELD_CREDENTIAL
from tests.linear_growth import linear

repo = spine.repo

CLAIM_WORDS = "No gate checked it, and the reviewer was not shown it."
#: A word of the agent's that is no credential: it must reach the quote, so a fix that drops the
#: whole message cannot pass for one that withholds the credential in it.
SENTINEL = "SENTINEL-885"

GITHUB_TOKEN = "ghp_" + "q7" + "SECRET" * 6
GITHUB_PAT = "github_pat_" + "11AB" + "q7SECRET" * 4
JWT = ("eyJ" + "hbGciOiJIUzI1NiJ9") + "." + ("eyJ" + "zdWIiOiIxMjM0In0") + "." + ("q7" + "SECRETsig" * 3)
HEX_TOKEN = "5e" + "c4e7" * 9 + "a1"
BARE_BEARER = "q7SECRET" * 4
BASIC = "dXNl" + "cjpxN1NFQ1JFVA=="
#: 8 bytes of base64 whose only credential's mark is its padding: no digit, no lowercase before an
#: uppercase (review on 34209477).
PADDED = "QSECRET" + "OPAQ="
#: A value whose only mark is one lowercase letter followed by one capital, `eV` (review on
#: c0bb69c0).
CASE_PAIR = "opaque" + "Valuexyz"
#: A SPNEGO and an NTLM negotiate message, base64 as the header carries them.
SPNEGO = "YIIB" + "hwYGKwYBBQUCoIIBezCCAXeg"
NTLM_MESSAGE = "TlRMTVNT" + "UAABAAAAB4IIog=="
#: A Digest `response=` (an MD5 hex) and an AWS SigV4 `Signature=` (a SHA-256 hex).
DIGEST_RESPONSE = "6629fae4" + "9393a053" + "97450978" + "507c4ef1"
#: A Digest `response=` under RFC 7616's SHA-256: 64 hex (review on 34209477).
DIGEST_SHA256 = "9b1e44c0" * 2 + "e7d3f6a8" * 6
AWS_SIGNATURE = "5d672d79" + "c15b1316" + "2d9279b0" + "855cfba6" * 2 + "789a8edb" * 3
DB_PASSWORD = "q7" + "hunter" * 3
OPAQUE = "q7" + "OPAQUE" * 5
LINK_PASSWORD = "q7" + "linkpw" * 3
#: Passwords written with punctuation, as a password usually is (review of PR #445): at d32308a the
#: value was read only through a header value's alphabet, `[\w.~+/-]`, so the run before the first
#: `!` or `&` was withheld and the rest published — or, under 8 characters, nothing was withheld.
PUNCTUATED_PASSWORD = "Pa55word" + "!Secret#xyz"
AMPERSAND_PASSWORD = "Tr0ub4dor" + "&3horse"
QUOTED_PASSWORD = "hunter2" + "!Abcdef9"
#: A quoted value with an escaped quote inside it, as JSON writes one (review of PR #445): at
#: 04790d2 the quoted value ended at the `\"`, so the tail after it was shown — or, with fewer than
#: 8 characters before it, nothing was withheld.
ESCAPED_TAIL = "Abc123xyz" + '\\"' + "rest-of-it"
ESCAPED_HEAD = "abc" + '\\"' + "Def123xyz"
ESCAPED_SINGLE = "Abc123xyz" + "\\'" + "rest-of-it"
#: A password in a Markdown code span (review of PR #445): at 04790d2 a backtick was no opening
#: quote, so the value came back unchanged.
SPANNED_PASSWORD = "Pa55word" + "!Spanned"
#: A percent-encoded value, withheld whole: `%` is part of an unquoted value.
PERCENT_ENCODED = "Abc123def" + "%2Fghi"
#: A passphrase, read to its closing quote, spaces included.
PASSPHRASE = "correct horse " + "battery 9staple"
#: A key of this process, PEM-shaped: three lines, its body a line no shape would catch alone.
KEY_BODY = "MIIEv" + "q7KEYBODY" * 6
PEM = "-----BEGIN " + "PRIVATE KEY-----\n" + KEY_BODY + "\n-----END " + "PRIVATE KEY-----"
#: A model vendor's key written without its `sk-` prefix, as another machine holds it (#198).
UNPREFIXED_KEY = "q7" + "OPENAIKEY" * 3
#: A SigV4 header's `SignedHeaders=` list longer than the 1,000 characters the scan once read
#: (#198): one name of no whitespace or comma, as SigV4 writes it.
LONG_SIGNED_HEADERS = "host;" + ";".join(f"x-amz-meta-q{i}" for i in range(90))
#: A Digest `uri=` longer than 1,000 characters with a comma inside its quotes (#198): a pair
#: scan that read the comma as a separator would lose its place.
LONG_URI = "/x?" + "q" * 750 + "," + "q" * 750
#: The end of a private key whose BEGIN line was cut away, as a log's tail shows it.
KEY_END = "-----END " + "PRIVATE KEY-----"


@pytest.fixture(autouse=True)
def _no_secret_of_this_process(monkeypatch: pytest.MonkeyPatch) -> None:
    """A secret-named variable of the machine running the suite (`GH_TOKEN` on a person's box or
    in CI) must not change what is withheld: these tests hold the SHAPES, not the environment."""
    for name in list(os.environ):
        if model._SECRET_NAME.search(name):
            monkeypatch.delenv(name, raising=False)


def _rendered(markdown: str) -> str:
    markdown_it = pytest.importorskip("markdown_it", reason="markdown-it-py renders the body")
    return markdown_it.MarkdownIt("commonmark").render(markdown)


def _shown(fragment_html: str) -> str:
    """The text a reader sees: the tags dropped, the entities decoded."""
    return html_lib.unescape(re.sub(r"<[^>]+>", "", fragment_html))


def _assert_withheld_and_said(body: str, secret: str) -> str:
    """`secret` is nowhere in the body (its source, or its render, attributes included), the
    marker stands in the agent's quote, and the agent's other words are still quoted. Returns the
    quote's render."""
    assert secret not in body, f"the credential is in the pull request body as written: {body}"
    whole = html_lib.unescape(_rendered(body))
    assert secret not in whole, f"the credential is in the pull request body as rendered: {whole}"
    quote = _rendered("\n".join(_quoted_block(body)))
    assert WITHHELD_CREDENTIAL in _shown(quote), (
        f"the quote does not say a credential was withheld: {_quoted_block(body)}")
    assert SENTINEL in _shown(quote), f"the agent's own words did not reach the quote: {quote}"
    return quote


# ── criterion 1: a token by its prefix ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("token", [GITHUB_TOKEN, GITHUB_PAT], ids=["ghp", "github_pat"])
def test_a_github_token_in_the_agents_message_is_withheld_and_the_body_says_so(
        repo: Path, tmp_path: Path, token: str):
    """At 620bb577 the executor's message was quoted with the token in it: `_neutralised` escaped
    its `_`, so the source read `ghp\\_q7…` and GitHub rendered the whole token."""
    said = f"{SENTINEL}: pushed with GH_TOKEN={token} and the remote accepted it"
    _assert_withheld_and_said(_opened(repo, tmp_path, _Says(said)), token)


@pytest.mark.parametrize("token", [GITHUB_TOKEN, GITHUB_PAT, "glpat-" + BARE_BEARER,
                                   "xoxb-" + BARE_BEARER], ids=["ghp", "github_pat", "glpat", "xoxb"])
@pytest.mark.parametrize("before", ["xxxx", "GH_", "v2"])
def test_a_token_glued_to_the_word_before_it_is_withheld(before: str, token: str):
    """#444: the shapes opened at a word's start, so `xxxxghp_…` was quoted whole. The word stays."""
    assert model.scrub_credentials(f"it printed {before}{token} twice") == (
        f"it printed {before}{WITHHELD_CREDENTIAL} twice")


@pytest.mark.parametrize("word", [
    "highs_20261219T101500Z", "weighs_calculateTotalWeightOf2Items", "task-0123456789abcdefgh",
    "risk-assessment-for-2026-q3", "MAKIA0123456789ABCDEF", "the ghp_ and glpat- prefixes",
])
def test_a_word_that_holds_a_prefix_is_no_token(word: str):
    """#444: what a prefix read anywhere would have withheld."""
    assert model.scrub_credentials(f"renamed {word} here") == f"renamed {word} here"


# ── criterion 1: the value of an Authorization header ───────────────────────────────────────────

@pytest.mark.parametrize("said, secret", [
    (f"{SENTINEL}: I called it with Authorization: Bearer {JWT} and it answered 200", JWT),
    (f'{SENTINEL}: ran curl -H "Authorization: token {HEX_TOKEN}" https://api.example.test/x',
     HEX_TOKEN),
    (f"{SENTINEL}: the route accepts Bearer {BARE_BEARER} for now", BARE_BEARER),
    # review on 28e5da94: a lowercase header name (HTTP/2 and most tooling print it so), a JSON
    # key, and `=` — the forms the shape's comment claims, which no case held
    (f'{SENTINEL}: ran curl -H "authorization: token {HEX_TOKEN}" https://api.example.test/x',
     HEX_TOKEN),
    (f'{SENTINEL}: the client sends {{"Authorization": "token {HEX_TOKEN}"}}', HEX_TOKEN),
    (f"{SENTINEL}: set Authorization=Basic {BASIC} in the env file", BASIC),
    # review on 5fe330d2: a scheme the comment names and nothing held (a Discord bot's header)
    (f"{SENTINEL}: sent Authorization: Bot {HEX_TOKEN}", HEX_TOKEN),
    (f"{SENTINEL}: the proxy sent Authorization: Negotiate {SPNEGO} back", SPNEGO),
    (f"{SENTINEL}: the proxy sent Authorization: NTLM {NTLM_MESSAGE} back", NTLM_MESSAGE),
    # review on 34209477: a value whose only mark is the `=` padding that ends it
    (f"{SENTINEL}: sent Authorization: Basic {PADDED} once", PADDED),
    # review on c0bb69c0: the same value at a sentence's end. With `.` read as a value character
    # after the padding, `QSECRETOPAQ=.` had no mark and was quoted raw (0.20% of 8-byte values)
    (f"{SENTINEL}: I sent Authorization: Basic {PADDED}. It answered 401", PADDED),
    # review on c0bb69c0: a value whose only mark is ONE lowercase letter followed by ONE capital
    # (`eV`); every other case's pair is followed by a second capital, so `[a-z][A-Z]{2}` survived
    (f"{SENTINEL}: sent Authorization: Basic {CASE_PAIR} once", CASE_PAIR),
    # #198: a value another machine holds, written with no scheme at all
    (f"{SENTINEL}: I called it with Authorization: {JWT} and it answered 200", JWT),
    (f'{SENTINEL}: the client sends {{"Authorization": "{JWT}"}}', JWT),
], ids=["bearer-jwt", "curl-token-hex", "bare-bearer", "lowercase-header", "json-key", "equals",
        "bot", "negotiate", "ntlm", "padding-only-mark", "padding-before-a-full-stop",
        "one-case-pair-mark", "schemeless-jwt", "schemeless-json-key"])
def test_the_value_of_an_authorization_header_in_the_agents_message_is_withheld_and_the_body_says_so(
        repo: Path, tmp_path: Path, said: str, secret: str):
    """At 620bb577 none of these values carries a vendor prefix, and `scrub_credentials` returned
    each unchanged: a fix that only calls it would still publish them."""
    _assert_withheld_and_said(_opened(repo, tmp_path, _Says(said)), secret)


@pytest.mark.parametrize("said, secret, kept", [
    (f'{SENTINEL}: it sent Authorization: Digest username="ann", realm="api", nonce="q7nonce", '
     f'uri="/x", response="{DIGEST_RESPONSE}", qop=auth', DIGEST_RESPONSE, 'Digest username="ann"'),
    (f"{SENTINEL}: it sent Authorization: AWS4-HMAC-SHA256 "
     f"Credential=AKIDEXAMPLE/20261021/us-east-1/s3/aws4_request, SignedHeaders=host;x-amz-date, "
     f"Signature={AWS_SIGNATURE}", AWS_SIGNATURE,
     "AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/20261021/us-east-1/s3/aws4_request"),
    # review on cfe48e02: the scheme in lowercase, as a header name may be written
    (f'{SENTINEL}: it sent authorization: digest username="ann", response="{DIGEST_RESPONSE}"',
     DIGEST_RESPONSE, 'digest username="ann"'),
    # review on 34209477: with `=` a mark only as padding, `Credential=AKID…` carries none, so only
    # a parameter list in another order shows the scheme read as one token (`SignedHeaders` has
    # its `dH`): `AWS4-HMAC-SHA256 [credential withheld]host;x-amz-date, …`
    (f"{SENTINEL}: it sent Authorization: AWS4-HMAC-SHA256 SignedHeaders=host;x-amz-date, "
     f"Credential=AKIDEXAMPLE/20261021/us-east-1/s3/aws4_request, Signature={AWS_SIGNATURE}",
     AWS_SIGNATURE, "AWS4-HMAC-SHA256 SignedHeaders=host;x-amz-date"),
    # review on 34209477: a SHA-256 response. The secret asserted absent is the half a 32-hex
    # bound would leave after the marker (`response="[credential withheld]<the last 32 hex>"`).
    (f'{SENTINEL}: it sent Authorization: Digest username="ann", algorithm=SHA-256, '
     f'response="{DIGEST_SHA256}"', DIGEST_SHA256[32:], "algorithm=SHA-256"),
    # #198: a presigned URL carries the signature in its query string, with no space after a scheme
    (f"{SENTINEL}: fetched https://bucket.s3.example.test/k?X-Amz-Algorithm=AWS4-HMAC-SHA256"
     f"&X-Amz-Credential=AKIDEXAMPLE%2F20261021%2Fus-east-1%2Fs3%2Faws4_request"
     f"&X-Amz-Date=20261021T000000Z&X-Amz-SignedHeaders=host&X-Amz-Signature={AWS_SIGNATURE}",
     AWS_SIGNATURE, "X-Amz-Algorithm=AWS4-HMAC-SHA256&X-Amz-Credential=AKIDEXAMPLE"),
    # #198: parameters before the secret one that run past 1,000 characters
    (f'{SENTINEL}: it sent Authorization: Digest username="ann", realm="api", uri="{LONG_URI}", '
     f'response="{DIGEST_RESPONSE}", qop=auth', DIGEST_RESPONSE, 'Digest username="ann"'),
    (f"{SENTINEL}: it sent Authorization: AWS4-HMAC-SHA256 "
     f"Credential=AKIDEXAMPLE/20261021/us-east-1/s3/aws4_request, "
     f"SignedHeaders={LONG_SIGNED_HEADERS}, Signature={AWS_SIGNATURE}", AWS_SIGNATURE,
     "AWS4-HMAC-SHA256 Credential=AKIDEXAMPLE/20261021/us-east-1/s3/aws4_request"),
    # #444: the same headers with blanks, not commas, between their parameters
    (f'{SENTINEL}: it sent Authorization: Digest username="ann" realm="the api" nonce=q7nonce '
     f'uri="/x" response="{DIGEST_RESPONSE}" qop=auth', DIGEST_RESPONSE,
     'Digest username="ann" realm="the api" nonce=q7nonce'),
    (f"{SENTINEL}: it sent Authorization: AWS4-HMAC-SHA256 "
     f"Credential=AKIDEXAMPLE/20261021/us-east-1/s3/aws4_request SignedHeaders=host;x-amz-date "
     f"Signature={AWS_SIGNATURE}", AWS_SIGNATURE,
     "Credential=AKIDEXAMPLE/20261021/us-east-1/s3/aws4_request SignedHeaders=host;x-amz-date"),
], ids=["digest", "aws4-hmac-sha256", "digest-lowercase", "aws4-signedheaders-first",
        "digest-sha256", "presigned-url", "digest-past-1000", "aws4-past-1000",
        "digest-no-commas", "aws4-no-commas"])
def test_a_signed_header_withholds_its_secret_parameter_and_keeps_the_rest(
        repo: Path, tmp_path: Path, said: str, secret: str, kept: str):
    """Review on 5fe330d2, decision 3: a `Digest` or SigV4 header is a parameter list. At d892b0a3
    the scheme shape put the marker on its FIRST parameter's name (`Digest [credential
    withheld]"ann", … response="6629fae4…"`) and quoted the response or signature — a withholding
    claimed where none happened. Only `response=` and `Signature=` are withheld now; the rest is
    quoted as written."""
    quote = _assert_withheld_and_said(_opened(repo, tmp_path, _Says(said)), secret)
    assert kept in _shown(quote), f"the header's other parameters were not quoted as written: {quote}"


def test_a_signed_headers_parameter_list_is_read_pair_by_pair_not_scanned():
    """#198: the scan from `Digest` to its `response=` reads `name=value` pairs separated by
    commas, not any run of characters. Unbounded, a free scan read to the end of the line from
    every `Digest` (11.29 s on a 400 KB line, review on cfe48e02); bounded at 1,000 characters it
    left a longer header's response raw. A `response=` after a prose word is no header's, so the
    400 KB line comes back unchanged — a free scan would withhold every one of them; and a header
    of a thousand-odd characters of pairs is matched from its scheme to its secret's end. No
    clock: the span is what is compared."""
    line = (f'the Digest scheme is how it signs, and its response="{DIGEST_RESPONSE}" is echoed. '
            * 5000)
    assert len(line) >= 400_000, "the line is shorter than the one measured — wrong case"
    assert model.scrub_credentials(line) == line

    header = 'Digest username="ann", ' + 'realm="api", ' * 100 + f'response="{DIGEST_RESPONSE}"'
    assert len(header) > 1000, "the header is within the old bound — wrong case"
    found = model._SIGNED_PARAMETER.search(header)
    assert found is not None and found.span() == (0, len(header) - len('"')), found


@pytest.mark.parametrize("said", [
    f'the Digest scheme signs it and response="{DIGEST_RESPONSE}" is echoed',
    f'Digest of the body, then response="{DIGEST_RESPONSE}"',
    f'Digest username="ann" was refused response="{DIGEST_RESPONSE}"',
])
def test_a_response_after_a_word_that_is_no_parameter_stays(said: str):
    """#444: without commas a list is still read pair by pair, so prose between `Digest` and a
    `response=` ends it."""
    assert model.scrub_credentials(said) == said


# ── in time linear in the text (#446) ───────────────────────────────────────────────────────────

@pytest.mark.parametrize("before, piece", [
    ("", "some-words-"),
    ("", "token-"),
    (KEY_END + " ", "word\n"),
    (KEY_END + " ", "q"),
    ("Digest ", "a=Digest "),
    ("Digest ", "a=b "),
    ("Digest a=", " "),
], ids=["hyphenated-words", "hyphenated-secret-words", "lines-beside-a-key", "a-run-beside-a-key",
        "digest-as-a-value", "pairs-with-no-comma", "blanks-after-an-equals"])
def test_a_long_text_is_searched_in_time_linear_in_its_size(before: str, piece: str):
    """#446: 200 KB of hyphenated words took 12 s, each word read to the end of the line for a
    `://`. Every place agent text is quoted runs through this, so a long line stalled the publish
    step. Beside one `PRIVATE KEY-----`, 16 KB of words took 2.6 s. The others are the shapes a
    parameter list read twice would take. A ratio, never seconds (`tests/linear_growth.py`)."""
    linear(model.scrub_credentials, lambda n: before + piece * (n // len(piece)), 4_000)
    linear(model.scrub_credentials, lambda n: before + piece * (n // len(piece)), 50_000)


def test_a_url_scheme_is_read_from_where_its_run_starts_and_never_from_inside_it():
    """#446, with no clock: the span a match starts from. The work grew with the square of a run
    because every word start inside it read the rest of the run again, for a `://` that was not
    there. Searched from the middle of a long run, the pattern now finds nothing, where read from
    every word start it found a match that began there and spanned the rest of the run. Read once
    from the run's own start, the whole text costs the sum of its runs."""
    run = "some-words-" * 5_000
    text = run + "https://user:secret@host/"
    whole = model._USERINFO.search(text)

    assert whole and whole.span() == (0, len(text) - len("host/")), "the run is read once, whole"
    for inside in (len("some-"), len(run) // 2, len(run) - 1):
        assert model._USERINFO.search(text, inside) is None, f"a scheme was read from {inside}"


def test_a_key_whose_begin_was_cut_away_is_withheld_after_other_lines():
    """The run before an END line is taken whole, and one that no END line follows is kept."""
    body = "\n".join([KEY_BODY] * 2)
    assert model.scrub_credentials(f"one two\nthree.\n{body}\n{KEY_END}\nfour\n") == (
        f"one two\nthree.\n{WITHHELD_CREDENTIAL}\nfour\n")


# ── criterion 1: a value under a secret-named name (#198) ───────────────────────────────────────

@pytest.mark.parametrize("said, secret, kept", [
    (f'{SENTINEL}: ran curl -H "X-Api-Key: {HEX_TOKEN}" https://api.example.test/x', HEX_TOKEN,
     "X-Api-Key:"),
    (f"{SENTINEL}: the gateway wants Api-Key: {OPAQUE} on each call", OPAQUE, "Api-Key:"),
    (f"{SENTINEL}: ran export OPENAI_API_KEY={UNPREFIXED_KEY} first", UNPREFIXED_KEY,
     "OPENAI_API_KEY="),
    (f"{SENTINEL}: the bed connects with password={DB_PASSWORD} today", DB_PASSWORD, "password="),
    (f"{SENTINEL}: the config reads passwd: {DB_PASSWORD} now", DB_PASSWORD, "passwd:"),
    (f'{SENTINEL}: the client sends {{"api_key": "{OPAQUE}"}}', OPAQUE, '"api_key":'),
    (f"{SENTINEL}: the bed connects with password={PUNCTUATED_PASSWORD} today",
     PUNCTUATED_PASSWORD, "password="),
    (f"{SENTINEL}: the config reads passwd: {AMPERSAND_PASSWORD} now", AMPERSAND_PASSWORD,
     "passwd:"),
    (f'{SENTINEL}: the env file sets DB_PASSWORD="{QUOTED_PASSWORD}" for the bed', QUOTED_PASSWORD,
     'DB_PASSWORD="'),
    (f'{SENTINEL}: the env file sets DB_PASSWORD="{PASSPHRASE}" for the bed', PASSPHRASE,
     'DB_PASSWORD="'),
    (f"{SENTINEL}: the client sends {{'password': '{PASSPHRASE}'}}", PASSPHRASE, "'password':"),
    # a query string's next `name=` ends the value before it, so SigV4's credential (quoted as
    # written) does not carry the session token after it into the quote
    (f"{SENTINEL}: fetched https://bucket.s3.example.test/k?X-Amz-Credential=AKIDEXAMPLE"
     f"&X-Amz-Security-Token={OPAQUE}&X-Amz-Date=20261021T000000Z", OPAQUE,
     "X-Amz-Credential=AKIDEXAMPLE&X-Amz-Security-Token="),
], ids=["x-api-key", "api-key", "export-openai", "password-equals", "passwd-colon",
        "json-api-key", "punctuated-password", "ampersand-passwd", "quoted-short-run-password",
        "double-quoted-passphrase", "single-quoted-passphrase", "presigned-security-token"])
def test_a_secret_named_value_in_the_agents_message_is_withheld_and_the_body_says_so(
        repo: Path, tmp_path: Path, said: str, secret: str, kept: str):
    """#198, measured at an older commit: none of these values carries a vendor prefix or follows
    a named `Authorization` scheme, and each came back unchanged. The value is withheld; its name
    and its `=` or `:` are quoted as written. The WHOLE value is withheld: no run of it between
    its punctuation is shown either (review of PR #445)."""
    quote = _assert_withheld_and_said(_opened(repo, tmp_path, _Says(said)), secret)
    assert kept in _shown(quote), f"the name the value was under was not quoted: {quote}"
    for part in re.split(r"[^A-Za-z0-9]+", secret):
        assert not part or part not in _shown(quote), f"part of the value was shown, {part!r}: {quote}"


@pytest.mark.parametrize("said, kept, pieces", [
    (f'{SENTINEL}: the client sends {{"password": "{ESCAPED_TAIL}"}}', '"password":',
     ["Abc123xyz", "rest-of-it"]),
    (f'{SENTINEL}: the client sends {{"client_secret": "{ESCAPED_HEAD}"}}', '"client_secret":',
     ["abc", "Def123xyz"]),
    (f"{SENTINEL}: the client sends {{'password': '{ESCAPED_SINGLE}'}}", "'password':",
     ["Abc123xyz", "rest-of-it"]),
    (f"{SENTINEL}: ran export DB_PASSWORD=`{SPANNED_PASSWORD}` first", "DB_PASSWORD=",
     ["Pa55word", "Spanned"]),
    (f"{SENTINEL}: ran export DB_PASSWORD=`{PASSPHRASE}` first", "DB_PASSWORD=",
     ["correct horse", "9staple"]),
    (f"{SENTINEL}: fetched it with token={PERCENT_ENCODED} today", "token=",
     ["Abc123def", "2Fghi"]),
], ids=["escaped-quote-tail", "escaped-quote-head", "escaped-single-quote", "code-span-password",
        "code-span-passphrase", "percent-encoded"])
def test_a_secret_named_value_is_withheld_whole_through_its_escapes_and_code_spans(
        repo: Path, tmp_path: Path, said: str, kept: str, pieces: list[str]):
    """Review of PR #445, measured at 04790d2: `"password": "Abc123xyz\\"rest-of-it"` was quoted as
    `"password": "[credential withheld]"rest-of-it"`, the tail shown; `"abc\\"Def123xyz"` under a
    secret name, and a password in a Markdown code span, came back unchanged. A quoted value reads
    `\\` and the character after it as part of it, and a backtick opens a value read to the closing
    backtick on its line. No piece of the value is shown, as written or as rendered."""
    body = _opened(repo, tmp_path, _Says(said))
    quote = _shown(_rendered("\n".join(_quoted_block(body))))
    assert WITHHELD_CREDENTIAL in quote and SENTINEL in quote, quote
    assert kept in quote, f"the name the value was under was not quoted: {quote}"
    whole = html_lib.unescape(_rendered(body))
    for piece in pieces:
        assert piece not in quote and piece not in whole, (
            f"part of the value was shown, {piece!r}: {quote}")


@pytest.mark.parametrize("name", ["q-" * 40 + "TOKEN", "TOKEN" + "-q" * 40, "Q_" * 60 + "TOKEN" + "_Q" * 60],
                         ids=["before", "after", "both"])
def test_a_secret_named_name_is_read_whole_and_only_from_where_it_starts(name: str):
    """#198 read at most 64 characters on each side of the secret word, so that a long hyphenated
    line is read once and not from every character of it, and a longer name's value was quoted.
    #444: the name is read whole, whatever its length, and still from its first character only.
    Compared by span, never by clock."""
    said = f"{name}={OPAQUE}"
    found = model._SECRET_NAMED_VALUE.search(said)
    assert found is not None and found.span(1) == (0, len(name)), found
    assert not any(model._SECRET_NAMED_VALUE.match(said, at) for at in range(1, len(name)))
    assert model.scrub_credentials(said) == f"{name}={WITHHELD_CREDENTIAL}"
    unmarked = f"{name}=required"
    assert model.scrub_credentials(unmarked) == unmarked


# ── criterion 1: the password of a URL ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("said, secret", [
    (f"{SENTINEL}: the tests use postgres://app:{DB_PASSWORD}@db:5432/app", DB_PASSWORD),
    (f"{SENTINEL}: cloned https://x-access-token:{OPAQUE}@github.com/o/r.git first", OPAQUE),
    (f"{SENTINEL}: the [db](https://u:{LINK_PASSWORD}@host/x) is up", LINK_PASSWORD),
    # review on 5fe330d2: only a userinfo of exactly `git` is left as written — a password after
    # it, or GitLab's CI user whose job token no vendor prefix matches, is withheld
    (f"{SENTINEL}: cloned ssh://git:{DB_PASSWORD}@github.com/o/r.git", DB_PASSWORD),
    (f"{SENTINEL}: CI cloned https://gitlab-ci-token:{OPAQUE}@gitlab.example.test/o/r.git", OPAQUE),
    # #446: the scheme is read from where its run starts, so text written against it hides nothing
    (f"{SENTINEL}: it printed {'some-words-' * 10}https://u:{OPAQUE}@host/x", OPAQUE),
    (f"{SENTINEL}: it printed url_https://u:{OPAQUE}@host/x", OPAQUE),
], ids=["postgres", "clone-url", "markdown-link", "git-with-password", "gitlab-ci-token",
        "a-long-run-before-the-scheme", "an-underscore-before-the-scheme"])
def test_the_password_of_a_url_in_the_agents_message_is_withheld_and_the_body_says_so(
        repo: Path, tmp_path: Path, said: str, secret: str):
    """At 620bb577 the password was quoted; `scrub_credentials` would have dropped it with nothing
    in its place, so the body could not say it withheld anything. A markdown link's destination is
    kept raw by `_neutralised`, so a scrub after it would miss the third. The host left after the
    marker must notify nobody."""
    quote = _assert_withheld_and_said(_opened(repo, tmp_path, _Says(said)), secret)
    assert _names_read(quote) == [], f"a name in the withheld URL is read: {quote}"


# ── criterion 1: "the body says it was redacted" — the platform's own sentence stays true ───────

def test_the_claim_above_the_quote_says_credentials_in_it_are_withheld(repo: Path, tmp_path: Path):
    """At 620bb577 the claim read "This is the implementing agent's own account, as it wrote it.":
    false once a credential in it is shown as the marker."""
    body = _opened(repo, tmp_path, _Says(f"{SENTINEL}: did the work"))
    claim = _section(body)[1]
    assert CLAIM_WORDS in claim, f"the row after the heading is not the claim: {claim!r}"
    assert WITHHELD_CREDENTIAL in claim, f"the claim names no withholding: {claim!r}"


# ── criterion 1, for later passes: each pass line ───────────────────────────────────────────────

def _pass_line_after_a_ci_repair(repo: Path, tmp_path: Path, said: str) -> tuple[str, str]:
    """Drive a CI repair that pushed, as the later-pass tests do, and return the body the forge
    holds and the render of its one pass line."""
    card_says._pr_branch(repo)
    runner, forge = _repairing(repo, tmp_path, _Repairs(said))
    runner.repair_ci("#9", "CI failed: test_x", pr_url=PR)
    body = forge.opened["body"]
    rows = _pass_rows(body)
    assert len(rows) == 1, f"the CI repair added no pass line — wrong case: {rows}"
    return body, _rendered(rows[0])


@pytest.mark.parametrize("said, secret", [
    (f"{SENTINEL}: pushed with GH_TOKEN={GITHUB_TOKEN} and CI is green", GITHUB_TOKEN),
    (f"{SENTINEL}: called it with Authorization: Bearer {JWT} and it answered", JWT),
    (f"{SENTINEL}: the job reads postgres://app:{DB_PASSWORD}@db:5432/app now", DB_PASSWORD),
], ids=["github-token", "bearer-jwt", "postgres"])
def test_a_credential_in_a_later_passs_words_is_withheld_and_the_body_says_so(
        repo: Path, tmp_path: Path, said: str, secret: str):
    """At 620bb577 `_pass_words` folded the pass's final message, cut it at
    `AGENT_PASS_WORDS_MAX` and neutralised it, and nothing withheld a credential: the pass line
    carried it."""
    body, row = _pass_line_after_a_ci_repair(repo, tmp_path, said)
    assert secret not in body, f"the credential is in the pass line as written: {_pass_rows(body)}"
    assert secret not in html_lib.unescape(_rendered(body)), (
        f"the credential is in the pass line as rendered: {row}")
    assert WITHHELD_CREDENTIAL in _shown(row), f"the pass line does not say so: {row}"
    assert SENTINEL in _shown(row), f"the pass's own words did not reach its line: {row}"


def test_a_credential_cut_by_the_pass_lines_200_characters_is_withheld_whole(
        repo: Path, tmp_path: Path):
    """A token that starts 10 characters before the cut: cut first, its head is too short for any
    shape to match, and the line published `ghp_q7SECR` — measured at 620bb577, where nothing
    withheld it at all. Withholding before the cut leaves none of it."""
    start = AGENT_PASS_WORDS_MAX - 10
    lead = SENTINEL + " " + "a" * (start - len(SENTINEL) - 2)
    said = f"{lead} {GITHUB_TOKEN} was the token used"
    assert said.index(GITHUB_TOKEN) == start, "the token does not straddle the cut — wrong case"
    head = GITHUB_TOKEN[:10]  # what a cut before the withholding keeps: `ghp_q7SECR`
    body, row = _pass_line_after_a_ci_repair(repo, tmp_path, said)
    assert head not in _shown(row), f"the head of a token the cut split is in the pass line: {row}"
    assert head not in html_lib.unescape(_rendered(body)), "the token's head is in the body"


def test_a_secret_of_this_process_that_spans_lines_is_withheld_from_the_quote_and_the_pass_line(
        repo: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A key the process holds (`_SECRET_NAME` names `…KEY_CONTENT`, as the GitHub App key is
    passed) is a value with newlines: matched line by line, or after the pass line's whitespace
    fold, it is never found whole. At 620bb577 its three lines were quoted, and folded onto the
    pass line."""
    monkeypatch.setenv("SOME_APP_KEY_CONTENT", PEM)
    said = f"{SENTINEL}: signed with\n{PEM}\nand it verified"

    (tmp_path / "opened").mkdir()
    opened = _opened(repo, tmp_path / "opened", _Says(said))
    quote = _rendered("\n".join(_quoted_block(opened)))
    assert KEY_BODY not in opened and KEY_BODY not in html_lib.unescape(_rendered(opened)), (
        f"the key is quoted: {_quoted_block(opened)}")
    assert WITHHELD_CREDENTIAL in _shown(quote), f"the quote does not say so: {quote}"

    body, row = _pass_line_after_a_ci_repair(repo, tmp_path / "repaired", said)
    assert KEY_BODY not in body and KEY_BODY not in _shown(row), f"the key is on the pass line: {row}"
    assert WITHHELD_CREDENTIAL in _shown(row), f"the pass line does not say so: {row}"


# ── "Plain prose is quoted unchanged" ───────────────────────────────────────────────────────────

#: Each a near miss of a shape the withholding reads: the scheme word with no value, a variable
#: reference where a value would stand, a word too short to be a header's value, a prefix named but not used, an address with no userinfo.
NEAR_MISSES = [
    "a Bearer header",
    "the Bearer credential every route accepts",
    "Bearer authentication",
    'curl -H "Authorization: Bearer $GH_TOKEN"',
    'curl -H "Authorization: Bearer $GH_TOKEN_2"',          # a variable whose name has the mark
    "send an Authorization: Bearer token with it",
    "- Authorization: handled centrally in middleware.py",   # a word, not a scheme (review on 28e5da94)
    "Authorization: see docs/authorization.md for details",
    # review on 5fe330d2: an English word after a named scheme, and a short value with a digit
    "Authorization: Basic authentication is kept for the legacy API",
    "Authorization: token validation now happens in middleware.py",
    "Authorization: token v2 only",
    "Authorization: Basic username/password pairs are refused now",  # review on cfe48e02
    "Authorization: requires OAuth2.0 scopes on every route",  # a word, not a scheme, before a mark
    "Authorization: Basic username=admin is refused",  # an `=` inside prose is no padding (review on 34209477)
    # #198: no scheme — a word with a digit under 16 characters, and a long word with no digit
    "Authorization: OAuth2.0 is required",
    "Authorization: authenticationMiddleware decides it",
    # #198: a secret-named name with no value after it, a variable where the value would stand, a
    # value with no credential's mark, and SigV4's Credential (a key id and a scope, no secret)
    "password= is required",
    "password: required for login",
    "export OPENAI_API_KEY=$OPENAI_API_KEY",
    "X-Api-Key: required on every call",
    "token_env: ADO_FOR_THIS_CLIENT",
    "X-Amz-Credential=AKIDEXAMPLE/20261021/us-east-1/s3/aws4_request",
    # review of PR #445: a secret-named value is read to its natural end, `$`, `(`, `:` and `)`
    # included — so a variable or a command whose name has a mark, a link, and a closing `)` or a
    # full stop after a value with no mark stay prose
    "export OPENAI_API_KEY=$OPENAI_API_KEY_2",
    "TOKEN=$(cat ~/.token2)",
    "the token: https://docs.example.test/auth2 explains it",
    "the login form (password: required).",
    'password: "required for login"',
    # review of PR #445: a backtick opens a value only when a value starts after it, so a code span
    # naming a variable, or a span's closing backtick after a name, stays prose
    "set `API_KEY` in your env",
    "the `password:` field takes 12 characters",
    "set `TOKEN=` in step 2 of `setup`",
    # #198: the presigned URL's parameter named, and a value too short to be a signature
    "the SDK appends X-Amz-Signature= to the query string",
    "X-Amz-Signature=deadbeef is too short to be one",
    "Digest authentication sends a response= field",
    "ghp_ is the prefix of a personal token",
    "sk-learn",
    "https://octocat.github.io/x",
    "https://github.com/@octocat",
    "a@b.com",
    "git@github.com:o/r.git",
    "ssh://git@github.com/o/r.git",                         # `git` is never a credential
    "postgres://db:5432/app",
    "see #12, @ann and foo_bar in x.py",
]


@pytest.mark.parametrize("prose", NEAR_MISSES)
def test_plain_prose_is_quoted_exactly_as_before(repo: Path, tmp_path: Path, prose: str):
    """Green at 620bb577 by design: a preservation property cannot be red before the change. It
    holds the withholding to credentials — the mutation plan's cuts that loosen the bare-`Bearer`
    condition, admit `$` to a value, or drop the userinfo's `@` turn it red. The quote is the
    neutralised message, row for row, and the pass line its neutralised fold."""
    said = f"{prose}\n\nand {prose} again"
    expected = [f"> {machine._neutralised(line)}" if line.strip() else ">"
                for line in said.splitlines()]
    assert _quoted_block(_opened(repo, tmp_path, _Says(said))) == expected

    words = machine._pass_words(AgentRunResult(ok=True, summary=said))
    assert words == machine._neutralised(" ".join(said.split())), words


# ── a secret after a flag, and a shared-access signature ────────────────────────────────────────

FLAG_VALUE = "Madeup" + "9value" + "Zz"


@pytest.mark.parametrize("before, after", [
    ("tool --password ", " --port 8080"),
    ("tool --passwd ", ""),
    ("tool --token ", " done"),
    ("tool --api-key ", ""),
    ("tool --client-secret ", ""),
    ("tool --secret-access-key ", ""),
    ("tool --secret '", "' --verbose"),
    ('tool --db-password "', '" --verbose'),
    ("docker login -u ana -p ", " registry.example.test"),
    ("az login --service-principal -u ana -p=", " --tenant t"),
    ("sshpass -p ", " ssh ana@host.example.test"),
])
def test_a_secret_given_after_a_flag_is_withheld_and_the_rest_of_the_line_stays(before, after):
    assert model.scrub_credentials(before + FLAG_VALUE + after) == (
        before + WITHHELD_CREDENTIAL + after)


@pytest.mark.parametrize("said", [
    "tool -p 8080",
    "docker run -p 8080:8080 app",
    "mkdir -p build/v2/output-files",
    "docker login ghcr.example.test && docker run -p 8080:8080 app",
    "ssh login@host.example.test -p 22022",
    "tool --token-file /run/tokens/file2.txt",
    "tool --max-tokens 120000000",
    "tool --password-stdin registry2.example.test",
    "tool --token --output=Results2",
    "tool --secret id=npmrc2,src=.npmrc",
    "tool --token $FORGE_TOKEN_2",
    "the --password flag is required",
])
def test_a_flag_that_gives_no_secret_is_left_as_written(said):
    assert model.scrub_credentials(said) == said


@pytest.mark.parametrize("piece", ["--token-", "login ", "-", "sshpass -p ", "?sig="])
def test_flags_and_signatures_are_searched_in_time_linear_in_their_size(piece):
    linear(model.scrub_credentials, lambda n: piece * (n // len(piece)), 50_000)


def test_the_signature_of_a_shared_access_address_is_withheld_and_the_address_stays():
    signature = "Mad3up" * 6 + "%2Fsig%3D"
    address = "https://files.example.test/box/proof.log?sv=2026-01-01&sig=" + signature + "&sp=r"

    assert model.scrub_credentials(address) == address.replace(signature, WITHHELD_CREDENTIAL)
    assert model.scrub_credentials("?sig=short123") == "?sig=short123"
