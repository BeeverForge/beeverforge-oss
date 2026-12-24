# What the product role can do

Made from `beeverforge/roles/tools/` (`python -m beeverforge.roles.tools`): one file per act, and a test fails when this page is out of date or a tool is declared elsewhere (record 0067). The role calls a tool; code does the act, the same every time, and the receipt stands under the reply (record 0066).

## `look` (`roles/tools/look.py`)

Look at what there is.

- `do: overview` (reads): who is talking to you, every requirement and the board
- `do: card` (reads): one card whole, with `tests` the evidence its tests pass
- `do: requirement` (reads): one requirement whole, with its cards
- `do: queue` (reads): what starts next and what each other waits for

## `requirement` (`roles/tools/requirement.py`)

Write down what is agreed, or change it.

- `do: write` (writes): write at once, agreed, what they dictated
- `do: propose` (writes): put what will be true in front of the person: one yes writes and agrees it
- `do: show_again` (reads): put an earlier proposal in front of them again, as it was
- `do: agree` (writes): agree to a requirement written already, for them
- `do: decide` (writes): write into an agreed requirement what they decided afterwards

## `hand_over` (`roles/tools/hand_over.py`)

Hand the technical work to the Tech Lead, who writes the cards.

- `do: hand` (writes): a fault, a small change or a card to correct
- `do: prepare` (writes): have the work of an agreed requirement prepared again
- `do: cards` (writes): write the cards of a requirement or a fault

## `card` (`roles/tools/card.py`)

Change where a card stands.

- `do: change` (writes): what a card waits for, or the requirement it follows
- `do: queue` (writes): put cards in the queue
- `do: unqueue` (writes): take cards out of the queue, back to the backlog
- `do: order` (writes): put cards in an order, starting nothing
- `do: send_on` (writes): say what a card's next run must do, and have it go again
- `do: choose` (writes): give a stopped card the option they chose
- `do: set_aside` (writes): end the work on a stopped card without delivering it
- `do: tests` (writes): run the checks of a card nobody holds results for

## `take_out` (`roles/tools/take_out.py`)

Take something out of force.

- `do: card` (writes): a card nobody wants any more
- `do: requirement` (writes): a requirement that will not be done
- `do: replaced` (writes): a requirement another one replaces
- `do: handed_over` (writes): what was handed over or agreed, when they say to leave it
- `do: proposal` (writes): what you kept for their yes and they refused
- `do: delivery` (writes): ask again whether a delivery works, closed by mistake

## `keep` (`roles/tools/keep.py`)

Keep something.

- `do: about_them` (writes): what they told about themselves, or a fact of the business
- `do: forget` (writes): take back what was kept: a line of their card, or a fact they gave
- `do: document` (writes): what they sent, into the product's documents

## `find` (`roles/tools/find.py`)

Look up what the product holds and what people said.

- `do: documents` (reads): documents, requirements and cards by meaning and exact words
- `do: said` (reads): what people said, by meaning and exact words; with no words, every line of a time or of a speaker
- `do: done` (reads): what was done in a time, counted, from the receipts
- `do: conversation` (reads): a conversation or a passage of it, whole

## `questions` (`roles/tools/questions.py`)

Questions to the person.

- `do: keep` (writes): keep a question only they can decide, and remind them
- `do: answer` (writes): give the platform their answer to a question it asked

## `confirm` (`roles/tools/confirm.py`)

- `confirm` (writes): Their yes to what you kept for them: the id of each thing they agreed to, one or several ("yes to both", "the first and the third")

## `ask_others` (`roles/tools/ask_others.py`)

- `ask_others` (writes): What neither you nor the person can do: tell the people who run the factory what only they can mend (`operators`), or write down what somebody outside must do before work goes on (`outside`), which stays listed until it is done

## Only in a turn that the factory begins (`roles/tools/tell_nothing.py`)

- `tell_nothing` (reads): End this turn with no message to the person: what happened changes nothing for them, or they know it already

## What is done at once, and what is shown first (`roles/door.py`)

- **at once**: `queue`, `tests`, `adjust`, `instruct`, `accept_change`, `drop`, `supersede`, `align`, `release`, `resume`, `choose`, `set_aside`, `outside`, `tl_answer`, `decision`, `reopen`, `handed`, `agree`, `manual_verify`, `hold_release`, `waits`, `reorder`, `close`, `acceptance`, `fact`, `correct`, `file`
- **shown**: `proposal`
