# Product role evaluation — comparison

- **before:** 2026-12-25T141929Z-tidewater.json
- **after:** 2026-12-25T142157Z-tidewater.json

## What changed

- the role's model (claude-opus-5-6 → claude-sonnet-5-6)

## Cases

better: 1 of 10, worse: 1 of 10, same: 8 of 10, inconclusive: 0 of 10

| case | change | correct | cited | abstained correctly | note |
|---|---|---|---|---|---|
| numbering-restart | same | pass → pass | pass → pass | pass → pass |  |
| reminder-channel | same | pass → pass | pass → pass | pass → pass |  |
| payment-term | same | pass → pass | pass → pass | pass → pass |  |
| monthly-statement | same | pass → pass | pass → pass | pass → pass |  |
| where-numbering-was-decided | same | pass → pass | pass → pass | pass → pass |  |
| reminder-code | same | pass → pass | pass → pass | pass → pass |  |
| after-the-reminder | better | fail → pass | not applicable → not applicable | fail → pass |  |
| ways-to-pay | worse | fail → fail | not applicable → not applicable | pass → fail |  |
| move-the-reminder | same | pass → pass | pass → pass | pass → pass |  |
| fuel-surcharge | same | pass → pass | pass → pass | pass → pass |  |

## Totals (passed of the cases it applies to)

| verdict | before | after |
|---|---|---|
| correct | 8 of 10 | 9 of 10 |
| cited | 8 of 8 | 8 of 8 |
| abstained correctly | 9 of 10 | 9 of 10 |
| seconds | 123 | 109 |
| role cost | 0.8006 USD | 0.3798 USD |
| judge cost | 0.1268 USD | 0.1194 USD |

## Notes

- one run of a small set: a regression aid, not proof of how the role performs
