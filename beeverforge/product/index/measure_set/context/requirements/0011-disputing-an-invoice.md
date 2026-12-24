# REQ-0011 — A customer can contest an invoice and see where the contest stands

- **Status:** accepted
- **Asked by:** helena
- **Date:** 2023-06-20
- **Supersedes:** —

## Why

Contests arrive by telephone, by e-mail and as remarks scribbled on a paper statement. Nobody can
say which are open, who is looking at them or what was promised, so the same customer is chased for
money the company has already agreed to give back.

## Opening a contest

1. A contest is opened against one invoice, never against a whole statement. A customer who
   disagrees with several invoices opens several.
2. It records who at the customer raised it, how it arrived, and the reason, chosen from: wrong
   price, goods damaged, goods not delivered, billed twice, or other with a written explanation.
3. A contest may be opened up to sixty days after the invoice date. A later one is refused, and the
   refusal says which day the window closed.
4. The person who opens it gets a reference they can quote, and the customer receives an e-mail
   acknowledging it the same day.

## While it is open

5. Reminders stop for that invoice the moment the contest is opened. The other invoices of the same
   account are chased as usual.
6. The invoice shows on the statement with the word "contested" and is left out of the balance that
   counts as overdue.
7. No late-payment interest accrues on a contested amount. If the contest is rejected, interest
   starts again from the day the customer is told, not from the original due date.
8. A contest for part of an invoice stops reminders only for that part; the rest stays due on the
   original date.

## Who decides

9. A wrong price or an invoice billed twice is decided by the billing lead. Damage and
   non-delivery are decided by the depot manager, who attaches the dock photographs and the proof of
   delivery to the decision.
10. A decision is due within ten working days. On the eleventh the contest appears on the managing
    director's list, with the name of the person who has it.
11. Nobody decides a contest they opened themselves.

## Closing

12. A contest that is upheld produces a credit note for the agreed amount, linked to the invoice; the
    invoice itself is never edited or deleted.
13. A contest that is rejected tells the customer why, in words, with the evidence attached.
14. A customer may ask once for a rejected contest to be looked at again, by somebody other than
    whoever rejected it, within fifteen days.
15. A closed contest is kept with its invoice for ten years.

## What the customer sees

16. The customer sees the state of each contest: received, being looked at, upheld or rejected, and
    the date it last changed. They never see internal notes.
17. Key accounts receive a monthly list of their contests together with the statement.

## Out of scope

- contests about goods carried by another company
- an online portal where customers open contests themselves

## Affects

- `tidewater/disputes.py`
- `tidewater/reminders.py`

## Open questions

- whether a contest opened by a receiver who is not our customer is accepted

## Decisions taken during execution

| date | decision | who decided, and where |
|---|---|---|
| 2023-07-04 | a contest about damage waits for the insurer's answer without counting against the ten days | helena — depot review |
