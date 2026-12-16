# REQ-0011 — Map the rules to the inputs

Status: accepted

## Why

The pricing team needs to know which input each eligibility rule reads, so that a change to an
input is reviewed together with the rules it affects.

## What must be true

- Every rule of the rule catalogue (`documents/rule-catalogue.md`) is mapped to the inputs it reads.
- A rule whose input is named nowhere is listed as an open point, never guessed.

## Source

Table B8 of the decision package (`documents/decision-package.md`).
