# ADR-0002: Prices are cached for a minute

## Status

Accepted

## Decision

A price read from the catalogue is cached for sixty seconds and never longer: a price shown to a
buyer is at most one minute old.
