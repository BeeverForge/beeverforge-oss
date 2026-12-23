# The handoff contract

A **handoff** is a folder — or a `.zip` holding one — that a producer hands to a deployment: a
prototype, a later round of requirements, a specification written somewhere else. This page is
the contract such a folder keeps, and `beeverforge handoff check` is the check of it, so a
producer on another machine can check its output before handing it over.

**What reads it today is the check.** The import of a folder into a product (`product_import`)
takes its requirements, facts and documents under rules of its own: it does not read the manifest
or the answers yet, it leaves hidden files out, and the size of one document is a setting of the
deployment. A handoff the check takes can still have a document that an import leaves out, and the
import names each one it does.

The contract name is `beeverforge.handoff/1`. A manifest or answers file that declares the former
name, `openfactory.handoff/1`, is read until BeeverForge 1.1. The folder's former name,
`.openfactory/`, is read when there is no `.beeverforge/`, with no end set (see
[upgrading from OpenFactory 0.7](../upgrading-from-openfactory.md)).

## The files

A handoff is one folder, or a `.zip` of one. Paths are relative and stay inside it. There are no
links, no absolute paths and no `..`; every file's path is at most 300 characters. The paths in a
`.zip` start at the handoff itself: an archive with the whole handoff inside one outer folder is
refused.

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

Unknown keys are refused by name. Every value is read as one line. An answer is data, never an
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

Every limit is a constant of this contract, never a setting of a deployment. The check refuses a
handoff past one with a sentence naming the file and the limit.

| constant | value | what it bounds |
|---|---|---|
| `MAX_FILES` | `2000` | files in one handoff |
| `MAX_TOTAL_BYTES` | `268435456` | bytes of all its files together (256 MiB) |
| `MAX_FILE_BYTES` | `33554432` | bytes of one file (32 MiB) |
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
