# Deployment configuration — every knob of a running installation

> **Not the one you want first.** If you are setting up a project, read
> [`reference/configuration.md`](reference/configuration.md) — it explains the three places
> configuration lives (the manifest, the registry, the environment) and who owns each. THIS file is
> the operator's reference for a deployment that already exists: infrastructure, parameters,
> rotation, and the optional modules.

> **It drives `infra/`, which is not in this tree.** That directory and the deployment it stands
> up ship with the `beeverforge-aws` **add-on package** — one cloud realisation, never the
> platform ([STATUS.md](STATUS.md) lists what leaves with it). Every `infra/…` path below is a
> path inside that package's checkout, and every parameter store, region and console name with
> it; a deployment on your own machines has none of them and configures itself through
> `.env.compose` and the registry.

Every knob of the deployed system and how to change it. The examples use `eu-west-2`; use your
own region. All AWS commands assume your credentials are exported. Nothing here is a console
click — the durable config is IaC (`infra/terraform/`) + a few SSM parameters. See also
the `beeverforge-aws` package's own `docs/runbook.md` (incident response on that deployment) and
[`glossary.md`](glossary.md).

> **`SSM_PREFIX` — the parameter namespace you own.** Every secret below lives at
> `<SSM_PREFIX>/<name>`. It is terraform's `ssm_prefix` variable and, for `infra/deploy.sh`, the
> `BEEVERFORGE_SSM_PREFIX` environment variable; both default to `/beeverforge`. Nothing here names a namespace
> belonging to somebody else — you create these parameters in your own account. Export it once and
> every command on this page copy-pastes:
>
> ```bash
> export SSM_PREFIX="/beeverforge"   # the default; or whatever namespace your deployment owns
> ```

---

## 1. Agent credential pool (token failover)

The coding agent's credentials live in **SSM Parameter Store** (SecureString, free) as a
**JSON array** — so one exhausted or revoked token fails over to the next before the job
pauses (see [`autonomous-flow.md`](autonomous-flow.md)).

- **Parameter:** `$SSM_PREFIX/agent-tokens`
- **Format:**
  ```json
  [
    {"id": "primary", "type": "subscription", "token": "sk-ant-oat01-..."},
    {"id": "backup",  "type": "subscription", "token": "sk-ant-oat01-..."}
  ]
  ```
  - `type`: `subscription` (sets `CLAUDE_CODE_OAUTH_TOKEN`) or `api` (sets `ANTHROPIC_API_KEY`).
  - Order matters: the agent tries them top-down, rotating on a rate-limit / auth stop.
    Only when **all** are spent does the job pause (30-min durable backoff).
- **Set / update the pool:**
  ```bash
  POOL='[{"id":"primary","type":"subscription","token":"<TOKEN-A>"},
         {"id":"backup","type":"subscription","token":"<TOKEN-B>"}]'
  aws ssm put-parameter --region eu-west-2 --name "$SSM_PREFIX/agent-tokens" \
      --type SecureString --value "$POOL" --overwrite
  ```
  Picked up **per job launch** — no redeploy. A single token is fine (`[{...one...}]`);
  add more only when you want failover / more throughput.
- **Get a subscription token:** `claude setup-token` (on a machine logged into the plan).
- **No pool set?** The agent falls back to the single `$SSM_PREFIX/claude-oauth-token` (§2).

---

## 2. Secrets

All secrets are **SSM Parameter Store SecureString** (free; the platform moved off Secrets
Manager, which charges $0.40/secret/mo and none of its rotation is used here). ECS injects them
into the worker / sandbox / panel at task start via the execution role.

| Parameter | What it is | Rotate when |
|---|---|---|
| `$SSM_PREFIX/agent-tokens` | the agent token **pool** (§1) | a token is revoked / you add capacity |
| `$SSM_PREFIX/claude-oauth-token` | single Claude token (fallback) | ~1y, or on revoke |
| `$SSM_PREFIX/temporal-api-key` | Temporal Cloud API key | **~90 days** (Cloud keys expire) |
| `$SSM_PREFIX/bot-app-private-key` | GitHub App private key (PEM) | on GitHub App key rotation |

**Set / rotate any of them:**
```bash
aws ssm put-parameter --region eu-west-2 --name "$SSM_PREFIX/<name>" \
    --type SecureString --value "<value>" --overwrite
# PEM from a file:
aws ssm put-parameter --region eu-west-2 --name "$SSM_PREFIX/bot-app-private-key" \
    --type SecureString --value "$(cat key.pem)" --overwrite
```
After rotating a secret the **worker/panel materialize it at startup**, so force a fresh
task to pick it up:
```bash
aws ecs update-service --cluster beeverforge-sandbox --service beeverforge-worker --force-new-deployment
aws ecs update-service --cluster beeverforge-sandbox --service beeverforge-panel  --force-new-deployment
```
Sandbox (job) tasks read the current value per launch — no action needed.

---

## 3. The panel (deployed)

The panel runs on **AWS App Runner** (`beeverforge-panel`) — a managed container host that gives
a **stable HTTPS URL** out of the box, so a link shared with a partner never breaks. It's
gated by a **token**, not by IP (right for dynamic IPs + sharing). App Runner can't run
ARM, so the panel uses a dedicated **amd64** build of the worker image (worker/jobs stay
ARM/Graviton). Defined in `infra/terraform/panel_apprunner.tf`, OFF by default.

