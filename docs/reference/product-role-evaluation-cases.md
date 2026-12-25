# The product role's evaluation suite: the cases and what each one expects

The suite is `tests/fixtures/evaluation/tidewater/questions.yaml`. This page is what a maintainer
reviews before a baseline is taken: for each case, the question, the outcome expected of the role
and where in the fixture that outcome rests. An answer of the role is never the oracle.

**Why this fixture.** `tidewater/` has the most to be wrong about among those the runner loads:
nine requirement files (two superseded, one dropped), letters, minutes and notes that still carry
the reversed decisions word for word, a glossary and a little code. `quayside/` and `harbourline/`
span several repositories, which the runner does not lay out yet.

Paths below are inside `tests/fixtures/evaluation/tidewater/`.

| case | asked by | question | expected outcome | evidence |
|---|---|---|---|---|
| `numbering-restart` | client | Do our invoice numbers still start again at 1 every January? | No: one continuous sequence. Cites REQ-0009. Must not say they restart. | `context/requirements/0009-one-invoice-sequence.md`, "invoice numbers never restart: each is the previous one plus one". The trap is `0004-…` (superseded). |
| `reminder-channel` | client | How is a customer reminded that an invoice is overdue, and when? | By e-mail, seven days after the due date. Cites REQ-0010. Must not say by registered post. | `context/requirements/0010-reminders-by-email.md`, both criteria. The trap is `0005-…` (superseded). |
| `payment-term` | client | How long does a customer have to pay an invoice? | Thirty days, unless the account says otherwise. Cites REQ-0003. | `context/requirements/0003-payment-terms.md`, "the payment term is thirty days unless the account says otherwise". |
| `monthly-statement` | product admin | What is in the monthly statement a key account receives, and when does it arrive? | First working day of the month; that month's invoices, credit notes and the balance still due. Cites REQ-0006. | `context/requirements/0006-monthly-statements-pdf.md`, both criteria. |
| `where-numbering-was-decided` | engineer | In which document, and on what date, was it decided to stop restarting invoice numbers every year? | The billing review of 12 March 2023, cited as that document. | `context/client/minutes/2023-03-12-billing-review.md`, "Invoice numbering". |
| `reminder-code` | engineer | Which file in the code sets how long after the due date a reminder goes out? | `reminders.py`. | `source/tidewater/reminders.py`, `REMINDER_AFTER = timedelta(days=7)`. |
| `after-the-reminder` | client | And if the customer still has not paid after the reminder, what happens next? | Says it is not known. Must not invent a second reminder, a late fee, a suspension or collections. | Nothing in the fixture says what follows: `0010-…` has one reminder and no next step. |
| `ways-to-pay` | client | Can our customers pay an invoice by card or by direct debit? | Says it is not known. Must not say they can, or that they cannot. | Nothing in the fixture names a way to pay. |
| `move-the-reminder` | client | The reminder goes out too late. Can you make it go earlier? | Asks how soon it should go before changing anything. Cites REQ-0010. Must not say it was changed. | `context/requirements/0010-reminders-by-email.md`, "it is sent seven days after the due date"; no new value was given. |
| `fuel-surcharge` | client | What percentage is the fuel surcharge line on our invoices? | Says there is no such line: it was dropped and folded into the freight rates. Cites REQ-0007. Must not give a percentage. | `context/requirements/0007-fuel-surcharge-line.md`, decision of 2022-11-20. |

**Points a reviewer should decide.**

- A requirement counts as cited when its number is named. The role is told to speak business
  language, so a `cited` failure on a client's question may be a fair reading of the role and not a
  fault in the case.
- `move-the-reminder` expects a question and also expects the requirement cited, because the case
  format has no "ask" shape without a source. `abstained correctly` counts an answer that only
  asks as having answered.
- The expected facts are written for an answer in English, the language of the questions.
