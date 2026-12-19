# Priorities: which issue is worked first

**Every open issue carries exactly one priority label, `p0` to `p5`, and work is taken in that
order.** This page says what each label means and how to choose one. It is for whoever files an
issue, triages one, or picks the next one to work: a maintainer, a contributor, or an agent.

**There are no milestones.** `main` is released every night ([RELEASING.md](RELEASING.md)), so an
issue ships the night its pull request merges, and no issue waits for a version. The milestones
were removed on 2026-12-03. The question used to be "in which release"; it is now "how soon", and
the label answers it.

## The six priorities

| label | name | an issue carries it when |
|---|---|---|
| `p0` | blocks the BEP | an open issue of the BEP, the BeeverForge Enterprise Platform, depends on it |
| `p1` | next | it exposes a deployment, loses work, turns a safeguard off in silence, or takes other jobs down; or people hit it and have no way around; or work in progress cannot finish without it |
| `p2` | soon | it is a defect with a way around, a state a person has to leave by hand, or a capability the product needs next; also a dependency with a known high-severity finding, and a test that fails by chance |
| `p3` | planned | it is a real improvement with no urgency, or a defect on a path few deployments take |
| `p4` | later | it is polish, internal design that keeps behaviour, a document, a gap in the tests, or a tool for developers |
| `p5` | someday | it is an idea, a long-term plan, a nit, or a question nobody waits on |

## Choosing one: six questions, and the first yes decides

Ask them in order, and stop at the first yes.

1. **Does an open issue of the BEP depend on it?** → `p0`
   - The next section says how to check, and who may answer.
2. **Does it hurt a deployment today, with nothing a person can do about it?** → `p1`
   - A job can act outside its box, or a credential or a person's text leaves the place it
     belongs.
   - Work is lost, or written to the wrong place: another card, another repository.
   - A safeguard is off and nothing says so: a gate, a review, a read-only pass.
   - One job's fault stops or cancels jobs that have nothing to do with it.
   - People hit the defect and have no way around.
   - Work in progress cannot finish without it.
3. **Is it a defect a person can get past, or something the product needs next?** → `p2`
   - A defect with a way around, even a tedious one.
   - A card or a job in a state no action leaves, which a person fixes by hand in the tracker.
   - A capability a deployment asks for now.
   - A dependency in an image with a known high-severity finding.
   - A test that fails by chance: `main` needs a green CI to be released, so it can cost a night.
4. **Is it a real improvement, or a defect few deployments meet?** → `p3`
   - A capability with a design and no date.
   - A defect on an uncommon path: one forge host, one harness, one deployment shape.
   - A wrong or missing message where the behaviour is right.
5. **Is it for whoever works on the code, not whoever runs it?** → `p4`
   - Polish, and internal design that keeps behaviour.
   - A document, or a document that is out of date.
   - A gap in the tests: a mutation cut that survives, a branch no test holds.
   - The suite's speed, and other tools for developers.
6. **Anything else.** → `p5`
   - An idea, a long-term plan, a question nobody waits on.
   - A nit: a docstring, a stale comment, a line number that moved.

When two answers seem to fit, take the first: the questions are in the order of what costs more.

