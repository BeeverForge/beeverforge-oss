# The client contract suite — checking a front end against a release

A front end built on BeeverForge's API — the default panel, or a screen of your own — can prove,
against a given release, that it and the API still agree. You declare what your client uses in a
small manifest. The suite asks a running API for each of those things and holds every answer to
what the release promises. It ships in the package, and the core's own tests hold the default
front end to it, so it is the same test the default front end has to pass.

```bash
beeverforge conformance-client http://localhost:8787 --manifest my-client.json --token-env MY_TOKEN
```

```
CONFORMANT — acme dashboard: 4 route(s) and 2 event kind(s) hold against http://localhost:8787, 5 answer(s) asked
```

Before that last line it says what became of the event stream (section 3):

```
STREAM  4 event(s) read; resumed: 3 of the 3 after the first came again, 2 replayed event(s) compared
```

The suite only reads. It calls the typed reads your manifest names (the `GET` routes whose answer
declares a model) and opens the event stream. A route that writes and a file are checked against
the description and never called, and so are the other streams and the sockets, so a run against a
production deployment changes nothing in it.

## 1. The manifest: what your client uses

```json
{
  "schema": "beeverforge.client/1",
  "client": "acme dashboard",
  "routes": [
    {"method": "GET", "path": "/api/v1/whoami", "fields": ["display", "scopes"]},
    {"method": "GET", "path": "/api/v1/budget", "fields": ["summary", "rows.state"]},
    {"method": "POST", "path": "/api/act/{name}"},
    {"method": "WS", "path": "/api/product/stream"}
  ],
  "events": [
    {"kind": "said", "fields": ["text"]},
    {"kind": "ended"}
  ]
}
```

- `routes` are the routes your client calls, written as the contract's table writes them
  ([the front-end API](the-front-end-api.md), section 3): the method (`WS` for a socket) and the
  path with its `{parameters}`.
- `fields` are the fields of a route's answer your client reads. A dotted name reads into an
  object, and a list's items are read through, so `rows.state` is the `state` of each row. A field
  counts only if the model declares it. A key the API happens to send and no model names is not one
  a release promises to keep.
- `events` are the event kinds your client branches on, and the fields of their `data` it reads, as
  [`events.schema.json`](events.schema.json) names them.

A key the suite does not read, a method it does not know or an empty manifest is refused in one
sentence, exit 2. A key that is silently ignored would be a client that thinks it declared
something it did not.

## 2. What the suite checks

