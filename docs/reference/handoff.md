# The handoff contract

A **handoff** is a folder — or a `.zip` holding one — that a producer hands to a deployment: a
prototype, a later round of requirements, a specification written somewhere else. This page is
its contract, and `beeverforge handoff check` holds a folder to it, so a producer on another
machine can check its output before handing it over.

`product_import` ([product-role.md](product-role.md)) reads the manifest and the answers of a
handoff ([Importing a handoff](#importing-a-handoff)). It applies the deployment's own size limit
to each document, so a `take` here says the folder keeps the contract, not that an import lands all
of it.

The contract name is `beeverforge.handoff/1`. A manifest or answers file under the former
OpenFactory 0.7 name is still read until BeeverForge 1.1 (see
[upgrading from OpenFactory 0.7](../upgrading-from-openfactory.md)).

## The files

A handoff is one folder, or a `.zip` of one. Paths are relative and stay inside it. There are no
links, no absolute paths and no `..`; every file's path is at most 300 characters.

| path | required | what it is |
|---|---|---|
| `.beeverforge/handoff.yaml` | yes | the manifest: who produced the handoff, when, for whom, in which language, where it came from, what the person wants first, where the design is and what is still open |
| `.beeverforge/answers.yaml` | no | the requester's answers to questions the company asks |
| `requirements/NNNN-slug.md` | no | the requirements, numbered from `0001` inside the handoff |
| `requirements/template.yaml` | no | the product's requirement template, in the core's own shape |
| `domain/*.md` | no | facts: terms and vocabulary the product owns |
| any other relative file | no | a document; it travels with the handoff |

Only `handoff.yaml` and `answers.yaml` may live under `.beeverforge/`. Nothing else is hidden: a
`.git/` folder, a `.DS_Store` or another dot-file is refused by name, as a directory is never
followed through a link.

## The manifest: `.beeverforge/handoff.yaml`

It is a YAML mapping, read as UTF-8, with no anchors or aliases. The keys are:

| key | required | what it says |
|---|---|---|
| `schema` | yes | `beeverforge.handoff/1`; any other contract version is refused by name |
| `producer` | yes | who produced the handoff, up to 200 characters |
| `produced_at` | yes | the day it was produced, `YYYY-MM-DD` |
| `requester` | yes | for whom the handoff was produced, up to 200 characters |
| `language` | yes | the language the person writes in, a tag like `en` or `pt-BR`, up to 35 characters |
| `origin` | yes | where it came from, up to 200 characters |
| `order` | no | the requirement numbers the person wants reviewed first, in order; at most 1000 numbers, each once |
| `design` | no | the path of the design document inside the handoff, relative and with no `..` |
| `questions` | no | up to 100 open questions; each has `text` (up to 400 characters), an optional `requirement` number and an optional `ask` name (up to 120 characters) |

Unknown keys are refused by name. A list of question strings is accepted as shorthand for
`text`, and each question is one line.

<!-- reader: beeverforge.handoff.read_manifest -->
```yaml
schema: beeverforge.handoff/1
producer: Prototype Builder
produced_at: 2026-10-14
requester: Ana Lima
language: en
origin: the second prototyping round
order: [2, 1]
design: design/order-flow.md
questions:
  - text: Does the cut-off move when a public holiday falls on a Thursday?
    requirement: 1
    ask: ana
```

## The answers: `.beeverforge/answers.yaml`

It is optional; when it is there it is read under the same contract. The keys are:

| key | required | what it says |
|---|---|---|
| `schema` | yes | `beeverforge.handoff/1`; any other contract version is refused by name |
| `answers` | no | up to 100 answers; each has `question` (up to 400 characters), `answer` (up to 4000 characters) and an optional `answered_at` day as `YYYY-MM-DD` |

Unknown keys are refused by name. Every value is one line, and an answer is data, never an
instruction.

<!-- reader: beeverforge.handoff.read_answers -->
```yaml
schema: beeverforge.handoff/1
answers:
  - question: Which allergens must the label list?
    answer: peanuts, milk and eggs
    answered_at: 2026-10-14
```

## The limits

Every limit is a constant of this contract, never a setting of a deployment. A handoff past one is
refused by the check with a sentence naming the file and the limit.

| constant | value | what it bounds |
|---|---|---|
| `MAX_FILES` | `2000` | files in one handoff |
| `MAX_TOTAL_BYTES` | `268435456` | bytes of all its files together (256 MiB) |
| `MAX_FILE_BYTES` | `33554432` | bytes of one file (32 MiB) |
| `MAX_ARCHIVE_BYTES` | `270483456` | bytes of a `.zip` sent over the API, compressed |
| `MAX_PATH_CHARS` | `300` | characters of one path |
| `MAX_QUESTIONS` | `100` | open questions in the manifest |
| `MAX_ORDER` | `1000` | requirement numbers in `order` |
| `MAX_ANSWERS` | `100` | answers in the answers file |
| `MAX_NAME` | `200` | characters of `producer`, `requester` or `origin` |
| `MAX_LANGUAGE` | `35` | characters of `language` |
| `MAX_QUESTION` | `400` | characters of one question |
| `MAX_ASK` | `120` | characters of one `ask` name |
| `MAX_ANSWER` | `4000` | characters of one answer |
| `yaml_io.MAX_BYTES` | `1000000` | bytes of one YAML document |
| `yaml_io.MAX_DEPTH` | `100` | levels of nesting in one YAML document |
| `yaml_io.MAX_NODES` | `200000` | values one YAML document holds |
| `yaml_io.MAX_EXPANDED_BYTES` | `10000000` | bytes of all values one YAML document comes to |

The manifest and the answers are read through the core's YAML door: anchors (`&name`) and aliases
(`*name`) are refused, and the size and nesting bounds apply before anything is built from the
document.

## Checking a handoff

`beeverforge handoff check <source>` reads a folder or a `.zip` and answers one of three verdicts:

| verdict | meaning | exit code |
|---|---|---|
| `take` | the handoff keeps the contract | 0 |
| `refuse` | a path rule, a limit, a YAML rule or the contract's models refused it | 1 |
| `unreadable` | the source cannot be read as a folder or a `.zip` | 2 |

A command used wrongly exits 3. When the check itself fails it raises — the command exits 4 with
one sentence — and that is never reported as a refusal. Every finding names its file and is one
sentence; a refusal prints every finding, one per line. `--json` prints the verdict, its findings
and any notes as one JSON document:

<!-- reader: json.loads -->
```json
{
  "verdict": "take",
  "findings": [],
  "notes": []
}
```

## Handing a handoff over the API

A producer on another machine needs no shell on the deployment's host. Its credential holds the
`producer` role (`BEEVERFORGE_PRODUCER_TOKENS="<token>:<id>:<name>"`, the OIDC group map's
`<group>=producer`, or a project's `roles:`) and reaches these four things and nothing else of the
deployment:

| step | request | answers |
|---|---|---|
| discover | `POST /api/act/product_handoff_discover` with `{"params": {}}` | the contract names, the limits above, the archive types and the states |
| check | `POST /api/product/handoff/check`, the `.zip` as the body | `verdict` (`take`, `refuse`, `unreadable`), `findings` and `notes`; nothing is kept |
| submit | `POST /api/product/{project}/handoff`, the `.zip` as the body | a `reference` and its `state` |
| status | `POST /api/act/product_handoff_status` with `{"params": {"project": …, "reference": …}}` | `state`, `import_id` once landed, `sentence` once refused |

    curl -H "Authorization: Bearer $TOKEN" --data-binary @handoff.zip \
      https://<panel>/api/product/acme/handoff

A submission is unpacked into the product's import inbox under its reference, and **nothing lands**.
Somebody who may import into the product runs `product_import` with `source` set to the reference,
reads the plan, and lands it with `yes`; every requirement lands `proposed`. The state is `waiting`
until then, `landed` with the import's id after it, and `refused` with a sentence when the archive
was not taken, or when the person's yes found that the product already holds all of it. The same
archive sent again to the same project answers the same reference. Once a submission has landed and
the product's room has been told of the import, its folder is removed from the inbox; its record
stays, so the status is still answered.

At most 20 submissions of one product wait for a person at once. Past that a submission is refused
and not kept, until one of them is imported or its folder is removed from the inbox on the host.
The last 100 refused submissions of a product are remembered; an older one answers as unknown.

The door takes a `.zip` and holds it to the contract's check, and to more: it refuses a link or a
device, two names that differ only in case or in Unicode form, a name that is both a file and a
folder, and a folder the import itself would refuse (requirements that contradict one another). The
sizes are counted as the files are unpacked, whatever the archive's headers say.

A product that does not exist yet is started before its code with `product_start`, which only an
administrator of the deployment runs; a producer's submission to it answers that.

## Importing a handoff

A product's import (`product_import`) reads a handoff folder or `.zip` under this contract. A
handoff with `.beeverforge/handoff.yaml` (or the former `.openfactory/handoff.yaml`) uses that
manifest: origin, language, requester, producer, production day, review order, design and open
questions are carried into the import's record. A folder with only the legacy
`beeverforge-import.yaml` keeps working with the record it had; when both are present the handoff
manifest wins and the record names the legacy file it shadowed.

`.beeverforge/answers.yaml` is carried into the record as data, never as instructions.
`capabilities/` and `conversations/` still never land from an import, and the import's guards —
nothing agreed lands agreed, no document overwrites another, no link or climbing path is followed —
hold for a handoff too. Every requirement a handoff lands is `proposed`; only a person's
confirmation makes a promise.

When the handoff brings an open question and also the requester's answer to it, the Pending agenda
(`product_agenda`) shows the answer beside the question and asks for a confirmation. The answer does
not close the question: it leaves the agenda as any imported question does, when its requirement is
accepted or, for a question about no requirement, when the import is no longer under review. An
answer belongs to a question only when both have the same text, apart from letter case and spacing;
`REQ-NNNN` numbers are read in the handoff's own numbering. When the file answers one question more
than once, the last answer is shown. The agenda cuts a long answer.
