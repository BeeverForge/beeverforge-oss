# Claude Code on Microsoft Foundry, with no API key anywhere

Microsoft Defender for Cloud raises **"Microsoft Foundry resources should have key access disabled
(disable local authentication)"** on a Foundry resource whose keys still work, and the remedy is
Microsoft Entra ID as the only way in. A `claude_code` project can run that way: the worker holds no
key, mints an Entra ID access token for the Foundry resource from its own identity, and hands the
box that token for one pass. This page is that setup. A project that names the API key keeps
working exactly as it did; nothing below changes it.

## How it works

Claude Code reaches Foundry three ways: an API key (`ANTHROPIC_FOUNDRY_API_KEY`), the Azure SDK's
default credential chain, or a bearer token another process obtained
(`ANTHROPIC_FOUNDRY_AUTH_TOKEN`). The third is the one a box can use without holding an identity:

- The **worker** asks for the token, for the audience `https://ai.azure.com`. It asks the instance
  metadata endpoint (`169.254.169.254`) of the machine it runs on, with no proxy in between, and, if
  that does not answer, the machine's `az` login. A machine with several user-assigned identities
  names the one to use in `AZURE_CLIENT_ID`, where the worker runs.
- The **box** is handed the token as `ANTHROPIC_FOUNDRY_AUTH_TOKEN`, a value that lives for one pass
  and that nothing in the box can use for anything but Foundry. It is handed the same way for the
  agent's passes in the job's box, for `box prove`, for the rehearsal (`env rehearse`), and for
  every judging role (the sizer, the tech lead, the product module) in the worktree box.
- The **project chooses it**, by naming `ANTHROPIC_FOUNDRY_AUTH_TOKEN` in its `box.env` (below).
  Claude Code sends the token in preference to the key, so a token handed to a project that named
  the key would move it onto the identity without anybody having said so. A project that names the
  key is never handed a token, and a value you set for `ANTHROPIC_FOUNDRY_AUTH_TOKEN` yourself (in
  the worker's environment or the credential store) is the credential: nothing is minted.

## 1 · Give the worker an identity and the identity a role

1. The machine the worker runs on needs an identity. On an Azure VM, enable a **system-assigned
   managed identity** (or attach a user-assigned one); anywhere else, `az login` as the principal
   the worker should run as.
2. Give that identity the **Foundry User** role (formerly **Azure AI User**) or **Cognitive Services
   User** on the Foundry resource:

   ```bash
   az role assignment create \
     --assignee-object-id <principal id of the identity> --assignee-principal-type ServicePrincipal \
     --role 53ca6127-db72-4b80-b1b0-d745d6d5456d \
     --scope /subscriptions/<subscription>/resourceGroups/<group>/providers/Microsoft.CognitiveServices/accounts/<resource>
   ```

   The GUID is Foundry User's. Microsoft asks for it in place of the name while the rename rolls
   out. A new assignment takes up to five minutes to apply.
3. Token authentication needs the resource to have a **custom subdomain**
   (`https://<resource>.services.ai.azure.com`), which a Foundry resource has by default.

## 2 · Say it in the registry

The worker keeps the two provider variables it always did, and no key:

```bash
CLAUDE_CODE_USE_FOUNDRY=1
ANTHROPIC_FOUNDRY_RESOURCE=<resource>     # the name alone, not a URL
```

and the project's `box.env` names the token where it used to name the key:

```yaml
box:
  env:
    - CLAUDE_CODE_USE_FOUNDRY
    - ANTHROPIC_FOUNDRY_RESOURCE
    - ANTHROPIC_FOUNDRY_AUTH_TOKEN        # was ANTHROPIC_FOUNDRY_API_KEY
    - ANTHROPIC_DEFAULT_SONNET_MODEL      # the deployment names, as before
```

The registry names variables and the environment holds their values. Here the value is not in the
environment at all: the worker mints it when a box needs it.

## 3 · Turn key access off

Once every project that uses the resource runs this way (a project that still names the key stops
working when its key stops), disable local authentication on the resource:

```powershell
Set-AzCognitiveServicesAccount -ResourceGroupName <group> -Name <resource> -DisableLocalAuth $true
```

or set `disableLocalAuth: true` in the template that creates it, or assign the Azure policy
*Azure AI Services resources should have key access disabled (disable local authentication)*. The
change reaches the gateway that enforces it within minutes and can take hours: a request with an old
key is refused with a `401` and `Access denied due to invalid subscription key` once it has.

## 4 · Check it

```bash
beeverforge doctor              # the route says which credential it takes: a key or an Entra ID token
beeverforge env check <project> # the same, against the box
beeverforge box prove <project> # the harness answers from inside the box, with the token
beeverforge env rehearse <project> --yes
```

`resolve_route` reports the Foundry credential as a **key**, an **Entra ID token** (the project
names `ANTHROPIC_FOUNDRY_AUTH_TOKEN`), or **the box's own** (neither is named, so the harness
authenticates with what the box itself holds, which a box does not). When Foundry refuses the
token, the proof names what to check, because the two refusals mean different things:

| the harness says | what it means | what to do |
|---|---|---|
| `401` | the token is missing, expired, or for another audience | the worker could not mint one: `beeverforge doctor` says whether the identity or the login answered |
| `403` | the identity has no role on the resource (the harness stops as an authentication failure, and the proof reads `403`, `Forbidden`, `PermissionDenied` or `AuthorizationFailed` as this one) | assign **Foundry User** or **Cognitive Services User** to the identity the doctor names, on the resource (§1), and wait up to five minutes |

## What a box can and cannot do with it

- It is handed **a token for Foundry's audience and nothing else**: no `az` session, no variable of
  the Azure SDK's credential chain. Code the agent writes in the box cannot get a token for anything
  else the machine's identity can reach, *as long as it cannot reach the metadata endpoint itself*.
- The **container box cuts itself off from the endpoint**. Before anything runs in the box of a
  project that names the token, a short-lived `alpine:3` container that shares the box's network
  (and holds `NET_ADMIN`, which the box never gets) adds a blackhole route for `169.254.169.254` and
  exits. The route belongs to the network namespace: a connection to the address fails at once, the
  box cannot remove the route, and everything else is reachable as before. There is no rule to
  write on the host. If the cut cannot be made (the image cannot be pulled, the daemon refuses the
  capability) the box is **not started** and the job says why. A project that names the token
  cannot use `network: host` (or a network shared with another container): a route written there
  would be written into the host's own routing table and the worker would lose its identity too, so
  that configuration is refused by name. `beeverforge doctor`'s `box_identity` line measures a
  container started the same way.
- The **worktree box cannot be cut off**: the agent's code runs as the machine, so it can ask the
  endpoint itself and can read the `az` login in `~/.azure` (the box strips the *variables* an Azure
  identity is read from, `IDENTITY_ENDPOINT`, `MSI_SECRET`, `AZURE_CLIENT_SECRET`,
  `AZURE_FEDERATED_TOKEN_FILE` and the rest, but not a file in the home directory). The doctor
  says so in red. Run jobs in the container box, or keep the key for that project.
- **The judging roles are in a worktree box whatever the job box is.** The sizer, the tech lead and
  the product module run their harness in a worktree box of their own, on the worker, and are
  handed the token the same way. So even on a deployment whose jobs run in the container box they
  are not isolated: their tools are read-only (`Read`, `Grep`, `Glob`), they cannot run a command,
  but a read can open `~/.azure` where the worker has an `az` login. Keep that in mind when the
  machine holds a login with more reach than its managed identity; the doctor's green line about
  the container box says it too.
- A **remote box** is handed the token the worker minted when it launched it, and nothing renews
  it: it must not reach the identity that minted it. A managed identity's token lives long enough
  for most jobs; an `az` login's lives about an hour, so a remote job that runs longer is cut off
  with an authentication failure. Use a managed identity for a remote box.

## How long a pass can run

Claude Code reads the token once, when it starts, and documents no way to renew one in flight. So
the worker bounds a pass by its token: it renews a token fifteen minutes before it expires, and a
pass that is handed one runs for at most the life the token has left, less a minute.

A pass the token cuts is **not** the four-hour wall, and is not read as a stuck agent. The call
continues the same session, on a token minted for it, up to three times; the log says so
(`BEEVERFORGE_FOUNDRY_TOKEN: …`). A pass that ends that way again and again is held with a sentence
that names the token, not the wall, and the partial work is on the branch. With a managed identity,
whose tokens last hours, a pass is rarely cut; with an `az` login (about an hour) a long pass can be.