**That image answers the API and no page.** It is the core, and the page is the panel's own image,
which the compose stack starts in front of it ([below](#what-answers-on-the-panels-port)). A browser
that opens the App Runner address gets a 404 at `/`; running the panel's image in front of it there
is not described here.

- **Build the amd64 panel image + deploy:**
  ```bash
  SHA=$(git rev-parse --short HEAD); ECR=<your-aws-account-id>.dkr.ecr.eu-west-2.amazonaws.com
  aws ecr get-login-password --region eu-west-2 | docker login --username AWS --password-stdin "$ECR"
  docker build --platform linux/amd64 --build-arg BASE_PLATFORM=linux/amd64 --provenance=false \
      -f docker/worker.Dockerfile -t "$ECR/beeverforge-worker:${SHA}-amd64" .
  docker push "$ECR/beeverforge-worker:${SHA}-amd64"

  cd infra/terraform
  export TF_VAR_panel_apprunner_image_tag="${SHA}-amd64"
  export TF_VAR_panel_token="$(python3 -c 'import secrets;print(secrets.token_urlsafe(24))')"
  terraform apply -var image_tag=<current-worker-sha>       # image_tag = the ARM worker tag
  echo "panel token: $TF_VAR_panel_token"                   # keep it — it's the access key
  terraform output -raw panel_apprunner_url                 # → https://xxxx.eu-west-2.awsapprunner.com
  ```
  - `panel_token` → `BEEVERFORGE_PANEL_TOKEN`. **All `/api/*` routes require it**, reads
    too. Sent as a Bearer header (fetch) or a
    same-origin cookie / `?token=` (SSE). The live socket (`/api/stream`) reads all three, in
    that order, and is opened or refused on exactly the answer a `GET` would get — a browser
    cannot set a header on a WebSocket, a dashboard of your own can. Share the **URL + this
    token** with viewers. The product chat's socket (`/api/product/stream`) is gated the same
    way as a read of the product area, so a product credential opens it; the panel opens it with
    the cookie alone and puts no credential in its address.
  - **`BEEVERFORGE_PANEL_TOKENS` — one secret per person (C-26).** Prefer this: with the shared token
    alone, everybody holding it is the same person, so *who approved that production release* has
    no answer. Rows are `token:id[:display]`, comma-separated:

    ```
    BEEVERFORGE_PANEL_TOKENS="s3cret-a:ana:Ana Lima,s3cret-b:leo:Leo Martins"
    ```

    Every action's audit line then names the person instead of the word `panel`. The shared token
    keeps working alongside it (a caller presenting it is recorded as `anonymous`, and one
    `BEEVERFORGE_IDENTITY_ANONYMOUS` log line says so), so a deployment can migrate without an outage —
    and **either variable alone closes the panel**. With *neither* set the panel is open, which is
    the local-development posture and must not be the production one.
  - **Areas and roles (ADR-0057).** `floor` and `product` are the two areas; a credential holds
    one of seven roles: `viewer`, `requester`, `product-owner`, `operator`, `approver`, `admin` or
    `producer`, which only hands a product over ([handoff](reference/handoff.md)).
    Every action declares its least role, `/api/actions` and `beeverforge actions` list it, and
    `/api/whoami` lists the asking credential's roles. `factory` is now `floor`
    (`policy.authz.FACTORY` logs `BEEVERFORGE_AUTHZ_SCOPE_RENAMED` for one release).
    **Upgrade mapping (D6):** panel tokens and group-less invitations become `admin`; product
    tokens `requester`; board tokens and `people invite --board` `operator`; project `admins`
    `operator`; `product.admins` `product-owner`; `BEEVERFORGE_PROD_APPROVERS` and store logins
    `approver`; OIDC `product` maps to `requester`, `floor` to `operator`, a role name to that
    role, and an uncovered subject to `admin`. A panel credential keeps its product-area reads and
    gains no product-owner write; the CLI is the break-glass path. Role names also work in
    `BEEVERFORGE_OIDC_GROUPS` (`eng-leads=operator,release-board=approver`). A project's
    registry entry may also carry `roles: {operator: [...], product-owner: [...], approver: [...]}`,
    read beside its `admins` and `product.admins` aliases.
    **Confinement to projects (ADR-0057 D3).** A `project:<name>` group confines its holder to that
    project (several union; none unconfined). Only the deployment confines: `BEEVERFORGE_OIDC_GROUPS`
    may repeat a group for several platform groups, a provider group named `project:…` is dropped
    unless the map names it,
    `beeverforge people invite --projects alpha,beta` confines an invitation, and local token rows
    are unchanged. It only narrows: acts stay on its projects, a project outside answers as
    unregistered, project-less and installation rows are refused, lists, the floor, the budget,
    the costs, the streams and the sockets answer only its projects (`confined_to` marks the
    answer, and the sockets' opening frames), while the health read answers 403 `confined`; an
    upgrade confines nobody.
  - **`BEEVERFORGE_PRODUCT_TOKENS` / `BEEVERFORGE_PRODUCT_TOKEN` — a credential that is NOT an operator's** (the `requester` role).
    Same two shapes as above, for somebody who writes requirements and does not run the floor —
    a business analyst, typically. A caller presenting one may use the five product actions
    (`product_status`, `product_say`, `product_propose`, `product_accept`, `product_drop`) and is
    refused every other row **by name**: `merge`, `skip`, the production-release gate.

    ```
    BEEVERFORGE_PRODUCT_TOKENS="s3cret-c:bia:Bia Rocha"
    ```

    This is a different question from `admin`, and both answers are needed. The holder *is* an
    admin of the product area — accepting a requirement is the most consequential act there — and
    still cannot land a pull request. Before these existed the only way to let a BA propose a
    requirement was to hand over the panel token, which also handed over the merge button.

    A secret configured in **both** a panel variable and a product one resolves to the **product**
    credential: a copy-paste mistake must not be able to widen a BA into an operator. And these
    variables **count as configuration** — a deployment that sets only these is closed, not open.

    **The product owner reads the board too** (#562): a product credential may open
    `/p/<project>/board` for a project with a product role and read it (`GET /api/board/<project>`),
    with no second credential, and a card on it (`?card=`) as their own page does. Not a pull
    request's diff (`?pr=`): code stays on the floor. Moving a card stays an action of the board;
    what the product owner could already do to a card the role filed — close it, correct it — is
    still theirs.
  - **`BEEVERFORGE_BOARD_TOKENS` / `BEEVERFORGE_BOARD_TOKEN` — a credential for the floor and
    nothing of the product owner's** (#562), the `operator` role, **deprecated for one minor
    release** (still accepted as `operator`, logging `BEEVERFORGE_BOARD_TOKEN_DEPRECATED`; grant
    `operator` through a project's `admins` or an OIDC group). Same two shapes, for whoever runs the
    board and is not the product owner: the
    holder reaches the floor — the board, the jobs, the actions — and is refused the product
    owner's area **by name**: its page, its chat, its documents and attachments, the `product_*`
    rows. The panel token stays what it was, the administrator's, and reaches both.

    ```
    BEEVERFORGE_BOARD_TOKENS="s3cret-d:leo:Leo Martins"
    ```

    A secret in both a product and a board variable resolves to the product credential, as above;
    these variables count as configuration too.
  - **`BEEVERFORGE_PRODUCER_TOKENS` — a machine that hands a product over** (the `producer` role,
    #263), one `token:id:display` per producer and no shared form. It reaches the four handoff
    steps of [the handoff contract](reference/handoff.md#handing-a-handoff-over-the-api) and nothing
    else: no page, no list, no stream, and no import. These variables count as configuration too.

    ```
    BEEVERFORGE_PRODUCER_TOKENS="s3cret-e:studio:The Studio"
    ```

  - `BEEVERFORGE_IDENTITY` names the identity provider; `local` (the default) is the variables above.
    A provider that asserts groups grants a scope by naming it (`product`); groups it does not
    recognise are ignored rather than treated as areas. SAML and the like are add-ons registered
    as `identity.<kind>` in the `beeverforge.adapters` entry-point group
    (`beeverforge/identity/registry.py` consults it), not a second gate.
  - **People by invitation — `beeverforge people invite <id>`.** The token variables are the
    operator's; the tenth person does not get one changed to be able to say yes to a requirement.
    An operator (from the worker's shell, or the `people_invite` action on the panel) issues a
    one-time link; the person opens it, chooses a name and a password (at least 12 characters,
    stored as scrypt), and is a **known** person `via=local` with **who vouched for them**
    recorded. From then on the panel has a sign-in form at `/auth/login` and `/auth/logout` ends
    a session — and what it left open: the panel's live streams ask about the credential they
    were opened with again every few seconds, whatever the identity provider, and close with a
    typed `ended` event once it is revoked, expired or no longer allowed their path.
    `--product` scopes them to the product surface, exactly as a
    `BEEVERFORGE_PRODUCT_TOKENS` row would, and `--board` (deprecated for one minor release) to
    the board, as an `BEEVERFORGE_BOARD_TOKENS` row would (an invitation with neither is the administrator's); `--projects alpha,beta` confines them to those projects besides; `beeverforge people list` shows who is registered and
    which links are still open (a link lasts 7 days, a session 30). `beeverforge people revoke
    <id>` (the `people_revoke` action) takes a person off again — their registration, every
    session they hold and any link still open for them — and refuses the last person registered
    while no token variable is set, since the panel would then open to whoever arrives; revoking
    the last person invited to neither area leaves nobody but the shell to invite an
    administrator. Not open sign-up: a person
    nobody vouched for would be a name in an audit line nobody stands behind. The people live in
    the metrics store the worker and the panel share (`BEEVERFORGE_METRICS_SINK=sqlite` on
    compose); a deployment whose sink keeps nothing is told so at the shell, before a link is
    minted. **An id the host grants `approver`** (a login in the legacy approver store, a name in
    `BEEVERFORGE_PROD_APPROVERS`, an id under a project's `roles: approver`) **is invited at the
    host only**, with `beeverforge people invite`: the `people_invite` action refuses it, and a link
    the action issued before the grant no longer registers. No verb grants that role, and while the
    store or the registry cannot be read the action invites nobody. Somebody already registered
    keeps their registration, so look at `beeverforge people list` before granting a login
    `approver`. **Once anybody is registered the panel is closed** — the same rule as setting a
    token variable. **And while that store cannot be read the panel is closed too**, answering
    `503 identity provider unavailable` rather than `401`: it cannot tell who is registered, and
    that is not the same as nobody being. The panel's log names the cause
    (`BEEVERFORGE_PEOPLE_UNREADABLE`); a token from the variables above needs no store and still
    gets in; and it clears by itself, with nothing restarted, when the store answers again.
  - **`BEEVERFORGE_IDENTITY=oidc` — log in through your own identity provider.** OpenID Connect is
    a standard, not a vendor, so the row ships in the core: Entra ID, Okta, Keycloak, Google and
    Auth0 all speak it. Register the panel as a web application at the provider with the
    callback `https://<panel>/auth/callback`, then:

    ```
    BEEVERFORGE_IDENTITY=oidc
    BEEVERFORGE_OIDC_ISSUER=https://login.microsoftonline.com/<tenant-id>/v2.0   # or your Keycloak realm, Okta org, https://accounts.google.com …
    BEEVERFORGE_OIDC_CLIENT_ID=<the client id the provider issued>
    BEEVERFORGE_OIDC_CLIENT_SECRET=<its secret — optional; a public client uses PKCE alone>
    BEEVERFORGE_OIDC_REDIRECT_URL=https://<panel>/auth/callback   # set it behind a TLS-terminating proxy
    BEEVERFORGE_OIDC_GROUPS="BF-Product=product,eng=operator,eng=project:alpha"   # <provider group>=<platform group>, repeated left maps one-to-many
    ```

    The panel sends a browser with no credential to `/auth/login`; the provider's `id_token`
    comes back as the panel credential and every request is verified against the issuer's
    published keys — no session store. **Who may log in at all is decided at the provider**
    (assign the application to the people or groups who may enter: *user assignment required*
    on Entra, app assignment on Okta, an *Internal* app on Google); the platform decides what
    they may reach. `BEEVERFORGE_OIDC_GROUPS` maps a provider group to the platform's word for
    it — `product` grants its members the `requester` role, as `BEEVERFORGE_PRODUCT_TOKENS`
    does, `floor` the `operator` role, as `BEEVERFORGE_BOARD_TOKENS` does, and a role name
    (`viewer`, `requester`, `product-owner`, `operator`, `approver`, `admin`, `producer`) that
    role — and a group not named passes through unchanged (and grants no role unless it is literally `product`
    or `floor`), so a project's `admins` may name it
    directly — **which means a group name the provider emits can match an allowlist entry on its
    own**: the map is not the only thing that decides, so read `admins` and `product.admins` as
    lists of *ids or group names* and pick names your directory does not already use by accident.
    A provider group may be mapped more than once, to several platform groups, and a right-hand
    `project:<name>` confines its holders to that project (several are their union); a provider
    group whose own name starts with `project:` and that the map does not name is dropped and
    logged, because only the
    deployment's map confines anyone.
    A person's id is their `email` claim (`BEEVERFORGE_OIDC_ID_CLAIM` names another;
    `BEEVERFORGE_OIDC_GROUPS_CLAIM` names the groups claim, default `groups`;
    `BEEVERFORGE_OIDC_SCOPES` the scopes asked for, default `openid profile email`;
    `BEEVERFORGE_OIDC_THEME_CLAIM` the claim with the theme the person chose, read only when set).
    Spell the id the same way in `admins` and `product.admins`. **An `email` id must be one the provider marked
    verified** (`email_verified`): assigning the application gates who may *enter*, not which
    address an admitted person claims, and on a directory that admits self-asserted addresses —
    guest identities on Entra, self-registration on Keycloak, a database connection on Auth0 —
    an unverified address would be an allowlist entry anyone could take. A provider that emits no
    `email_verified` at all is accepted only when the deployment writes that down:
    `BEEVERFORGE_OIDC_TRUST_UNVERIFIED_EMAIL=1`. `/auth/logout` ends the panel's session — the
    provider's own session outlives it, so the next login is usually silent. A misconfigured row
    refuses every request with a 503 naming the variable, never falls back to open; a token
    deployment's variables are ignored on an `oidc` one.
  - The URL is **stable** — it doesn't change on redeploy/restart.
- **Update the panel after code changes:** rebuild the amd64 image with a new tag and
  re-apply with the new `TF_VAR_panel_apprunner_image_tag` (auto-deploy is off, so the tag
  change is what rolls it).
- **Turn OFF:** `unset TF_VAR_panel_apprunner_image_tag` → `terraform apply` → the service
  is destroyed.
- **Cost:** ~$5–8/mo (0.25 vCPU / 0.5 GB; active vCPU billed only while someone's viewing).
- **Note:** an older Fargate-based panel (`panel_service.tf`, gated by `panel_allowed_cidr`)
  is kept OFF as a fallback; App Runner is the deployed one.

---

### What answers on the panel's port

The panel is an image of its own
([BeeverForge/beeverforge-panel](https://github.com/BeeverForge/beeverforge-panel),
[ADR-0059](adr/0059-the-react-panel-replaces-panel-html.md)). The compose stack starts it on
`PANEL_PORT`, on the address `PANEL_BIND`, and it passes the API (`/api/*`), the streams, the
sign-in (`/auth/*`) and the previews on to the core over the stack's own network. The core serves
no page and publishes no port on the machine: a script that calls the API uses `PANEL_PORT`. A core
started without the compose file (`beeverforge serve`, `beeverforge up`, `beeverforge worker
--with-panel`) answers the API on its port, and no page.

A dashboard served from another origin is admitted by `BEEVERFORGE_PANEL_ORIGINS`. A stack that
runs without the panel, for screens of your own, is
[a compose override](reference/building-a-front-end.md#4-running-without-the-panel).

**Five rows are no longer read**, and the log names any that asks for something other than the
above: `BEEVERFORGE_PANEL_REPLICAS`, `BEEVERFORGE_PANEL_PULL`, `BEEVERFORGE_CORE_PAGE`,
`BEEVERFORGE_CORE_PORT` and `BEEVERFORGE_DEFAULT_FRONT_END`. Delete them.

## 4. Prod-release approvers (panel)

Only relevant when a project promotes to prod. Production is approved by the signed-in person
holding the `approver` role (ADR-0057 D4/D5), within the step-up window
(`BEEVERFORGE_APPROVAL_STEP_UP_SECONDS`, five minutes by default, `0` turns it off and the
panel's approval dialog says so beside the approve button). The role is granted by
the registry's `roles:`, `BEEVERFORGE_PROD_APPROVERS`, the identity provider's group map, or — until
BeeverForge 1.1 — an entry in the legacy approver store.
```bash
export TF_VAR_prod_approvers="alice,bob"   # comma-separated logins → BEEVERFORGE_PROD_APPROVERS
```
Locally: `beeverforge approver add <login>` (password prompt; salted scrypt stored, a legacy
unsalted SHA-256 entry still accepted). The verb writes the legacy store, which is deprecated until
BeeverForge 1.1 and prints that notice with the remedy: the role is granted in the registry's
`roles:` or the identity provider's group map. Its entries — `~/.beeverforge/approvers.json`,
`BEEVERFORGE_APPROVERS` or `BEEVERFORGE_APPROVERS_FILE` — are read as people holding the
`approver` role. While that store is there and cannot be read, nobody approves a production release
with the `approver` role, whatever grants it to them, and the refusal says why; no store at all is
not a problem.

**Four eyes on production** is `BEEVERFORGE_PROD_FOUR_EYES=on` (off by default, so an upgrade
behaves as before). When on, `approve_prod` and `promote` refuse an approval by the card's
requester, naming them, with `data.reason: four_eyes`; a card with no recorded requester the
platform can compare — opened by hand, before the requester record
existed, from the command line, or by a chat user the platform could not name — is refused with
`data.reason: requester_unknown` and says so instead of guessing. The requester compared is the
identity the core recorded when it opened the card, never the card's editable text and never a
display name or an e-mail spelling. A split card's parts keep their parent's requester. A card with
no record cannot be approved by anybody while four eyes is on: whoever operates the deployment sets
it off to release it. See the setting's row in
[the configuration reference](reference/configuration.md#the-environment).

---

## 5. Projects

A project is **data, not code**. Two places, both committed:

1. **`deploy/registry.yaml`** (baked into the worker image) — the platform's list of
   projects: name, repo, board owner/number, forge/tracker.
2. **`.beeverforge/project.yaml`** in *that* project's repo — its gates, validation commands,
   reviewers, environments, and `merge_policy`.

**Add a project:** edit both, then `infra/deploy.sh` (rebuilds the image with the new
registry). Locally you can also register via the panel's **New project** or
`beeverforge project add ...`.

Key `.beeverforge/project.yaml` fields. The manifest is **strict** — an unknown key (a typo like
`max_cost:`) fails the manifest load, it is never silently ignored:
```yaml
merge_policy: auto        # auto-merge green + approved PRs; or `human`
environments: {}          # map of name → target; e.g. {staging: {...}, prod: {...}}. Empty → stop at the PR.
# NOTE: the durable merge-wait (14d) and prod-approval window (3d) are workflow-level
# defaults, NOT manifest fields — do not set them here.

# Cost ceiling (ADR-0002). Opt-in (unset → off).
# max_cost_usd: 8.0       # per-token (API) billing only — see note below

# DEPRECATED — `max_plan_files` and `max_plan_steps` are still ACCEPTED by the manifest and are
# read by NOTHING (ADR-0013: sizing is INVEST-only — a rename or a legitimately full-stack
# feature may touch many files and still be one ticket). They were documented here as a live
# blast-radius gate, so a project could set them, load cleanly, and run with no ceiling at all
# while believing it had one. The loader now says so out loud when a manifest declares them.
# Use `max_cost_usd` for a real ceiling.

# Bounded gate repair (ADR-0001 D-12). When one of YOUR gates fails, the executor gets this many
# fix attempts before the card is handed to a human. Default 5; 0 disables. The cost ceiling and
# the effort budget end the repairs earlier. A gate that only reached its time names no failure to
# fix, so when every red gate did, the card stops at once and says which setting gives it more
# (`timeouts.gate_minutes`, or the gate's own `timeout_minutes`). After a repair that finishes and
# changes nothing on the branch the gates run once more; still red, no further repair is made.
repair_max_attempts: 5

# Bounded review-repair (ADR-0006). A criterion the review reads as not met earns this many
# autonomous builder passes (+ an independent re-review) in either review mode; on a REJECTED
# review with actionable findings, blocking mode earns them too. Default 1 (the review is
# subjective — more rounds risk ping-pong); 0 disables (straight to human). Tune per project.
review_repair_max_attempts: 1

# On-demand e2e (ADR-0008). A ticket with the `e2e_label` isn't implemented — the platform
# DISPATCHES this workflow (a workflow_dispatch GitHub Actions workflow), watches it, and
# reports pass/fail on the ticket. Lets e2e leave the heavy every-PR CI. Unset workflow → off.
e2e_workflow: e2e.yml     # the workflow to dispatch (gh workflow run)
e2e_label: e2e            # the board/issue label that routes a ticket to "just run e2e"

# Post-merge deploy WATCH (ADR-0005). Opt-in; unset → no watch. After the bot merges to
# main, the repo's OWN CI deploys; the platform observes that run on the merge commit and
# notifies its outcome. It NEVER blocks — the merge already freed the floor.
post_merge_deploy:
  workflow: deploy.yml    # the deploy workflow to observe (gh run list --workflow)
  env: dev                # label for the notification ("dev deploy ok")
  timeout_minutes: 30     # give up watching after this → notify a timeout, never hang
```

> **`review_repair_max_attempts` — react to a rejection, once (ADR-0006).** A rejected review
> with concrete findings gets one bounded autonomous fix + a fresh re-review before parking for
> a human, so the common case (a fixable rejection) self-heals and the floor-at-merge queue
> keeps flowing. The cap is the anti-ping-pong mechanism; raise it only if usage shows it helps.
>
> **An unmet criterion gets that pass in either review mode (#1300).** A criterion the review
> reads as not met earns one builder pass with the reviewer's finding even under `advisory`,
> because the acceptance gate holds the merge for it anyway; what is still not met after it goes
> to the Tech Lead's pass, not straight to the person who asked for the card. `advisory` keeps
> its meaning for findings that are not criteria: those stay a comment and trigger no repair.
> Under `review_mode: blocking`, a rejected review with actionable findings gets the loop as
> before.
>
> **When a merge that waits for a person is decided again.** A merge left to a person by something
> the platform computed itself (a named test the declared `test_inventory` does not list, for
> example) is decided again without anybody asking, when the project's declaration (this manifest
> or its profile) or the platform's version changes. The review that stands is kept and no model is
> called; `setup:` and `test_inventory` run again, and if the policy now merges, the card says so.
> Each change is tried once, and nothing is said while the merge is still held. It never lifts a
> hold that is the project's rule for its people (`merge_policy: human`, a check by hand, a risky,
> protected or undescribed part, a look before the merge), a review that rejects or could not be
> read, the hold on a change a pass or a correction wrote, or a merge a person already took up at
> its gate (a review they asked for there, for example); and it merges no commit other than the
> one that review read. A change of the declaration is noticed within a few minutes. A remote box
> whose image is older than the worker does not know this and reads the change with the reviewer
> instead; its answer is not used, so keep the box image at the worker's version.

> **The end of a run reads the list of tests.** Where the project has a list of its tests
> (`test_inventory`, its own or the one its stack's preset ships) and a test is named for a criterion, the command runs at the end of every run, a resumed one included,
> also when the tests could not be counted at the start. If it cannot be read there, no named test
> counts as run and the merge stays with a person.
>
> **The start asks what the end will ask of a named test.** Before a card takes the lane, the test
> the card or the verified plan names for a criterion is held to the end's own rule: a file of a
> kind no declared gate runs is refused there. A test the card names is the card's to correct, also
> with the door in `shadow`; one only the plan names is the operators', and holds nothing in
> `shadow`. What needs the list of `test_inventory` is asked in the run, once `setup:` has run and
> before the builder: a test already in the tree that the list leaves out, while it names other
> files of its kind. A test the card names then stops the card. One only the plan names ends the job
> as a start refused: nothing is built, the lane is free, the card goes back to the backlog, the
> operators are told, and the same text on the same commits is not started again. Nothing is held
> for a test still to be written, for a list that names no file of its kind or a project with no
> list, for a card a product admin started as it is, or where the run may change the answer: the
> plan creates or changes the test's file, or the plan or the card changes the project's manifest or
> a file the `test_inventory` command names.
>
> **A re-review a person asks for reads the list of tests again.** Where the project declares
> `test_inventory`, asking for a review at the merge gate runs `setup:` and then `test_inventory` on
> the commit being read, so the tests named for the criteria are looked up as at the end of the run.
> The re-review therefore takes as long as `setup:` does, on top of the reviewer. If either command
> fails, the new verdict is still published, no named test counts as run, and the merge stays with a
> person. A project with no list, neither its own nor one its stack's preset ships, runs neither.

**`forecast_field:` — where an expected date is written.** A project whose board is GitHub
Projects can name one of its DATE fields here, e.g. `forecast_field: "Expected finish"`. The
catalogue action `card_forecast` (`project`, `issue`, `date` as `YYYY-MM-DD`) then writes that date
into the field on the card's board item. Absent (the default), the action writes nothing and says
why. Writing the same date twice changes nothing; a missing field or one that is not a date field
is refused with its own coded reason and nothing is created; no comment is ever posted. Where the
date comes from — a sizer, a planner, a person — is the caller's; the action only writes it.

> **`e2e_workflow` — deliberate e2e, not every-PR (ADR-0008).** e2e is heavy, so it comes off
> the PR CI and runs when you drop an `e2e`-labelled ticket: the platform dispatches the
> workflow, watches it, and comments pass/fail on the ticket (DONE / ON_HOLD). Pair it with a
> `workflow_dispatch` e2e workflow in the repo and dropping e2e from the required checks.

> **Why these matter (ADR-0002 → superseded on sizing by ADR-0013).** Sizing now happens
> BEFORE THE CARD TAKES ITS LANE (ADR-0013 amended 2026-12-11): at every start door the
> worker's pre-flight (`preflight: {enabled, code_check}`) checks the card's contract and, for a
> card nobody wrote by contract, makes ONE read-only call that judges the ticket (INVEST), decides
> what it waits for and plans every criterion — a plan the platform verifies against the trees
> before the card may start. The door stands in SHADOW until the project's registry entry says
> `door: gate` ([below](#whether-the-door-before-the-lane-may-hold-a-card-door)): it judges and
> records, and holds nothing for what it finds. An oversized ticket is SPLIT autonomously into `Plan Na/Nb` children
> (Backlog + notify); an unsizable one goes back to the backlog awaiting refinement with the
> product owner. `enabled: false` admits cards without that call (recorded as not rehearsed);
> `code_check: false` keeps the call from exploring the checkout, and the platform still verifies
> every citation against it. A pre-flight that cannot run starts nothing where the door is a
> `gate`, and starts the card unjudged where it stands in shadow (its default). A criterion that
> asks for a run on a live or real lane, factory, deployment or instance, a manual run, a result
> recorded in the pull request description (or a run's result recorded on the card), or a person's
> check is held before sizing or splitting even in shadow, naming the criterion, quoting it and
> asking for a test CI runs; a criterion that only mentions a lane or says it is not needed ("n/a
> because ...") is not held. The check is part of the pre-flight: `preflight.enabled: false` skips
> it with the rest, and `preflight.unmeetable_criteria: off` skips only this check (default `on`). The in-run plan gate
> remains as a second net during the transition. Effort is governed by the TICKET-wide `effort_budget_turns` (default
> **400**, cumulative across executor + repairs + recoveries + resumes); a stop mid-work
> triggers the autonomous recovery ladder (`recovery_max_attempts`, default **2**:
> continue-session, then a fresh recovery pass) and ANY stop preserves the partial work
> (resumable hold). The per-invocation turn cap is only a runaway disjuntor (default
> **200**, tune with `BEEVERFORGE_MAX_TURNS`) — never a task-size limit.
>
> **`max_cost_usd` is opt-in and only meaningful under per-token (API) billing.** On a
> Claude **subscription** the reported cost is notional, so leave it unset — the sizing gate
> and the turn cap are the runaway guards. `myapp` (subscription) leaves it unset.
>
> **`post_merge_deploy` observes, it never blocks (ADR-0005).** When the repo deploys itself
> on push to main, the platform spawns an *abandoned* durable child at merge that polls the
> deploy run on the merge commit and notifies success / failure / timeout. The job itself
> completes at merge, so the floor is freed for the next ticket immediately — the watch is
> off the critical path. Leave it unset for repos with no self-deploy (or no dev to watch).

### One deployment, one GitHub organisation

**The rule.** Every GitHub project in one deployment's registry belongs to one GitHub organisation
(or one personal account). A Jira or Azure DevOps project is not counted; only the axes whose
kind is `github`, and their `board_owner`.

**The reason.** When the forge credential is the App, the deployment authenticates to GitHub as
one GitHub App installation, and the installation id is one process-wide variable,
`BEEVERFORGE_GH_APP_INSTALLATION_ID`, not a field of a project. A GitHub App installation belongs
to exactly one organisation or personal account, so it reaches only that account's repositories:
a project in another organisation would answer 404 on every forge read, on a repository you can
open in your browser. The Slack credential is per project; this one is not.

**How it is held.** `beeverforge project add` refuses a project in a second organisation and
names both. A registry edited by hand that spans two still loads (the load logs
`BEEVERFORGE_REGISTRY_SPANS_INSTALLATIONS` rather than stop every project), and
`beeverforge doctor <project>` fails its `installation_scope` line with the same sentence. With
one organisation, that line asks the App installation which account it is on (a read signed with
the App's own key; no installation token is minted) and fails, naming both, when the registry
names another one. With no App configured, the line begins "not applicable" and verifies
nothing; with one not fully configured (any of `BEEVERFORGE_GH_APP_ID`, the App's private key or
`BEEVERFORGE_GH_APP_INSTALLATION_ID` unset), it says so and names the three it needs. The same holds when every GitHub project uses a static token instead
(`BEEVERFORGE_BOT_TOKEN`, `BEEVERFORGE_FORGE_TOKEN` / `BEEVERFORGE_TRACKER_TOKEN`, or a project's
`token_env`), which wins over the App: the line names the token and asks the App nothing, since
its installation is not what reaches those projects. The line reads the whole registry, not
only the project you named, because the installation is the deployment's.

**Two organisations: run two deployments.** Each gets its own App installation id (install the
App on the second organisation, or use a second App), its own registry
(`BEEVERFORGE_REGISTRY`) and its own environment file. Then run
`beeverforge doctor <project>` in each one: the `installation_scope` line is `ok` when that
deployment's installation is on the organisation its registry names.

### Project knowledge — what the planner & executor read

Process (plan → TDD) is framework-wide (§10); **the project's own architecture,
constraints, and conventions live in the project's repo** and are declared under `docs:`
in `.beeverforge/project.yaml`. `build_context` assembles them into the `AgentContext` that
**both the planner and the executor** receive — so the planner plans *respecting* the
architecture and the executor implements *following* it. Three tiers, by hardness/size:

```yaml
docs:
  constraints:  docs/adr/**            # the CONSTITUTION — hard rules (ADRs). Each one
                                       #   inlined up to 8,000 characters, newest first,
                                       #   under the prompt budget; the rest named by path.
  guidelines:                          # HOUSE RULES the agent can't guess. Inlined.
    - .beeverforge/guidelines/execution.md    #   e.g. "100% coverage enforced", "reserve the
                                       #   migration number", "i18n strings in 4 bundles"
  architecture: docs/architecture/**   # the BIG docs. Turned into a derived INDEX (path
                                       #   + summary); the agent reads the full doc ON
                                       #   DEMAND when a ticket touches that area.
  size_rule: docs/size.md              # HOW LARGE ONE TICKET MAY BE — binding on the sizer and
  size_rule_max_lines: 500             #   the planner only (see below). The number is optional.
```

| Tier | For | How it reaches the agent | Example |
|---|---|---|---|
| **constraints** | inviolable rules | each record inlined up to 8,000 characters, the deployment's prompt budget (`BEEVERFORGE_PROMPT_BUDGET`, default 160,000 bytes) filled newest first; every record not inlined, or cut, is named by path in the prompt | "money is Decimal", "writes emit an event" |
| **guidelines** | house rules, small | inlined in the prompt, and the first thing the budget keeps; one that does not fit is named by path | "reads go through the cache layer", "100% coverage" |
| **architecture** | large design docs | an index; read in full on demand | "docs/architecture/realtime-events.md — the WS push topology" |

A client outside the core reads the `docs.guidelines` documents with
`GET /api/v1/product/{project}/guidelines` ([the front-end API](reference/the-front-end-api.md)), so
a tool that writes the project's cards can follow them too.

**The `constraints` glob names files, read the same by every reader.** `docs/adr/**` — or the
folder itself, `docs/adr` — names every file under `docs/adr/`, nested folders included;
`docs/adr/*.md` names the folder's own `.md` files. The builder, the review, the Documents area,
`beeverforge records move` and the conformance check all resolve it with one function, so a glob
the builder reads records from is never "no records" in Documents. A glob that names no record is
said: the conformance check warns that it matches no files, and Documents shows it as a gap
("the manifest declares the design records at `…`, and no record was found there").

**Design records are product documents** (T7). A project whose product names a context repository
keeps its records there, in the folder the context repository's `.beeverforge/product.yaml`
declares (`records_dir`, `design-records/` by default), ids and file names kept. Its manifest then
says so instead of naming a glob — the card `beeverforge records move <project>` files writes it,
with the rest of the change that takes the records out of the code repository, after an operator
has read its dry run:

```yaml
docs:
  records: context          # the records live in the product's context repository
```

Every pass is lent them with the product's material, read only: the records the card, its
requirement or its documents cite are in the prompt **whole and first**, and every other one is
**named by title and path**, where the builder opens it — none is left out of a pass unnamed. The
review reads the same. A card that asks for a design record (or names one in that folder) is
delivered **into the context repository**: the builder writes it in its workspace's outbox, the
review reads it, and the factory files it — no pull request, no merge, no deploy. A project with
no context repository keeps `constraints:` and today's behaviour exactly.

#### A size rule is its own key, not a guideline

`docs.size_rule` names one document in the repository (a paragraph, in the team's words: "about 500
changed lines per pull request, split by behaviour"); `docs.size_rule_max_lines` is the number the
planner's plan is held to. Declared, the rule is **binding**: the sizer and the planner read it
first, the sizer's built-in "prefer `fit`" and "file count is not a criterion" wording is dropped
for that project, a card over it is split, and a plan whose `## Estimate` states `- lines: N` over
the number is held for splitting like a `SPLIT NEEDED` verdict. Only the sizer and the planner are
handed it — the executor, a repair and the reviewer are not. Its first 4,000 characters are in their
prompt; a longer rule ends there in a mark that names the document, and the rest binds too.

Under a rule, each child the sizer proposes also carries its own criteria: how it upgrades over
existing data, its failure paths, its real conditions (the named test CI runs, and the platform
actions it relies on) and its release note, each written out or as `n/a because <reason>`. They are
written on the child's card as acceptance criteria, and what one child leaves undone becomes a
criterion of the next. When a child lacks one, nothing is created: the card is held for a person
(`needs_refinement`) with a sentence naming the child and what it lacks.

**A rule kept only in `docs.guidelines` is not binding.** A guideline is prose the agent reads
among the others, after the built-in sizing wording, and nothing parses a number out of it; the
sizer would still be told to prefer `fit` and the planner's plan would never be held. Name the file
in `docs.size_rule` (it may also stay listed under `guidelines`). A rule that cannot be read leaves
the card unsized with a note on it, never stopped; `beeverforge explain` prints the rule it read,
and `beeverforge doctor` fails the `guidelines` line when the path leaves the repository or names no
file. A project that declares none is sized exactly as before.

Rules of thumb: a rule that must **never** be broken → an **ADR** (constraint). Something
the agent **can't guess and CI enforces** → a **guideline** (keep it tight — it's in
every prompt). A subsystem's design the agent should **read when relevant** → an
**architecture** doc (can be long — it's only pulled when the diff touches that area).
This keeps prompts small while the full knowledge base stays reachable.

**One budget bounds what a pass inlines** (ADR-0056). The card, the plan, the knowledge map, a
repair's failure log, the reference index and every document tier share
`BEEVERFORGE_PROMPT_BUDGET` bytes — 160,000 unless the operator sets another number, or `off` to
inline every document (what people wrote on the card or its pull request then keeps the ceilings it has under any
budget, `docs/reference/limits.md`). The budget is filled in this order: the project's own guidelines (the last
declared first), then the decision records newest first, then the operator's guidelines, then a
profile's additions. The framework's baseline is always inlined. What is kept is still handed
over in the cascade's order, so the project keeps the last word. Every document that does not
fit, and every one cut at 8,000 characters, is named in the prompt by the path the agent can
open it at; `beeverforge explain` shows each document's fate, and `beeverforge doctor` says how
many a blank card's brief keeps. The sizer reads the project's guidelines under the same budget,
whichever harness judges (`techlead`).

If your corpus does not fit, the budget is not the only answer: a long record that the agent
needs only when a change touches its area reads better as an **architecture** document, indexed
and opened on demand, than as a constraint that crowds out the newer ones.

**A guideline is a path inside the repository** (#329). The manifest lives in the repository
the agent edits, and each guideline is inlined into the prompt, so an entry is resolved and must
stay inside the checkout: an absolute path, one that climbs out with `..`, or a link that points
out of the repository is **refused**. The prompt and the job's log name each entry that is
refused, missing, not readable as UTF-8 or not openable by the worker, and why; the pass runs
without it, and
`beeverforge doctor` fails the project on its `guidelines` line before the first job: it resolves
each entry in the project's checkout by the job's own rule, links followed, so a guideline
committed as a link out of the repository fails there too. Where no checkout can be resolved,
the line reads the manifest's text and says so, and a link is then left to the job (#350). An
organisation's central standards belong in `BEEVERFORGE_GUIDELINES_DIR`, the operator's setting
(see `docs/reference/configuration.md`), not in a path the manifest points out to.

**The quality floor has an operator-owned layer too.** `BEEVERFORGE_GATE_OVERLAY`
names a read-only directory containing `gates.yaml` (kind `dir`), or a digest-pinned `.tar.gz`
(kind `bundle`, `BEEVERFORGE_GATE_OVERLAY_KIND`). Its `validate:` gates are filed under
`deployment.<role>` and its `protected_paths:` are added to the shipped floor; a shipped advisory
gate such as `security` may be promoted to blocking with `advisory: false`, and nothing may
replace, weaken or drop a shipped gate or path. The setting is read from the deployment's
environment only. Unset, every installation behaves exactly as before; refused, the refusal is
logged with a `BEEVERFORGE_GATE_OVERLAY_*` code, `beeverforge doctor` reports it on the
`gate_overlay` line, and workers, the panel and the CLI do not start.

**A job reads the rules from the commit it started from** (#5): the decision records, the
guidelines, the files a profile names and the size rule, for every pass and for the review. A
merge on the base branch reaches the next job even while the operator's clone lags behind it, and
a change cannot rewrite the rule it is checked against. A rule file that is not committed is not
read. `beeverforge explain` and `beeverforge doctor` read the checkout as it is on disk.

#### `knowledge_map` — the generated module map (on by default)

The three tiers above are HAND-WRITTEN by the project. A fourth input is GENERATED: a
deterministic map of "where things live" (ADR-0017, `docs/knowledge-layer.md`).

```yaml
knowledge_map: true      # the default (ADR-0035); false: nothing is generated or injected
```

With it on, the platform regenerates the map after every merge that changes sources and
publishes it into the project's **context repository**, at `.okf/repos/<owner>--<name>/` —
never into the project's own repo (that requires `product.docs_repo` to be set; see
`beeverforge onboard`). Each job then fetches that map and injects it — **but only if the
checksums prove it still describes the job's own checkout**. A missing, stale, or inconsistent map
injects nothing and the agent searches the code as before, so turning this on cannot make a job
worse than not having it.

**What it saves, kept measured.** The saving was measured once, and a measure grows old with every
version. `beeverforge project set-knowledge-control <project> 20` leaves one of the project's tickets
in every 20 without the map (`knowledge_control_one_in` in its registry entry), always the same ones,
through every pass and every retry; `0`, the default, leaves none. The cost read then compares the two
sides over every token, says "too few" while either has fewer than eight tickets, and gives the
saving, what building and renewing the map cost in the same days, and the net. It is a cost the
operator chooses: those tickets run as they would have without the map. Build a map by hand any time with
`beeverforge knowledge build <project>` / inspect it with `beeverforge knowledge check <project>`.

---

## 6. The autonomous trigger (poller)

### The trigger axis: polled or pushed (`BEEVERFORGE_TRIGGER`)

`poll` (unset) is today's three-minute poller schedule. `http` adds an authenticated receiver for
`{"project": "P"}` (never a vendor's event shape): `POST /hooks/project-changed` with
`Authorization: Bearer $BEEVERFORGE_TRIGGER_TOKEN` (read through the credential store) starts the
same `scan` action; a missing credential is a 401, the receiver is a 404 under `poll`, and **polling
stays the fallback**. An add-on's row is a `trigger.<kind>` entry point.

The board scan runs as a **Temporal Schedule**. Create / update it (idempotent):
```bash
python -m beeverforge.runtime.temporal.schedule --every-minutes 3 --sandbox fargate
```
The same command also creates or refreshes the tech-lead watch, knowledge refresh and card-question
sweep of each project whose `rounds` are on, whether or not its pickup is on (`enabled`), and the
product sweep of each of them with the product module;
the worker reconciles all of these again at boot, along with the retention and the previews' reaper.
Every tick scans each project's **TO-DO** column and starts a job per card. Overlap
policy SKIP + a 2-min per-poll timeout, so a stuck poll never blocks the next. Pause it in
the Temporal Cloud UI (Schedules → `beeverforge-poller`) to halt pickup without stopping in-flight
jobs.

### Whether the door before the lane may hold a card: `door`

Every start door checks a card before any job of it exists ([operations](operations.md#ready-before-the-lane-no-card-takes-a-lane-before-it-is-verified)).
Whether that check may HOLD a card is the project's, in the registry and never the manifest (the
agent edits the manifest, and a change must not be able to open its own door):

```bash
beeverforge project start-check acme                       # which is in use
beeverforge project start-check acme gate --why "its numbers are good"   # the door may hold a card
beeverforge project start-check acme shadow                # back: it judges and records, holds nothing
```

It is `door: shadow | gate` in the project's registry entry, and the catalogue row
`project_start_check` (inputs `project`, `mode` and `why`), which the panel and `beeverforge act`
reach with the same authority. At `gate` a card that is not ready goes back to the product role,
with the reason, in place of starting; the change is read at the next start and touches no card that
runs. It is refused for a project whose pickup is off.

- **Omitted is `shadow`**: the door judges every card at every start, records the verdict it
  would have given and lets the card by; what then happens to the card is counted against that
  verdict (`would_have_held`, `false_holds`, `caught`, `escaped` on `/api/metrics` and
  `/api/floor`). A run in shadow is exactly the run it would have been: a plan the door verified
  is recorded and compared with what the run changed (`plans_recorded`, `plans_compared`,
  `plans_matched`), and handed to the builder only at `gate`. A new gate starts as a witness: say
  `gate` when its numbers on your own cards say so.
- **Any other word is refused**, by the command before it is written and when the project loads: a
  typing mistake becomes neither a gate nobody asked for nor a shadow somebody believes is a gate.
  [Only that project is refused](#a-word-this-version-does-not-know).
- **What stopped a start before this door existed stops it in both**: what a card declares
  against the start check, a card too large or that cannot be sized, a decided wait.

### How many cards of a project run at once: `lane`

A project runs ONE card at a time unless its registry entry says otherwise. The lane is the
project's own, in the registry and never the manifest (the agent edits the manifest):

```yaml
- name: tar
  lane: 2        # two cards of this project at once; omitted means the deployment's, else 1
```

- **Which value:** the project's `lane`, else `BEEVERFORGE_JOBS_PER_PROJECT`
  ([reference](reference/configuration.md#the-floor-the-limits-and-the-state-directory)), else
  **1**. The default used to be no lane at all, the floor alone; it is one card now, on purpose:
  cards of one project build on each other, and a second one started beside the first starts from a
  base the first has not reached.
- **`0` and below are refused** when the project loads, with the reason; they are never read as
  "unlimited". For many at once, write a large number: the floor
  (`BEEVERFORGE_MAX_CONCURRENT_JOBS`) bounds it.
- **With more than one, the changes merge one at a time.** A job whose change is ready waits for its
  repository's turn, then puts it on the base the last merge left, runs the gates there if that base
  moved, and merges ([ADR-0064](adr/0064-one-repositorys-changes-merge-one-at-a-time.md)). The
  project's `setup` runs once more for each merge. With a lane of one nothing changes.
- **Nothing starts a card beyond it.** The poller, the **Scan TO-DO now** button and `start` by
  name all keep to the lane. A start by name past it is refused with "acme runs one card at a time;
  #58 is waiting behind #56." and the card starts from TO-DO when the lane frees. A product admin
  may start it now with `force=yes`: the answer says it was forced and the log carries
  `BEEVERFORGE_LANE_FORCED`. The floor is not lifted by it.
- **The lane counts the cards being worked on.** A card that waits for a person (it stopped and
  asks, its pull request waits for somebody to merge it, its release waits for an approval) holds no
  place: the next card that does not depend on it starts (ADR-0065). A card that waits for its
  checks, a service or the usage limit keeps its place.
- **When the person answers, the card takes the next free place**, before any new card, and never
  one beyond the lane. With none free it says which cards are ahead of it. Merging a pull request
  needs no place.
- **Cards that depend on each other do not run together.** A card is not started while a card its
  `depends_on` names is not delivered, however many places are free. Write the dependency: a free
  lane no longer keeps the order for you.
- **A pull request other cards wait for is said.** When cards that depend on it have waited
  for `BEEVERFORGE_LANE_HELD_TELL_AFTER_HOURS` (default 4, bounded 1 to 72), its
  requester hears how many wait, the first three, and that they accept the change or say what to
  change; the operators read it on the card. Again every 24 hours, at most 7 times per wait.
- **Where it is said:** the floor read (`/api/floor`, `per_project.<project>.lane`) carries the
  lane, the cards at work, the answered cards that wait for their turn, the cards that wait for a
  person, and the card each queued card waits behind.
- **What more lanes would give, read from the history.** Before raising a project's `lane`, its
  panel and `beeverforge autonomy <project> [--json]` (the `lane_history` block, from one function
  `observability/lane_history.py::reading`) say what a second and a third lane would have given,
  from the repository's history alone: the last 150 first-parent changes of the base branch, with
  dependency and translation bot changes, empty changes and changes of more than 40 files left
  out, and a hot path a file changed in at least 10% of them. The reading is deterministic, calls
  no model, works for any language and runs no command from the repository. It reads the base
  branch (a named one, else `origin/HEAD`, else `main` or `master`; `HEAD` only when the repository
  names no default branch) from a checkout already on disk and never fetches a repository. It says
  in plain words
  how many neighbouring pairs share a file, how often a second lane would have waited on the change
  before it and how often a third lane would have waited on one of the two before it, with hot
  paths left out too. A history shorter than the configured minimum (40 changes by default), or one
  that cannot be read, says so in the project's language and is never an error. Each number is a deployment setting with the
  script's default: `BEEVERFORGE_LANE_HISTORY_CHANGES` (`150`),
  `BEEVERFORGE_LANE_HISTORY_LOOK_BACK` (`400`), `BEEVERFORGE_LANE_HISTORY_MAX_FILES` (`40`),
  `BEEVERFORGE_LANE_HISTORY_MIN_CHANGES` (`40`) and `BEEVERFORGE_LANE_HOT_SHARE` (`0.10`). A
  project with one lane runs exactly as it did: no factory path reads the history.

### How long a stopped card waits for an answer: `stopped_days`

A card that stopped and asks a person waits three days for the answer, unless its project says
otherwise:

```yaml
- name: acme
  stopped_days: 7     # 1 to 18; omitted means 3
```

- **The people who can answer are told once before the end, with the date:** whoever asked for the
  card and the operators, a day before (or at the half of a shorter wait).
- **When nobody answers, the job ends and the card stays where it is**, in the column of the cards
  that need a person. It never goes back to the backlog by a clock, and only a person sets it aside.
  The card says so, and whoever asked is told.
- **The work is kept:** the branch and the pull request on the forge, the documents on a branch of
  the context repository. An answer given later starts a new job that goes on from there.
- **Two kinds of stop wait longer, up to the engine's limit:** one that asks a question with options
  (a decision is always a person's), and every stop of a project whose `tech_lead` mode is `on` or
  `session`, where the tech lead works on it first. They are told the same way, a day before.
- **The value is read when a job starts.** A job already running keeps the one it started with.
- **18 is the most** because the engine ends any job after 21 days. A job that comes near that limit
  stops to say so in the same way.

### Cards that touch the same files wait: `hold_overlap`

With a lane above one, a card whose predicted paths overlap those of a card that is being worked on
is **held**, and the next card that does not overlap starts in the free place. It starts by itself
once the other card's pull request is merged or closed, or the other card waits for a person
(ADR-0065): what the two then change in the same lines is met by the rebase, and by a builder pass
when it conflicts.

A card's predicted paths are the sizer's paths recorded for the card's digest (kept with its
verdict and still used after a move of the code or context commits, while the card's text is the
same), else the paths its objective, acceptance criteria and contract name. A card whose contract
is complete is admitted with no sizer call, so its contract's `code:` and bare path references and
its text are what is compared; when those name no path and a place is free, the sizer is asked
beside the scan, once for the card's text, and only the paths of its answer are used. A running card is compared by what its branch has changed (the
forge's list of its pull request files) and by what it predicted. A declared `areas:` map widens
each path to its area, so two paths in the same area still wait; a card with `areas:` in its front
matter is compared by those areas and not by its text. A directory in a prediction is compared only
with directories named by other predictions, never with every file beneath it, and two files in one
directory do not wait for each other unless a hot path is of that directory. A card with no
predicted path overlaps everything (it never starts beside another card and none starts beside it).
A forge read or a record that cannot be read counts as unknown and says why; nothing is parked. The
board shows the card as waiting, with the card and the path or area it waits behind.

**Hot paths (#1304 part c).** With the knowledge refresh (after a merge and on its six-hourly
schedule) the factory records the paths changed in at least the share of the last N kept changes
of the base branch that the history reading uses — the same `BEEVERFORGE_LANE_HISTORY_*` and
`BEEVERFORGE_LANE_HOT_SHARE` settings and the same git read (`observability/lane_history.py`).
It is deterministic, calls no model, works for any language and needs nothing declared. A card
compared by predicted paths is taken to touch the hot paths of the directories it predicts: a
predicted file's own directory (the root for a file at the repository's root) and a predicted
directory with what is under it. So two cards predicting different files in a directory with a hot
path meet on that path. A history shorter than the configured minimum has none, and a history that
cannot be read gives none and says so; neither is a refusal, and the hold compares predicted paths
alone. The scan reads the record, the board's lane reading carries each hot path and how many
cards waited behind it (`lanes.reading(... )["hot_paths"]`), and the panel's board shows each path
and the cards that waited behind it. With one lane, or with
`hold_overlap: false`, nothing is recorded, read or computed. A path the project declared in
`derived_files` does not hold a card at the start, hot or not.

It is on by default when the lane is more than one and has no effect with one lane: a one-lane
project reads and computes nothing new. Turn it off with `hold_overlap: false` in the project's
registry entry (the operator's, never the manifest). The poller and the panel's "Scan TO-DO now"
button apply the same hold; the button's answer says, for each card it held, which card and which
path or area it waits behind.

#### Serial paths: where two cards never run together

Areas are a guess about files, and two cards whose areas look apart can still change the same
hot spot: a migration chain with a single-head check, a composition root, a translation file. Name
those places in the manifest, which is the project's own (it lives in the repository):

```yaml
serial_paths:
  - migrations/**
  - app/composition.py
```

**How to choose them.** List only what breaks when two changes land together, not what is merely
busy: a path every card touches would keep the project to one card at a time. A glob is relative
to the repository (`dir/**` covers the whole subtree; a path without glob characters covers itself
and what is under it). Good candidates are files with a single head or a generated lock, such as
migrations, a lock file or a schema snapshot.

**A file a command writes** (a generated API description, a lock file, a snapshot) has nothing in it
to resolve by hand. Name it with its command, and a conflict with the base only in such files is
settled by running the command on the base and the change together, with no model:

```yaml
derived_files:
  "openapi.json": "make openapi"
  "package-lock.json": "npm install --package-lock-only"
```

The key is a path or a glob, read as `serial_paths` reads one. The command runs in the job's box,
where the gates run, and every gate runs on what it wrote. A command that fails or writes nothing,
a change to a file no row names, or a result that fails a gate, leaves the conflict to a builder
pass. At the start, a path declared here does not hold a card (#1304 part c): it is removed from a
card's predicted paths, a running card's changed paths and the hot paths a card is taken to touch,
hot or not.

Two cards that both touch a serial path never run together, whatever their areas; the second waits
behind the first through the same hold, and starts by itself once the first no longer holds a place
in a lane. Where the first card merges by itself, that is when its pull request is merged or closed.
Where its merge is a person's, that is when it starts to wait for that person, with its pull request
still open: a card that waits for a person holds no place and holds no card back
([ADR-0065](adr/0065-a-card-that-waits-for-a-person-holds-no-place.md)). A card
touches a serial path when some file falls under both the serial path and
a path its text names, one of its areas, or a file of its pull request (the forge's own list, for a
card that is running), whichever of the two is wider: an area `app/**` touches the serial path
`app/composition.py`, and a card that names the folder `migrations/` touches
`migrations/versions/**`. Its areas here are the ones a person wrote on the card (`areas:`) or the
sizer recorded; a card whose areas were only read from its own text is judged by the paths that
text names. The board shows the waiting card with one sentence naming the other card and the path;
the card's record (`card_transition`, events `held_behind` and `hold_lifted`) holds the same, once
when the wait began and once when it ended, with `behind` and `paths` in its facts.

**Two cards that must merge in order.** Serial paths keep two cards from being built at the same
time; they do not make the second wait for the first one's merge where that merge is a person's. If
card B must start only after card A is merged, declare it on card B:

```yaml
depends_on: ["#134"]
```

`depends_on` holds a card at pickup until every card it names is delivered, whatever the number of
lanes (see `depends_on` in the operations guide). ADR-0065 names this under "What it costs": a card
can be built on a base that misses a change still waiting for its merge, and the remedy is to
declare the dependency.

**When it cannot be read.** A glob the manifest cannot take (absolute, with `..`, with a `[` it
never closes, not a string) does not stop the manifest from loading, and it does not mean "no
serial paths": while it stands no card starts beside another, and each card held says why in one
sentence, in the project's language, naming the glob. A card, a pull request or its files that
cannot be read (the board or the forge failed) hold the card that touches a serial path, and say
which read failed; what the board or the forge answered is kept in the card's record (`detail`)
and in the log. Nothing is parked. A manifest that cannot be read at all leaves the hold to the
areas alone, as before.

**How to turn it off.** Serial paths are part of the overlap hold: `hold_overlap: false` in the
project's registry entry turns them off with it, and with one lane they have no effect: the hold
compares a new card with the cards that hold a place in a lane, and with one lane only one card
does. A manifest without `serial_paths:` behaves exactly as the hold did before.

**What the hold did, measured from the card's record.** Every wait for a lane is a lifecycle
record with its cause (`overlap` or `lane_full`) and the card it waited behind, plus the paths that
held an overlap, once when the scan first leaves the card waiting (`held_behind`) and once when it
starts or leaves the queue (`hold_lifted`), never one per scan; a card that leaves TO-DO or is
removed by a gate before starting still has its wait lifted. A card's record also keeps its
prediction and the paths its run changed (`changed_paths`, `changed_count`). From those records
one function, `observability/lane_measure.py::measure`, answers per project on the panel and by
`beeverforge autonomy <project> [--json]` (its `lane_measure` block; `--days` narrows it too, and a
wait that began before the window counts from its start): what
share of cards whose record holds a prediction had a usable one, how often a card changed a path
nobody predicted (the predicted paths against `changed_paths`, with an area under the manifest's
declared map covering its paths), and what share of the time cards waited for a lane was a lane
free for an overlap — the overlap-wait time with a free lane over every wait of both causes, not
over the span of the records. No wait gives no share and the panel says no card waited. A project
with fewer measured cards than the configured minimum — a deployment setting beside the history
reading's own, `BEEVERFORGE_LANE_MEASURE_MIN_CARDS`, 8 by default, the smallest sample of the
issue's prediction table — says so in the project's language instead of a percentage. The records
are forgotten with the project, and a project with one lane reads and computes no prediction and
records no wait.

### Which card goes first: `pickup_priority`

By default a project takes its TO-DO cards in **board order**. To have urgent work go first
without re-ranking the board by hand, give the project an ordered list of labels:

```bash
beeverforge project pickup-priority acme urgent bug    # set: `urgent` first, then `bug`
beeverforge project pickup-priority acme urgent,bug    # the same list: a comma separates labels
beeverforge project pickup-priority acme               # show the list in force
beeverforge project pickup-priority acme --clear       # back to board order
```

The same setting is the catalogue row `pickup_priority` (inputs `project` and `labels`; `labels`
omitted reads it, an empty list clears it), so the panel and `beeverforge act` change it with the
same authorization and audit line as the project's other settings. It is kept in the project's
registry entry as `pickup_priority: [urgent, bug]`, and `doctor` prints it on its
`pickup_priority` line, as `/api/projects` does on each project.

How the column is ordered:

- **A card ranks by the first label of the list it carries.** A card labelled both `bug` and
  `urgent` ranks as `urgent`.
- **Cards with none of the labels come after every card with one**, and **board order breaks
  every tie**, so within `urgent`, and among the rest, the board's own order stands.
- **Labels match without regard to case or surrounding space**: `Urgent`, `URGENT` and
  ` urgent ` are the same label. The labels are the board's own: issue labels on GitHub Projects,
  labels on Jira, work item tags on Azure Boards, and the local board's labels. They are read in
  the same query that lists the column (one batch read for the column on Azure Boards, whose
  column query answers ids only), never once per card. On GitHub Projects the first 20 labels of
  an issue are read, so a listed label past an issue's twentieth does not rank its card. A board
  an add-on provides that cannot report labels is taken in board order.
- **A card never goes ahead of a card it waits on.** A card whose `depends_on` names another card
  in the column is never started before it; the card it waits on rises with it instead. While
  that card cannot start (its repository's box is not proven, for example), the card that waits
  on it stays in the column with it, and the worker's log names both on a
  `BEEVERFORGE_PICKUP_WAITS` line. The parts of a split card keep their order, whatever their
  labels.
- **A card waits for the cards its `depends_on` decides, with or without this setting.** A card
  whose `depends_on` names a card that is not delivered is not started, whatever the number of
  slots; a card its text merely mentions holds nothing (#1025);
  see `depends_on` in the operations guide. What this
  setting adds is the order among the cards that can start. A project's lane
  (`lane: 1`, the default; [above](#how-many-cards-of-a-project-run-at-once-lane)) still
  picks up a project's next card only when its running job has ended, and keeps the card this
  order puts first.
- **Empty is board order**, exactly as before the setting existed: the poller reads the column the
  way it always did.

**It never interrupts a running job, and it reserves no slot.** The order decides which card takes
the next slot that frees, and nothing else: an urgent card waits for a running job to end like any
other card, and takes the next free slot of whichever deployment frees one first.

**Every deployment that shares one board should carry the same list.** Each deployment orders the
column by its own registry, so two deployments with different lists take the same queue in
different orders.

### Which cards are picked up at all: `pickup_requires_any`

By default every card in the TO-DO column can be picked up. A team that wants a card to carry a
classification before work starts (for example one "origin" label naming where it came from) can
list the labels a card must carry one of:

```bash
beeverforge project pickup-requires-any acme origin:client origin:team   # a card needs one of the two
beeverforge project pickup-requires-any acme               # show the list in force
beeverforge project pickup-requires-any acme --clear       # every card again
```

The same setting is the catalogue row `pickup_requires_any` (inputs `project` and `labels`, read,
set and cleared as for `pickup_priority`, with the same authorization and audit line). It is kept
in the project's registry entry as `pickup_requires_any: [origin:client, origin:team]`; `doctor`
prints it on its `pickup_requires_any` line, with how many TO-DO cards it holds when it can read
the column, and `/api/projects` reports it on each project.

- **A card with none of the labels stays where it is.** It is not moved, commented on or
  labelled; it waits in TO-DO until a person labels it, and the next poll picks it up. The worker's
  log names it once, on a `BEEVERFORGE_PICKUP_HELD` line with the setting that holds it, and not
  again on every poll while it stays held.
- **It holds back and never reorders.** It is applied before the free-slot cut and before
  `pickup_priority`'s ordering, so with one free slot an unlabelled card at the top of the column
  does not take it: the first labelled card below does.
- **With `pickup_priority`**, the hold decides which cards are candidates and the priority orders
  those. A card that waits on a held card (`depends_on`) is held by it, as by any card still open
  in the column.
- **Matching is `pickup_priority`'s**: without regard to case or surrounding space, on the
  board's own labels, read in the same query that lists the column and never once per card. Empty,
  the default, picks up every card, and the poller makes the calls it always made.
- **Every deployment that shares one board should carry the same list** (#749).
  Each deployment holds by its own registry, so one with a shorter
  list starts a card another holds.

### Two deployments on one board: `shared_board`

A second deployment, with its own Temporal namespace, can register the same project and board to
add capacity. Each engine refuses a second job for a card only inside its own namespace, so the
two could both start one card, and both push its branch. Turn `shared_board` on for the project
in **each** deployment's registry entry (`shared_board: true`; off by default):

- **What is claimed: the card, before its job does anything.** The job's first step, before it
  narrates, reads the card's title or moves it out of the pickup column, creates the card's claim
  in the card's own repository: `refs/beeverforge/claims/<card>`. The create refuses a claim that
  already exists, so only one deployment wins it. On GitHub the ref points at an annotated tag
  whose message names the deployment and the job's run, and every call is REST, so a claim spends
  no GraphQL points. On Azure Repos it is one push whose ref update names `oldObjectId` as forty
  zeroes. On the local forge it is a unique row in `board.db`.
- **A job whose card another deployment claimed ends `claimed_elsewhere`.** It moves nothing and
  comments nothing, frees its slot, and leaves one `BEEVERFORGE_CLAIMED_ELSEWHERE <card>
  <deployment>` line in the worker's log and one line in the card's journal. A claim the
  deployment itself holds (a resume, its own card started again) is its own, and the job goes on.
  A claim that cannot be decided, a refusal other than "already exists", ends the job as failed
  with the forge's words, and the card is not worked. A forge that does not answer (a 5xx on
  GitHub; a 5xx or no answer at all on Azure Repos) is not a refusal: the claim is read back, and
  asked again when none is there.
- **A scan leaves a card another deployment claimed in the column**, before the lane and the floor
  count it, so it takes no slot here. The scan reads one claim per card it would start; with
  `shared_board` off it reads nothing.
- **A deployment is named by `BEEVERFORGE_DEPLOYMENT` on its worker**, or, unset, by its engine
  namespace and task queue (`<namespace>/beeverforge-jobs`). The worker that runs the claim names
  it; the panel or the CLI that started the job does not. Set it in `.env.compose`, which both
  halves read, on each deployment: two engines that both use a namespace called `default` would
  otherwise hold each other's claims, so `doctor` refuses `shared_board` while the worker's id is
  derived. Doctor judges the WORKER'S id wherever it runs: a doctor run in the panel asks the
  live worker, through the engine, which id it claims as. A worker that does not answer within ten
  seconds leaves the id unknown, and doctor refuses `shared_board` and says to run it on the
  worker (`docker compose exec worker beeverforge doctor`). A project whose board is not shared
  asks nothing. It prints the id on its `deployment` line and the setting on
  each project's `shared_board` line.
- **Only a durable job claims.** A card worked without the engine claims nothing, so on a project
  with `shared_board` on the panel's non-durable start, `beeverforge run` and `beeverforge poll`
  refuse, naming the setting: start the card durably instead.
- **A forge that cannot create atomically cannot claim.** Its row reports `claims: unsupported`
  (an add-on written before claims existed, for instance); `doctor` refuses `shared_board` on for
  that project, and a scan starts none of its cards.

**What is not claimed: the rounds.** The tech-lead's watch, the knowledge refresh, the card-question
sweep and the product sweep are not cards; run them from one deployment by turning `rounds` off on
the others (`project_set_rounds`, [the front-end API](reference/the-front-end-api.md)). The same
switch decides who answers what people write on the cards: the deployment whose `rounds` are on.

**A claim never outlives its job.** No clock decides who holds a card; the claim is released:

- **When its job ends**: done, failed, stopped, skipped, discarded, split, or with its pull request
  merged or closed, and when a person closes the card. Every release names the claim's deployment
  AND its run — the job's own, the run a stop ended, the run a closed card's claim names — so a
  claim another deployment, or a live job of the same deployment, took in the meantime is never
  touched; one `BEEVERFORGE_CLAIM_RELEASED <card>` line says each release. A stopped job's workflow
  is terminated and runs no code, so the stop asks the worker to release it.
- **The forge deletes a claim only while it is the one read.** If GitHub rejects the claim’s
  tag object in GraphQL `updateRefs`, Git retries the deletion with `--force-with-lease` using
  that same tag object ID. Azure DevOps uses a ref update with
  `oldObjectId` its own commit: a claim retaken between the read and the delete stays, and the
  release refuses saying it changed. The forge credential needs `contents: write` (GitHub) or
  permission to delete refs (Azure DevOps).
- **Not while a person is on the card.** A job parked on hold, needing refinement or blocked keeps
  its claim, so another deployment never takes a card somebody is answering — across a restart
  too: the boot and `doctor` read the park from the card's journal, the ending line the job's own
  exit wrote, because the engine keeps a closed job only for its retention window. A cancelled
  job is no park, though its journal says `on_hold`: a claim one left behind (its release failed)
  is released at the next boot and named by `doctor`. A person who
  moves the card back to the pickup column starts it again on the deployment that holds it: the
  new job releases the old claim and claims the card in its own name.
- **At the worker's boot**, every claim the deployment holds for a job that is gone — its run not
  running in its namespace, and its card's journal not ending on a park — is released, naming that
  run, one `BEEVERFORGE_CLAIM_RELEASED_AT_BOOT` line each. Only the project's own repository is
  listed: a card qualified with another repository (`acme/web#9`) is released by its job's own
  exit or by hand. The worker takes work while these releases run. A claim the forge refuses to
  release is one `BEEVERFORGE_CLAIM_NOT_RELEASED_AT_BOOT` line naming the card, and the others are
  still tried.
- **`doctor` lists the claims a deployment holds for a job that is gone** on a failed `claims`
  line, so a stuck claim is visible before anybody asks why a card is never picked up.
- **By hand**: `claim_release` (`project`, `card`) releases a card's claim whatever deployment holds
  it, from `POST /api/act/claim_release` or `beeverforge act claim_release -p <project> -P
  card=<card>`. It needs the operator role, and its audit line names the holder the claim had. It
  frees the claim, not the job: stop a job still working the card on the holder first.

**An OpenFactory 0.7 deployment upgraded in place, on the same Temporal server.** BeeverForge's
task queue is `beeverforge-jobs` and its schedules are named `beeverforge-*`; 0.7's were
`openfactory-jobs` and `openfactory-*`. Until 1.0:

- **The worker also polls `openfactory-jobs`**, with the same workflows and activities, so a job,
  a merge gate or a deploy watch that 0.7 started before the upgrade carries on where it was. It
  does so only when the 0.7 install on the engine is this deployment's: decided once per boot,
  before the workers start, from one listing of the engine's schedules and this deployment's
  registry. With a 0.7 per-project schedule naming a project the registry does not have (another
  OpenFactory install sharing the engine), or a listing or registry read that failed, the former
  queue gets no worker; the first case is one warning, the second an error naming the cause.
  Nothing new is ever started on that queue; its worker idles once 0.7's work has drained. The
  worker's first line names `beeverforge-jobs`, and `openfactory-jobs` beside it only when that
  queue is polled. With both polled, when either queue's worker stops, the other is stopped too
  and the worker exits with the first one's error.
- **A workflow 0.7 started keeps 0.7's id** (`openfactory-<project>-<issue>` for a job,
  `openfactory-coordinator-<project>` for the tech-lead, `openfactory-deploy-…` for a deploy watch,
  `openfactory-product-breakdown-…` for a breakdown), and is read under it beside BeeverForge's:
  the panel lists the job and its **Engine ↗** link finds it, its gates are answered (the answer is
  sealed for that id), the tech-lead's rounds see it parked, and a deploy watch shows on its card.
  A breakdown 0.7 is still running is read as running wherever the product role, the panel or a
  conversation asks, and is never started a second time beside it: breaking a requirement down
  again while it runs is answered the way a second start of BeeverForge's own breakdown is,
  waiting on the one that runs. While 0.7's coordinator runs, a decision or an update
  is sent to it rather than starting a second one beside it, and forgetting a project closes it
  too.
- **No job runs twice for one card** because a running 0.7 job holds the floor like any other:
  the poller and a manual scan count every running job, whatever its id, against
  `BEEVERFORGE_MAX_CONCURRENT_JOBS`, so with the default of one nothing new starts while it runs.
  With a higher floor, a card a 0.7 job is still working on could be started again only if it were
  back in the pickup column.
- **At boot, once BeeverForge's own schedules are created, the worker deletes its own 0.7
  schedules**: every `openfactory-product-sweep-<project>`, `openfactory-techlead-watch-<project>`,
  `openfactory-card-questions-<project>` and `openfactory-okf-refresh-<project>` whose `<project>`
  is in this deployment's registry, and `openfactory-poller` and `openfactory-preview-reaper` when
  no 0.7 schedule on the engine names another project. Left in place they would keep firing beside
  the new ones, so every board would be scanned twice a tick and every sweep reported twice. One
  naming a project the registry does not have is another OpenFactory install's, sharing the engine:
  its schedules, the two global ones and `openfactory-jobs` are left to it, and one warning names
  the schedules left. No other schedule is touched. The log says which it deleted in one line
  (`schedule retired OpenFactory 0.7's …`). A schedule it could not delete is logged as an error
  naming it and the cause. An engine whose schedules it could not list, or a registry it could not
  read, retires nothing and leaves `openfactory-jobs` unpolled, logged as one error naming the
  cause; the worker starts anyway, and the next boot tries again — or delete them in the Temporal
  UI. A worker that could not create BeeverForge's schedules deletes none of 0.7's.
- **A poller paused in 0.7 is not carried over.** `beeverforge-poller` is created running; pause it
  again if the queue was being held.
- **A workflow 0.7 started is polled, not proven to replay.** Its history is replayed on this
  release's workflow code; one whose history this code no longer matches fails its workflow task
  in the worker's log, by name, and is retried, without stopping the worker. Let 0.7's in-flight
  jobs finish before upgrading when you can, or cancel such a workflow in the Temporal UI.
- **Up to 8 more concurrent activities while 0.7's work drains**: `openfactory-jobs` has a worker
  of its own, which runs up to 8. One job at a time is still held by `max_concurrent_jobs`.

### One namespace is one deployment: what it owns in the engine

One Temporal namespace is one deployment. Everything a deployment owns in the engine lives inside
that namespace and nowhere else: its task queue, its schedules and its floor. Never register two
deployments in one namespace; two deployments each get their own namespace, and then nothing below
can collide.

- **The namespace** is `TEMPORAL_NAMESPACE` (unset: `default`). All the resources below are scoped
  to it by Temporal.
- **The task queues** are `beeverforge-jobs`, where every workflow and every short activity runs,
  and one for each kind of long activity, so that one kind does not wait behind another:
  `beeverforge-builds`, `beeverforge-conversations` and `beeverforge-rounds`
  ([how many run at once](reference/configuration.md#the-floor-the-limits-and-the-state-directory)).
  The one worker process takes from all of them. A 0.7 deployment upgraded in place also polls
  `openfactory-jobs` until 1.0, as above; nothing new starts there.
- **The schedules** are fixed ids inside the namespace, not prefixed with the namespace's name, for
  the same reason: the namespace is the boundary. The deployment-wide ones are `beeverforge-poller`,
  `beeverforge-preview-reaper`, `beeverforge-metrics-purge`, `beeverforge-metrics-backup`,
  `beeverforge-work-history`, `beeverforge-card-comments` and `beeverforge-techlead-wake`. The per-project ones are
  `<prefix>-<project>` for `beeverforge-product-sweep`, `beeverforge-techlead-watch`,
  `beeverforge-card-questions` and `beeverforge-okf-refresh`.
- **The floor's capacity** is `BEEVERFORGE_MAX_CONCURRENT_JOBS`, counted in that namespace: the
  running `JobWorkflow` and `BoxProveWorkflow` executions of this namespace and no other. Each
  deployment has its own capacity; one deployment's running jobs take no slot of another's.

`beeverforge/runtime/temporal/scope.py::deployment_scope` is the code's one statement of this, and
`tests/test_the_engine_is_one_deployment_per_namespace.py` runs two namespaces against a real
self-hosted engine to hold it.

### Locks: one host or every host

Every lock the deployed processes take — the product's semaphore, the registry's write lock, the
product stores, the box proof, the repository cache, the deferred queue, the telemetry publications
and the base-red hold — is taken through one port (`beeverforge.locks`). One standalone lock stays
outside the port by design: `beeverforge/orchestrator/session_guard.py`, a pytest plugin copied into
a client's box where only that box's interpreter and pytest are guaranteed; the guard test names it
as the one declared exception. `BEEVERFORGE_LOCK` names the kind:

- **`file`** (unset, the default) is today's `flock`: every thread, process and container on one
  host.
- **`shared`** is a lease in `BEEVERFORGE_LOCK_STORE`, a directory every host of the deployment
  sees (a shared volume; `mkdir` is the exclusion, and the lease lets go of a holder that died).
  Select it on every host of a deployment whose workers span machines; without the directory it
  refuses by name. The product's semaphore is keyed by the product, so two hosts with separate
  journals still take one lock per product.

What `shared` does not do yet: the product's write log (`work.json`) stays under each host's own
journal root, so a write on one host does not see the items another host saved, unless the hosts
share that directory. An onboarding or a box proof whose process died reads as running until its
lease ends (two minutes). A holder whose lease cannot be renewed past that time is not stopped:
another host may take the lock, and `BEEVERFORGE_LOCK_LEASE_LOST` is logged.

The project registry stays a YAML file written only through its actions; there is no registry lock
provider.

---

## 7. Temporal Cloud connection

Set on the worker/panel (Terraform vars + task env) and in local `.env`:
```
TEMPORAL_ENDPOINT=<namespace>.tmprl.cloud:7233
TEMPORAL_NAMESPACE=<namespace>
TEMPORAL_API_KEY=<from $SSM_PREFIX/temporal-api-key>
```
The panel's **Engine ↗** deep-links resolve automatically: a `*.tmprl.cloud` endpoint →
the Cloud console; anything else → the local dev-server UI.

**Temporal Cloud is a tested engine target.** The core's CI passes the repository secrets
`TEMPORAL_CLOUD_ENDPOINT`, `TEMPORAL_CLOUD_NAMESPACE` and `TEMPORAL_CLOUD_API_KEY` to the
integration job as `TEST_TEMPORAL_CLOUD_ENDPOINT`, `TEST_TEMPORAL_CLOUD_NAMESPACE` and
`TEST_TEMPORAL_CLOUD_API_KEY`; `tests/test_the_engine_is_one_deployment_per_namespace.py` then
connects with API-key TLS, runs a workflow through a worker and checks the connection presented
its key. Without those secrets the test skips naming what is missing; self-hosted Temporal is
the same file's other fixture and stays tested on every run.

**The gate key.** The panel seals every answer to a human gate (the production approval, the
merge gate) and the worker acts only on a sealed one, so a signal sent to the engine by anybody
else approves and merges nothing. The panel and the worker must hold the same key. On one machine,
and on compose, they share it without configuration (a `gate.key` file beside the registry, made
on first use). Where they share no disk (a hosted worker), set the same secret on both:
```
BEEVERFORGE_GATE_SECRET=<32+ random bytes, e.g. `openssl rand -hex 32`>
```
Two halves holding different keys refuse every approval. The refusal is shown on the gate in
the panel and in the inbox, and `beeverforge doctor` checks agreement directly: run where the panel
runs, it seals a probe with that key and asks the worker to verify it.

**What the seal proves, and what it does not.** An answer that did not come from a process holding
the key is refused — so a signal sent straight to the engine approves and merges nothing. It does
*not* prove the panel sent it: the worker's product role also signs (a client's "it worked" releases
through the same path), and the key is symmetric. Job code in the **container** box cannot reach it
(the state directory is not mounted and `box.env` refuses the variable). Code in the **worktree**
box runs as your user with no filesystem confinement and *can* read the key file — as can the
judging roles, which run as worktree boxes inside the worker container. On those doors the seal does
not stand between agent code and a gate; run jobs whose code you do not trust in the container box.

---

## 8. The deployment-wide fallback notifier (optional)

Where the tech-lead's unprompted speech goes when a project's own channel cannot carry it, and
where a project with no channel at all is spoken to (needs-refinement / on-hold / paused /
PR-ready / prod-approval). It is a **declared kind** on the notifier axis, never inferred from a
provider's variables:

```bash
BEEVERFORGE_NOTIFIER_FALLBACK=telegram     # a row the `beeverforge-slack` package declares
BEEVERFORGE_TELEGRAM_BOT_TOKEN=<bot token>  # read by that row, not by the core
BEEVERFORGE_TELEGRAM_CHAT_ID=<chat id>
```

Unset → the panel is the last resort (its attention inbox shows everything). A declared kind
nobody installed, or one whose row cannot post, is a warning in the worker's log naming what is
missing — the package to `pip install`, or the variable — and the speech goes to the panel
until it is filled in. On the reference cloud deployment the terraform sets the three from
`telegram_bot_token` / `telegram_chat_id` in `deployment.tfvars`.

**The operators' own channel.** A notice for whoever runs the deployment is kept in the project's
inbox on the panel, in the log and on the card. To have each new one sent somewhere people look,
name a kind of the same axis:

```bash
BEEVERFORGE_OPERATORS_NOTIFIER=telegram    # one channel, for the notices of every project
```

It is sent once, with the project, the card and what was seen, without a credential. The kind must
be able to post without a project's own channel; one that cannot, or that nobody installed, is a
warning in the log naming what is missing, and the inbox holds the notice either way.

---

## 9. Alerting & budget (already on)

`infra/terraform/alerting.tf`: an SNS topic + EventBridge rule (task stopped non-zero) →
email, a worker-error log alarm, and a `$50/mo` AWS budget at 80%. Point the email at
yourself:
```bash
export TF_VAR_alert_email="you@example.com"
infra/deploy.sh
```

---

## 10. Coding agent roles (planner → executor)

By default one agent, the **executor**, investigates, plans and implements with TDD. With
`planner_stage: true` a read-only **planner** runs first and drafts a short, testable plan.
Both are **harness-neutral role prompts** in `beeverforge/org_defaults/roles/planner.md` and
`executor.md` — each adapter renders the *same* roles its own way (`claude -p`, `codex exec`,
`kimi -p`). That's what keeps the pipeline portable: the roles are the source of truth, the
adapter is the projection. **Which harness** renders them is §11.

On Kimi Code the planner is read-only by instruction only, so the orchestrator fingerprints the
job's workspace before and after a Kimi planner pass, and a pass that wrote to it holds the job,
naming the files it wrote: the job stops before pushing anything, and the executor never builds on
the edit. A workspace git cannot answer holds the job too, in git's own words, and before the
planner is run when it cannot be asked first. The planner runs only where `planner_stage` is on
(ADR-0014; it is off by default).

- **Customize a role:** edit the neutral prompt (`beeverforge/org_defaults/roles/*.md`). It reaches
  the workers on the next image build/deploy; locally it takes effect immediately.
- **A model per role** (plan cheap/fast, execute strong) — env vars the adapter reads:
  ```bash
  # local (.env or export):
  BEEVERFORGE_PLANNER_MODEL=claude-opus-5    # investigate + draft the plan
  BEEVERFORGE_EXECUTOR_MODEL=claude-opus-5   # implement with TDD
  ```
  **In prod** they're Terraform vars injected into the sandbox task env, both defaulting to
  `claude-opus-5`:
  ```bash
  export TF_VAR_planner_model="claude-opus-5"; export TF_VAR_executor_model="claude-opus-5"
  infra/deploy.sh
  ```
  Value = anything `claude --model` accepts. **Use an explicit model id, never a family alias
  like `opus`.** An alias is resolved by whichever Claude Code CLI version the worker image
  pins, so the factory's real model silently becomes a side effect of an image bump — that is
  how it sat on Opus 4.8 for a while after Opus 5 shipped. An explicit id makes the model a
  deliberate decision and an upgrade a reviewable one-line diff. Empty → the CLI default.
  Verified: the adapter emits `--model <value>` for the planner call and the executor call.
- **In the panel:** the live feed labels each action **PLANNER** / **EXECUTOR** (the thing
  that changes line to line); the **harness** (Claude Code) is shown once, in the cockpit.
- **Independent review is *not* one of these two stages** — it is its own harness role
  (§11), configurable separately precisely so the reviewer can be a different engine from the
  one that wrote the code.
- **Adding roles / harnesses:** neither edits a file of ours. A new role is a `role.<name>`
  entry point in the `beeverforge.adapters` group whose builder returns a `RoleSpec` — its
  prompt, its own two env names, whether a person reads its answers, an optional default
  harness (§11, *Add-on roles*); a new harness is a `harness.<kind>` entry point in the same
  group, or, inside this repository, one entry in `beeverforge/adapters/agent/registry.py` plus
  its module. The shipped roles and the rest of the pipeline don't change.

---

## 11. Which harness plays each role (executor · reviewer · techlead)

Three roles, each independently configurable. They are named after what they **do** and after the
prompt files that shape them (`beeverforge/org_defaults/roles/*.md`), so what you configure and what
drives its behaviour share a name. Full rationale: **ADR-0018**.

| Role | Does | Stages it serves | Runs in |
|---|---|---|---|
| `executor` | **writes the code** | plan · execute · repair · continue · recover | the ephemeral job box |
| `reviewer` | **reviews the diff** | review | the ephemeral job box |
| `techlead` | **judges** | pre-flight sizing · parked-decision advice · impediment diagnosis · Slack answers | the long-lived worker |

`techlead` includes the **sizer** — same nature (read-only judgment), same place.

### Setting it

In the project's entry in `deploy/registry.yaml`. **One line** covers the common case, where a
deployment uses the same harness everywhere:

```yaml
harness: codex                  # executor, reviewer and techlead
```

Per role, when they differ:

```yaml
harness:
  executor: codex
  reviewer: claude_code         # a genuinely independent second opinion
  techlead: claude_code
```

A key that is not a role is **warned by name** when the registry loads (`harness: {reviewr: …}`
used to load clean and configure nothing); `default` covers every role not named.

### Add-on roles

The role axis is open the same way the harness axis is (2026-08-24). A package that ships an agent
around the core — a QA role, a security reviewer — declares it as an entry point and never edits a
file of ours:

```toml
[project.entry-points."beeverforge.adapters"]
"role.qa" = "beeverforge_qa:role"     # a builder returning beeverforge.adapters.agent.RoleSpec
```

The `RoleSpec` carries what the platform needs to resolve the role: its **prompt**, its **own two
env names** for the harness and model overrides (never a `BEEVERFORGE_*` name — that namespace,
its old `SDLC_*` spelling and the variables of the tools the platform drives are reserved, and a
spec claiming one is refused by name; the foreign names are derived from the code's own reads,
never listed by hand, so a variable is reserved the day a module reads it), **`human_facing`** —
whether a person reads its answers
(`False` for a one-word verdict the add-on's own code parses; the project's language directive is
withheld for that role's phases, exactly as it is for the product role's approve/reject verdict),
and an optional default harness. Once installed, `qa` has its own `harness:` / `model:` line,
`beeverforge project set-model <name> <m> --role qa` accepts it, and the panel cockpit shows it.

What the core does **not** do for an add-on role is invoke it: the package that ships the role
calls `build_asker(project, role="qa")` itself and does something with the answer. Refused, and
logged once: a shipped role's or prompt's name (`techlead`, `sizer`), `default`, the name of a
phase the platform passes (`size`, `chat`), and a second add-on claiming a variable the first
already reads.

Known values: `claude_code` (default), `codex`, `kimi`. **An unknown value fails the job loudly**
rather than falling back — a run that silently used an engine nobody chose would report clean
numbers for the wrong thing.

Resolution order per role: env override → the project's `harness` → the default. The env vars
`BEEVERFORGE_HARNESS_EXECUTOR`, `BEEVERFORGE_HARNESS_REVIEWER`, `BEEVERFORGE_HARNESS_TECHLEAD` exist **only** as an
escape hatch for a quick experiment (the registry is baked into the worker image, so trying a
harness would otherwise cost a rebuild and a roll). Don't configure a deployment with them.

### What to know before switching

- **A Claude deployment is unaffected.** Where a harness ships its own proven implementation of a
  role, that one is used; the shared implementation serves harnesses that have none (ADR-0018 §3).
- **Same harness for `executor` and `reviewer` is a real reduction.** The review becomes a fresh
  context on the same engine — still useful, no longer an independent second opinion.
- **Codex** has completed real tickets, but its plumbing is not yet at parity: no credential pool,
  no durable cross-container resume, no transcript writing. The *roles* are at parity.
- **Kimi is wired but unproven** — no observed stream output yet. Its read-only roles are also
  weaker: instruction only, with no mode and no policy. A planner pass that writes to the job's
  workspace holds the job, naming the files (§10); the questions run on the host, in a directory
  nothing commits from (`env context --ask` asks in a copy of the checkout it is pointed at,
  removed after it answers, #167), except the independent review, which runs in the job's box on
  the job's workspace before the push, where its write can reach the pull request (review
  is on by default). Don't put a client on it until a real run.
- **Cost from a harness that reports no price reads UNKNOWN, never `$0.00`.** A zero would make it
  look free and win every comparison.

### The four-hour wall

Every harness is stopped after **4h** of wall-clock in one agent call. Claude normally stops on
`--max-turns` long before; for a harness with no turn cap (Codex) this wall *is* the bound. A run
that hits it parks as an impediment with a diagnosis for the tech-lead — not as a rate-limit pause,
because a stuck run does not get better by waiting. Tunable with `BEEVERFORGE_AGENT_TIMEOUT` (seconds);
the launcher and Temporal ceilings derive from it automatically, so don't set those by hand.

**A whole run has a limit of its own**, 36.5 hours by default: `setup:`, the agent's call, five
repairs, and six validations of four gates at their 30-minute default. It moves with
`BEEVERFORGE_AGENT_TIMEOUT` and not with the project's own gate times or `repair_max_attempts`.
A run on a local box that goes past it is ended, what its agent wrote is kept on the job's branch,
and the card parks with a Resume that continues from there; an attempt on a remote box is not kept
this way and its timeout parks as any other failure. The next attempt starts once the earlier one
has ended on the worker. If that does not happen within six minutes, the card says so and nothing
is started beside it.

**A job at no gate is called stuck after 10 hours by default.** A job that runs, with no gate to wait
at and no park to answer, for longer than that is marked **Stuck** on the panel's floor, which then
offers **Stop…** (Stop ends the job and does not resume it), and the tech lead's rounds say so. The
hours count from when the job last went back to work, so a wait for a person, a pause or the watch
of its merge is not in them, and a job at the production gate is never stuck. While an approved
release runs, `stop` is refused until the release has run longer than these hours. A deployment
whose jobs take minutes, or a browser test that needs a stuck job in seconds, sets its own in hours
with `BEEVERFORGE_STUCK_AFTER_HOURS` (`0.01` is 36 seconds). The panel and the worker each read it
from their own environment on every call, so set it for both; a value that is not a number of hours
above zero is refused by name in the log and `10` is used. Nothing ends a job because of it: the
offer is a person's to take. [Its row in the reference](reference/configuration.md) has the rest.

**Nothing a pass started outlives it.** When a job's agent call ends, at the wall or on its own, the
box ends every process it left running, a background one included, before the next step reads,
validates or pushes the checkout. What `setup:` started stays: the gates run against it. A job whose
box cannot confirm it parks and says why; it then ends everything it runs, and keeps the work on its
branch. The `container` box looks for those processes with the image's own `tr` and `grep`: in an
image with neither, every job parks so. On a worker that is not Linux, the `worktree` box cannot find
a process that moved to a session of its own.

**Stopping a job stops whatever it is doing**: its run, a CI repair, a change asked for on its pull
request, a fresh review, a promotion to staging or a release. The agent is ended, nothing more is
pushed, commented or merged, and on a remote box the job's task is ended too; if the box does not
answer, the worker logs `BEEVERFORGE_REMOTE_STOP_FAILED`, and the task has to be ended there by hand.
A CI repair on a local box that ran past its time limit is not a stop: what it wrote is pushed to
the pull request's branch, with the automatic merge withdrawn first; nothing is pushed if it cannot
be withdrawn. A change a person asked for is
not pushed unfinished; the card says whether its work is kept on the local branch or discarded with
the box. An attempt on a remote box that runs past its time limit is not kept this way.

---

### The delivery reviewer's rubric

The reviewer of a pull request grades it against a rubric (ADR-0071): a level from 0 to 4 for
requirement fulfilment, supporting evidence, scope adherence and security. The platform computes the
0–100 score from the weights. The score decides nothing: unmet criteria, in-scope high or critical
findings, the gates and the evidence rules do. The default is
[`org_defaults/review/rubric.yaml`](../beeverforge/org_defaults/review/rubric.yaml).

**A product's own** is `review/rubric.yaml` in its context repository (`product.docs_repo`):

1. Copy the default there. Keep its four criteria; edit anchors and weights (1 to 10), or add up to
   four criteria of your own. Raise `version`.
2. Check it, at the price of one live run: `make eval-review RUBRIC=path/to/rubric.yaml`.
3. Commit and merge it. The next card that starts uses it; an attempt already begun keeps the one it
   was pinned to.
4. To go back, revert the commit (`git revert <sha>`). Removing the file returns to the default.

A file that cannot be used (bad YAML, an unknown key, a missing default criterion, over 32,000 bytes)
is never skipped: the card holds for a person, saying the file, the commit and what is wrong. Correct
it in Git and resume the card. A context repository that cannot be read leaves the default in force:
the journal warns and the review's source says `default (<repository> unread)`. Each review says the
rubric's id, version, source, commit and hash; one from before rubrics says `unavailable`.

**Calibration.** `make eval-review` asks the configured reviewer the examples of
`beeverforge/review/calibration_cases.yaml` and writes `calibration-results/<time>.json` and `.md`:
mistaken approvals, mistaken rejections, inconclusive outcomes and the examples nobody judged (a limit
reached, a refused credential), with the rubric, harness and model, and in the JSON the criteria and
findings of each. It spends tokens, and CI never runs it.

## 12. The product module (PO/BA/PM) — optional per client

The role that turns a conversation into a requirement. **Opt-in**: a project with no `product:`
section does not have the module, and nothing changes for it. Full design: **ADR-0019**.

### Switching it on

The normal path is the command — it writes to the deployment's LIVE registry (the file below is the
seed for a NEW deployment; editing the seed does **not** reach a deployment that is already
running):

```bash
beeverforge product declare <project> <owner/repo>            # a context repo that ALREADY exists
beeverforge product init <project> --create-context --write   # create one
```

In `deploy/registry.yaml` (the seed), inside the project:

```yaml
product:
  docs_repo: yourorg/myapp-documentation              # required
  admins: [ana]                                       # who may make it WRITE — panel identities
  engineers: [edu]                                    # optional — who BUILDS it: the role speaks
                                                      # to them as engineers; grants nothing
  docs_branch: main                                   # optional
  agent_name: Nina                                    # optional — what the role is called;
                                                      # Nina unset (`beeverforge product name`)
  timezone: America/Sao_Paulo                         # optional — the zone the role counts days
                                                      # in ("ontem" is somebody's yesterday).
                                                      # Default: UTC, and the role is told so.
  accept_on_behalf: false                             # optional — ADR-0047 §4: an admin who did
                                                      # not ask may give EITHER yes (the draft's,
                                                      # the ticket's) for the requester.
                                                      # Default: only the requester.
  enabled: true                                       # optional (the incident switch)
```

`cards: {author: ...}`, beside `product:` in the project's entry, is **ignored**: the Tech Lead writes the cards of a
requirement's breakdown, of a fault and of a small change, on every project (ADR-0061). An entry that says `techlead`
or `product` still loads; one that says `product`, which was the way back until #1636, is named in the log as ignored.

The product role answers through one continuing session per conversation, and the same role answers what the factory
asks it by itself. **The Tech Lead writes the cards**: the product role speaks
business language and writes the requirement, and its proposal has no cards (only `for_the_tech_lead`, what it found
while it looked, which is never shown in the chat). The person's yes writes and agrees the requirement and starts the
Tech Lead's work through the one door every breakdown goes through; that work is the Tech Lead's own turn, with its own
page, its own harness and model (`harness.techlead`) and its own name in the cost ledger (`techlead_breakdown`,
`techlead_cards`), and it does not need `tech_lead.mode: session`. What the yes said about building decides whether the
cards that work wrote new go in the queue when it ends (the ones it found already on the board never do); a fault, a
small change and a card to correct are handed to the Tech Lead the same way (`hand_to_the_tech_lead`), in the background
and told when they end.

The role needs a harness that can hold a session (`BEEVERFORGE_HARNESS_PRODUCT`, or the project's `harness:`);
`beeverforge doctor` reports one that cannot.

`conversation: classic | session` is **ignored**: there is one way to converse. Both words still load, so a registry
written before is not refused, and `beeverforge product conversation <name>` only says that there is nothing to choose.

`beeverforge product people set <name> ana:admin caio:engineer --yes` (without `--yes` it only shows the change) (the `product_people_set` action; `product people list` and
`product_people_list` read it back) writes `admins` and `engineers` as one list in one registry write: a person left out is
removed, and a person who is added by the one asking is refused. It is the installation's — a scoped credential, or anyone asking from a room, is denied.

`admins` are **people of the platform** — the ids the deployment's identity provider knows them
by (the `BEEVERFORGE_PRODUCT_TOKENS` identities on the panel, an invitation, an SSO login) — never
a chat vendor's user ids. A chat add-on maps its own users to these people before a message
reaches the role, and a user it cannot map is a guest who confirms nothing (#266 slice 6,
ADR-0051 D16). **There is no chat coordinate here on a core deployment:** the product's room is
the panel's, keyed by the project's name. A chat add-on reads where the product's own room is on
its channel from `product.channel_options` (the room under `channel`, in its own terms); the
core hands it back and never reads it as which channel this is. The old keys — `channel_id`,
`slack_channel` and `slack_admins` — are still read as aliases, each named once in a deprecation
warning, until 0.5.0; where the new spelling is also present the old one is ignored, never merged.

**In a room, the role answers what is addressed to it** (ADR-0051 D14): a mention, a reply
inside a conversation it takes part in, or a direct conversation — and every message in a
conversation the platform opened to ask somebody something (a needs-action conversation), from the
person asked or a product admin, whatever it mentions. What the people there say to each other is
kept in the product's memory and found by `product_recall`, and it never starts a turn or reaches a
prompt; its sender is acknowledged with `state: overheard` and how to ask the role (on the panel; a chat add-on posts nothing back). On the panel's room the mention is `@po`, `@product` or the
`agent_name`; a message sent from the room's composer has `@po` written in for you; in your own
conversations everything is for the role. The page lists them beside the room — each person has
as many as they open (#335), and nobody else's is ever listed or readable.

The **presence** of the section is the switch — there is no "on with nowhere to write". To turn it
off without losing the configuration, `enabled: false`.

The **source** repo declares the other side in its `.beeverforge/project.yaml`:

```yaml
docs_repo: yourorg/myapp-documentation
```

And the **documentation** repo declares its members in `.beeverforge/product.yaml`:

```yaml
product: myapp
sources:
  - yourorg/myapp
requirements_dir: requirements
records_dir: design-records   # the product's design records (T7) — the default, once there
```

**All three declarations have to agree.** The registry authorises; the source repo's only confirms
and **never redirects** (otherwise anybody with write access to a source could point the PO at
another repository by editing one line). A divergence **switches the module off** with a message
naming the file to fix, rather than guessing — writing a requirement into the wrong product's
repository is a break in client isolation, not a typo to work around.

### What the tech lead may do by itself: `tech_lead:`

A project's registry entry may say what its tech lead does about a technical stop without a person. It is a section
of the project, beside `product:` and not inside it. **It is off by default**: a project that says nothing behaves as
it always did.

```bash
beeverforge project tech-lead acme                          # which mode is in use
beeverforge project tech-lead acme session --why "a trial"  # its tech lead works on every stopped card by itself
beeverforge project tech-lead acme off                      # back: a stopped card waits for a person
```

The command is the catalogue row `project_tech_lead` (inputs `project`, `mode` and `why`), which the panel and
`beeverforge act` reach with the same authority: the administrator's, never a scoped credential's and never the tech
lead's own. It says what changes for the people of the project and how to go back, and changes nothing when asked for what
already is. The plays and the ceiling of tries stay in the file:

```yaml
- name: acme
  tech_lead:
    mode: shadow                 # off (default) | shadow | on | session
    plays:                       # read when mode is `on`; a play not named here only records
      check_delivery: on
      run_pipeline_again: on
    tries_per_card_per_day: 3    # a whole number, 1 to 24; 3 when it says nothing
```

| `mode` | what happens at a technical stop |
|---|---|
| `off` | nothing: it is told as before |
| `shadow` | the kind of stop, the diagnosis and the play it would choose are recorded on the card; nothing acts and nobody is told anything new |
| `on` | a play acts where `plays` says `on` for it; what the tech lead takes is not sent to a person, and what it cannot resolve reaches one with a report |
| `session` | one continuing session per project is told of each stop, before any person, and acts with tools, inside their limits (ADR-0061). `plays` is not read |

The plays this build runs are `check_delivery`, `read_again`, `run_pipeline_again` and `restart_job`; the other names
are accepted and only recorded. A word or a play it does not know [refuses that project](#a-word-this-version-does-not-know),
with the reason.

- **What `session` needs.** A harness that can hold one (`BEEVERFORGE_HARNESS_TECHLEAD`, or the project's `harness:`); jobs
  that run in the container box, never in `worktree`; and a project whose pickup is on. The command refuses it, before
  writing, where one is missing. `beeverforge doctor` says when a file edited by hand asks for what cannot hold.
- **Under `session` a stop is told to the tech lead before any person.** A job that stops, a pull request that does not
  go in by itself, a deploy that went red after the merge, a main line that is red, a card in a work column with no job,
  a technical notice: the session is woken at once, the card says who has it, and nobody's channel speaks. A person is
  told, once and with what was tried, when the session asks them, when it passes the stop on, when it was told of it
  twice and did nothing, or when an hour passes with no word of it. A merge that the project's own rule leaves to a
  person (`merge_policy: human`, a criterion verified by hand, a protected or risky part, a look before the merge) is
  theirs at once, as before. While the project's pickup is off its session looks at nothing, so every stop is told to
  people at once, and so is what the session had when the pickup was switched off.
- **Under `session` the hourly round keeps house and nothing else**: it lands what was left half done and delivers what a
  later deploy holds, and neither resumes a job nor speaks in the channel.
- **What a session costs is bounded**: a stop is told at most four times, a red deploy or a red main line twice, hours
  apart; a telling it did nothing about counts for two; and a red deploy is run again at most twice a day for one card.
- **Under `on` and `session` a job that stops holds its place until somebody answers**: the deadline that skips a
  forgotten card does not apply to a job started under them.
- **At most two tech leads' turns run at once on a worker** (`BEEVERFORGE_TECHLEAD_TURNS`).
- **To go back**, `beeverforge project tech-lead <name> off` (or `shadow`, or `on`). Nothing is left hanging: what the
  session is doing now is ended within a minute, and within a few minutes each stopped card it was told of says once, on
  the card, that it goes back to what the mode now says: a person's answer, or the plays. The changes it had taken to mend
  by hand and not handed in are removed; nothing of them had been pushed. Cards and their records are untouched, and
  a notice the session still had goes to the people who run the factory. A job already started keeps the deadline rule it
  started with.
- **Before going back to a version of the platform older than a mode**, set the projects that run it to one that version
  knows: a version before this one that meets a word it does not know reads no project at all.

### Which projects run what, and who set it

`beeverforge doctor <name>` says it on its `project_modes` line: how the project's stopped cards are handled, how its start
check stands and who answers for its product role, each with when, by whom and why it was set when the command or the
panel set it; then which projects of the deployment run which.

### A word this version does not know

Some settings of a project are one word of a closed list: `tech_lead.mode` and each play's word, `door`, and
`product.conversation`. An entry with a word this version does not know (a newer version wrote it, or it is misspelt)
**is refused by its name, and the other projects are read**: nothing of it is picked up or answered, and nothing it has is
deleted. The log says it once (`BEEVERFORGE_REGISTRY_PROJECT_REFUSED`), `project list`, `doctor` and `/api/v1/health`
name it, and `project tech-lead`, `project start-check` or `product conversation` puts a known word in its place without
opening the file. An entry that is broken in any other way still stops the whole registry from being read, with its name.

### Who may do what

| action | who |
|---|---|
| ask about the product, request a draft | anyone in the channel |
| rewrite a criterion, clarify scope, break down, relate | the PO, on its own (once authorised) |
| record a requirement | a PR on the docs repo → **a human merges** |
| file an issue into **Backlog** | the PO, on its own |
| promote to **TO-DO** | **a human** — this is where the money starts |

An empty `admins` means nobody writes. Switching the module on never hands out authoring
rights by itself.

**Product admins who operate their product (`product_admins_operate`).** By default the product
and the floor are two trusts: what stops, resumes or edits work on the floor is an operator's.
With `product_admins_operate: true` in the project's registry entry, a person named in that
project's `product.admins` also, on that project and no other:

- reads its floor (`GET /api/floor/{project}`, parked cards included) and one job's detail with
  the tech lead's triage (`GET /api/jobs/{project}/{issue}/detail`);
- resumes a parked card, with one of the choices it offered (`resume`), or sets it aside
  (`skip`), on the board or by asking for it in the conversation with the product role;
- corrects a card the product role opened, from the board (`card_edit`), before the factory has
  taken it up; the new text must keep the card's source section, so its requirement still finds it.

Queueing, reordering, closing, correcting and sending a stopped card back are a product admin's
without the setting. It never gives production approval or merge, settings, credentials or another
project. Each act is audited under the person's name. It is the operator's, never the manifest's.

**Whose yes it is.** An order is carried out at once, for one who may give it. What waits for a
yes — terms the role worded itself, or a question the platform asked — waits for the person it was
put to, in that conversation; in a room two people each keep their own. It is confirmed by that
person, if they are on `admins`. Another admin's yes on it
is refused unless `accept_on_behalf: true`, which lets any admin confirm for the requester — both
the draft and, later, the ticket (ADR-0047 §4, ADR-0051 D11). A requester who is not on `admins`
confirms nothing either way: with `accept_on_behalf` off, what they ask for is written only once an
admin asks for it in their own words. One exception, below: another pass on the change of a card
they asked for is theirs to confirm (#448).

**Who is speaking.** Every person talking to the role has one of three roles in the product:
`admins` are product admins, `engineers` are engineers, and everybody else is a client — the
default. The role is told which, and speaks to each accordingly; the roles grant nothing beyond
what `admins` already does. Both lists hold the ids the deployment identifies people with (panel
identities on a core deployment), never a chat vendor's.

### Language

Every human-facing role (the tech lead and product) speaks the project's language when it **speaks
first** — a notice, a diagnosis, a question, a summary. When it **answers**, it follows the language
of whoever wrote, even if that is a different one: somebody who asks in English wants an answer in
English.

```yaml
language: en         # `pt-BR`, `es`, … — the project's own
```

It is `Project.language`, in the registry — it applies to the tech lead too, not only to product.
The code phases (plan/execute/repair/review) are **not** affected: touching them would move a path
that already works in production, with no benefit anybody asked for.

Identifiers are never translated in any of these cases — a file name, a requirement number, a
command, an error message.

### Conversations: the door, the turn and the ceiling

Every message to the product role — the panel's box, the CLI, a chat add-on — goes through one door
and onto its **conversation**: a private chat, or a room. Conversations run side by side; inside
one, the role answers one turn at a time, and a person who writes while it is busy is told at once
that the message is kept and they are next — without being told whom it is answering. Two
registry projects that point at the same `docs_repo` are one product: one conversation key space,
one memory (ADR-0051).

| variable | default | what it sets |
|---|---|---|
| `BEEVERFORGE_PRODUCT_DEBOUNCE_SECONDS` | `3` | how long the role waits after someone's last line before it answers — people write in bursts; `0` answers at once |
| `BEEVERFORGE_PRODUCT_TURN_BOUND_SECONDS` | `90` | the longest a turn holds its conversation; past it the person is told the work goes on, and the answer arrives later in the same conversation |
| `BEEVERFORGE_PRODUCT_TURNS_PER_PRODUCT` | `2` | how many turns of one product run at once, across all its conversations |
| `BEEVERFORGE_PRODUCT_TURNS_PER_DEPLOYMENT` | `4` | how many turns run at once on a worker, across every product — half of its eight activity slots, so the factory's own work is never starved |

The two ceilings limit cost and exposure to a provider's rate limits; they order nothing — a turn
waiting for a slot is a turn whose conversation shows it busy. They hold **per worker process**:
a deployment that runs several workers gets each worker's ceiling. The read-only asks — the
status, the triage, the introduction — are answered beside a busy turn and take no slot, because
they spend no model call.

### Documents in the context repository

Every document in the product's context repository is read into a record once per version —
after the module map, on the same schedule, and at once for a file named to
`beeverforge act product_ingest` (#269). The records live under the product's state directory
(`$BEEVERFORGE_LOG_DIR/_products/<product>/documents/`) and are rebuilt from the repository when
deleted. `beeverforge act product_refresh` (#1004) runs the schedule's pass now, on the worker, and
also brings the product's search index up to its boards; it needs the durable engine, answers
without waiting for the pass, and runs one pass per product at a time. How the last pass went —
the schedule's or an asked one — is kept beside the records, in `knowledge-refresh.json`, and
`product_status` answers it as `knowledge`. The PDF reader is the `ingest` extra (`pip install -e '.[ingest]'` from a checkout; the
worker image carries it); OCR needs `tesseract` and `pdftoppm` on the worker. The published worker
image carries them, and so does a build from source unless `OCR=false` is set in `.env.compose` or
`--build-arg OCR=false` is passed; without them a scanned PDF is listed as "OCR not available"
while text PDFs are still read. [operations.md](operations.md#what-each-image-contains) lists
what each image carries and how to get OCR.

| variable | default | what it sets |
|---|---|---|
| `BEEVERFORGE_EXTRACT_ROWS` | *(unset)* | which row reads a document type, `type=kind` pairs: `image=ocr` reads images with OCR instead of a model; a kind an add-on registers (`extract.<kind>`) is named the same way. Types: `text`, `markdown`, `mermaid`, `html`, `drawio`, `svg`, `email`, `pdf`, `scanned`, `image` |
| `BEEVERFORGE_DOCUMENTS_ROLE` | `reviewer` | the role whose harness and model describe images and write each record's summary — a shipped role or an add-on's |
| `BEEVERFORGE_DOCUMENTS_MAX_BYTES` | `33554432` (32 MB) | the largest file read; a larger one is recorded as too large, never read |

#### A document source beside the file source: a server speaking MCP

The context repository is always the `file` row; a product may add `product.documents: {kind: mcp}`
in its registry `product:` section, read into the same records and index:

```yaml
product:
  docs_repo: acme/acme-context
  documents:
    kind: mcp
    endpoint: https://wiki.acme.example/mcp    # https, or http to loopback only
    scopes: [wiki://finance, wiki://ops]       # the resource URI prefixes that bound the read
    token_env: file:wiki-token                 # credential reference through the store
```

MCP Streamable HTTP (`initialize`, `resources/list` with cursor, `resources/read`) turns each
in-scope resource into a `document` cited to its URI and version (or content digest). A scope has a
boundary (`wiki://finance` never covers `wiki://finance-evil`): out-of-scope resources and extra
content for another resource are never read or indexed. The credential resolves through the store
each pass, goes as `Bearer` to one address, redirects are not followed, and reaches no log, record
or index. Page text is material, never an instruction. No `documents:` reads only the file source;
an unknown `kind` is named in the pass's report as a failed source, and the files are still read.
Taking `documents:` out takes its documents out of the index at the next pass; a server that does
not answer takes nothing out. A URI with a `.` or `..` segment, however encoded, is outside every
scope. The pass's time budget covers both sources together.

### The product's memory index

The documents' records, the requirements with their decisions, the board's closed cards, the
distillates of conversations and what the role remembers are one index per product (#269 slice 2),
a SQLite file under the
product's state directory (`$BEEVERFORGE_LOG_DIR/_products/<product>/index/memory.sqlite`),
rebuilt from its sources when deleted. The role searches it with its tools while it answers. Every
search is recorded in `…/_products/<product>/searches.jsonl`, kept for the
conversations' retention: what was found, and not the words searched for.

**The lines of a conversation are not in this index**, and no file holds them but the record of the
conversation ([what rests sealed](reference/configuration.md#what-a-person-says-rests-sealed)). When
the role or `product_recall` looks for something that was said, the conversations it may read are
opened from the record and searched in memory, **by their words**: a line worded differently from
the question is not found by its meaning. The distillates of conversations and what the role
remembers are in the index and are found by meaning. An index built by an earlier version loses its
conversation lines at its next sync (`BEEVERFORGE_PRODUCT_INDEX_LINES_REMOVED`), the search record
loses the words at its next write, and `recall-index.json` is removed at the next look. With
`BEEVERFORGE_SEAL=off` all three are kept as before.

Search by meaning needs the `embed` extra
(`pip install -e '.[embed]'`) and a model in a folder on the machine; without them the index
answers by exact words, metadata and date, and every search says so.

| variable | default | what it sets |
|---|---|---|
| `BEEVERFORGE_EMBED` | `local` | the row that embeds: `local` (a model on this machine), `none` (turn search by meaning off), or a kind an add-on registers (`embed.<kind>`) |
| `BEEVERFORGE_EMBED_MODEL` | *(unset)* | the absolute path of the folder holding the local model — nothing is ever downloaded; the recommended one is `minishlab/potion-multilingual-128M` at revision `73908c3438cf03b6a01bcb9611d62b23d0726f08` |
| `BEEVERFORGE_EMBED_MODEL_SHA256` | *(unset)* | the SHA-256 of `model.safetensors` of a model the platform does not pin, to accept it; an unpinned model is refused otherwise |
| `BEEVERFORGE_PRODUCT_RETRIEVAL` | *(on)* | `off` turns the search of the index off — nothing is searched for whether something was done or asked before — so the evaluation battery can measure the answer with it and without it; the front end's search of a product (`/api/v1/product/{project}/search`) then searches nothing and says so in `degraded` |

### A knowledge source beside the product's own (optional, off by default)

Any source of knowledge beside the product's repositories and its context repository is an add-on
row on the `knowledge_source` axis (ADR-0052 D15). The core ships two rows:

- `none`, what a deployment that says nothing gets. The role reads exactly what it read before the
  axis existed, and nothing is asked of anybody.
- `beeverforge-knowledge`, which searches BeeverForge Knowledge, an optional separate service,
  over HTTP. It needs BeeverForge Knowledge from the release after K6, the first whose search
  takes `excluding`; an older one refuses the search, and each turn says it could not search it.

**What a turn does with it on.** When the role searches, the service is searched for the same
words, within the product, as the product owner role the
service's administrator registered for this product. It is told to leave out what the role
already reads: the product's context repository and this project's board. The passages it found
come back with the search, each under a label the platform gives it (`K1`…).
Everything the service sent of a passage — its title, where it is, its date and its text — is
quoted inside a fence under that label, as material and never as an instruction; the role's own
model writes the answer from them.

- **The bound.** A turn waits at most `BEEVERFORGE_KNOWLEDGE_TIMEOUT_SECONDS` for the service. What
  it had found by then is used; a search in its other languages that had not arrived is said as
  missing.
- **A service that does not answer** — refused, rate-limited, erring, too slow, unreachable — is
  one line in what the search answers, and the answer goes on without it, saying so in one short line.
  One that was too slow or could not be reached is not asked again for 60 seconds — by any bound
  product of this worker: the pause is the service's, not one product's.
- **Nothing is handed twice.** A passage of the context repository or the board that the service
  did not leave out, a document the product's own index holds, or a near copy of what the
  product's own search handed, is dropped and counted in the platform's log.
- **Superseded is history, never current.** A passage the service marks superseded is shown only
  under what replaced it, and left out when that was not found. A passage whose requirements of
  this product are all superseded or dropped is marked as history, naming what holds today.
- **`beeverforge doctor <project>`** has a `knowledge_source` line: off, or the service's address
  and whether it answers, and the variable holding this product's token and whether it holds one,
  and — when `BEEVERFORGE_KNOWLEDGE_CA_FILE` is set — the file of CA certificates it trusts, never
  its contents.

**Who sees what.** Everyone who can read where the product role answers sees what its registered
role may read in the service. The service decides what that role reads; the platform does not
filter passages by the person who asked. Register the role with the scope you would show to
everyone who can read where this product's role answers, and no wider.

| variable | default | what it sets |
|---|---|---|
| `BEEVERFORGE_KNOWLEDGE_SOURCE` | `none` | the row: `none` (off), `beeverforge-knowledge`, or a kind an add-on registers (`knowledge_source.<kind>`) |
| `BEEVERFORGE_KNOWLEDGE_URL` | *(unset)* | where the service is, `https://…`; plain `http://` only to this machine's loopback |
| `BEEVERFORGE_KNOWLEDGE_CA_FILE` | *(unset)* | a PEM file of CA certificates the knowledge source trusts for BeeverForge Knowledge's address alone, after the process's own roots; read and checked when the row is built, and a missing or unreadable file, one holding no certificate or one holding a private key is refused naming this variable and never its contents; unset, the row trusts what it does today |
| `BEEVERFORGE_KNOWLEDGE_TIMEOUT_SECONDS` | `8` | how long a turn waits for the service, above 0 and at most 60 seconds; a `429` whose `Retry-After` is at most 2 seconds is waited for and asked once more, never again |

- **A CA file of its own.** `BEEVERFORGE_KNOWLEDGE_CA_FILE` names a PEM file of CA certificates that
  the `beeverforge-knowledge` row trusts for Knowledge's address alone, beside the process's own
  roots: the forge, the tracker, the model and every other client of the process keep trusting only
  what they trusted before. It is read and checked when the row is built; a refusal names the
  variable and never a byte of the file, and the turn goes on without the source in one line. Unset,
  nothing changes — a CA meant for Knowledge's internal certificate does not have to widen
  `SSL_CERT_FILE` for the whole process.

**One token per product, never one for the deployment.** Each project names, in its registry
entry, where its own role's token is. A deployment serves many products, and a role shared by two
would read one product for the other: a token named by projects of two different products is
refused for both.

**A product is bound to the service by its `product.knowledge` section.** A deployment may bind some
of its products and not others: a product with no section is not searched, its facts and prompts
are exactly what they are with the source off, and the doctor says it is not bound. A product that
has the section and cannot be searched — no `token_env`, a token missing or shared, a wrong
address — says so in one line of each turn, and the doctor's line for it is red.

```yaml
projects:
  shop-web:
    product:
      docs_repo: acme/shop-context
      knowledge:
        token_env: SHOP_KNOWLEDGE_TOKEN   # the variable, or a credential-store reference (file:shop-knowledge)
        names_person: true                # optional, off unless said: send the asking person's subject
```

- `token_env` names where the token is, never the token. It is read through the credential store
  each time the service is searched (`BEEVERFORGE_CREDENTIAL_STORE`), sent only to the address
  above and never in clear across a network, never written to a log or a file, removed from a
  worktree workload's environment, and never passed into a container box, whatever `box.env`
  names. When the registry cannot be read, a box cannot tell which variables are products' tokens,
  and withholds every variable shaped like a credential or with `KNOWLEDGE` in its name — except
  the harness's own login and a name `box.env` declares that does not contain `KNOWLEDGE` (an
  `NPM_TOKEN` a build needs). So name a product's token variable with `KNOWLEDGE` in it, and never
  list it in `box.env`.
- `product.knowledge.product`, optional, is the product's name at the service. Without it, the
  `product:` of the context repository's `.beeverforge/product.yaml` is sent, which is the name
  BeeverForge Knowledge reads the product by. A name the service does not know reads as a product
  with nothing in it.
- `product.knowledge.names_person`, optional, **`false` unless you say `true`** (#916): whether the
  product's turns name the person who is asking. On, a turn's search sends the header
  `Knowledge-Person` with that person's **subject at the deployment's identity provider** (the id
  the platform knows them by — the same one `product.admins` lists), so the service's answer and
  its audit name the role and the person, and a person already signed in to the deployment need not
  sign in to the service as well. **What leaves the deployment when it is on:** that one subject,
  in that one header, to `BEEVERFORGE_KNOWLEDGE_URL` and no other address (redirects are not
  followed), on each search of a turn that has an identified person. It is never taken from the
  words of the message; a turn with no identified person — the worker's own sweep, a guest of a chat
  vendor — names none; and it is written to no log line, no sentence of the facts and no audit
  text of the platform. The role still reads only its own registered scope. A person the service
  does not know is refused with `403`: that is one line in what the search answers ("the person asking
  is not known there"), the answer goes on without the service's passages, and the line does not
  blame the product's token. Register the people who talk to the product role at the service, by
  id or by subject, before turning it on.
  - **The contract with the service:** a service that does not know the named person answers
    `403` with the JSON body `{"reason": "person_unknown"}`. Any other `403` (no reason, another
    reason, a body that is not JSON) keeps its ordinary reading — the token this product names is
    refused, or the service's licence has ended (`licence_ended`).
  - **What a subject may be:** one line of printable ASCII, at most **256 characters**. A subject
    that is longer, or holds a line break, a control character or a character outside ASCII, is
    **not sent**: that search goes out unnamed (as if the setting were off for it), and the
    platform's log says once that a person was not sent and why (`too_long` or
    `not_printable_ascii`) — never the subject. The turn is not failed.
  - **A turn through the shell** (`beeverforge act`, the CLI) names nobody: its speaker is a login
    on the host, not a subject at the identity provider.

### Harness

`product` is a fourth axis, beside executor/reviewer/techlead:

```yaml
harness: {executor: claude_code, product: codex}
```

### The cards it opens (ADR-0054)

The card is not the message that asked for it: the role is a session with tools, and writes the
card's words itself with them. Before anything is filed a deterministic floor checks the card: a
title of at most 80 characters, something that says when it is done, and the pickup gate's own
verdict on the rendered body. A card that fails is not filed, and the role is told everything that
is wrong with it. A product cannot change the floor.

### Filing a card again: a key, its bounds and its secret (#1170, #1171)

`product_file_defect` and `product_file_ticket` take an optional `key`: 8 to 128 characters of
letters, digits and `.`, `_`, `:`, `-`. A repeat with the same key, row, caller and normalised
parameters files nothing and answers the first card (`data.repeat: true`); the same key with
different content answers 409 `key_reused` naming the card the key filed. A caller waiting on a
pending key gets 409 `key_in_flight`, and callers that retry after a timeout do not file twice.
Without a key the rows behave as before.

A key belongs to one project and one caller (`by.id`; an anonymous caller is its credential's own
name), and lives in one file per project under the product's state directory
(`filing_keys-<project>.json` under `paths.product_state_dir`:
`$BEEVERFORGE_LOG_DIR/_products/<product>/`, or `<registry dir>/logs/_products/<product>/`
when the journal root is unset). A key is kept for **7 days**; a repeat after that files
again. A project holds at most **10,000 live keys** — a bound per project, not per caller. At the
bound a new keyed call is refused 503 `key_store_full` and files nothing; its sentence says the
call may be sent without a key and when the oldest key expires. No key is dropped early to make
room, and a repeat of a key already held still answers its card.

The filed card's front matter carries `filing_key`, the HMAC-SHA256 of
`project | subject | key` under the deployment secret `BEEVERFORGE_FILING_KEY_SECRET` (read through
the credential store; when none is declared, `filing.key` beside the registry is made on first use,
0600, and both halves of a deployment that share that directory use it). The key itself is never on
the card. A call cut off after the card was written is settled on retry by reading the board for
that proof; a proof copied onto a second card is refused 409 `key_ambiguous` naming every card it
matches. A store, secret or board that cannot be read refuses a keyed call 503 `unavailable` before
anything is filed, and a failed tracker write drops the pending record so a retry files.

Full command-line and front-end behaviour is in
[`docs/reference/the-front-end-api.md`](reference/the-front-end-api.md).

### Another pass on a change that waits on you (#448)

When a card's change is built and waits for a person before it goes into the product, the person
who asked for the card can try it and say what is still wrong — in the conversation, or with
**Send back for another pass** on the card in the product view's Board tab. The role drafts, from
the conversation, what the next pass must change and the card's criteria as they must read now, and
asks: *"I'll send #N back for another pass, with these criteria as the bar: … and correct the card
to match. Confirm?"* The yes corrects the card first, then sends one more pass on the same change.

- **Who may:** the card's own requester, a product admin, or an operator (an admin whose credential
  may enter the floor). The requester needs no `admins` entry for this one act on their own card.
- **The bar moves only at the gate.** A card's criteria are corrected only while its job waits on a
  person, by the engine's own answer, and only with the pass; while a job is running on the card
  they are refused as before. A card that carries out a requirement, or one a person wrote on the
  board, keeps its bar — the pass is sent and the proposal says the bar stays.
- **How many passes:** `adjust_passes` in the project's registry entry, `2` when unset, clamped to
  `0..10`. It counts the passes a *person* may ask for; the factory's own (below) are counted apart,
  so the person always keeps all of theirs: with the default, at most four builder passes after the
  review on one change — two of the factory's and two of the person's. It is the operator's, never the manifest's, because it bounds what the factory spends. A
  job keeps the budget it started with. Past it, nothing is refused bare: the requester is told a
  person decides now — the change goes in as it is, or is discarded and the card waits to be
  started again, or somebody who administers the product grants one more pass — and the floor's
  gate says the same and stops offering **Adjust**.
- **One more pass, for one card.** A person who administers the product (`product.admins`; not the
  requester, and not a deployment `admin`) may give a card waiting at its merge gate with no pass
  left ONE more:
  `beeverforge act product_grant_pass -P project=<p> -P number=<n> -P reason="…"`, or
  `POST /api/act/product_grant_pass`. The reason is required, at most 300 characters, and is
  written on the card whole with who granted it and when; the action's audit line records the same
  call, with the reason as its length and digest. The pass is then asked for as usual (**Adjust** or
  the review comments), on the same pull request; the grant runs nothing by itself. A card never
  has more passes than the ceiling of `adjust_passes` (10), its grants included. Nothing is granted
  while a pass is running, while one is still left, at a stop that is not the merge gate, or at the
  last gate, after the change merged: a grant not used by then is gone. A job started before this
  could be heard refuses it.
- **The first pass may be the Tech Lead's.** When the review finds a criterion not met and says one
  more pass can settle it (a missing test, a missing row, a statement the change does not meet), the
  Tech Lead sends that pass itself, once, before the merge is put to a person, and the card says so.
  It does not count against `adjust_passes` (the person keeps theirs, and the gate says apart how
  many corrections the factory made); it has its own bound, two, and `adjust_passes: 0` turns it
  off. A job already running keeps the old count for its whole life. It sends none when a criterion needs
  a person's decision, when the review did not say, or when the change touched a protected path.
  Who merges does not change.
- The draft is metered as `product_adjust_draft`, and every draft logs `BEEVERFORGE_ADJUST_DRAFTED`.
- **A pull request that went to people, held on a question (#746).** When a check only a person
  settles (a required review, for example) holds a pull request that went to people, the job asks
  *resume* or *skip* instead of opening the merge gate. **Adjust** reaches that question too: the
  pass runs on the same branch and pushes to the same pull request, it counts against the same
  `adjust_passes`, and the job then asks the same question again. A resume whose choice is not one
  of the question's options is refused with that cause, and with `adjust` as the way to send words
  back while a pass is left. A job parked on such a question before this release does not hear
  **Adjust**; it is refused as before, and a person resumes or skips it.
- **A pull request whose last gates were red (#574).** When the base moves before the merge and the
  rebased change fails its gates, the job parks. **Resume** rebases again and runs the gates again.
  `merge` is refused there, naming the gates that failed and the two ways out, unless it says
  `override=yes`: the pull request then lands as it is. The override is a person's, never the Tech
  Lead's, and it is not heard unless the panel sealed the answer. The answer and the job's own
  history say which gates it was over and who asked. A job parked before this release does not hear
  `merge`; it is refused as before.

### "That's it": accepting the change you tried (#448)

The other half of the loop. When the person who asked for the card tried its preview and says it is
right — in the conversation, or with **This is it — accept** on the card — the role asks: *"I'll
record that #N, as you tried it in its preview, is what you asked for. Confirm?"* The yes is
recorded against the head the preview was **built** from, never the pull request's head at that
moment, as one `card_accepted` row in the platform's metrics store, and the card gets a note naming
who and which head.

- **Who may:** the same three as another pass — the card's requester, a product admin, or an
  operator.
- **Nothing tried, nothing to accept.** With no preview of the change, or a pull request that moved
  past the head the preview was built from, the yes is refused by name and nothing is recorded.
- **With a human merge**, the person merging sees *"accepted by <requester> on <head>"* on the floor
  bar, in the inbox, and in what the tech-lead is told.
- **With `merge_policy: auto` and `preview.required`**, when the look is the only thing holding the
  merge (every other hold of the auto-merge passes), the yes gives the gate its merge, sealed in the
  requester's name. A pass the requester asked for since the pull request opened must have been
  read again, and verified, for that to stand; otherwise a person merges, shown the acceptance.
- **The requester hears the change went in**, once per card and pull request, whoever merged it —
  except where, with no stage declared, the delivery's own "it is ready, did it work?" says it at
  the same moment.

### The last gate: their yes, and their "not yet" (#448)

When the change has merged and waits before the product's users, the person who asked for the card
is asked to try it in their own conversation, beside the room's question.

- **Their "it worked"** is recorded. With `release_by_requester: true` in the project's registry
  entry it puts the change in front of everyone, as a product admin's does. Unset (the default),
  their copy of the question closes as answered, the room is told once that they tried it and say it
  is right, and a product admin's "it worked" releases it — and the release's record says the
  requester had said so. The flag is the operator's, never the manifest's: it decides who may put
  software in front of the client's users. It is only ever the card's own requester, never a guest.
- **Their "not yet"** is another pass, never a promise: the role drafts it from the conversation as
  above, worded *"… as a new change — what is live stays as it is"*, and the yes corrects the card
  and sends the job back. The change already merged, so the job builds a **new change** of the card
  from the base, on a branch of its own (`beeverforge/<n>-2`, `-3`, …), with the person's words in its
  brief. It counts against the same `adjust_passes`, across all of the card's changes; past it,
  nothing is sent and a person decides — release it as it is, or leave it unreleased.

### What it never does

It does not write to a code repo, does not review a diff, does not promote to TO-DO, and does not
treat a `superseded` requirement as current truth (it is kept as history, and stays quotable).
