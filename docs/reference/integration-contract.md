# The integration contract each release ships

An integrator that drives the engine through its actions and reads — a service, a control plane, a
script — can only find out that it relies on something a release lacks when it runs against that
release. Each release therefore ships one machine-readable file, the **integration contract**: it
lists what the release answers, generated from the code and checked so it cannot drift.

The file is committed at [`docs/reference/integration-contract.json`](integration-contract.json),
is attached to every GitHub Release as `integration-contract.json`, and carries:

```json
{
  "schema": "beeverforge.integration-contract/1",
  "release": "0.3.16.dev0",
  "actions": {
    "resume": {
      "required": ["project", "issue"],
      "optional": ["choice"],
      "refusals": ["bad_parameters", "bad_ref", "out_of_scope", "no_such_project", "not_role", "no_code_yet", "engine_unreachable", "raised", "reported_nothing", "not_found", "conflict", "unavailable", "failed"],
      "needs_admin": true,
      "installation": false
    }
  },
  "read_models": ["attention", "board", "change_requests", "decisions", "floor", "jobs", "releases", "requirements", "work_history"],
  "checks": {"factory": ["factory.engine"], "project": ["project.knowledge_map"]},
  "credentials": ["ANTHROPIC_API_KEY"],
  "environment": ["BEEVERFORGE_ENGINE_DEADLINE"],
  "addressing": {"rules": {"direct": "the conversation is the role and one person alone"}},
  "get_paths": ["/api/v1/actions", "/api/v1/address"]
}
```

The example is abridged: the committed file holds every entry. Its shape is:

| key | what it lists |
|---|---|
| `schema` | the file's shape (`beeverforge.integration-contract/1`), so a reader can tell a later shape apart |
| `release` | the package version this file describes; it is generated from `beeverforge.__version__` |
| `actions` | every catalogued action, with its `required` and `optional` parameters, every refusal reason it can answer in `data.reason` (`refusals`), whether it needs an admin, and whether it changes the installation itself |
| `read_models` | the read models the engine publishes through the metrics/event sink: `floor`, `jobs`, `attention`, `decisions`, `work_history`, `board`, `change_requests`, `releases`, `requirements` |
| `checks` | the health checks `GET /api/v1/health` publishes: `factory` and `project`, each with the check names of [`health.md`](health.md) |
| `credentials` | the credential environment-variable names the code reads — names only, never a value |
| `environment` | every other environment-variable name the code reads, derived from the code by AST scan |
| `addressing` | the rules a message must meet to start a turn with the product role: `direct`, `asked`, `mention`, `reply`, each with what it means |
| `get_paths` | every GET path of the API, from the OpenAPI description in [`openapi.json`](openapi.json) |

The action parameters and refusal reasons come from the action catalogue
([`beeverforge/actions/catalog.py`](../../beeverforge/actions/catalog.py)); the read models and
checks from the modules that publish them
([`observability/panel_models.py`](../../beeverforge/observability/panel_models.py),
[`work_history.py`](../../beeverforge/observability/work_history.py),
[`board_publication.py`](../../beeverforge/observability/board_publication.py),
[`delivery.py`](../../beeverforge/observability/delivery.py),
[`requirements_publication.py`](../../beeverforge/observability/requirements_publication.py),
[`factory_health.py`](../../beeverforge/observability/factory_health.py)); the credential and
environment names from `environ.names_read`; the addressing rules from
[`product/addressing.py`](../../beeverforge/product/addressing.py); and the GET paths from the app's
generated OpenAPI description. Nothing here is a hand-written list to keep in step.

## Writing it and checking it

The committed file is generated, never edited by hand:

```bash
python -m beeverforge.api.contract
```

writes [`docs/reference/integration-contract.json`](integration-contract.json) again. In CI, the
suite's drift test fails when the committed file differs from what the code generates, and its
failure message names this command. The file carries the package version as `release`, so the
version pull request writes it again in the same commit (`docs/RELEASING.md`, "Versions").

The same command checks a file without writing anything:

```bash
python -m beeverforge.api.contract --check
python -m beeverforge.api.contract --check path/to/integration-contract.json
```

It regenerates the contract in memory and exits 1, naming the command above, when the file differs
or cannot be generated. A file it cannot read is said as such, also with exit 1. The release workflow
runs `--check` before any job publishes, so a drifted file fails the release: no image, no wheel
and no GitHub Release is published.

## Asking what a release has

A tool can answer whether one release's contract has an action, and whether that action takes a
parameter:

```bash
python -m beeverforge.api.contract --has-action resume --param choice
python -m beeverforge.api.contract --has-action resume --param choice --file integration-contract.json
```

Exit 0 means yes; exit 1 means no, and the printed line names the action or parameter that is
missing; exit 2 means the contract could not be read. Use `--file` with the
`integration-contract.json` attached to the release you care about, or leave `--file` out for the
release installed beside the command, whose contract is generated from its own code. Without `--param` it answers only
whether the action exists.

## What a consumer should know

- **The file starts with this release.** Releases published before this change attach no
  integration contract; a consumer should treat an absent asset as an older release, not as a
  release that promises nothing.
- **Nothing stored changes.** The file is generated and holds no state; upgrading a deployment
  changes no stored data and nothing at runtime reads it. Existing scripts keep working as they did
  until they choose to check themselves against the contract.
- **It is read from the release, not the domain.** Pin a release and fetch
  `https://github.com/BeeverForge/beeverforge-oss/releases/download/<tag>/integration-contract.json`,
  or copy the `integration-contract.json` asset beside the release's `SHA256SUMS`.
- **Re-running a release replaces the asset.** `action-gh-release` uploads `dist/*` by name, and
  the assembly copies `docs/reference/integration-contract.json` on every run, so a re-run
  replaces `integration-contract.json` and never adds a second copy.
