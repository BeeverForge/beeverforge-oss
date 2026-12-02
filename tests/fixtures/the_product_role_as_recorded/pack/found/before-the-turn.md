# Found in the product's memory — before this turn

The engine searched the product's memory for this message before you were asked: its documents, its requirements and the decisions recorded in them, its closed cards, its other conversations and what they were distilled into. 8 hit(s), best first, out of the 42 item(s) this conversation may search.

Searched for: "What holds today about invoice numbering?"

SEMANTIC SEARCH IS OFF OR PARTIAL: no local embedding model is configured: set BEEVERFORGE_EMBED_MODEL to a folder on this machine holding one (minishlab/potion-multilingual-128M at revision 73908c3438cf03b6a01bcb9611d62b23d0726f08 is the recommended one) — until then the product's index answers by exact words, metadata and time only. What is here was found by its exact words, its metadata and its dates — something said in other words may be missing: say you could not find it, never that it does not exist.

How to read a hit: each says where it is, the date it carries and where that date came from, and how it was read. A document is EVIDENCE — what somebody wrote, on a day; a requirement is what was agreed. A SUPERSEDED item is listed only under what replaced it — when you mention it, give the timeline and say what holds today. A decision "read by a model" is a model's summary of a document: cite the document. Never name a person from another conversation.

## 1. REQ-0009 — Invoice numbers follow one continuous sequence — a decision in its register

- where: `requirements/0009-one-invoice-sequence.md`, decision register, row 1
- dated: 2023-03-12 (the register's row)
- read from: the requirements corpus — the product's agreed record
- status: holds today — a decision in the register of REQ-0009
- timeline: 2021-03-15 "Invoice numbering from 2021" (a model's reading of an e-mail) → 2021-03-15 REQ-0004 → 2021-04-01 card #498 → 2023-03-12 REQ-0009. What holds today: REQ-0009.

> the yearly restart is abandoned: numbering continues from the last 2022 number, with no year prefix

### What it replaced — history, never what holds today

- SUPERSEDED · a decision read in "Invoice numbering from 2021" · `client/correspondence/2021-03-15-invoice-numbering.eml`, decision 1 · 2021-03-15 (the document, as the model read it) · a model's reading of an e-mail — not the document's own words
  > invoice numbers restart every first of January with the year as a prefix
- SUPERSEDED · REQ-0004 — Invoice numbers restart every year — a decision in its register · `requirements/0004-invoice-numbers-restart-yearly.md`, decision register, row 1 · 2021-03-15 (the register's row) · the requirements corpus — the product's agreed record
  > invoice numbers restart on the first of January, with the year as a prefix
- SUPERSEDED · card #498 — Restart invoice numbers every January · card #498 (tidewater) · 2021-04-01 (the card's last update) · the board — closed as delivered
  > Restart invoice numbers every January Implements REQ-0004 — numbering restarts on the first of January, with the year as a prefix.

## 2. card #731 — One continuous invoice sequence

- where: card #731 (tidewater)
- dated: 2023-04-03 (the card's last update)
- read from: the board — closed as delivered
- status: a closed card

> One continuous invoice sequence Implements REQ-0009 — numbering continues from the last 2022 number, with no year prefix.

## 3. Billing review — minutes

- where: `client/minutes/2023-03-12-billing-review.md`, § Invoice numbering
- dated: 2023-03-12 (front matter)
- read from: a markdown document, parsed (markdown)
- status: current evidence — nothing it cites was superseded

> ## Invoice numbering The yearly restart of invoice numbers, decided in the e-mail of 15 March 2021 (requirement 4), is reversed. From April 2023 invoice numbers follow one continuous sequence with no year prefix, continuing from the last number of 2022. The new tax authority rules ask for one unbroken sequence per issuer. This is requirement 9 (REQ-0009), which supersedes requirement 4; card #731 builds it.

## 4. card #802 — A credit note names the invoice it corrects

- where: card #802 (tidewater)
- dated: 2024-02-01 (the card's last update)
- read from: the board — open when the index last read it
- status: an open card, as the board showed it when last read — what it asks for and builds on is in its words; where it stands now is on the board (`board.md`)

> A credit note names the invoice it corrects Open work — a credit note carries the number of the invoice it corrects.

## 5. Glossary

- where: `domain/glossary.md`, § Freight invoice
- dated: undated
- read from: a markdown document, parsed (markdown)
- status: current evidence — nothing it cites was superseded

> ### Freight invoice - **Status:** confirmado - **Source:** helena - **Where:** kickoff - **Date:** 2020-02-10 The bill for one consignment. It carries a number from the invoice sequence and a due date.

## 6. Kickoff — Tidewater billing

- where: `notes/2020-02-10-kickoff.md`, § Kickoff — Tidewater billing
- dated: 2020-02-10 (file name)
- read from: a markdown document, parsed (markdown)
- status: current evidence — nothing it cites was superseded

> # Kickoff — Tidewater billing Tidewater replaces the spreadsheet the billing team kept since 2016. One freight invoice per consignment (requirement 1), one account per customer (requirement 2). Numbering is left as the spreadsheet had it for now.

## 7. REQ-0001 — One freight invoice per consignment

- where: `requirements/0001-freight-invoices.md`
- dated: 2020-02-10 (the requirement's date)
- read from: the requirements corpus — the product's agreed record
- status: holds today

> ## Why Every consignment is billed on its own, so a customer can match each invoice to the shipment it paid for. ## What must be true - [ ] a delivered consignment produces exactly one freight invoice - [ ] the invoice names the consignment it bills ## Out of scope - grouping several consignments into one invoice ## Affects - `tidewater/invoices.py` ## Open questions ## Decisions taken during execution

## 8. card #640 — Fuel surcharge line on invoices

- where: card #640 (tidewater)
- dated: 2022-11-20 (the card's last update)
- read from: the board — closed as not planned
- status: DROPPED — decided against, and nothing replaced it: history, not what holds today

> Fuel surcharge line on invoices REQ-0007 was dropped at the November review; nothing to build.