| rule | what fails it |
|---|---|
| `client.reachable` | the address does not serve the API's description at `/openapi.json` |
| `client.release` | the API runs another release than the suite's (the finding names both and the `pip install` that matches) |
| `client.credential` | the deployment asks for a credential and none was given, or the one given is refused (exit 2: the run's configuration, not the API's answer) |
| `client.dependency` | `whoami` answered `503`: a dependency the API needs (the identity provider, the durable engine) cannot answer right now, so nothing was held (exit 1: the deployment's state, not a bad secret) |
| `client.refusal-401` | no credential, or one nobody issued, is not the contract's `401 {"detail": "unauthorized"}` |
| `client.route` | a route the manifest names is not a route of the API, or not with that method |
| `client.field` | a field the manifest names is not one the route's answer declares |
| `client.event`, `client.event-field` | an event kind no stream of the release sends, or a field its data does not declare |
| `client.answer-status` | a read answered a status its description does not name, beyond the `401`, `403` and `503` the contract names for every route |
| `client.answer-model` | a read said yes with a body that is not the release's model for it |
| `client.refusal-by-name` | a read refused without a `detail` sentence |
| `client.stream` | `/api/v1/events` is not served, does not answer as an event stream, ends, or goes silent with no keepalive |
| `client.stream-envelope` | a frame is not the envelope of [`events.schema.json`](events.schema.json), or its `id:` line is not the envelope's `id` |
| `client.stream-order` | a connection's ids do not grow |
| `client.stream-resume` | a reconnect with `Last-Event-ID` sends an event at or before that id, or two reconnects from the same history disagree |

A route named in the manifest that is a deprecated alias passes, with a `NOTE` naming its
`/api/v1/` address. The run exits 0 when nothing is broken, and 1 otherwise, after listing every
finding. A `client.credential` finding exits 2 instead, as an option the suite cannot use does: a
credential missing or refused (`401`) is the run's configuration, so a CI job can tell a
misconfigured secret from a client that no longer conforms. A `503` from `whoami` is not a refused
credential: it is `client.dependency`, exit 1, and says to run again when the deployment answers.

**The parameters.** `--param project=acme` fills a route's `{project}` and any query parameter its
description declares by that name. A path parameter you do not fill is a name no deployment holds,
so a read that takes a project answers its refusal, and the refusal is what is checked. Fill them
to have the success bodies checked as well.

**The credential.** `--token-env` names the environment variable that holds the credential. The
credential itself is never an argument, so it never reaches a process list or a CI log. Without
one, the deployment must answer without one: the suite says the 401 was not checked, and against a
deployment that asks for one it fails `client.credential`, exit 2, as it does with a credential
the API refuses.

## 3. The event stream

Every run opens `GET /api/v1/events`, whatever the manifest names, up to four times:

1. without an id, to hold each frame to the envelope and the ids to their order;
2. resumed from the last id it gave, where nothing at or before it may come again;
3. resumed from the first id it gave, where what came after it comes again;
4. resumed from the first id of that replay: the two replays must give the same events.

Each connection ends after 50 events, at the first keepalive after an event, after three keepalives
with none, or after 10 seconds. A server that sends nothing at all, not even a keepalive, is cut by
the 10 second read timeout and fails `client.stream`.

**The `STREAM` line says what was checked, and a part that was not checked is not a finding.** The
suite cannot make events happen, so read the line:

- `nothing to stream`: no event arrived, so the envelope, the order and the resume were not checked;
- `loss on resume not checked`: fewer than two events could be replayed;
- `resume not checked: … resync`: the server no longer held the id it had just given;
- `not checked: this credential may not open the event stream`: a credential confined to projects
  is refused the stream;
- `resumed: N of the M after the first came again`: on a server started for the run, N equals M.
  On a long-running one N may be less: a stream that has just opened is told how things stand under
  ids of its own, which no reconnect replays. So this count is reported and not judged, and a CI job
  that wants it judged runs against a fresh server.

## 4. Against a pinned release

The models a body is held to, and the event kinds, are those of the release the suite ships in. So
run the suite of the release your client pins, against an API of that release. The command is in
releases after 0.3.16; set `VERSION` to the release you pin. Either install that version:

```bash
pip install "beeverforge==$VERSION"
beeverforge conformance-client http://localhost:8787 --manifest my-client.json --param project=acme
```

or run it from the image the API runs, which carries the same package:

```bash
docker run --rm --network host -v "$PWD/my-client.json:/my-client.json:ro" \
  ghcr.io/beeverforge/beeverforge-worker:v$VERSION \
  beeverforge conformance-client http://localhost:8787 --manifest /my-client.json
```

The panel the image serves answers the API with or without the default front end turned on
(`BEEVERFORGE_DEFAULT_FRONT_END`), so a deployment that runs only your screens is checked the same
way.

### In CI

A job that starts the pinned image, waits until it answers, and runs the suite against it.
Upgrading is then one change, the version in `env:`, and the job says what the upgrade breaks
before your users find out:

```yaml
name: client contract
on: [pull_request]
jobs:
  contract:
    runs-on: ubuntu-latest
    env:
      BEEVERFORGE_VERSION: ${{ vars.BEEVERFORGE_VERSION }}   # the release your client pins
      CLIENT_TOKEN: ci-only-credential
    steps:
      - uses: actions/checkout@v4
      - name: start the API of the pinned release
        run: |
          docker run -d --name api -p 8787:8787 -e BEEVERFORGE_PANEL_TOKEN="$CLIENT_TOKEN" \
            ghcr.io/open-factory-digital/beeverforge-worker:v$BEEVERFORGE_VERSION \
            python -m beeverforge.cli serve --host 0.0.0.0 --port 8787
          for _ in $(seq 60); do curl -fs http://localhost:8787/healthz && break; sleep 1; done
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
      - run: pip install "beeverforge==$BEEVERFORGE_VERSION"
      - name: the client contract suite
        run: beeverforge conformance-client http://localhost:8787 --manifest my-client.json --token-env CLIENT_TOKEN
```

## 5. The default front end is held to the same suite

The default front end's manifest is read from the page the package ships each time it is asked
for (`beeverforge.conformance.front_end`), never written by hand. The routes are the addresses the
page calls, with the method each call names, and the event kinds are the ones it compares a frame's
`kind` with. So the page and the manifest cannot drift there.

**The fields are the exception: they are a list kept by hand beside the reader** (`FIELDS` and
`EVENT_FIELDS`), because the page reads a body through variables that a reading of its text cannot
follow. The core's tests check that each name still appears in the page's code, and the suite that
each is still declared by the model. A release that drops a listed field fails, naming it. A field
the page reads and the list does not name is not checked. Without `--manifest`, the command checks a
deployment against it. `python -m beeverforge.conformance.front_end` prints it, which is also a
worked example of the shape.

What cannot be read off the page's text is written so the run names it, never guessed: a call
whose method is not a string literal in its own options (`mfetch(u, o)`, `method: m`, `{...o}`)
has the method `?`, and an address whose route is itself a runtime value (`` `/api/${x}` ``) is
written `/api/${…}`. Each fails `client.route`, naming the call, the way a call to a route the
release does not have does. Only the reader may write them: in a manifest you write, the method
`?` and a path with `${…}` are refused like any method or path the suite cannot read, exit 2.

`tests/test_a_client_checks_itself_against_the_release.py` runs the suite with that manifest
against the app on every run of the core's suite: populated, holding nothing, and with a
credential. `tests/test_the_client_suite_runs_against_a_running_server.py` starts
`beeverforge serve` and runs the command against it over HTTP, the event stream included. A change
to the API that takes away something the page calls, or a field the list names, fails there.

## 6. What is not here

- **The sockets and the three older streams.** A socket in the manifest is checked as a route of
  the release. Its frames, and those of `/api/temporal/stream` and a job's log stream, are not
  opened; `/api/v1/events` carries the same events on the envelope.
- **A guarantee across a restart.** An id is good for the process that gave it; a reconnect the
  server cannot serve is answered with `resync`, and a client reads again.
- **What a route that writes answers.** Writes are checked against the description only. Calling
  them would change the deployment the suite runs against.
