# Building a front end of your own

BeeverForge's core is headless on its public contract: the action catalogue and the typed read
models are the reference surface, and every front end is a client of
[`the-front-end-api.md`](the-front-end-api.md). `GET /api/v1/whoami` names a credential's areas,
`GET /api/v1/vocabulary` the server's words, `GET /api/v1/projects` the projects,
`GET /api/v1/actions` the catalogue; `POST /api/act/{name}` with `{"params": {...}}` runs one.

## Credentials and origins

- `Authorization: Bearer <credential>` — for `fetch` and any program;
- the `beeverforge_token` cookie (`__Host-beeverforge_token` over TLS) — a browser on the core's origin;
- `?token=<credential>` — an `EventSource`, which cannot set a header.

A credential is scoped to the **floor** or the **product** area; outside it a route answers 403.
Sign-in stays in the core; nothing configured means open.

`BEEVERFORGE_PANEL_ORIGINS` names allowed origins, comma-separated; a preflight needs no credential
and `*` does not work with credentials. `BEEVERFORGE_DEFAULT_FRONT_END=off` serves `/api`, streams,
sign-in and previews, and page addresses answer 404.

## A minimal example

Serve it from an origin in `BEEVERFORGE_PANEL_ORIGINS`.

```html
<!doctype html>
<html><head><meta charset="utf-8"><title>My BeeverForge screen</title></head>
<body><input id="token"><button id="load">Load</button><pre id="out"></pre>
<script>
async function api(path, options = {}) {
  const headers = {"content-type": "application/json",
    Authorization: "Bearer " + document.getElementById("token").value};
  const res = await fetch(path, {credentials: "same-origin", ...options,
                                 headers: {...headers, ...(options.headers || {})}});
  if (!res.ok) throw new Error((await res.json()).detail || res.status);
  return res.json();
}
document.getElementById("load").onclick = async () => {
  try {
    const who = await api("/api/v1/whoami");
    const projects = await api("/api/v1/projects");
    const actions = await api("/api/v1/actions");
    document.getElementById("out").textContent = JSON.stringify(
      {who, projects, actions: actions.map(a => a.name)}, null, 2);
  } catch (err) { document.getElementById("out").textContent = "Refused: " + err.message; }
};
</script></body></html>
```

Run an action with `api(\`/api/act/${name}\`, {method: "POST", body: JSON.stringify({params})})`.
