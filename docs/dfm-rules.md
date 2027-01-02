# DFM rules

**The built solid read the way a shop quoting it would.** Each rule measures the part and
compares the measurement with a threshold in a process profile. No solver is involved.

```python
from anvilate.dfm import DfmProcess, default_profile, screen_dfm

profile = default_profile(DfmProcess.CNC_MILLING).override(
    "internal_radius_min", 4.0, source="shop standard MS-12: smallest pocket tool Ø8"
)
for entry in screen_dfm(built, profile, tool_direction=(0, 0, 1)):
    print(entry)
```

## The rules

| Process | Rule | Measured on the solid | Practice default |
| --- | --- | --- | --- |
| CNC milling | `internal_radius_min` | Every concave fillet about the tool axis, and every sharp concave edge along it (radius 0) | 1 mm |
| CNC milling | `hole_depth_ratio_max` | Each drilled feature's depth over its diameter | 10 |
| CNC turning | `slenderness_max` | The worst of overall length over largest diameter and each exterior cylindrical section's length over its own diameter; the spindle lies along x, y or z | 4 |
| Sheet metal | `bend_radius_ratio_min` | Inside bend radius over thickness | 1 |
| Sheet metal | `hole_to_bend_min` | A hole's edge to the nearest bend line less the inside radius, in thicknesses: the edge needs that many thicknesses plus the radius | 2.5 |
| Sheet metal | `hole_to_edge_min` | A hole's edge to the blank's edge, in thicknesses | 2 |
| Sheet metal | `flange_length_min` | Each flange's length over thickness | 4 |
| Injection molding | `draft_min` | Each face's angle to the pull: planar faces, and cylinders about the pull | 1° |
| Injection molding | `wall_ratio_max` | The thickest wall over the thinnest: the declared walls, or, where fewer than two are declared, the walls measured on the solid | 2 |
| Injection molding | `rib_ratio_max` | The declared rib over the declared wall it stands on, so it does not sink | 0.6 |
| Die casting | `draft_min` | As for molding | 1° |
| Die casting | `wall_ratio_max` | As for molding | 2 |
| Additive (material extrusion) | `wall_min` | The thinnest wall measured on the solid | 0.8 mm |
| Powder bed fusion | `wall_min` | As for material extrusion; the powder holds an overhang up, so there is no overhang rule | 0.7 mm |
| Additive (material extrusion) | `overhang_min` | Each down-facing planar face's angle above horizontal, off the build plate | 45° |

The corner rule judges only corners along the tool axis. Where a wall meets the floor that
a flat end mill cuts, the corner is sharp by design and needs no cutter radius. A sharp
inside edge is found by probing beside it: for an edge between faces with outward normals
n₁ and n₂, the point m + ε(n₁ − n₂) lies inside the material only when the edge is concave.

## Where the thresholds come from

Every bundled threshold is a **practice default**: a common shop figure, not a clause of a
standard. Every finding says so. A shop loads its own figures with
`profile.override(rule, value, source=...)`, and each finding then names that source.
Thresholds from licensed handbooks are never bundled. You enter them yourself, with their
citation.

A profile saved as JSON and read back with `ProcessProfile.model_validate_json` is held to
the same rules as `override`. Each threshold must be finite and zero or more. An angle must
fall between 0° and 90°. The unit must be the rule's own unit, because the screen never
converts it. A shop figure cannot be marked as a practice default. Each rule may appear
once. Before this check, a NaN limit passed every corner, and 0.04 labelled `inch` was read
as 0.04 mm.

## What a finding carries

Each rule gives one scorecard entry for the part. It names the faces, edges or features
beyond the limit, and compares the worst measurement with the limit. A bend radius that is
too tight also says the `inside_radius` that meets the limit. The screen reads a built
solid, so it does not yet emit a typed repair hint into the part's spec. These findings are manufacturability
findings. They sit beside the physics verdicts and change none of them.

A card holding both kinds is read apart with `card.manufacturability()` and
`card.physics()`. A manufacturability finding is an entry that addresses a failure mode the
[catalogue](failure-mode-coverage.md) says is normally found in production: a feature the
shop cannot make as drawn, a fastener no tool reaches, an adjustment sealed away, a
tolerance nobody can measure. Every other entry is physics, and keeps its verdict.

A rule that cannot read its property off the part is not evaluated, naming what is missing,
rather than passed: a wall ratio on a part that declares fewer than two walls and has no
planar face to measure one under, or a rib with no wall for it to stand on. A part with nothing of the kind to judge, such as no holes, passes
and says there was nothing to judge.

The wall ratio reads the walls the part declares, and where it declares fewer than two, the
walls measured on the solid. Under each planar face, a ray inward gives the depth of
material, and twice the distance from the ray's midpoint to the nearest face bounds it from
the side, so a rim measures its width and not its height. A 40 × 40 × 10 tray with 2 mm
walls on one axis, 5 mm on the other and a 4 mm floor measures 5 over 2, a ratio of 2.5.
Curved faces are not sampled.

Turning checks full exterior cylindrical sections aligned with the spindle direction.
Touching faces of the same radius on the same axis form one section, including STEP
exports that split a cylinder into several faces. Separate sections of the same diameter
are not joined across a step. Internal bores and partial cylindrical rounds are excluded.
The overall ratio is still checked: a Ø40 × 20 mm flange with a Ø10 × 60 mm journal
measures 6 rather than the overall 2; increasing the journal to Ø20 measures 3.
These are geometric screens for a part held at one end. Actual unsupported length depends
on workholding and support conditions; cumulative overhang across steps is not evaluated.

Not built yet: weldments, undercuts, boss proportions, curved down-facing faces, and cost
estimates.

## Contributing a rule

A rule from another project or a shop's handbook arrives as four things, not as code
([design decision D6](design-decisions.md#d6-manufacturability-is-screened-in-the-library-on-the-built-solid-a-module-never-sees-geometry)):

| Part | What it is |
| --- | --- |
| The rule | What is measured, the limit, its sense (at least or at most), the process it applies to, and its source. A licensed handbook's figure stays out of the bundle; cite it and let a shop enter it as an override. |
| A violating part | A STEP file, or a spec this library builds, that breaks the rule. |
| A passing part | One that meets it, with something to judge: a pass on a part with no holes says nothing about a hole rule. |
| The expected findings | The status each part gets, and the worst measurement. |

A maintainer writes the measurement into `anvilate.dfm`, and the two parts become a row in
the sample table in `tests/test_dfm.py`. That table holds every bundled rule to this shape: a
rule with no violating and passing part fails the suite, and so does a passing part on which
the rule found nothing to judge.