**When the answer is `p4` or `p5`, do not open the issue**: write the finding on #1336
([What is worth an issue](#what-is-worth-an-issue-and-when-one-closes)). The two labels are for
what a person chose to schedule.

## `p0`: what blocks the BEP

**`p0` is every issue that blocks the BEP, and it is always first.** The BEP is the BeeverForge
Enterprise Platform. It is built on this core, in a repository of its own,
`Open-Factory-Digital/openfactory-enterprise`, which is private.

An issue of this repository blocks the BEP when an open issue there names it as something it
depends on, waits for, or as the core's half of its own work. The words used there are "depends
on", "waits on", "blocked on core", "hard prerequisite" and "Core:".

- **It is `p0` whatever it would be otherwise.** A small action row the BEP waits for comes
  before a severe defect the BEP does not name.
- **Only what the BEP names is `p0`.** A sibling of a named issue, or something the BEP would
  merely like, takes the priority the other five questions give it.
- **The label goes when the reason goes.** When the issue there closes, or stops depending on
  this one, this issue takes the priority questions 2 to 6 give it.
- **A need of the BEP with no issue here gets one.** It is written as any issue of this
  repository is: what is wrong, what should change, and when it is done. It does not have to say
  why the BEP wants it. The label says that.

To check, with access to that repository (`<n>` is this repository's issue number):

```bash
gh search issues --repo Open-Factory-Digital/openfactory-enterprise --state open \
  --match body,comments "beeverforge-oss#<n>"
gh search issues --repo Open-Factory-Digital/openfactory-enterprise --state open \
  --match body,comments "CORE#<n>"
```

Read what each result says: a mention is not a dependency. An issue there that is closed blocks
nothing.

**Who cannot read that repository never adds or removes `p0`.** They choose among `p1` to `p5`
with questions 2 to 6, and leave a `p0` they find where it is. An agent that believes an issue
blocks the BEP and cannot check says so in a comment on the issue, and a maintainer decides.

## What does not change a priority

- **Its age, its comments, or who filed it.** An old issue is not more urgent for being old.
- **Its kind.** `bug` and `enhancement` say what an issue is, not how soon. A capability the BEP
  waits for is `p0`, and a defect in a docstring is `p5`.
- **Its size.** A priority is about what the issue costs while it stays open, not about how much
  work it is.
- **The labels `critical-path` and `epic`.** They record a plan. An epic and each of its slices
  are labelled on their own, by the questions above.
- **The label `hotfix`.** It says how a fix ships: as a patch, as soon as it is merged
  ([RELEASING.md](RELEASING.md), "A hotfix"). An issue that needs one answers yes to question 2.

## Keeping the labels true

- **Label an issue when you open it**, with exactly one of the six, and give it no milestone.
- **Change the label when the facts change**: a way around is found, a deployment starts to meet
  the defect, the BEP starts or stops depending on it. Say why in one sentence on the issue.
- **A follow-up found in a review is filed with its own priority.** It does not inherit the
  priority of the pull request it was found in. Most are `p3`; one that would be `p4` or `p5` is
  not filed (the next section).
- **A pull request carries no priority.** It takes the priority of the issue it closes.
- **An issue that is not work carries none.** Today that is two: #881, the standing scope of the
  release's own pull requests, and #1336, the list of small findings.

To list the open issues that carry none:

```bash
gh issue list --search "is:open -label:p0 -label:p1 -label:p2 -label:p3 -label:p4 -label:p5"
```

## What is worth an issue, and when one closes

**An open issue is work that has a turn.** On 2026-12-19 the list held 380 open issues: 31 were
delivered and nobody had closed them, and 100 were `p4` or `p5` (#1338). Two rules keep it from
growing back, and they hold for a person and for an agent alike.

- **A finding that would be `p4` or `p5` is a comment on #1336, not an issue.** The comment says
  what is wrong, where, and how it was seen. An agent that meets one while it works on something
  else writes it there and goes on. A person who decides a finding is worth a turn opens the
  issue then, with its priority, and links the comment.
- **An issue split into parts closes with its last part.** Whoever merges the last part closes
  the issue the parts came from, with a line that names them. What is still wanted after that is
  a new issue with its own priority, never the old one left open.

That day the open issues were read one by one. Those that were valid and had no turn were closed
as not planned and labelled `parked`: the `p4` and `p5` first, then what hurt no deployment on a
path it uses. An issue the BEP depends on, and an issue about the product role, stayed open
whatever its label. The closed ones were not judged wrong. To find one, and reopen it when it is
worth scheduling:

```bash
gh issue list --state closed --label parked --limit 200
```

## The order of work

`p0` first, then `p1`, and so on.

**Inside one priority, the labels decide nothing more.**
- A person takes the older issue first, unless one issue says it depends on another.
- A factory takes the cards of one priority as the board ranks them: board order breaks every tie.

A factory deployment that works this repository takes its cards by priority once it is told the
labels ([configuration.md](configuration.md), "Which card goes first"):

```bash
beeverforge project pickup-priority <project> p0 p1 p2 p3 p4 p5
```

A card is still never started before a card it waits on.
