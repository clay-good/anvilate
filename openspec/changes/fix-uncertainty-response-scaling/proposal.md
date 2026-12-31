# Proposal

## Why

Uncertainty statistics can overflow on finite large responses or erase nonzero scatter on tiny responses. Sensitivity shares can become NaN or all zero solely because the response scale changes.

## What Changes

- Preserve representable mean and sample standard deviation across response scales.
- Normalize sensitivity contributions before squaring so their shares remain scale independent.

## Capabilities

### Modified Capabilities

- `uncertainty-quantification`: Require stable statistics and sensitivity shares under finite positive response rescaling.

## Impact

src/anvilate/uncertainty.py and tests/test_uncertainty.py; no API or dependency changes.

Both vacation PRs also carry the identical formatting-only repair in `_patterns_parts.py`, so either passes the format gate without waiting for another PR. Their functional files and spec directories are separate.

Regression cases extend existing tests, preserving the suite count and avoiding competing README count edits.
