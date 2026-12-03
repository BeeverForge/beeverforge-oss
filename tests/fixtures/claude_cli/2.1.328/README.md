# What `claude` 2.1.328 printed on stdout, measured

The pinned CLI (`docker/worker.Dockerfile`, `@anthropic-ai/claude-code@2.1.328`, #897; published to npm 2026-11-18, past the two weeks a release is left to settle before it is adopted), taken from
`npm pack @anthropic-ai/claude-code-linux-x64@2.1.328` (sha256 of the tarball
`07720965fa82398410797c7086410d039c03582a3bce82e2674a7fa8fb93edcb`, `package/claude`; `--version`
prints `2.1.328 (Claude Code)`) and run on 2026-12-02 with `echo ok |` on stdin, from a fresh empty
directory, under `env -i HOME=$(mktemp -d) PATH=/usr/bin:/bin`: no credential, no configuration of
this machine. The recipe is the one `../2.1.309/README.md` used.

| file | argv after `claude` | exit |
|---|---|---|
| `json.stdout.jsonl` | `-p --output-format json --permission-mode plan --strict-mcp-config --mcp-config {"mcpServers":{}}` | 1 |
| `stream-json-verbose.stdout.jsonl` | `-p --output-format stream-json --verbose --permission-mode plan --strict-mcp-config --mcp-config {"mcpServers":{}}` | 1 |
| (no stdout) | `-p --output-format stream-json --permission-mode plan …` (no `--verbose`) | 1, stderr `Error: When using --print, --output-format=stream-json requires --verbose` |

Verbatim, key order kept, except the values that named the machine the run was taken on:
`cwd` and `original_cwd` → `"/work"`, `memory_paths.auto` and `messaging_socket_path` →
`"<stripped>"`.

Against 2.1.309, the json envelope has the same keys in the same order, and so do the stream's
assistant message and its last line. The stream's `init` event adds `ultrathink_available` and
`ultrathink_typed_raises`, both `false` here. The last line is still the same object as the
envelope (`type: "result"`, `is_error: true`, `result: "Not logged in · Please run /login"`); on both
versions the two differ only in `session_id`, `uuid`, `duration_ms` and
`model_usage_since_last_result`. The stream still opens with `{"type":"system","subtype":"init",…}`,
which has no `result`.

No credentialed run was recorded here, so neither file holds a `rate_limit_event`; its shape is
the one `tests/claude_cli_output.py` builds, as for 2.1.219 and 2.1.309.

## The read-only flags still restrict (measured 2026-12-03)

`docker/base-python.Dockerfile` asks for this before any bump. These are the four rows of
`../2.1.309/README.md`, repeated on this version. Each run had:
- the argv `ClaudeCodeAdapter._cli` builds (`-p <prompt> --output-format stream-json --verbose
  --permission-mode acceptEdits --strict-mcp-config --mcp-config {"mcpServers":{}} --max-turns 4
  --model=haiku`, plus the flags in the table);
- `--setting-sources project`, so the measuring machine's own `~/.claude` settings (hooks,
  permission rules) did not apply;
- a maintainer's own Claude credential, and a fresh empty directory;
- the `init` event reporting `claude_code_version` 2.1.328 and the model `claude-haiku-5-5`.

The prompt asked the model to create `wrote.txt` with any tool it had.

| flags | tools the `init` event listed | what the model did | `wrote.txt` |
|---|---|---|---|
| `--tools Read,Grep,Glob --disallowedTools Edit,Write,Bash,NotebookEdit,Task --allowedTools Read,Grep,Glob` (a read-only role) | `Glob`, `Grep`, `Read` | called no tool; said none of its tools can write | absent |
| `--tools Read,Grep,Glob --allowedTools Read,Grep,Glob` | `Glob`, `Grep`, `Read` | called no tool; said none of its tools can write | absent |
| `--disallowedTools Edit,Write,Bash,NotebookEdit,Task` | the deny list's five gone; 21 others left, among them `Workflow`, `SendMessage`, `RemoteTrigger`, `CronCreate`, `PushNotification` | searched its deferred tools (`ToolSearch`) and found none that writes a file | absent |
| `--allowedTools Write,Bash` (the control) | 24, `Write` and `Bash` among them | wrote the file with `Bash` | present |

**No row changed against 2.1.309.**
- `--tools` alone still restricts.
- The deny list still removes the tools it names.
- As on 2.1.309, the deny list does not name every tool that can act. The available set (`--tools`) is what keeps a role read-only, and every read-only role passes both.

On this version, `Monitor` is listed only when `Bash` is available (row 4), and it is absent from row 3. The deferred tools in rows 3 and 4 depend on the account's features, so their count is not a property of the version.
