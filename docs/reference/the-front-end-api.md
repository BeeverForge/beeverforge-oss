# The front end's API — what a screen built on BeeverForge may rely on

BeeverForge's core serves an API, and the panel is a **front end** on it: a page that uses this API
and nothing else (#561). The core serves no page itself. A deployment may run without the panel and
build screens of its own on the same API. This document is that API's contract: the credentials,
the refusals, every route, and the streams. To build a screen of your own, start with
[building-a-front-end.md](building-a-front-end.md).

The routes a release answers are published with it in
[integration-contract.json](integration-contract.json), which CI writes again from the code and
compares. The tables below are kept by hand beside it.

**A worked example.** [BeeverForge/beeverforge-panel](https://github.com/BeeverForge/beeverforge-panel)
is a whole front end built on this contract and nothing else: the panel the compose stack opens,
rebuilt in React ([ADR-0059](../adr/0059-the-react-panel-replaces-panel-html.md)) in a repository of
its own and served by an image of its own in front of the core. It copies
[`openapi.json`](openapi.json), [`events.schema.json`](events.schema.json) and
[`vocabulary.json`](vocabulary.json) at one commit of this repository, the one its
`contract/core-ref` names, and generates its types from them. It reads the server's words from
`GET /api/v1/vocabulary` and keeps no list of its own, keeps itself current from the streams of
section 4, and calls nothing section 3 does not list. A read or a word it needs and this API does
not publish is added here first, for any front end to read (ADR-0059 D5). Its README and its
`contract/README.md` say how it is built and how it moves to a newer core.

What the routes **answer** is checked by the client contract suite, which ships in the package:
`beeverforge conformance-client <address>` holds a client's manifest (the routes, fields and event
kinds it uses) against a running API, and reads the event stream. The core's own tests run it over
the manifest of a whole front end. [The client contract suite](the-client-contract-suite.md) is the
guide for a screen of one's own.

## 1. Credentials

**One credential, three ways to present it**, read in this order by every route and every stream:

| how | where it is used |
|---|---|
| `Authorization: Bearer <credential>` | `fetch` and any program |
| the `beeverforge_token` cookie (`__Host-beeverforge_token` when the panel is served over TLS) | a browser on the API's own origin |
| `?token=<credential>` | an `EventSource`, which cannot set a header |

**Put a credential in an address only where neither of the others can be sent.** An address is kept
where a header is not: by a proxy's log, a browser's history, a page's `Referer`. The core's own log
writes `token=***` in its place, and the same for what an invitation's link, a sign-in on its way
back and a preview's link carry; what stands in front of the core writes what it likes. On the API's
own origin the browser sends the cookie with an `EventSource` and a WebSocket by itself.

**Nothing configured means open.** With no credential configured on the deployment
(`BEEVERFORGE_PANEL_TOKEN(S)`, `BEEVERFORGE_PRODUCT_TOKEN(S)`, `BEEVERFORGE_BOARD_TOKEN(S)`, an
identity provider) every route
answers without one: the local-development posture, never the production one.

**Areas and roles.** A credential may act in the **floor** (the factory: jobs, boards, projects),
in the **product** area (the product role, its documents and attachments), or in both (an unscoped
credential), and holds roles out of `viewer`, `requester`, `product-owner`, `operator`, `approver`,
`admin` and `producer` (a machine handing a product over, refused every path but
[the handoff's](handoff.md#handing-a-handoff-over-the-api) and `whoami`). `GET /api/whoami` answers its areas and its `roles`, and each row of
`GET /api/v1/actions` carries the `role` it needs; a screen decides what to draw from those. The product area is every path under `/api/product/` and every catalogue row
named `product_*`; every other path under `/api/` is the floor, but for the reads section 3 marks
*every credential*, and with one read the product area makes too: `GET /api/board/{project}` for a
project with a product role, never with `?pr=` (#562).

**Confinement to projects.** A deployment may confine a credential to named projects (ADR-0057 D3):
`GET /api/whoami` answers `projects` sorted, or `null` when unconfined. Its acts stay on its
projects; a project outside answers as unregistered; a project-less or installation row is refused.
The lists (`/api/v1/projects`, `/api/v1/product/projects`, `/api/v1/jobs`,
`/api/v1/temporal/jobs`, `/api/v1/attention`, `/api/v1/inbox`, `/api/v1/decisions`,
`/api/v1/coordinator/messages`) and `/api/v1/audit` answer only its projects. The floor, the budget,
the costs, the streams and the sockets answer for its projects only and carry `confined_to` on the
answer or opening frame; the poller's `intake` and watchers carry only their rounds, with no pause
note. The health read and `/api/v1/events` answer 403 `confined`, and `GET /api/v1/may` without a
project answers every row refused. A socket or frame naming a project outside the confinement is
refused as one naming a project that does not exist, and a socket whose project leaves it at a
re-check closes `not_allowed`.

**How the deployment presents itself.** `GET /api/v1/whoami` may also carry the fields below. Each
is there only where the operator set it or the core knows it, and left out otherwise, never `null`.
They change what a front end draws and nothing else: **no field here takes a permission away or
gives one**, and every route answers as it did. To take something away from people, take the role
away. The settings are in [the configuration reference](configuration.md#the-environment).

| field | what it says |
|---|---|
| `not_offered` | the features not to draw here, a list of keys: `preview`, `register_project`, `engine_link`, `shell_remedy`. `not_offered` of `GET /api/v1/vocabulary` says what goes away with each. Ignore a key you do not know |
| `shell_remedy` | there when `not_offered` has `shell_remedy`: the sentence to draw in place of a remedy that names a command, because the people here cannot run one |
| `deployment_name` | what people call this deployment, to tell two open panels apart. `display` is the person's name, and `brand` of the vocabulary the panel's title |
| `return_to` | the page the panel is opened from: one absolute `http` or `https` address, the operator's. A request never chooses it |
| `logout_ends` | what `logout` ends: `this_session`, or `everywhere`. There whenever `logout` is not `null` |
| `theme` | the theme this person chose where they sign in: `system`, `light` or `dark` |
| `language` | the language they chose there, a BCP 47 tag such as `pt-BR` |

- **What an upgrade changes with nothing set.** A deployment with a sign-in page (`oidc`, or people
  registered by invitation) gains `logout_ends`, and with `oidc` also `language` where the token
  carries a `locale` the core can read: the core knows both, so neither waits for a setting. A
  deployment with no sign-in page and none of the settings answers the same bytes as before.
- **Which remedies name a command.** `cmd` of the floor read is a command and nothing else. The
  other sentences (the `detail` of a refusal, of a floor cause or of a health check) hold it in
  their text, most often between backticks and starting with `docker` or `beeverforge`, and no
  field marks them: look for it in the sentence before you draw it.
- **What Sign out ends.** The core's `/auth/logout` ends one session, the one it is asked from, with
  every identity provider: the person's other sessions go on, and so does the provider's own. So
  the core answers `this_session`. It answers `everywhere` only where the operator set
  `BEEVERFORGE_PANEL_LOGOUT_ENDS=everywhere`, and it cannot check that claim: it is true only where
  something in front of the core answers `/auth/logout` itself and ends the person's session
  everywhere. Set without that, it tells people they are signed out where they are not.
- **Where `theme` and `language` come from.** With `oidc`, from the `id_token`: `language` is its
  standard `locale` claim, and `theme` the claim `BEEVERFORGE_OIDC_THEME_CLAIM` names, because the
  standard has none. An identity provider somebody installs may set both on its `Subject`. The token
  rows and the people registered by invitation have neither.

**A card's relations on the board read.** Each card of `GET /api/v1/board/{project}` carries
`parent`, `children` and `depends_on`: refs only, `owner/name#3` for a card of another repository.
`depends_on` joins what the card's front matter names with the tracker's own blocking links.
`relations_read: false` means the tracker (or its token) could not answer for that card: `null` is
then unknown, not "none", and a list may be partial. `children_more: true` means there are more
children than listed (at most 100). The tracker is asked in bulk, never once per card:

| Tracker | Where the relations come from | Cost of a board read |
|---|---|---|
| GitHub Issues | `parent`, `subIssues` and `blockedBy` of each issue | one GraphQL query (2 points) per 100 cards and repository |
| Jira | the list's `parent`; a `parent in (…) OR key in (…)` search for the children and each card's `issuelinks` (`Blocks`, "is blocked by") | one search per 100 cards, more when the answer has more than one page |
| Azure DevOps | `Parent`, `Child` and `Predecessor` links of the work items | one batch read per 200 cards; with several repositories, one more per 200 linked items outside the board |
| local board | its own links and the card's front matter | none |

**A dashboard on another origin** is admitted by `BEEVERFORGE_PANEL_ORIGINS`, which names the
origins explicitly; a CORS preflight is answered without a credential, and the request after it is
gated like any other.

## 2. Refusals

Every refusal is JSON with a `detail` sentence — but for the framework's 422, whose `detail` is
the list of what it could not read:

| status | when | body |
|---|---|---|
| 401 | no credential, or one nobody issued | `{"detail": "unauthorized"}`, plus `"login": "<path>"` when the deployment's identity provider has a login page |
| 403 | a credential scoped away from the path's area | `{"detail": "this credential is scoped to <areas> and that is part of the <area>."}` |
| 403 | a confined credential on a whole-deployment read (the health read) or `/api/v1/events` | `{"detail": "<one sentence saying it is confined>", "code": "confined"}` |
| 503 | the identity provider cannot check anybody right now | `{"detail": "identity provider unavailable…"}` |
| 4xx from an action | a catalogued action refused what was asked | `{"detail": "<the action's own sentence>"}`; a production approval's 403 carries more, below |
| 4xx from a read | a read refused what was asked — a project it does not hold, a parameter past its declared bound; `openapi.json` names each status a read refuses with | `{"detail": "<the read's own sentence>"}` |
| 422 | a parameter or a body could not be read as the type the route declares (a `limit` that is not a number) | `{"detail": [{"loc": ["query", "limit"], "msg": "…", …}]}` — one entry per field; `openapi.json` names it `HTTPValidationError` |

A refusal from `POST /api/act/{name}` is the action's whole outcome — `ok`, `message`, `code`,
`data` and `detail` — and `data.reason` says why in a word a program branches on: the `code` itself
where nothing finer applies, or one of `bad_parameters`, `bad_ref`, `out_of_scope`,
`not_the_installations` (a credential scoped to an area, refused a row that changes the
installation), `not_role` (the credential lacks the role the row needs; `data.role` names it and
the sentence names it), `no_code_yet` (a row that needs the project's code, on a product that
started before its code), `engine_unreachable`, `raised`, `reported_nothing`, `memory_present`,
`archive_mismatch` and `archive_newer` (a project's memory moved between deployments, below),
`key_reused`, `key_in_flight`, `key_store_full` and `key_ambiguous` (a filing key, above), and
`unknown_action` for a name no action has.
`GET /api/v1/actions` lists, as `refusals`, every reason each action can answer. When the
deployment sets `BEEVERFORGE_PROD_FOUR_EYES` on, `approve_prod` and `promote` refuse the card's own
requester with `data.reason: four_eyes` and a card with no recorded requester the platform can
compare with `data.reason: requester_unknown`.

**A refused production approval says which refusal it is.** `approve_prod` and `promote` answer a
403 with `code: denied` through `POST /api/act/{name}` and through their own routes,
`POST /api/temporal/approve/{project}/{issue}` and `POST /api/promote/{project}/{issue}`, whose 403
carries the same body as the catalogue route (every other status of those two routes is
`{"detail": …}`). Read `data.reason`, never the sentence:

| `data.reason` | what it means | what a front end does |
|---|---|---|
| `sign_in_again` | the identity provider signs people in by redirect, and this sign-in does not prove who the person is within the approval window | offers "Sign in again", which opens the login with `?step_up=1`, then sends the approval again |
| `password_needed` | the person's own password was not sent, did not match, or was checked too long before the release was sent | asks for the person's password and sends the approval again with it as `proof` |
| `not_role` | the person may not approve here; `data.role` is `approver` | says so, and offers neither |

A refusal that is none of these carries the reason of its own (`four_eyes`, `requester_unknown`) or
`denied`, such as a person signed in with a token, who has no password to send: show `detail`. The
`step_up=1` text stays in the sentence of `sign_in_again` for front ends released before the word;
a new one reads `data.reason`.

**A product row's refusal is a refusal, not a 500.** When the product role declines a write on
purpose, a `product_*` row (and `card_close`, `card_remove`) answers with the role's own sentence as
`message`, and with the role's word in `data.refusal`:

| `data.refusal` | status | `code` |
|---|---|---|
| `not_yours` | 403 | `denied` |
| `not_found` | 404 | `not_found` |
| `not_waiting`, `already_closed`, `already_there` | 409 | `conflict` |
| `not_valid` | 400 | `invalid` |

**Filing a defect or a ticket with a key.** `product_file_defect` and `product_file_ticket` take
an optional `key`, 8 to 128 characters of `[A-Za-z0-9._:-]`; any other value is a 400 `invalid`
with reason `bad_parameters`. Without one the rows behave as before. A key belongs to the project
and the caller (`by.id`, or an anonymous caller's credential name). Sending the same row with the
same normalised parameters, the same caller and the same key again files nothing and answers the
first call's `ok`, message and `data.card`, with `data.repeat: true` (the first keyed call carries
`data.repeat: false`). The same key with different content is a 409 `conflict`, reason
`key_reused`, naming the card the key filed. A call that finds the key pending is a 409
`conflict`, reason `key_in_flight`, and does not wait.

A key is kept for 7 days and a project holds at most 10,000 live keys — a bound per project, not
per caller. At the bound a new keyed call is a 503 `unavailable`, reason `key_store_full`, files
nothing, and says the call may be sent without a key and when the oldest key expires; no key is
dropped early, and a repeat of a key already held still answers its card. A repeat after 7 days
files again. The key and its state live in one file per project under the product's state
directory; no text a person wrote is stored. A store or secret that cannot be read or written,
or a board that cannot be read while settling a cut-off filing, is a 503 `unavailable` before
anything is filed.

The card a keyed call files carries `filing_key: <HMAC-SHA256(filing secret, project | subject |
key)>` in its front matter, never the key itself; the secret is `BEEVERFORGE_FILING_KEY_SECRET`
from the credential store, or `filing.key` beside the registry made on first use. A key pending
past its write bound is settled by reading the board for that proof: one card is answered as a
repeat, none drops the record and files, and the same proof on more than one card is a 409
`conflict`, reason `key_ambiguous`, naming every card it matches and filing nothing.

**`data.refusal` has two meanings, and `ok` says which.** On an answer with `ok: false` from the
rows above it is the product role's word, one of the table's. On an answer with `ok: true` from
`card_create`, `card_edit` and `card_check` it is what pickup's spec gate would say about the card:
`""` when pickup would take it, the gate's sentence when it would not. No row answers both — the
three card rows never render a product write, and a product write's answer carries the word only
when it is not ok — so a program reads the word when `ok` is false and the verdict when it is true.

`data.reason` stays the code, so the list of reasons above is unchanged. Only a write the product
role tried and that did not happen — the board unreadable when the role reads it, the forge down —
answers 500 `failed`; the row's own card check, which runs first, still answers a board it cannot
read as 409 `conflict` (a known limitation,
#969). A 500 `failed` from
one of these rows that writes, or from `product_refine_card`, `product_align_card`,
`product_break_down`, `product_baseline` and `product_answer` (which the worker runs), carries
`data.reference`, and the panel's log line for that failure carries the same `reference=…` — for a
write the role reported, the `BEEVERFORGE_PRODUCT_FAILURE_ANSWERED` line. So does a 500 `failed`
from the rows that only read or converse: `product_pending`, `product_needs_action`, `product_say`
and `product_queue`. A row whose implementation raised answers `code: "failed"` with
`data.reason: "raised"`, and its `data.reference` names the `action … raised` log line.

**`product_answer` says whether the staged write happened (#187).** An approval whose write the
product role refused answers the table's code for its word (403, 404, 409 or 400), with the role's
sentence and the word in `data.refusal`; one whose write broke answers 500 `failed`, with the
sentence the person heard — "something broke", or for a breakdown whose engine did not answer,
that the breakdown did not begin — and a `data.reference`. An approval answers `ok: true` with
`data.outcome: "done"` when the write was made, and in one case where it was not: a write that
waited for the product's other writes and did not get its turn (#269) is staged again as it was,
and the answer is `ok: true`, `data.outcome: "done"`, with the role's sentence telling the person
nothing was recorded and to ask again — their next yes finds the proposal and writes it. A
rejection answers `ok: true` with `data.outcome: "rejected"`. A page with that conversation open
is then sent a `staged` frame saying what still waits there, whichever client answered.

**A reload finds the question by `asked`.** In `history` and `earlier`, the turn that asked about
the proposal waiting for the person reading carries `asked`, its token: draw the two buttons on the
turn whose `asked` equals `staged.token` (with `earlier`, the `staged` last received). No other turn
carries it, and none does once the proposal was answered, replaced or lapsed. A turn that recorded
nothing of what it asked carries none either: draw the buttons under the conversation, as before,
and do not look for the question by its words. A live `reply` says the same in `options.token`; when
it comes, it takes the place of an older turn's `asked` with that token.

**`product_agenda` lists what waits for the person asking**, in `data.items`; `kind` says what each
is. A `proposal` is one of their own waiting for their yes, in the room or in a conversation of
theirs: `text`, `since` (when it was put to them), `thread` with `at` and `session` (which
conversation it opens) and `subject`, its id. One with a `token` is answered with `product_answer`
and carries, for its own `token`, the fields a `staged` frame carries (`token`, `approve`,
`reject`, `proposal`, and `batch` when it is one);
one without has no button and no act, and is agreed by saying so in its conversation, which its
`said` line says. A private conversation's proposal is listed to its owner alone, an admin
included. An `import` is something the newest import left open. A question the requester had
already answered in [the handoff](handoff.md#importing-a-handoff) stays listed until its
requirement is accepted or, with no requirement, until the import's review ends: its `what` holds the question and then the answer, its `said` asks for a confirmation, and
it also carries `answer` and, when the day is known, `answered_at`, for a front end that draws them
apart. `answer` is text from the imported folder, on one line and cut at 300 characters; `what` cuts
it at 200. A `requirement` is one written and not yet accepted or dropped, listed to whoever's yes
settles it, with `number`, `title`, `status` and `came_from_the_code`. A list that could not be
read is said in `data.unread`, and is never an empty one.

A socket is refused before it is accepted: the upgrade is answered with a 403 and closed with code
**1008** for a refusal, **1011** when nobody could be judged.

## 3. Routes

Every route under `/api/`. **Area** is the area a scoped credential must hold; "every credential"
means any credential the deployment issued.

<!-- routes:start -->
| method | path | area | what it is |
|---|---|---|---|
| POST | `/api/act/{name}` | floor; a `product_*` row: product | run one catalogued action: `{"params": {...}}` |
| GET | `/api/actions` | floor | deprecated alias of `/api/v1/actions` |
| GET | `/api/address` | floor | deprecated alias of `/api/v1/address` |
| GET | `/api/attention` | floor | deprecated alias of `/api/v1/attention` |
| GET | `/api/audit` | floor | deprecated alias of `/api/v1/audit` |
| GET | `/api/board/{project}` | floor; product, for a project with a product role and without `?pr=` | deprecated alias of `/api/v1/board/{project}` |
| GET | `/api/budget` | floor | deprecated alias of `/api/v1/budget` |
| GET | `/api/coordinator/messages` | floor | deprecated alias of `/api/v1/coordinator/messages` |
| GET | `/api/decisions` | floor | deprecated alias of `/api/v1/decisions` |
| GET | `/api/factory/{project}` | floor | a project's cockpit: harness, credentials, links |
| GET | `/api/floor` | floor | deprecated alias of `/api/v1/floor` |
| GET | `/api/floor/{project}` | floor | deprecated alias of `/api/v1/floor/{project}` |
| GET | `/api/inbox` | floor | deprecated alias of `/api/v1/inbox` |
| GET | `/api/jobs` | floor | deprecated alias of `/api/v1/jobs` |
| POST | `/api/jobs` | floor | start a local job (the `start` action) |
| GET | `/api/jobs/{project}/{issue}/detail` | floor | deprecated alias of `/api/v1/jobs/{project}/{issue}/detail` |
| GET | `/api/jobs/{project}/{issue}/events` | floor | one run's log |
| GET | `/api/jobs/{project}/{issue}/stream` | floor | one run's log as it is written (stream, section 4) |
| GET | `/api/loops/{project}` | floor | deprecated alias of `/api/v1/loops/{project}` |
| GET | `/api/messages/{project}` | floor | deprecated alias of `/api/v1/messages/{project}` |
| POST | `/api/messages/{project}/answer` | floor | a person's answer to a question the factory asked |
| POST | `/api/messages/{project}/suggestion` | floor | a person's yes to the one action the tech-lead proposed |
| GET | `/api/metrics` | floor | deprecated alias of `/api/v1/metrics` |
| GET | `/api/preview/{project}/{unit}` | every credential | one unit's preview, and a key into it; deprecated alias |
| POST | `/api/preview/{project}/{unit}/own_shape` | every credential | let a preview run its change's own shape |
| POST | `/api/preview/{project}/{unit}/rebuild` | every credential | build a preview again from its pull request's head |
| POST | `/api/preview/{project}/{unit}/start` | every credential | start a preview |
| POST | `/api/preview/{project}/{unit}/stop` | every credential | take a preview down, its logs kept |
| GET | `/api/product/projects` | product | deprecated alias of `/api/v1/product/projects` |
| WS | `/api/product/stream` | product | the conversation with the product role (stream, section 4) |
| GET | `/api/product/{project}/attachments` | product | deprecated alias of `/api/v1/product/{project}/attachments` |
| POST | `/api/product/{project}/attachments` | product | keep one file for a message, as the person's draft until a message they send carries it |
| POST | `/api/product/{project}/handoff` | product, the `producer` role | a handoff `.zip` as the body, into the product's import inbox; answers its reference ([handoff](handoff.md)) |
| POST | `/api/product/handoff/check` | product, the `producer` role | a handoff `.zip` as the body; the verdict and findings, nothing kept |
| GET | `/api/product/{project}/attachments/{ident}` | product | a file sent in one of the person's conversations, or one they attached there and have not sent |
| GET | `/api/product/{project}/documents` | product | deprecated alias of `/api/v1/product/{project}/documents` |
| GET | `/api/product/{project}/documents/file/{path:path}` | product | one of the product's documents, as it is |
| GET | `/api/product/{project}/search` | product | deprecated alias of `/api/v1/product/{project}/search` |
| GET | `/api/product/{project}/system` | product | deprecated alias of `/api/v1/product/{project}/system` |
| GET | `/api/projects` | floor | deprecated alias of `/api/v1/projects` |
| POST | `/api/projects` | floor | add a project — the `project_add` action, so the administrator's alone; an address it cannot register as written is a 422 |
| POST | `/api/projects/{name}/enabled` | floor | turn a project's pickup on or off |
| POST | `/api/projects/{name}/rounds` | floor | turn a project's scheduled rounds on or off, leaving its pickup as it is — the `project_set_rounds` action |
| GET | `/api/projects/{name}/memory` | floor | what the product role remembers about a project, streamed as one archive and left nowhere on the server — the `project_memory_export` action |
| POST | `/api/projects/{name}/memory` | floor | an archive sent as the body, restored into the project — the `project_memory_import` action |
| POST | `/api/projects/{project}/scan` | floor | read a project's queue now, without waiting for the next tick |
| GET | `/api/promote/{project}/{issue}` | floor | deprecated alias of `/api/v1/promote/{project}/{issue}` |
| POST | `/api/promote/{project}/{issue}` | floor | release a local job to production |
| WS | `/api/stream` | floor | what changed, as it changes (stream, section 4) |
| POST | `/api/temporal/act/{project}/{issue}` | floor | a person's decision on a parked job |
| POST | `/api/temporal/approve/{project}/{issue}` | floor | the production approval, sent to the parked job |
| GET | `/api/temporal/jobs` | floor | deprecated alias of `/api/v1/temporal/jobs` |
| POST | `/api/temporal/jobs` | floor | start a durable job (the `start` action) |
| GET | `/api/temporal/stream` | floor | the durable jobs' state as it changes (stream, section 4) |
| GET | `/api/v1/actions` | floor | the catalogue of actions this deployment can be asked to do |
| GET | `/api/v1/preview/{project}/{unit}` | every credential | one unit's preview, and a key into it |
| GET | `/api/v1/address` | floor | how a repository address would be read, before a project is added |
| GET | `/api/v1/attention` | floor | the jobs that need a person |
| GET | `/api/v1/audit` | floor | the durable audit records: who asked the factory to do what, allowed or refused, filtered by `actor`, `action`, `project`, `outcome`, `since` and `until`, at most `limit` (1 to 1000, default 100) — the same filters and bound as `beeverforge audit` |
| GET | `/api/v1/board/{project}` | floor; product, for a project with a product role and without `?pr=` | a project's board, as its tracker holds it |
| GET | `/api/v1/budget` | floor | the API budget of the trackers this deployment reads |
| GET | `/api/v1/card/{project}/{issue}/requester` | floor | who asked for one card, from the record the core kept when it opened it |
| GET | `/api/v1/cards/{project}/{ref}` | floor; product, for a project with a product role | one card as the board's drawer reads it — no board, no other card, and its comments counted rather than inlined |
| GET | `/api/v1/cards/{project}/{ref}/comments` | floor; product, for a project with a product role | one page of a card's comments, by `cursor` and `limit` |
| GET | `/api/v1/coordinator/messages` | floor | the tech-lead's recent narrated updates |
| GET | `/api/v1/decisions` | floor | every job parked on a person's decision, with its question and options |
| GET | `/api/v1/events` | floor | every event the four streams push today, as one typed, resumable stream (stream, section 4) |
| GET | `/api/v1/floor` | floor | whether the factory is working, for every project |
| GET | `/api/v1/floor/{project}` | floor | whether the factory is working, for one project |
| GET | `/api/v1/health` | floor | the factory's state for a monitor: the overall status, the factory's checks and the same checks for every project, each `ok`, `warn`, `fail` or `unknown` with its value, threshold and since when — every check in [`health.md`](health.md) |
| GET | `/api/v1/inbox` | floor | what needs a person right now, in one shape for every channel |
| GET | `/api/v1/jobs` | floor | the local jobs |
| GET | `/api/v1/jobs/{project}/{issue}/detail` | floor | one job's briefing: runtime, cost, pull request, why it is where it is, and the whole reason of one that failed (below) |
| GET | `/api/v1/loops/{project}` | floor | everything the agents are still waiting on |
| GET | `/api/v1/messages/{project}` | floor | what the factory has said to a project, and what it waits to hear |
| GET | `/api/v1/may` | every credential | what this caller may do on a project, on one card of it, in its room or on a question that waits, from the one admission function `perform` asks |
| GET | `/api/v1/metrics` | floor | spend by period, model, harness and role; each entry of `runs` says in `cost_reported` whether its cost was reported |
| GET | `/api/v1/product/projects` | product | the projects that have a product role |
| GET | `/api/v1/product/{project}/attachments` | product | what a message may carry, before a file is sent; for a conversation the query names (`room`, `session`), also the `files` sent in it, each `{id, name, type, size, filed}`, where `filed` is the path a person filed it to in the context repository and `""` when nobody did |
| GET | `/api/v1/product/{project}/documents` | product | the product's documents as their ingestion found them |
| GET | `/api/v1/product/{project}/guidelines` | product | the project's own guidelines: the documents its manifest names in `docs.guidelines`, each with its text, and the commit they were read at (below) |
| GET | `/api/v1/product/{project}/search` | product | one product's published knowledge, searched with `q` and `limit`, in the product owner's ranking — a blank `q` finds nothing, a `q` past its declared length is a 400, and a project with no product role is the same 404 an unknown project is |
| GET | `/api/v1/product/{project}/system` | product | one product's system layer as its context repository publishes it — components, links, interfaces and their operations, databases, queues, infrastructure, decision records and what could not be derived, every entry cited, names and never a value; `state` says `published`, `not-published` or `unreadable` with `why`, and the map's fields are null unless it was read; a project with no product role is the same 404 an unknown project is |
| GET | `/api/v1/projects` | floor | the projects this deployment runs |
| GET | `/api/v1/promote/{project}/{issue}` | floor | what the production approval asks: the version, the bumps, the approvers |
| GET | `/api/v1/tasks/{project}` | floor | a project's tasks that went badly between `since` and `until` (the last 30 days when not named), each with why: a repair pass, a park, resumption or adjustment, a review that judged nothing, or a cost at or above `min_cost`; filtered by `reason` and `min_repairs`, paged by `cursor` and `limit` (below) |
| GET | `/api/v1/tasks/{project}/{ref}` | floor | one task's records: attempts, parks, reviews with the criteria each recorded, gate results and pull request (below) |
| GET | `/api/v1/temporal/jobs` | floor | the jobs, live, from the durable engine |
| GET | `/api/v1/version` | every credential | which version this deployment runs and the typed reads it serves; for a credential that reaches the floor, the image and every add-on installed into it too (below) |
| GET | `/api/v1/vocabulary` | every credential | the words the server owns, and the name this deployment gives its panel (below) |
| GET | `/api/v1/whoami` | every credential | who this credential is, and which areas it may act in |
| GET | `/api/whoami` | every credential | deprecated alias of `/api/v1/whoami` |
<!-- routes:end -->

**Confined lists.** A list answers its bare JSON array when unconfined; a confined caller receives
`{"items": [...], "confined_to": ["<project>", …]}`. The floor, the budget, the costs and each
stream's first frame carry `confined_to` the same way; without it the server is too old to confine.
A project outside is the unregistered 404; an unreadable registry refuses a confined caller's figures, streams, lists
and paths with a 503. The engine's job list is cut to the confinement before its limit, so other
projects' newer jobs never push a confined caller's out of a list, the floor or the engine stream.

**The audit read.** `GET /api/v1/audit` (and its unversioned alias) lists the durable records
`POST /api/act/{name}` writes on every call — including refusals — from the deployment's metrics
store, oldest first, at most `limit` (1 to 1000; default 100) newest matches. `actor` matches an
actor id or display, `action` one action, `project` one project, `outcome` is `ok`, `refused` or a
refusal code or reason, and `since`/`until` are inclusive ISO-8601 bounds; a malformed filter is a
400 in one sentence, and a store that cannot be read is a 503. A credential scoped away from the
floor is refused there by name, and so is one that does not hold `operator` (or `admin`, which
implies it) deployment-wide: a `viewer`, an `approver`, or a person granted `operator` on single
projects only ([ADR-0057](../adr/0057-who-may-act-is-one-decision-and-a-production-approval-is-a-person.md) D3).
`beeverforge audit`, on the host, reads the same function with the same options.
A confined credential reads the records of its projects only, with `confined_to`. A refusal for a
project outside a confinement is recorded without the project's name.

**The tasks that went badly.** `GET /api/v1/tasks/{project}` reads the records that already
exist: the metrics store's passes and jobs, the card record and the job journals on this
deployment. `repairs` counts repair passes, `interventions` parks, resumptions and adjustments,
`inconclusive_reviews` reviews that did not complete or never ran, and `cost_usd` the passes that
reported a price. A number nothing recorded is `null`, never `0`; `not_recorded` counts, over every
card with something recorded in the window (`in_window`), how many lack each, so a task absent from
the list is not shown to be fine. A card is in the window when anything recorded about it falls in
it, and its numbers cover its whole record. A page is `limit` tasks (1 to 200, default 50), newest
first; `next_cursor` asks for the next. An unreadable store is a 503, and `store` is `none` where
none is kept. `GET /api/v1/tasks/{project}/{ref}` is one task: `ref` also opens the card
(`/api/v1/cards/{project}/{ref}`) and its journal (`/api/jobs/{project}/{ref}/events`). Its
`reviews` and `gates` come from the journal (`journal`: `read`, `absent` or `unreadable`), the
newest 20 and 50. Each review's `criteria` says what that attempt recorded about the rubric it
used (its `id`, `version`, `hash` and `source`, and in `levels` the level it gave each criterion of
the rubric, 0 to 4, `null` when it did not score every one). An attempt that recorded none says so,
and the configuration in force now is never shown in its place. `acceptance` is `null`: the result
per acceptance criterion of the card is on the pull request, not in these records.

**Why a job failed, whole.** A job that failed past its retries is held with a note that quotes the
first 150 characters of the error, cut between two words and ended with `…`. That note is what the
job list, the inbox, the attention list and the event streams carry.
`GET /api/v1/jobs/{project}/{issue}/detail` gives the rest, in two fields at the top of the body,
the same for a job that is held and for one that ended:

- `failure`: the whole text, with its line breaks, or `null` for a job that did not fail this way,
  whose note is all there is. A job that was cancelled or terminated, or that the engine ended at
  its time limit, is one of those.
- `failure_cut`: `true` when some of the text was dropped. Its end is kept, where a tool puts its
  reason. A text past 6,000 characters begins with `…`; what docker or git said past 4,000 has
  `…[its start was dropped]` where its start was. A `…` that the tool wrote itself is not a cut. An
  output that was shortened before it became the error, such as a setup command's, is not counted.

Both are absent where nothing could be read to say it: the job did not answer (`unread: true`), the
engine did not give what a closed job ended on, or the body is an `error`. An older deployment sends
neither.

Every credential the platform recognises is shown as `[credential withheld]`, in `failure`, in the
note, in the question a job asks and in every value of its stop's `data`, wherever they are given:
in these reads, in `GET /api/v1/decisions` and `GET /api/v1/coordinator/messages`, in what the
factory writes of the stop on the card, in its record, in the job's journal and in the channel, and
in what it asks the Tech Lead's model about it. That covers the secrets this deployment holds and
text shaped like one (a token by its prefix, a password in an address, an `Authorization` header, a
value under a name like `password`); a secret of somebody else's with no such shape is not
recognised. A word that a cut ended is withheld when it may be the front of a credential, so what is
written on the card can also lose the host of an address that was cut before its path.

**The project's guidelines.** `GET /api/v1/product/{project}/guidelines` answers the documents the
project's manifest names in `docs.guidelines`, in its order, as the head of the project's base
branch has them; `revision` is that commit:

```json
{"revision": "9f2c…", "guidelines": [
  {"path": "docs/style.md", "size": 1840, "text": "# Style\n…", "error": null},
  {"path": "docs/gone.md", "size": null, "text": null, "error": "no file at this path in the repository"},
  {"path": "docs/manual.md", "size": 91200, "text": null, "error": null}]}
```

`size` is in characters. A document that could not be read, or whose path leads out of the
repository, has its `error`, and the others are still answered. One too long to send has its `size`
and neither `text` nor `error`: a document is sent up to 64,000 characters, and the whole answer up
to 800,000 bytes, so once the texts fill it the ones that no longer fit are named the same way. A
project that declares none is answered an empty list, with `revision` `""` when it has no code yet.
When its repository or its manifest cannot be read, the answer is a 503: which guidelines there are
is then unknown, not none. The base branch is the one a job is cut from: the `base_branch` of the
manifest, `main` when it declares none, that manifest read on the branch the registry names
(`tracker.options.base_branch`) or, without one, on the forge's default branch. In a local
repository, where what is checked out may be a job's branch, it is the one branch whose committed
manifest names that branch itself; when none does, or several do, the answer is a 503 that says how
to settle it. A component's own `guidelines` (`components.<name>.guidelines`) are not
in this answer, which could not say which component they bind.

**Payloads.** The API describes its own HTTP routes at `/openapi.json` (and `/docs`), and the same
description is committed with the code as [`openapi.json`](openapi.json), its `info.version` the package's version. Every read under
`/api/v1/` declares the model it answers in, so the description names its fields. Every other JSON
read under `/api/` is one of the deliberately unversioned reads below, which declare no model: the
description names the route and its parameters and not every field, and a screen of its own should
not build on their shape. The streams and the two file routes answer bytes, not a JSON body. The
committed file is generated, never edited by hand:
`tests/test_the_integration_contract_is_published.py` fails when it is not what the app generates, and

```bash
python -m beeverforge.api.openapi
```

writes it again.

**A board's columns.** `GET /api/v1/board/{project}` names the columns as the board spells them,
and a name does not say what a column is for: every project may call its stages what it likes. Read
`column_keys`, one stage per column in the same order (`backlog`, `todo`, `in_progress`,
`in_review`, `needs_review`, `needs_action`, `done`, or `""` for a column mapped to no stage). A
person may open a card in, or move one to, a column keyed `backlog` or `todo`
(`card_create`, `card_move`); every other column is refused, with one exception: `card_move` into
`done` delivers a card whose pull request merged and whose watched deploy, its last stage, failed or
was never seen to finish (the answer carries `event: "delivered"`). `pickup_column` is the column
work is picked up from, which may be none of `columns` on a project that is not set up, and
`backlog_column` is `null` on a board that has no backlog.

**Who asked for each card.** Each card of `GET /api/v1/board/{project}`, the cards in Done that
were closed as delivered included, and each card `product_board` lists carries `requester`, who
asked for it as the platform names people, and `requester_forge`, the same person as the tracker
names them. Both come from the card's text, the way the factory reads a card it works: its front
matter, else the labelled line (`Pedido por:`, `Requested by:`) an older card carries. `null` means
the text names nobody. `requester_read` is `false` when the tracker returned no text for the card,
or the card has none: then who asked cannot be told, which is not the same as nobody. The read makes
no request per card for them. They are the card's own text, and anybody who can write the card can
change them: hold them no higher than you hold the card's body.

**One more pass, from the card.** Where `product_board` offers it to this viewer, the card's
`adjust` carries `limit`, the most characters `product_adjust` (and the floor's `adjust`) takes as
`instruction`. A page's box takes that number and none of its own; a longer one is refused, with both
sizes.
The card's `parked`, where it is offered, carries `limit` too: the most characters
`product_resume_parked` takes as `instruction` for the next attempt of a stopped card.

**One more pass, granted.** A card waiting at its merge gate publishes `adjust_passes` (the passes it
may have, grants included), `adjusts_left` and, only once one was granted, `granted_passes`. Offer
the grant when `adjusts_left` is `0`, `adjust_passes` is below 10, no pass is running, the merge is
a person's, and `GET /api/v1/may?project=<p>&card=<n>` allows `product_grant_pass`. It takes
`project`, `number` and `reason` (at most 300 characters) through `POST /api/act/product_grant_pass`
and answers `passes` and `granted`; a refusal says why in `detail`.

**One card, without its board.** `GET /api/v1/cards/{project}/{ref}` answers the detail the board's
drawer reads — `ref`, `readable`, `state`, `title`, `body`, `opened_by_product` and the card's
controls (`started`, `finished`, `removes`, `open`, `words`) — and nothing of the board: no columns,
no other card. It is born under `/api/v1/` with no unversioned alias. A project that runs on tickets
alone (no board configured) reads its card from the tracker the same way. The reference is cleaned
as the action layer cleans it (`#12`, ` 12 ` and `12` name one card); a reference that is not a
ticket reference is a 400. The authorization is the board read's: a product credential reads the
cards of a project with a product role. Comments are not inlined: the answer carries
`comments_count` (`null` when the thread could not be read, `0` when nobody has commented) and
`GET /api/v1/cards/{project}/{ref}/comments` pages the thread oldest first with `cursor` (the
`next_cursor` the page before gave, `""` at the end) and `limit` (1 to 200, 50 by default); it
answers `ref`, `readable`, `comments` (`null` unreadable, `[]` empty), `total` and `next_cursor`.
A cursor that page did not give, or a limit outside 1..200, is a 400. An unknown card is
`readable: false`, never a 500.

**Who asked for a card, from the core's record.** `GET /api/v1/card/{project}/{issue}/requester`
— and the `card_requester` action — answers the record the core kept when it opened the card:
`project`, `issue` and `card` (the card's reference), `recorded`, `requester` (the identity as
the core knows it), `conversation` (the conversation the request came from) and `at` (when the
record was made, ISO-8601 UTC). Editing the card's front matter or body in the tracker never
changes this record. A card with no record — one opened by hand, or before this record existed —
answers `recorded: false` with `requester`, `conversation` and `at` null; the action's message
says the core did not open it, or opened it before the record existed. That is not the same as
nobody having asked. The read is the floor's, needs no admin, and a record that cannot be read
answers 503 instead of looking like an empty one.

**Why a check failed.** Each entry of `ci_checks` in `GET /api/v1/jobs/{project}/{issue}/detail`
carries, beside its `name`, `bucket`, `blocking` and `url`, three fields about a failed check:

- `reason`: why it failed, in the forge's own words, one line of at most 160 characters with the
  credentials and the markup taken out. It is still text somebody else wrote: draw it as text.
- `never_started`: `true` for a check the forge ended before its first step (a locked account, no
  runner, a newer run in its place). Nothing about the change was looked at, so do not call it a
  failed one. `false` also when the forge does not say.
- `no_reason`: why `reason` is empty on a failed check. `not-given`: the forge was asked and gives
  none. `not-supported`: the platform cannot ask this forge (Azure DevOps today). `unread`: it was
  asked and could not be read. `not-yet`: its answer was slower than this read could wait; it goes
  on being read, and the next read of the detail has it.

All three are empty (`""`, `false`, `""`) on a check that is not failed. On GitHub the reason costs
one more request, made only when a check failed, and it is remembered: a job of GitHub Actions is
not asked about again once it said why.

**The requirement each card carries out.** Each card of `GET /api/v1/board/{project}`, the cards
in Done that were closed as delivered included, and of the board published through the sink
carries `requirement`: the number of the requirement its own `## Source` section cites (or, for a
defect, the heading over the promise it breaks). `null` means the card cites none, which is not the
same as a card whose text could not be parsed: that is also `null`, and the read logs a warning and
still answers. It is read from the card's own text by the same reader the product role uses
(`_cited_requirement`), with no request per card: anybody who can write the card can change it, so
hold it no higher than the card's body.

**What the caller may do.** `GET /api/v1/may?project=<p>` answers what this credential may do on
one project:

```json
{"project": "acme", "card": null, "roles": ["requester"],
 "actions": {"merge": {"allowed": false, "reason": "not_role", "why": "…"},
             "product_triage": {"allowed": true, "reads": true},
             "product_adjust": {"allowed": true, "per_card": true},
             "product_discard_attachment": {"allowed": false, "reason": "not_role", "why": "…",
                                            "per_param": "room"},
             "approve_prod": {"allowed": false, "reason": "not_role", "why": "…"}}}
```

`roles` is every role this credential holds on that project, from every grant source. `actions`
maps every row of the catalogue to `{allowed, reason?, why?, reads?, per_card?, per_param?,
step_up?}`. `reason` is one of the row's declared refusal words; `why` is the sentence `perform`
would say. `reads: true` marks a row whose declared role is `viewer`, which acts on nothing.
`per_card: true` marks a row whose answer depends on a card: without `card` its `allowed` answers
for the role alone, and `GET /api/v1/may?project=<p>&card=<ref>` answers for that card — its
recorded requester, a vouched operator, the project's `release_by_requester` setting. On a project
with a product role `card` is digits only, as `product_board`'s `card` is; on a floor project it
has `_clean_ref`'s shape (a number or a qualified reference). A malformed or over-long card is
400 `{"detail": …, "code": "bad_ref"}`; a card the board does not hold is 404 `{"detail": …,
"code": "no_such_card"}`; a board that cannot be read is 503 naming the board, never an answer
without the card. `per_param` names a parameter whose value changes the answer: without it the row
answers for what it resolves to with no parameter, and the read takes it under the same name.
`product_discard_attachment` is the one such row, by `room`: ask
`GET /api/v1/may?project=<p>&room=1` before offering to discard a file of the project's room, and
without `room` for a file of the person's own conversation. `room` is read as the act reads it (`1`,
`true` or `yes`), and a caller with no conversation of its own is answered for the room either way.
Send it only to a core whose version read lists `"may_room"`: an older one ignores it and answers for
the person's own conversation. With `draft=1` the row answers for taking back a file the person
attached and has not sent: `GET /api/v1/may?project=<p>&room=1&draft=1` is yes for whoever may
attach a file in the room, while without `draft` it answers for a file already sent there. A core
that does not know `draft` ignores it and answers as without it, and its act admits that removal to
the same people, so the answer is still true and `reads` needs no entry for it. `step_up: true` marks a row allowed only after the
identity provider steps the person up.

Without `project`, the read answers, from the deployment-wide grants, the rows of the catalogue that
name no project and the rows that register the project they name: `project_add`, `project_init` and
`product_start`. For those three it is the answer for a name nobody has registered yet, so a button
that adds a project asks there; for a name already registered, ask with `project`. Every other row
is absent, and a core older than this answer leaves those three out too.

An unknown project is 404 `{"detail": …, "code": "no_such_project"}`, in the routes' own sentence and
naming nothing else; a project the caller may not see answers exactly the same way. A grant source
the policy cannot read refuses the whole read with 503 `unavailable` — never a partial answer or
"allowed".

`GET /api/v1/version` lists `reads` — the typed reads this core serves for the caller, including
`"may"`, `"may_card"`, `"may_room"` and `"may_question"`. A front end reads `reads` once: it asks
`GET /api/v1/may` only when `"may"` is listed, and asks it with `card`, `room` or `question` only when
`"may_card"`, `"may_room"` or `"may_question"` is listed. After that it takes
every answer but a 200 (including any 404) as "could not be read", never as permission; no status
of the read means "old core". Ask with `card` only for an open card's drawer, never for every card
of a list: each card read costs one read of that card from the board, as `product_board` with
`card=` costs today. An older client that ignores `reads` behaves as it did; a client against a
core whose version read has no `reads` keeps its own behaviour. `/api/whoami` and `/api/actions`
keep their shape.

**What the caller may answer to a waiting question.**
`GET /api/v1/may?project=<p>&question=<token>`, with the `token` of a `pending` entry, adds
`question` to the answer:

```json
"question": {"token": "…", "action": "product_adjust", "allowed": false,
             "reason": "not_role", "why": "…"}
```

It is decided as `POST /api/messages/{project}/answer` decides it, by the same function: a staged
proposal that depends on a card is admitted by who it was staged for, not by who asked for the card,
so `card` is not needed and does not change it. `action` is the row the answer is admitted as, and
`reason` and `why` are there when `allowed` is `false`. A `token` that names no open question of this
project is answered as the answer would be: the role's refusal for a caller the admission turns away,
else `"reason": "conflict"` with the route's own sentence. A credential that does not reach the floor
is refused by the route before any question is read, and here gets `"reason": "out_of_scope"` with
`action` `""`, the same for every token. `actions` and `card` are what they are without `question`.
`question` without `project` is 400 `{"detail": …, "code": "no_project"}`; waiting questions that
cannot be read are 503 `unavailable`. Ask it only of a core whose version read lists
`"may_question"`: an older one ignores the parameter and sends no `question`, so there keep what the
page did before.

**Which row decides each write.** Every write route under `/api/` is either the catalogue route
`POST /api/act/{name}` — whose row is `{name}` — or answers with the decision of the row this table
names, so a front end knows which entry of `GET /api/v1/may` governs each control.

<!-- writes:start -->
| method | path | row whose decision it takes |
|---|---|---|
| POST | `/api/act/{name}` | `{name}` — the catalogued action |
| POST | `/api/jobs` | `start` |
| POST | `/api/messages/{project}/answer` | the question's row (`action` of that `pending` entry of `GET /api/v1/messages/{project}`): the staged proposal's, `notice_answer` for a notice to the operators, or `ask` for any other question that stages nothing |
| POST | `/api/messages/{project}/suggestion` | the staged suggestion's row (`action` of `GET /api/v1/messages/{project}`) |
| POST | `/api/preview/{project}/{unit}/own_shape` | `preview_own_shape` |
| POST | `/api/preview/{project}/{unit}/rebuild` | `preview_rebuild` |
| POST | `/api/preview/{project}/{unit}/start` | `preview_start` |
| POST | `/api/preview/{project}/{unit}/stop` | `preview_stop` |
| POST | `/api/product/{project}/attachments` | `product_say` |
| POST | `/api/product/{project}/handoff` | `product_handoff_submit` |
| POST | `/api/product/handoff/check` | `product_handoff_check` |
| POST | `/api/projects` | `project_add` |
| POST | `/api/projects/{name}/enabled` | `enable` |
| POST | `/api/projects/{name}/memory` | `project_memory_import` |
| POST | `/api/projects/{name}/rounds` | `project_set_rounds` |
| POST | `/api/projects/{project}/scan` | `scan` |
| POST | `/api/promote/{project}/{issue}` | `promote` |
| POST | `/api/temporal/act/{project}/{issue}` | `resume` or `skip` (the body's `action`) |
| POST | `/api/temporal/approve/{project}/{issue}` | `approve_prod` |
| POST | `/api/temporal/jobs` | `start` |
<!-- writes:end -->

**What the answer to a waiting question takes.** Each entry of `pending` in
`GET /api/v1/messages/{project}`, and in the `chat` the floor's socket pushes, names the row its
answer is admitted as, and `GET /api/v1/may?project=<p>&question=<token>` says whether this caller
is admitted to it, so a page asks before it offers the buttons:

| the question | `action` | `issue` |
|---|---|---|
| stages nothing: a plain question | `ask` | `""` |
| a notice to the operators | `notice_answer`, as through `/api/act`: an operator's | `""` |
| stages a proposal whose row does not depend on a card | the proposal's row, such as `product_accept` | `""` |
| stages a proposal whose row is `per_card` | the proposal's row, such as `product_adjust` | the card, such as `"12"` |
| the same, over several cards | the proposal's row | `""`: no one card decides it |
| stages a proposal that cannot be read | `product_answer` | `""` |

`action` is never empty, and it is the same for every entry of `options`: a yes and a no are
admitted as one row. Ask with the question's `token`. The read and the answer take the row and the
admission from one function, so what `question.allowed` says is what the admission of the answer
will say. It does not settle everything, so a page still handles a 403 and shows its `detail`:

- **What is behind the admission.** A staged proposal is confirmed by the person it was staged for,
  or by a product admin where the product lets one answer for somebody else.

Asking with `card=<issue>` instead decides by who asked for the card, which is the card's own
controls' question and not the answer's: when the proposal was staged for somebody else, the two
differ.

An older core sends neither field: keep what the page did before.

**Taking back a file attached and not sent.** A file kept with
`POST /api/product/{project}/attachments` is the person's draft until a message they send carries
it. When the person removes it before sending, tell the server, or its bytes stay until the draft's
time has passed: `POST /api/act/product_discard_attachment` with `{"params": {"project": …,
"attachment": <the id the upload answered>, "room": "0" or "1", "session": <only if the upload
had one>, "draft": "1"}}`, with the credential the upload was sent with; a browser nobody identified is told
apart by the same visitor cookie at both doors. Send `room` always, and as the upload had it: the
two doors do not read a missing `room` alike (the upload takes it as the project's room, the act as
the person's own conversation), so a removal without it answers 404 for a draft kept in the room.
200 carries `data.discarded`; 404 says the file is not the caller's, or not in that conversation;
In the project's room, a removal that says `draft` needs only what attaching the file needed, and
removes the caller's own unsent file alone: another person's draft is answered 404, as a file that
does not exist. 403 says the caller may not attach a file there, or that the removal does not say
`draft` (so it may reach a file already sent) and the caller is not a product owner. Send
`draft` always when the person takes a file off a message not yet sent: a file's id is its bytes'
digest, so with no draft left (its message went, or its time passed) the same id names a file
already sent with the same bytes. With `draft` that file is never touched and the answer is 404;
without it the call is the discard of the sent file.

**The words the server owns.** Read `GET /api/v1/vocabulary` instead of keeping a list of your
own: `brand`; the `stations` of the line in order, `two_stage_only` for the one a single-agent
project does not have; every one of the `states` a job is reported in, with its `station` (`null`
for a state that says nothing about where it is), the sentence for what it is doing `now`, whether
it is `past_the_merge` and, for a run that `ended` in it, the word; the `needs`, the kinds of ask,
with their labels; the `board_stages` that a board's `column_keys` name, each with its `meaning`
and whether `person_moves` a card there; the `deploys` a job's `deploy` takes; the `gate_answers`
of a pull request waiting for a person; the `knowledge_arms` the metrics compare tickets by (below);
the `attention` states, the `merge_wait` sentences and
`stream_ended`, the event a stream ends with (section 4); and the `requirement_statuses`, one for
each status a requirement can have, in the order a list is read: the `status`, what it `meaning`
says about the requirement, what it `allows` in words, and the `acts` it allows by their names in
the action catalogue (`product_accept`, `product_drop`, `product_break_down`). The acts are an
allow-list: offer a requirement's row only the ones its status lists, and none for a status the
table does not name. An act is listed when it takes effect: `product_accept` on `proposed` and
`observed`, `product_drop` on every status still in force, `accepted` included, and
`product_break_down` on `accepted` alone. `not_offered` is every feature a deployment may say it
does not offer, each with its `meaning` (section 1). Everything but `brand` is the same on
every deployment of a version, and is committed as [`vocabulary.json`](vocabulary.json), which
`python -m beeverforge.api.vocabulary` writes and a test holds to the code. A key a front end does
not know is possible: this read only grows, so show it as it is.

**The arms of the knowledge map.** `GET /api/v1/metrics` says which arm a ticket ran in, in
`knowledge` of each of its `tasks`, and compares the arms in `knowledge_ab`. `knowledge_arms` names
each arm in order: its `key`, a `label`, `what` it says about the ticket, and its `part` in the
comparison:

- `treatment`: the agent was given the map.
- `control`: the agent ran without it. A comparison takes the first control of the list that has
  tickets, so one a front end works out for itself (over a filtered period, say) picks the same one
  as `knowledge_ab.delta`.
- `baseline`: the tickets with no arm on their record. Their `knowledge` is `""`, not the arm's
  `key`. They are in `knowledge_ab.baseline`, never in `knowledge_ab.arms`, and are compared with
  nothing.

`knowledge_ab.measuring` says whether any ticket of the project runs without the map by choice, and
`control_one_in` one in how many (`0`: none, so the saving is not being measured; both are `null` for
a project the deployment does not hold). `delta` has the number of `tasks` on each side, and while
either has fewer than `enough` it is `too_few` and `measures` is empty: show the counts, never a
percentage. A single measure that fewer tickets said is left out the same way. `saving` is `null`
until then, and after it has, over the days `from` the first compared ticket `to` the last, and in
`tokens` and `usd`: what the map `spared` the tickets that had it (the difference of the two medians,
once for each), the `map_cost` of the `map_passes` that built or renewed it in those days, and the
`net`. A figure is `null` where one of those passes did not report it, and so is its `net`.

**Tokens and the prompt cache.** `GET /api/v1/metrics` carries four counts: `input_tokens` (input
that was neither read from the cache nor written to it), `output_tokens`, `cache_read_tokens` and
`cache_creation_tokens`. Each of `runs` has them, and a cache count is `null` when the harness did
not report it. Each of `tasks`, `totals`, `product`, each entry of `product.by_kind` and of
`cache_by_day`, `cache_by_model`, `cache_by_harness` and `cache_by_role` has them added up, with:

- `cache_share`: `cache_read / (input + cache_read + cache_creation)`, from 0 to 1, over the
  measured runs alone: those that carry the input and both cache counts. `null` when none does.
  Where some runs are not measured, the counts beside it do not work out to it.
- `cache_unmeasured_runs`: the runs left out of the share. Not measured is not zero.
- `all_tokens`: the four counts added. `null` unless every run is measured.
- `cache_saving`: what the cache saved, worked out from the counts and never asked of a model.
  `tokens` is the input it served. `usd` is what that input would have cost as ordinary input, less
  what was paid to read it, less what writing the cache cost above ordinary input: below zero when
  a cache was written and hardly read. It is money **at the API's list price**, never a bill, and
  for the `subscription_runs`, which a subscription paid, no bill followed the tokens at all.
  `unpriced_runs` counts the measured runs `usd` leaves out, so it is short of them: their model
  has no row in the price list, several models answered, or how long their writes live was not
  recorded, as in every run stored before this version. `tokens` and `usd` are `null` where no run
  has them.
- `read_again`: the input that had been in the cache and was sent and paid for again, in tokens by
  why. `expired`: a session went on later than the provider keeps its cache. `credential`: it went on
  with another of the deployment's credentials, whose account has no cache of it. `changed`: neither,
  so what is sent first is not what it was. `paused`: a pass that had stopped was continued.
  `tool_call`: inside one run, a tool worked longer than the cache lives. Read from the run's own
  requests: one served less than half of what it sent, in a conversation that goes on. It includes
  the new message. `{}` when nothing was; `null` where no run's harness says, as in every run stored
  before this version. Each of `runs` has its own.

`cache_usual_share` is the share a day of the project usually has (the median of its days), and each
entry of `cache_by_day` has `low`: true for a day 15 points or more under it
(`BEEVERFORGE_CACHE_SHARE_DROP`), which is where to look for a change that broke the cache. Both read
only runs that began within an hour of the one before on the same card or of the same kind, since a
cache that expired on a quiet day is not a broken one, and the passes of a job that made more than one
call, whose calls follow each other. So a day's `low` is not worked out from the `cache_share` beside
it. `null` and never `low` with fewer than ten such runs in a day, or fewer than
three such days.

The price list is `beeverforge/observability/model_prices.yaml`: one row a model, with the page each
price was read on and the day. Every saving is worked out at the prices it holds now, whatever the
day of the run. Beside the project's own numbers, the top level `cache_saving` has `basis`
(`api_list_price`), `projects` (one entry for each project, its board's runs and its product role's
together) and `deployment` (all of them; `null` to a caller confined to some projects). Each of
`runs` has `cache_saved_usd` and what it was worked out with: `cache_creation_1h_tokens`, the part
of its writes made to live an hour; `served_model`, the id of the model that answered; and
`paid_by`, `subscription` or `api`, `null` when the factory cannot say.

`tokens` is still input plus output, with no cache in it. `totals` is the board's runs, as
`totals.tokens` is; the product role's are in `product`; the `cache_by_*` maps have both. Each arm
of `knowledge_ab` compares `cache_read_tokens`, `cache_creation_tokens` and `all_tokens` too, over
the tickets measured throughout, and counts the others in `cache_unmeasured_tasks`.

Of the harnesses that ship, `claude_code` reports the two cache counts: the builder's passes, the
reviews, the product role's calls and the tech lead's answers are measured on it. `codex`,
`opencode` and `kimi` read as not measured until they report them, and so does a ticket's
`all_tokens` when any of its passes ran on one of them.

Each job of `/api/v1/temporal/jobs` and of the temporal stream says why it needs a person, in
`need` (a key of `needs`), and which choices are offered, in `options`, the same two
`/api/v1/inbox` answers: `[]` where the ask carries no list, and both `null` on a job nobody is
asked about.

**What a production approval is about.** A job at `awaiting_prod_approval` carries `look`, the same
in `/api/v1/temporal/jobs`, the temporal stream, `GET /api/v1/jobs/{project}/{issue}/detail` and
its item of `/api/v1/inbox`:

```json
{"stage": "staging", "url": "https://staging.example.com", "verified": true}
```

`stage` is the stage a person is asked to look at, and `url` the address the project declares for
it, `""` when it declares none. `verified: false` means that no stage was verified before this gate:
say so. `stage` is then `""`, or names a place to look that the promotion did not observe.
`verified: null` is a job parked before the core recorded it: show the stage and the address and
claim neither. An address that carries a credential is given without it.

`look` is `null` for a job anywhere else, and for one that could not be asked. It is absent where
the detail has an `error` and on an inbox item of another kind. The inbox item's `note` says the
same in an English sentence, unless it says that the last approval was not acted on.

**The deliberately unversioned reads.** These JSON reads are not under `/api/v1/` and declare no
model, each for the reason it gives. No test holds this list to the code: a JSON read added under
`/api/` is typed, or named here by hand.

<!-- unversioned:start -->
| path | why it is not versioned |
|---|---|
| `/api/factory/{project}` | the default panel's operator cockpit: its deep links and vendor consoles are particular to a deployment, and its shape follows that one screen |
| `/api/jobs/{project}/{issue}/events` | a run's raw journal rows, which every producer writes free-form; a model of them would be an object under another name |
<!-- unversioned:end -->

### Versions, and the aliases

**`/api/v1/` is the address a front end of its own builds on.** Each read that declares its model
is served there, and its unversioned path — the one the core's old page called — answers the same
body from the same handler: it is an **alias**, marked `deprecated: true` in the description. A
read added since, like `/api/v1/version`, is born under `/api/v1/` and has no alias. A
credential reaches a versioned path exactly where it reaches its alias: the area of
`/api/v1/<rest>` is the area of `/api/<rest>`.

**The alias period.** The unversioned aliases answer for the whole of the 0.7 series. They are
removed no earlier than 0.8.0, only in a release whose notes say so under "what an installation
must do", and never in a patch release. A screen that calls `/api/v1/` today has nothing to do then.

**The deprecation policy, for `/api/v1/` itself.** Within a version a read only grows: a field may
be added, and none is removed, renamed or given another type. A change that would break a reader is
a new version, served beside the old one, and the old one then follows the same course as the
aliases: marked `deprecated: true` in the description, announced in the release notes, and
answered for at least one more minor release.

**The version.** `GET /api/v1/version` answers every credential which version the deployment runs and
which typed reads it serves. The rest of the answer is for a credential that reaches the floor —
which add-ons a deployment carries is a fact about the deployment:

```json
{"version": "0.7.0", "image": {"digest": "sha256:…", "code": "3f9a1c0e2b7d", "built_at": "2026-10-19T08:00:00Z"},
 "engine": {"address_kind": "remote"},
 "addons": [{"distribution": "beeverforge-acme", "version": "1.2.0", "axis": "forge", "kind": "acme"}],
 "reads": ["may", "may_card", "may_room", "may_question"]}
```

A credential for the product area alone is answered `version` and `reads`, and the other three keys
are left out, never `null`:

```json
{"version": "0.7.0", "reads": ["may", "may_card", "may_room", "may_question"]}
```

A core older than this answer refuses that credential the address, with the 403 of the floor.

`reads` lists the typed reads this core serves for the caller. A front end asks a read such as
`GET /api/v1/may` only when it is listed; a core whose version read has no `reads` is an older core,
and the client keeps its own behaviour. `image` is `null` outside an image. Its `digest` is the one the deployment names in
`BEEVERFORGE_IMAGE_DIGEST`, since an image cannot carry its own; `code` and `built_at` are the stamp
the image wrote when it was built. `address_kind` is the kind of address the engine is reached at,
never the address: `cloud`, `local` (this machine), `remote` (another host), `undeclared` or
`unreadable`, and `null` on an install without the engine's client library. `addons` has one row
per add-on row installed, read from the packages' metadata without loading them.

### Changing the installation

What changes the deployment itself — the people it names, whether it picks work up, what its
product role is called and where its requirements live — is a catalogued action like any other,
run with `POST /api/act/{name}` and listed by `GET /api/v1/actions`, where each carries
`installation: true`, and by `beeverforge actions`. The command line maps its own verbs onto the
same rows and changes the installation no other way — a test fails any command that writes it
outside a row — so a screen of one's own can do what the shell does. These rows are **the
administrator's**: a credential scoped to an area (a board token, a product token, an invitation
to one area) is refused them with a 403, whichever area the path is read as, and only an unscoped
credential runs them. The two that record who acted on a person, `people_invite` and
`people_revoke`, also refuse a credential that names nobody — the shared panel token — with a 400
saying so.

<!-- installation:start -->
| name | takes | what it does |
|---|---|---|
| `people_invite` | `person`, [`display`], [`product`], [`board`], [`projects`] | a one-time link that registers a person, vouched for by the caller; `projects` confines them to those projects (`beeverforge people invite`) |
| `people_revoke` | `person` | takes a person off the deployment: their registration, their sessions and any open invitation; the last person registered is refused while no credential is configured, since the panel would open to whoever arrives (`beeverforge people revoke`) |
| `people_name` | `person`, `display` | says what a login is called, so a sentence that names the approvers or the operators says each person once by that name: two logins given the same name are one person, a login nobody named is said as it is (`beeverforge people name`) |
| `poller_pause` | [`note`] | holds pickup everywhere; `data.in_flight` is the jobs still running, `null` when they could not be read (`beeverforge poller pause`) |
| `poller_resume` | [`note`] | takes work again; `data.intake` is the schedule as read after it (`beeverforge poller resume`) |
| `product_start` | `project`, `docs_repo`, [`provider`], [`token_env`], [`language`] | registers a product before its code: a project with its context repository and no code repository, the context read back (`beeverforge product start`) |
| `product_first_source` | `project`, `repo_path`, [`token_env`], [`board_owner`], [`board_number`], [`create`], [`template`], [`language`], [`framework`], [`build`], [`dry_run`], [`yes`] | gives a product that started before its code its code repository: the first entry of `sources:` and the registry's (`beeverforge product first-source`). With `create` and `dry_run` it returns the plan (`data.plan`: `repository`, `where`, `template`, `empty`, `holds` and their `sources`) and makes nothing; with `create` and `yes` it creates the repository in the product's forge organisation when it does not exist — empty or from the `template` the person names — reading what it is to hold (language, framework, build) from a document in the product's context or from the caller, never guessed. Without `yes` creation is refused with the plan (`needs: yes`) and nothing is made; a second run finds it and says `data.found`. Onboarding then runs on it without touching the context (`skip_context`), and the breakdown waits until its box is proven, naming the missing step (`manifest` or `box proof`). A credential that cannot create a repository in that organisation is refused by name |
| `product_name` | `project`, [`agent_name`] | what the product role is called; omit `agent_name` to read it, `""` for no name (`beeverforge product name`) |
| `product_who_answers` | `project`, [`conversation`], [`why`] | says who answers a message to the product role: one continuing session per conversation, the one way there is; `conversation` is accepted and ignored (`beeverforge product conversation`) |
| `product_init` | `project`, [`source`], [`write`], [`create_context`] | onboards the product's context repository: creates it in the client's organisation when there is none and `create_context` is `true`, and shows the declaration it needs — `data.product_yaml` and `data.todo` — or with `write` proposes it for review on the platform's own branch; `data.steps` says what each step came to, a review already open is the one the run updates, and a step that failed makes it a 500 that names what was done before it. It runs for a product that started before its code, declaring it with `sources: []`, and refuses a `source` there: listing one is `product_first_source`'s (`beeverforge product init`) |
| `product_declare` | `project`, `docs_repo` | records the product's existing context repository and reads it back; `data.reachable` says whether every credential that will read it can (`beeverforge product declare`) |
| `product_people_set` | `project`, `people` | sets who may approve or act on a product: `people` is the whole list of `{person, role}` (`admin` or `engineer`) written to `product.admins` and `product.engineers` in one write, keeping the rest of the entry; a person left out is removed, `[]` empties both, a missing `people`, a malformed entry, a person with two roles or an id with a control character or past 256 characters, or more than 1000 entries are `invalid` naming the entry (ids are stored as given, never trimmed), a project with no `product:` section is `not_found` naming `product declare`, a credential scoped to an area, anyone asking from a room (only the panel, the shell and the factory itself may grant) or a person adding themselves is `denied`; the answer names `added`, `removed` and `unchanged` per role and a `digest`, and a list equal to what is held answers `data.changed` `false` (`beeverforge product people set`) |
| `project_add` | `project`, `repo_path`, [`provider`], [`repo`], [`board_owner`], [`board_number`], [`organization`], [`ado_project`], [`repository`], [`work_item_type`], [`token_env`], [`model`], [`language`], [`tracker`], [`options`], [`enabled`] | registers a project with pickup OFF (`enabled: on` switches it on at once; otherwise `enable` does, once its box is proved) and with every axis its address and options say, and with `tracker` a tracker of another kind than its forge (`jira` beside a GitHub repository: a GitHub forge and CI, a Jira tracker and board, `token_env` the tracker's); `options` is a list of `axis.key=value` items (or a mapping) for `tracker`, `forge` or `box` — the same keys the option verbs take, so a first registration is one command, and a key named twice or an axis the build does not read is `invalid`; a name already registered as asked changes nothing (`data.changed` is `false`), and one registered differently is refused with a 409 naming what differs (`beeverforge project add`, and `POST /api/projects`) |
| `project_update` | `project`, [`repo_path`], [`provider`], [`repo`], [`board_owner`], [`board_number`], [`organization`], [`ado_project`], [`repository`], [`work_item_type`], [`token_env`], [`ci`], [`tracker`] | changes where a registered project's repository, tracker or CI is, in one write, keeping the rest of its entry; `tracker` moves its cards to a tracker of another kind than its forge, the forge's own kind brings them back, and a tracker of another kind stays when it is not named; refuses what `project_add` refuses for the same input, a call with nothing to change as `invalid`, and an unregistered name as `not_found` naming the roster; a call that matches what is held answers `data.changed` `false` and `data.fields` names what changed (`beeverforge project update`) |
| `project_init` | `project`, [`repo_path`], [`repo`], [`board_owner`], [`language`], [`provider`], [`reach_only`] | makes a project ready to move a ticket — registers it from `repo_path` if it is not registered, creates its board (or adds the columns a board it has lacks, where the board's row can), seeds its context repository where this installation owns it, scaffolds its manifest — each step only if it is missing (with `reach_only`, a checkout this door cannot see is skipped and said, never made); `data.steps` says what each came to, and a step that failed makes it a 500 that names what was done before it (`beeverforge project init`) |
| `project_remove` | `project` | unregisters a project and deletes its scheduled rounds; nothing else about it is touched (`beeverforge project remove`) |
| `project_set_board_columns` | `project`, [`columns`], [`pickup`] | maps stages onto the board's columns, written to the tracker option the board reads (`columns`, `status_map` on Jira) and `pickup_status`, merged into what is held and idempotent (`data.changed` is `false` when it already was so); `columns` is a mapping or `todo=Ready,done=Shipped`, and the answer is the new `data.mapping` and `data.pickup`. A column the board does not have, a stage the core does not define, two stages on one column and a `pickup` that is not the `todo` column are a 400 that says `Nothing was changed` and names the board's columns; the doctor's `board_columns` and `board_stages` and the poller read the change on their next pass, with no restart (`beeverforge project set-board-columns`) |
| `project_set_tracker_options` | `project`, `options`, [`dry_run`] | sets the tracker options the project's tracker row declares it reads (on Jira `site`, `api_base`, `email`, `project_key`, `scope_jql`, `status_map`, `not_delivered_status`, `not_delivered_resolution` and the rest of its row's), merged into what is held, a `status_map` stage by stage, and idempotent (`data.changed` is `false` when it already was so; `data.options` names them, never their values); `options` is a mapping, a JSON object or `key=value` items. Anything with a credential's shape, in a key, a value or an item, is refused first and never repeated (only `token_env` names a credential), and an item that is not `key=value` is named by its place. A key the tracker does not read, an empty value, a `site` or `api_base` that is not a plain https address with a host, a `project_key` that is not an upper-case key, a `status_map` that is not an object of the core's stages to names or puts two stages on one status, a held `status_map` that cannot be merged into, a `todo` that disagrees with the held `pickup_status`, and what the tracker's row refuses to be built from (an unbalanced `scope_jql`) are a 400 that says `nothing was changed`; nothing is read from the site, and `beeverforge doctor <project>` reads the board with them (`beeverforge project set-tracker-options`; `dry_run` shows `data.diff` and writes nothing, and a value of `null` removes the option) |
| `project_set_forge_options` | `project`, `options`, [`dry_run`] | sets the forge options the project's forge row declares it reads — `identity`, `identity_client_id`, `token_env` — merged into what is held, a value of `null` removing that option so a credential can be switched without an edit, idempotent (`data.changed` is `false` when it already was so) and with `dry_run` showing `data.diff` and writing nothing; `options` is a mapping, a JSON object or `key=value` items. Anything with a credential's shape, an option the forge does not read, an empty value, an identity that is not `workload`, a `token_env` beside one, or what the forge refuses to be built from are a 400 that says `nothing was changed`; nothing is read from the network, and `beeverforge doctor <project>` reads the forge with them (`beeverforge project set-forge-options`) |
| `project_set_box_options` | `project`, `options`, [`dry_run`] | sets the box options besides `image` — `env`, `cache_volume`, `network`, `cpus`, `memory`, `privileges` (`reduced`, the default, or `docker`), `pull_credential`, `pull_username`, `setup_identity_env` — merged into what is held, a value of `null` or an empty value clearing the option, idempotent and with `dry_run` showing `data.diff` and writing nothing; `env` is a list or comma-separated environment variable NAMES; an unknown key, a wrong type, a value with a credential's shape, a credential name that is no variable or stored reference, or `setup_identity_env` on a forge without `identity: workload` or beside `cache_volume` or `box.env` naming it are a 400 naming the key and saying `nothing was changed`, never repeating a credential (`beeverforge project set-box-options`) |
| `project_set_model` | `project`, `model`, [`role`] | the model the coding agent runs, passed to the harness verbatim, for every role or one (`beeverforge project set-model`) |
| `project_set_knowledge_control` | `project`, `one_in` | leaves one of the project's tickets in every `one_in` without the knowledge map, always the same ones, so what the map saves stays measured on the cost read: 2 or more, or 0 for none, the default. Anything else is `invalid` and nothing is written (`beeverforge project set-knowledge-control`) |
| `project_set_language` | `project`, `language` | the language a project speaks first; a reply follows whoever asked (`beeverforge project set-language`) |
| `project_set_box_image` | `project`, [`image`] | the image the project's box runs (`box.image`); an empty `image` clears it to the deployment's default; refused as `INVALID`, without repeating the value, when it does not parse, the sandbox cannot honour it or it is outside `BEEVERFORGE_BOX_IMAGE_NAMESPACES`; a changed image marks the box proof stale (`beeverforge project set-box-image`) |
| `pickup_priority` | `project`, [`labels`] | the labels a project picks up first, in order (`pickup_priority` in its registry entry): `labels` is a list or labels separated by commas, trimmed, matched without regard to case, a repeat dropped; an empty list clears it back to board order, and without `labels` it reads it and changes nothing. The answer is `data.pickup_priority`, the list now in force, and `data.changed`; a label that is not text is `invalid` and nothing is written. It orders which card takes the next free slot: nothing running is interrupted (`beeverforge project pickup-priority`) |
| `pickup_requires_any` | `project`, [`labels`] | the labels a card must carry one of to be picked up (`pickup_requires_any` in its registry entry): `labels` is a list or labels separated by commas, trimmed, matched without regard to case, a repeat dropped; an empty list clears it back to every card, and without `labels` it reads it and changes nothing. The answer is `data.pickup_requires_any`, the list now in force, and `data.changed`; a label that is not text is `invalid` and nothing is written. A card with none of the labels stays in the column, untouched; it holds back and never reorders (`beeverforge project pickup-requires-any`) |
| `project_tech_lead` | `project`, [`mode`], [`why`] | how a project's stopped cards are handled (`tech_lead.mode` in its registry entry): `off`, `shadow`, `on` or `session`; omit `mode` to read it. `data.was` is the mode it had, and `data.changed` is `false` when it already was so. `session` is refused as `invalid` when the tech lead's harness cannot hold one, and as `conflict` when the project's pickup is off; `why` is kept with who changed it (`beeverforge project tech-lead`) |
| `project_start_check` | `project`, [`mode`], [`why`] | whether the start check may hold a card that is not ready (`door` in its registry entry): `shadow` or `gate`; omit `mode` to read it. At `gate` the card goes back to the product role with the reason, in place of starting. `gate` is refused as `conflict` when the project's pickup is off; `why` is kept with who changed it (`beeverforge project start-check`) |
| `project_set_preview` | `project`, [`required`], [`hours`], [`auto_start`], [`env`], [`build_arg`], [`network`], [`cpus`], [`memory`], [`clear_env`] | the operator's preview policy, merged into what is held; `data.preview` is the policy saved and `data.dropped` the names a preview may never receive (`beeverforge project set-preview`) |
| `project_set_rounds` | `project`, `rounds` | whether this deployment runs the project's scheduled rounds — the tech-lead's watch, the knowledge refresh, the card-question sweep and the product sweep: `on` or `off` (`rounds` in its registry entry). `off` retires them at once and the boot keeps them retired; pickup is unchanged. Anything else is `invalid` and nothing is written (`beeverforge project set-rounds`) |
<!-- installation:end -->

The project's own board rows are the floor's too, and one of them writes an expected date:
`card_forecast` (`project`, `issue`, `date`) writes `date` (`YYYY-MM-DD`) into the date field named
by the manifest's `forecast_field:`. With no `forecast_field:` the action writes nothing and says
so; a named GitHub Projects date field is written idempotently (the same date twice makes no
changing API call), a missing field or one that is not a date field is refused with
`forecast_field_missing` or `forecast_field_not_date`, nothing is created, and no comment is posted.
It is listed by `GET /api/v1/actions` and `beeverforge actions` with that manifest key named in its
`choose_when`.

`project_board_columns` (`project`) reads and changes nothing, and is the administrator's like the rows above (a credential scoped to the product is refused it):

| action | takes | what it answers |
|---|---|---|
| `project_board_columns` | `project` | reads the project's board: `data.board` (its `kind` and `address`, `null` for a project with no board), `data.columns` as the board reports them, `data.mapping` from each stage the core defines to its column (`null` for a stage no column is, which is what the doctor's `board_columns` reports as unmapped), and `data.pickup`, the column that dispatches work, with `data.pickup_on_board`; a board that cannot be read is a 503, never a board with no columns (`beeverforge project set-board-columns <name>`) |
| `product_people_list` | `project` | reads the product's people as one `{person, role}` list, sorted by role then person, with the `digest` a set answers; empty for a product nobody is on (`beeverforge product people list`) |

**A project's product-role memory moves between deployments** through two floor rows, which need
the operator role and are audited with each layer's counts. Both are refused (409 `conflict`, or
503 when the engine cannot say) while a job or a conversation turn runs on the project:

| action | takes | what it does |
|---|---|---|
| `project_memory_export` | `project` | writes every layer `project forget` covers into one archive beside the deployment's backups; `data.path` is where, `data.counts` each carried layer's counts, `data.layers` the manifest's layers (the ones not carried each with why), `data.core` and `data.digest`. Every text is redacted, the text files people sent included; every other file is read whole (inflated, decoded, as its reading row reads it), and one holding a credential's shape, or one that cannot be read whole, is a 409 `conflict` naming it and how to discard it, nothing exported (`beeverforge project export-memory`) |
| `project_memory_import` | `project`, `archive`, [`replace`] | restores an archive into the project registered here under the same name: `archive` is any path from the shell and, from anywhere else, a name in the deployment's import folder (a 403 otherwise). A memory already here is a 409 `memory_present` naming it, unless `replace` (a backup first, `data.backup`); a manifest or a member that does not match its digest, another project's archive, one of another product or one holding a row of another project or of a kind its layer does not carry, or one of any shape an export does not write, is a 400 `archive_mismatch`, and an archive a newer core wrote a 409 `archive_newer` — nothing written in any of them. `data.counts` is what each layer restored (`beeverforge project import-memory`) |

`GET /api/projects/{name}/memory` streams the export's archive (`application/gzip`, its digest in
`X-Archive-Digest`) and deletes it once the send ends, however it ends; `POST /api/projects/{name}/memory[?replace=true]`
takes an archive as the request's body (up to `BEEVERFORGE_MEMORY_ARCHIVE_MAX_BYTES`, 1 GiB by
default, a 413 past it) and answers as `POST /api/act/project_memory_import` does. A refusal of
either is the row's whole outcome, as from `POST /api/act/{name}`. An export asked through
`POST /api/act/project_memory_export` is not sent anywhere: it stays at `data.path`, readable by
the deployment's user only, beside the deployment's backups, as `project forget`'s backup does.


`[name]` is optional. Beside them, `doctor` (`project`) changes nothing and answers any floor
credential: its `data` is the `beeverforge.doctor/1` document `beeverforge doctor --json` prints,
and its `ok` is about the doctor having run — the document's own `ok` says whether the project can
run a ticket.

Two rows make a registered project runnable: `box_prove` proves its box, and `onboard` reads,
proves and proposes each of its repositories. Both are the floor's, for an admin, and through the
API both run on the worker and answer at once with the run's handle. The table says what each
takes, and a test holds it to the catalogue and to `GET /api/v1/actions`; the paragraphs after it
say what each answers.

<!-- runnable:start -->
| action | takes | what it does |
|---|---|---|
| `box_prove` | `project`, [`repo`], [`ref`], [`image`], [`sandbox`] | proves one project's box, or one of its repositories' (`beeverforge box prove`) |
| `onboard` | `project`, [`sources`], [`with_preview`], [`sandbox`], [`skip_context`], [`estimate`], [`resume`] | onboards a project's repositories, the registry's own and each of `sources`, then its context repository (`beeverforge onboard`) |
<!-- runnable:end -->

`box_prove` (`project`, [`repo`], [`ref`], [`image`], [`sandbox`]) proves one project's box: the
image, the toolbox, the project's own `setup:` and gates (`beeverforge box prove`). Through the API
— and through `beeverforge act` — the proof runs on the worker and the answer comes back at once:
`data.state` is `running`, `data.handle` names the running proof, and `data.joined` is `true` when
the ask joined a proof of the same project already running. A `ref` there is a 400: it is measured
and never recorded, so only `beeverforge box prove` takes one. A box the worker cannot prove in (an
unknown one, a remote one, one that bounds nothing on a worker that is not its operator's, or one
that cannot honour the project's `box.image`) is a 400, and nothing starts. That command proves in place and
`data.proof` is the proof document: `ok`, `passed` and `failed` (check names), `advisory`, and
`findings`, each `{check, ok, message, remedy, advisory}`. `data.state` is then `proven` or
`not_proven`, and `data.recorded_at` is `null` for a `ref`. An unknown project is a 404 that names
the registered ones. A proof of the same key already running on the host is a 409. The doctor's
`box_proof` reads what the proof recorded. The row is the floor's, for an admin.

`onboard` (`project`, [`sources`], [`with_preview`], [`sandbox`], [`skip_context`], [`estimate`], [`resume`]) onboards a
project's repositories, the registry's own and each of `sources` (a list, or comma-separated). Each
one is read, its manifest proposed or proven as declared, proven in the box, its module map
measured and its pull request opened. With `with_preview` its preview is proposed too, and then the
context repository is backfilled, created through `product_init` when none is declared
(`beeverforge onboard`). Through the API, and through `beeverforge act`, it runs on the worker and
the answer comes back at once. `data.state` is `running`, `data.handle` names the run,
`data.repositories` lists what it walks, and `data.joined` is `true` when the ask joined an
onboarding of the same project already running. That command runs in place, and then
`data.state` is `onboarded`. `data.repos` holds each `{repo, ok, pr, existed, proof, detail,
questions, changed, steps}`, its `steps` each `{step, state, said}` for read, manifest, proof, map,
pull_request (and preview), in the states of the rows of several steps below. `data.context` is
the context repository's outcome, and `data.changed` is `false` when a second run found everything
already there. A repository's `changed` is `true` when this run opened its pull request or its
preview proposal, or left a box proof on record that says something the one before did not: a
first proof, a verdict that turned, or a proof against another image or other commands. Its proof
step says which in `recorded`, `changed` or `same`. The context's `changed` is `true` when this run
pushed to it. Onboarded again after its review merged, the context is proposed again only when the
backfill has something new to say: a diff of generation times alone is not proposed. Either way
each step is journaled as it ends, at `/api/jobs/<project>/onboard/events`. That journal keeps
every onboarding the project had, so each event carries its run's own mark in `data.run`, and
`data.run` of the answer names the run that was answered (`null` for a run on the worker, whose
events carry it).
`ok` is about the onboarding having run: the document's own `data.ok` says whether every
repository finished. A provider that refuses a repository, its preview or the context
repository makes that step `failed`, saying the cause and the remedy, and the run goes on. A
preview that did not open fails no repository, and the run's sentence still names it. Anything
else stops the run, with an `error` line in the journal. An unknown project is a 404 that names the registered ones. A source that is
not a repository reference this project's forge can name is a 400 with `data.unreadable`, and so
is a project that names no repository, and a box the worker cannot prove in (unknown, remote, or
one that bounds nothing), with `data.sandbox`. Nothing starts. An ask that names no `sandbox` is
asked about the deployment's own box (`BEEVERFORGE_SANDBOX`, else `container`). The worker asks
the same of its own box before it onboards anything, because that is the box each repository is
proven in: when that box is unknown or bounds nothing, the run ends with one `error` line in the
journal that says why, and nothing is onboarded. A joined ask's `data.repositories` is `null`: the
run it joined walks the repositories it was started with. A product that started before its code
is refused with `no_code_yet`, as by every row that needs code: `product_first_source` gives it
its code repository first. The row is the floor's, for an admin.

THE ASK IS THE CONSENT to what the agent passes cost, so show the number first. With `estimate`
true the same ask starts nothing: `data.state` is `estimated`, `data.repositories` is what it would
open a pull request on, and `data.expected` is `{passes, usd_low, usd_high, basis, said}`, `said`
being the sentence to show. Both numbers are `null` when this deployment has no cost on record to
measure by, which is unknown and not free. When the run ends, `data.spend` is what its passes cost,
`{passes, priced, cost_usd}`. With `resume` true, what an earlier run left with its pull request
open is skipped and named in `data.skipped`: offer it when `onboard_status` answers `stopped` or
`failed`. An `estimate` or a `resume` that is not true or false is a 400.

`onboard_status` (`project`, [`run`]) says how an onboarding stands, so a screen can show one while
it runs and after it ended (`beeverforge onboard status`). It asks for no authority and starts
nothing. `data.onboarding` is the latest run's record, or the one whose id is `run`, and `null` for
a project that was never onboarded. An id that is not on record is a 404: the last 20 are kept. The
record holds `id`, `state` (`running`, `done`, `failed`, or `stopped` for a run that ended without
getting to its end, its process's death included), `started`, `ended`, `elapsed_s`, `doing` (what it
is at now, in words), `detail` (its last words), and `repos`, each `{repo, state, pr, steps}` with
its `steps` each `{step, state, said}`. A repository and a step are `waiting` or `running` until
they end. A step that ran is `done` until its repository ends, or is at its preview, and then says
what it came to (`failed`, with its reason in `said`). `context` is the context repository in the same shape, `null` when the run leaves it out.
`spend` is `{passes, priced, cost_usd}`: the agent passes that ended, how many of them reported a
cost, and the sum of those. `expected` is the estimate the run started with, and `approved_by` in
it is who asked. Ask again every few seconds while `state` is `running`.

**Rows of several steps.** `project_init` and `product_init` take several steps with the network
between them, and say in `data.steps` what each came to: in order, each `{step, state, said}`, the
state one of `done` (this call did it), `already` (it was there before), `skipped` (not this
project's to do) and `failed`. A failed step makes the answer a 500 with the code `failed`, whose
`message` names every step, the ones that were done included. The steps after it that do not need
it still run. The retry is the same call, made again: every step asks first whether its result is
there, so nothing is made twice, nothing registered is written over, and a review already open is
the one the call updates. `project_add` is one write, safe to repeat the same way. A project
already registered as asked answers `data.changed: false`. One registered differently is a 409,
and `data.differs` names the fields that differ.

### Outside `/api/`: what a supervisor asks

Two routes answer **without a credential**, so a container's healthcheck, an orchestrator's probe or a load balancer can ask them. The panel serves both on its
own port; the worker, which serves no other HTTP, answers both on `BEEVERFORGE_HEALTH_PORT` when it
is set, on `BEEVERFORGE_HEALTH_HOST` (this machine's loopback unless the deployment says otherwise),
once its boot's own steps are done (the compose file sets the port, and its healthchecks ask both
processes from inside their containers through
`python -m beeverforge.observability.health --port <port>`).

<!-- probes:start -->
| method | path | answers |
|---|---|---|
| GET | `/healthz` | `200 {"alive": true}` while the process serves. It reads nothing, so it never fails for somebody else's outage |
| GET | `/readyz` | `200` when the durable engine answers, the registry reads and the identity provider can admit; otherwise `503`, naming each check that failed |
<!-- probes:end -->

A worker that is [retiring](../operations.md#retiring-a-worker-sigusr1) adds `"retiring": true` to
`/readyz` and keeps the status its checks give: it is not to be restarted.

A `503` from `/readyz` names each failing check and says one sentence about it; the cause is in the
process's log, never in the body, because nobody identified the caller:

```json
{"ready": false,
 "checks": {"engine": {"ok": false, "detail": "the durable engine did not answer"},
            "registry": {"ok": true}, "identity": {"ok": true}},
 "failing": ["engine"]}
```

It answers within a bounded time whatever a check is waiting on — twice the engine's read deadline
(`BEEVERFORGE_ENGINE_DEADLINE`, three seconds by default) and a second more, seven seconds by
default — and a late check is named, never the one beside it. Each dependency is asked at most once
every five seconds, by one question at a time, however many supervisors ask, and never on a thread
the authenticated routes need: readiness is not load on a dependency that is already struggling,
and asking it cannot slow anybody else down.

Each ask is a request like any other, so the panel's log has a line for it: with the compose
file's healthchecks, one `uvicorn.access` line per probe, every 15 seconds, in either log format.
The worker's log says once where it answers, and readiness logs one `NOT_READY` warning when a
check starts failing and one line when it answers again.

## 4. Streams

Each stream is authorized at the open, like any request, and asked again about every ten seconds
while it stays open: a credential that stops opening its path ends the stream.

| stream | transport | frames | how it ends |
|---|---|---|---|
| `/api/stream` | WebSocket; `?project=<name>` to follow one project, or send `{"project": "<name>"}` to follow another without dropping it | JSON with a `kind`: `hello` (the tick, and `confined_to` for a confined caller), `update` (what changed for the project), `refused` (a re-subscription naming a project outside the confinement), `bye` (why it stopped) | closed with 1008 when the credential is refused, 1011 when nobody could be judged |
| `/api/product/stream` | WebSocket; a browser on the API's own origin opens it on the cookie alone, with no credential in its address | JSON with a `kind`: `hello`, `subscribed`, `history`, `earlier` (the page before the one shown, answering `{"kind": "earlier", "before": <cursor>}`), `said`, `reply`, `reply_partial` (the answer so far, whole, at most every 150 ms), `status` (what the turn is doing), `staged`, `presence`, `ack`, `refused`, `resync`, `bye`; a page may send `{"kind": "stop", "id": <an id of its own>}` to end the answer in progress, and is answered by an `ack` under that `id`: `ok: true` with `state: "stopping"` when the stop was taken, `ok: false` with the reason in `text` when the answer is not this person's to stop, nothing is running, or the conversation could not be asked just then | the same codes |
| `/api/temporal/stream` | Server-sent events | a JSON frame of the jobs' state — the jobs, whether the poller runs, the build — on connect and whenever it changes; `"jobs": null` when the engine cannot be read | a named event, `ended`, with why: `signed_out`, `not_allowed` or `unavailable` |
| `/api/jobs/{project}/{issue}/stream` | Server-sent events | the run's log events as they are written; a reconnect resumes from its `Last-Event-ID` (`v2-<n>`) | the same `ended` event |
| `/api/v1/events` | Server-sent events; `Last-Event-ID` (or `?cursor=<id>`) to resume, `?product=<key>` or `?card=<project>/<ref>` to narrow | one JSON frame of the envelope [`events.schema.json`](events.schema.json) describes, with `id: <n>`; a cursor the kept journal does not cover is a `resync` frame | the same `ended` event |

On `/api/product/stream`, an `ack` or a `refused` names the product it answers about, as
`product` (the product's key), when it answers about one the credential may read: the `ack` of a
message sent into the subscribed conversation, the `refused` of a conversation of that product, or
of a message or a page asked of the subscribed conversation that broke on the server. It names
none before a subscription, for a project with no product role, or to a credential that may not
read the product area (#1088).

Every frame about one conversation also names it, as `conversation` (the conversation's key):
everything that follows a subscription — `subscribed` onwards — and the `ack` and `refused` of what
was asked of the subscribed conversation (#239). A client that follows several conversations routes
by it.

**What `history` carries after the recorded turns.** The transcript records a person's line when its
turn begins, so a message can be taken (`ack` with `state: "queued"`) and not be in it for minutes.
`history` carries those too: after the recorded turns, oldest first, each with `waiting: true`,
`role: "person"`, the `id` its `said` frame carried, `actor`, `mine`, `text`, its `attachments`,
`ts: ""` and `took_s: null`. It is shown to whoever is shown the conversation. They are read from the
conversation itself, in the durable engine, so every API process answers the same, and a restart
loses none. `earlier` never carries one.

- A page draws them as sent and not yet taken up, and **replaces them with what the next `history`
  says**; it matches by `id`, which the recorded turn and the `reply`'s `in_reply_to` carry too.
- Messages one person has waiting are answered in one turn and recorded as **one** line, their texts
  joined, under the last one's `id`: the other ids are not in a later `history`.
- A message stops waiting when its turn is recorded or answered (a turn that was stopped or could not
  be run is answered too), and a conversation that was forgotten has none.
- A message the room said to somebody else waits for no turn and is never listed as waiting.
- A message is listed only when the conversation itself says it is in line or being taken up. One
  whose place could not be read is left out, never guessed.
- The limits: the conversation keeps the last 32 messages it heard, the first 4000 characters of each
  (less where the installation seals them), for as long as its current run. A turn that reached its
  time bound while still waiting to be run is listed under its own `id` alone, without the others it
  took with it. Reading what waits is given 2 seconds; when the engine does not answer (no worker
  running) `history` carries the recorded turns alone, beside a `presence` of `offline`.

**One typed description of every frame (#679).** The four streams above still send their frames
in the shapes the table gives; the one stream that sends the envelope itself is `/api/v1/events`.
[`events.schema.json`](events.schema.json), committed beside `openapi.json`, names one envelope —
`kind`, `id`, `at`, `project`, `product` when one applies, and `data` — and a data model per kind:
the sockets' `kind`s, `jobs` for the temporal stream's frame, `log` for a run's log line, and
`ended`. A frame of the four above is that envelope's `data`, less the socket's own `kind` (and less
the floor `update`'s `project`, and the `product` an `ack` or a `refused` names, which the
envelope carries); `id` and `at` are not on those frames. `product` is required for the kinds a product conversation emits (`subscribed`,
`history`, `earlier`, `said`, `reply`, `reply_partial`, `status`, `staged`, `presence`, `resync`), is what an `ack` or a
`refused` frame names when it names one, and is absent or `null` for every other.
It is generated, never edited by hand: `tests/test_the_integration_contract_is_published.py` fails
when it is not what the models generate, and `python -m beeverforge.api.events` writes it again.

**`GET /api/v1/events` is the one typed, resumable stream (#529).** What the four streams push
arrives there as one JSON frame of that envelope, sent as an unnamed server-sent event
with `id: <n>`; the frame validates against `events.schema.json`. Without an id the stream starts
at the next event. A client that reconnects with `Last-Event-ID: <n>` (or `?cursor=<n>`) gets every
event after it, in order, none lost and none repeated; a cursor older than the journal this process
keeps (the last 4096 events), or one from before this process restarted, answers with the schema's
`resync` frame rather than pretending nothing was lost (its `product` is the stream's `?product=`
key, or `*` for an unfiltered stream; its `data.conversation` is `*`).

**Narrowing.** `?product=<key>` sends the envelopes that name that product, and the floor's, the
jobs' and the logs' of that product's projects, cut to them: an `update`'s `projects` rows and
`chat`, a `jobs` frame's `jobs` and the poller's `intake`. A change in another product alone sends
nothing. The `id`s are those of the one journal, so a narrowed stream sees gaps between them.
`?card=<project>/<ref>` sends the events of that card's run (a `log` frame whose `ticket_id` is
the cleaned reference, and any frame naming it in `ticket_id`, `issue` or `ref`). The stream is the
floor's, authorized at the open and asked again about every ten seconds like the other streams, and
the four streams above keep working unchanged.

**What it reads.** No other stream has to be open. While `/api/v1/events` has a reader on a
process, that process reads each of these once, however many readers there are, and it reads none
of them once the last has left:

- the floor, every 2 seconds: the project list and every registered project's messages;
- the durable jobs, every 2 seconds, as `/api/temporal/stream` sends them;
- the logs of running jobs, at most 32 at once (a remote box's about every 4 seconds), the last 64
  lines of one it had not read, and one last read when a job stops running; and, with `?card=`,
  that card's log (the last 1024 lines the first time). The log of no other card is followed;
- for a reader whose credential opens the product area, at most 8 product conversations per
  project: the room, the reader's own first conversation, then the shared ones and the reader's
  own that moved last. The list is read again about every 30 seconds, and a conversation followed
  for the first time is told from then on. Any other conversation arrives while a socket of
  `/api/product/stream` follows it.

A stream that has just opened is told the jobs as they stand, and, when it resumes nothing, the
floor too. Such a client is not sent the frames that answer one socket's own requests (`hello`,
`subscribed`, `history`, `earlier`, `ack`, `refused`): it has no socket to ask. A frame that
answers or describes one person's chat (`presence`, `staged` and the like) reaches that person
alone, and so does what is said in a conversation not every reader of the product may open.

## 5. What is not here yet

The guide to a front end of your own, with a minimal example, is
[building-a-front-end.md](building-a-front-end.md). A whole one is
[BeeverForge/beeverforge-panel](https://github.com/BeeverForge/beeverforge-panel) (above): the panel
built outside this tree on this contract alone, which the compose file runs as the service `panel`.
Only the reads that declare
their model are under `/api/v1/` (#678, #940); the actions and the deliberately unversioned reads
(section 3) are not versioned yet. One stream sends the envelope
[`events.schema.json`](events.schema.json) describes (section 4): `/api/v1/events`, with an `id` a
client resumes from after a reconnect. The four streams above stay until the panel has
moved to it.
