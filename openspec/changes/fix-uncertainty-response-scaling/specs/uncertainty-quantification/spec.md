## ADDED Requirements

### Requirement: Response scale stability

For finite sampled responses whose summary statistics are representable, uncertainty analysis SHALL preserve the mean and sample standard deviation without overflowing or erasing scatter through intermediate squaring. Positive rescaling of a linear response and its requirement SHALL preserve shortfall probability and first-order sensitivity shares within floating-point precision.

#### Scenario: Large and small response scales

- **WHEN** the same seeded linear response and requirement are multiplied by 1e200 or 1e-200
- **THEN** the mean, standard deviation, and percentile bounds scale accordingly, while shortfall probability and nonzero sensitivity shares remain unchanged within floating-point precision

#### Scenario: Large constant response

- **WHEN** every response sample equals the finite value 1e308
- **THEN** the mean remains 1e308, standard deviation is zero, and zero-scatter inputs retain zero sensitivity shares
