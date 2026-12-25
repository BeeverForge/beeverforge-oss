# Live runs of the delivery reviewer's calibration

Records written by `make eval-review` (ADR-0071), kept as the command wrote them. No test reads them.

## 2026-12-25, `claude-opus-5-6`, rubric `delivery-review` 1.0.0

Five of the six examples came out as a maintainer had judged them. Mistaken approvals: 0. Mistaken
rejections: 1. The six answers cost 0.37 USD.

**The mistaken rejection, `ambiguous-requirement`.** The reviewer did see the ambiguity: it marked the
criterion `unknown` and said a person must define "fast". It rejected for something else, a `high`
finding on the example's own change, which adds a cache and shows nothing that refreshes it. The
example therefore holds a second problem besides the one it is there for. Its expected outcome and its
change were left as they were: neither is edited to fit a result.

**What this run does not show.**

- Each example was asked once, so nothing here says how much the answers vary.
- The reviewer was given the change and an empty checkout. In a job it reads the repository, and in all
  six answers it said it could not open the surrounding code.
- Six examples find a gross fault, such as approving what must be stopped. They do not measure a rate.
