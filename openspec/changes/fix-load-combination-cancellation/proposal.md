# Proposal

## Why

Adding a small load between large opposing loads can round the residual demand to zero. The scorecard then reports no load to check instead of evaluating the declared nonzero demand.

## What Changes

- Accurately sum factored loads under cancellation regardless of factor mapping order.
- Verify that the residual reaches both the scorecard and combination evidence.

## Capabilities

### Modified Capabilities

- `spec-ir`: Preserve representable residual demand in typed load combinations.

## Impact

src/anvilate/loads.py and tests/test_loads.py; no API or dependency changes.

Both vacation PRs also carry the identical formatting-only repair in `_patterns_parts.py`, so either passes the format gate without waiting for another PR. Their functional files and spec directories are separate.

Regression cases extend existing tests, preserving the suite count and avoiding competing README count edits.
