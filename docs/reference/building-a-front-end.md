# Building a front end of your own

The panel is BeeverForge's front end, not a privileged one: it is a page that calls the
same API anybody else may call. This page takes you from nothing to a screen of your own.
[The front end's API](the-front-end-api.md) is the contract itself; what follows only points into it.

## 1. What you build on

| you need | read |
|---|---|
| every route, the area it belongs to and how it refuses | [the-front-end-api.md](the-front-end-api.md), sections 2 and 3 |
| the shape of every answer, to generate types from | [`openapi.json`](openapi.json) |
| the server's words: states, stations, what each status allows | `GET /api/v1/vocabulary`, committed as [`vocabulary.json`](vocabulary.json) |
| the shape of every event | [`events.schema.json`](events.schema.json) |

Build on the `/api/v1/` paths: they only grow within a version
([the deprecation policy](the-front-end-api.md#versions-and-the-aliases)). Do not copy the server's
words into your code; read them.

A screen usually starts with three reads:

- `GET /api/v1/whoami` — who the credential is, its areas and roles, so you draw only what it may use;
- `GET /api/v1/projects` — the projects. A list, or `{"items", "confined_to"}` for a credential
  confined to some of them;
- `GET /api/v1/actions` — what can be asked of the factory.

To do something, `POST /api/act/{name}` with `{"params": {...}}`. A refusal carries a sentence in
`detail` and a word in `data.reason` to branch on.

## 2. Credentials

One credential, sent in one of three ways ([section 1](the-front-end-api.md#1-credentials)):

| how | use it for |
|---|---|
| `Authorization: Bearer <credential>` | `fetch` and programs |
| the `beeverforge_token` cookie | a page served on the core's own address: its streams and sockets carry it too |
| `?token=<credential>` | an `EventSource` or a WebSocket on another address, which cannot set a header. The core's log leaves it out; a proxy's may not |

A credential may be scoped to the **floor** or the **product** area, or confined to some projects;
outside them the answer is a 403. A deployment with no credential configured answers everybody,
which is for a laptop only.

**Signing in stays in the core.** A 401 carries `"login": "<path>"` when the deployment has a login
page. Send the person to `<path>?next=<a path of yours>`; they come back with the cookie set. `next`
is a path on the core's own address, so this works when your screen is served on that address (a
reverse proxy that sends `/api/*` and `/auth/*` to the core and everything else to your files). A
screen on another address takes a token instead. `whoami` answers `logout`, the path that ends a
session, or `null` when there is none to end.

## 3. Where your screen is served

**On the core's address**, behind a proxy as above, nothing needs configuring and the cookie works.

**On another address**, name it in `BEEVERFORGE_PANEL_ORIGINS` (comma-separated, each spelled
exactly; `*` does not work with credentials) and restart the panel:

```bash
BEEVERFORGE_PANEL_ORIGINS=https://ops.example.com
```

Only `GET` and `POST` with the `Authorization` and `Content-Type` headers are admitted. A refusal of
the credential (401, or a 403 for its area) is sent without the CORS headers, so from another address
the browser reports it as a failed request and your page cannot read its sentence.

## 4. Running without the panel

The core serves no page, so a core started without the compose file has nothing to turn off. On the
compose stack the panel is a container of its own. To start none, write this
`docker-compose.override.yml` beside `docker-compose.yml`, which Compose reads by itself and an
upgrade through the installer leaves alone:

```yaml
services:
  panel:
    deploy: {replicas: 0}     # do not start the panel's image
    pull_policy: never        # nor download it
  core:
    ports: ["${PANEL_BIND:-127.0.0.1}:${PANEL_PORT:-8787}:8787"]
```

Then `docker compose --env-file .env.compose up -d`. The core answers on the panel's port with the
API, its streams, the sign-in, the previews and the health probes, and `/` is a 404. Leaving the
panel running costs one small container: it passes the same API on at the same address.

What stays in the core, as of now:

- **The sign-in pages** — the password form, the invitation page and the identity provider's
  callback — are the core's.
- **After a sign-out, or an invitation accepted, the browser is sent to `/`.** Serve your screen
  there on the same address. If nothing else answers `/`, the person lands on the 404 above: they
  are signed out, or signed in, all the same.

Links the factory writes into cards and messages point at the panel's addresses (`/p/<project>`,
`/p/<project>/card/<ref>`, `/p/<project>/preview/<ref>`). A screen that replaces the panel on that
address should answer them.

## 5. Following changes

Do not poll. [`GET /api/v1/events`](the-front-end-api.md#4-streams) is one server-sent event stream
with everything that changes:

- each frame is one envelope — `kind`, `id`, `at`, `project`, `data` — described by
  [`events.schema.json`](events.schema.json);
- remember the last `id`, and reconnect with `?cursor=<id>` to get what you missed;
- a `resync` frame means the server no longer has it: read your lists again;
- the named event `ended` means the credential stopped opening the stream: do not reconnect;
- `?product=<key>` or `?card=<project>/<ref>` narrows it.

It is part of the floor: a credential scoped to the product area, or confined to some projects, is
refused. The other streams and sockets are in [section 4](the-front-end-api.md#4-streams).

## 6. A working example

One file: it lists the projects and shows each change as it happens. Save it as `index.html`, then,
with port 8787 free:

```bash
python3 -m http.server 8000 --bind 127.0.0.1        # in the folder that holds index.html
BEEVERFORGE_PANEL_ORIGINS=http://127.0.0.1:8000 BEEVERFORGE_PANEL_TOKEN=try-me beeverforge serve
```

Open <http://127.0.0.1:8000> and connect with `try-me`.

<!-- example:start -->
```html
<!doctype html>
<meta charset="utf-8">
<title>My BeeverForge screen</title>
<form id="connect">
  <input id="core" value="http://127.0.0.1:8787" aria-label="The core's address">
  <input id="token" type="password" placeholder="credential" aria-label="Credential">
  <button>Connect</button>
</form>
<p id="status"></p>
<ul id="projects"></ul>
<ol id="changes" reversed></ol>
<script>
const field = id => document.getElementById(id);
let core = "", token = "", cursor = "", stream = null, retry = null;

// Everything from the server is put on the page as text, never as HTML.
function item(text) {
  const li = document.createElement("li");
  li.textContent = text;
  return li;
}

async function api(path) {
  const headers = token ? {Authorization: "Bearer " + token} : {};
  const answer = await fetch(core + path, {headers});
  const body = await answer.json();
  if (!answer.ok) throw new Error(body.detail || answer.status);
  return body;
}

async function load() {
  const who = await api("/api/v1/whoami");
  const read = await api("/api/v1/projects");
  const projects = read.items || read;  // a confined credential is answered {items, confined_to}
  field("status").textContent = "Connected as " + (who.display || "anybody");
  field("projects").replaceChildren(
    ...projects.map(p => item(p.name + (p.enabled ? "" : " (pickup off)"))));
}

function follow() {
  const query = new URLSearchParams();
  if (token) query.set("token", token);
  if (cursor) query.set("cursor", cursor);
  stream = new EventSource(core + "/api/v1/events?" + query);
  stream.onmessage = message => {
    const event = JSON.parse(message.data);
    cursor = message.lastEventId || cursor;
    if (event.kind === "resync") load();  // something was missed: read again
    field("changes").prepend(item(event.kind + " " + (event.project || "")));
    while (field("changes").children.length > 20) field("changes").lastChild.remove();
  };
  stream.addEventListener("ended", () => stream.close());
  stream.onerror = () => {
    stream.close();
    retry = setTimeout(follow, 3000);
  };
}

field("connect").onsubmit = async submit => {
  submit.preventDefault();
  clearTimeout(retry);
  if (stream) stream.close();
  core = field("core").value.replace(/\/+$/, "");
  token = field("token").value;
  cursor = "";
  try {
    await load();
    follow();
  } catch (refused) {
    field("status").textContent = "Not connected: " + refused.message;
  }
};
</script>
```
<!-- example:end -->

From here, add an action: `POST /api/act/{name}` with the same header and a JSON body, and draw the
buttons from `GET /api/v1/actions`. For a whole front end built this way, see
[BeeverForge/beeverforge-panel](https://github.com/BeeverForge/beeverforge-panel).
