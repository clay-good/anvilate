## ADDED Requirements

### Requirement: Residual load demand survives cancellation

A factored load combination SHALL retain a representable nonzero residual when large opposing finite terms cancel, within floating-point precision and independent of factor mapping order. The scorecard and combination evidence SHALL use that residual rather than reporting no load to check.

#### Scenario: Small residual between opposing loads

- **WHEN** a custom combination sums factored loads of 1e16, 1, and -1e16 in any order
- **THEN** its demand is 1, its capacity check is evaluated against 1, and its evidence records a nonzero demand
