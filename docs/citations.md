# What a citation on a result means, and how to check it

Every scorecard entry can carry a `reference`, and every worked derivation carries a
`citation`. This page says exactly what that claim is — and, just as importantly, what
it is not.

## What it means

A citation names **the source of the relation that was evaluated**. It is a pointer for a
reviewer: go to that clause, that table, or that page, and you will find the formula this
number came out of.

```python
entry.reference          # 'NDS'
entry.derivation.citation # 'AISC 360-22 §F2.1'
```

It means all three of these:

1. **The formula is transcribed from the named source.** Not adapted, not a
   simplification with the same name.
2. **The stated limits of that source apply**, and where they are sharp the code enforces
   them. `stokes_settling_velocity` refuses past the Reynolds number its own docstring
   names; `nds_euler_buckling_stress` refuses past the §3.7.1.4 slenderness cap rather
   than quoting the small, plausible stress the formula still yields.
3. **The numbers you supplied were used as given.** Nothing was defaulted in behind your
   back — see below.

## What it does not mean

- **It is not a code stamp.** Anvilate is a screening library. A green scorecard means
  the screened limit states screen clean, not that the design satisfies the code or that
  anyone has taken responsibility for it. The engineer of record owns the design.
- **It does not certify the input values.** A citation on the *method* says nothing about
  the allowable stress, material property, or load you passed in. Those carry their own
  provenance, separately.
- **It does not mean every limit state was checked.** Each entry cites the check it *is*.
  Read the whole card, and read the pack's scope section for what it deliberately leaves
  out — a pack screens the limit states it names and no others.
- **It is not a promise of coverage.** Every one of the 2,103 public analysis symbols now
  names a source — the debt in [`docs/api/uncited-symbols.txt`](api/uncited-symbols.txt) is
  paid, and the file stays as a ratchet so a new check cannot ship without one. Naming a
  source is not the same as having been checked against it: what a citation does and does
  not claim is the whole of this page.
- **And two of them still name it only by accident.** The gate matches a curated list of
  sources as substrings, and an eponym is both a person and a quantity: a docstring that says
  "Poisson's ratio ν" or "the Reynolds number" satisfies it while naming no source at all.
  `Young` was struck from the list once for exactly this ("Young's modulus"); sweeping for the
  *shape* rather than the token found 50 more. Forty-eight are paid off, and the last two are
  enumerated in
  [`docs/api/eponym-credited-symbols.txt`](api/eponym-credited-symbols.txt) — a downward-only
  ratchet, so a new one cannot ship and each paid off is one fewer. An eponymous *law*,
  *equation* or *solution* — `Paris law`, `Lamé stresses` — is a real citation and is not on
  it.

## How to verify one

**1. Read the substituted line.** The [calculation report](calculation-reports.md)
prints the formula, then the same formula with every symbol replaced by its value, then
the result. Do the arithmetic:

```
σ_b = M · c / I
σ_b = 1500000.00 N·mm · 50.00 mm / 2100000.00 mm⁴
σ_b = 35.7 MPa
```

That line multiplies out to the number under it, and every derivation the packs build is
asserted to, in both unit systems, by
`test_every_derivation_the_library_builds_evaluates_to_its_own_result`. If it does not for
some check you are reading, that is a bug worth reporting — it has been one twice, and
the units layer was the cause both times.

**2. Check the glossary.** Every symbol in a derivation is defined in plain language with
its value and unit. A symbol appearing bare in the substituted line means an input was
not declared, and the report labels that section unworked rather than presenting it as
complete.

**3. Go to the source.** The citation is specific enough to find. Anvilate does not
redistribute copyrighted tables, so you will need your own copy of the standard — which
is the point: the number you check against should be yours, not ours.

**4. Confirm the inputs are the ones you meant.** The `assumptions` list on a report and
the entry's `detail` line both echo what actually went in. Where an input carries a
condition, it is carried with it — an `AllowableStress` records the temperature its value
was read at, and the check refuses rather than silently applying a 200 °C allowable to a
400 °C line.

## Where an input's own provenance lives

Bundled standard data — pin dimensions, pipe schedules, bearing boundary dimensions,
material properties — carries a per-property citation you can read back:

```python
pipe = default_pipe_schedule_table().get("4", "40")
pipe.citations()["wall_thickness"].source     # 'ASME B36.10M ...'
pipe.citations()["wall_thickness"].retrieved  # when it was captured
```

Values *you* supply carry your provenance instead, which is the doctrine: Anvilate never
bundles someone else's allowables, so where a number came from is a thing you assert and
the report records.

## A strength value also says how much of the population it covers

A citation on a strength carries a `basis`, and it is the difference between a number you
may use as a design allowable and one you may not:

| `basis` | Means |
| --- | --- |
| `typical` | a handbook mean — roughly half the material is weaker than it |
| `specification_minimum` | the floor the producer guarantees |
| `b_basis` | 90% of the population exceeds it, at 95% confidence |
| `a_basis` | 99% of the population exceeds it, at 95% confidence |
| `None` | **unclassified** — satisfies no requirement at all |

This distinction was always in the database. It was in *prose*, inside a source string
that either said "specified minimum" or did not, so nothing could read it and a reviewer
had to know which handbook table was a mean and which was a minimum. Now it is a field,
the provenance roll-up prints it (`ASM — AISI 4140 (typical)` against `ASTM A36 specified
minimum (specification minimum)`), and a check that needs a design allowable can demand
one:

```python
from anvilate.standards import AllowableBasis, require_basis

require_basis(record.yield_strength, AllowableBasis.SPECIFICATION_MINIMUM,
              material_id="AISI-4140", name="yield strength")
# InsufficientBasis: AISI-4140 yield strength is typical (Shigley ... Table A-21), and
#   this check requires at least specification minimum ...
```

`InsufficientBasis.remedies` carries the same decision as data: supply the named material
property on the required basis from a cited record, or explicitly decide that the check may
use a weaker basis. It never selects that weaker basis for the caller. The exception remains
a `ValueError` for existing analysis code.

Every bundled strength is classified from **its own cited source**, not in bulk, and a
gate in the suite fails if a new record ships without one. Two records citing the same
book get different answers: Shigley's Table A-20 is titled "Deterministic ASTM *Minimum*
Tensile and Yield Strengths" and Table A-21 is "*Mean* Mechanical Properties of Some
Heat-Treated Steels". Of the 25 bundled materials, 8 carry specification minima, 8 carry
A- or B-basis allowables from the MIL-HDBK-5J pack below, and 9 carry typical values.

**Unclassified is not typical.** A record nobody has looked at fails a basis requirement
rather than passing as though somebody had — otherwise the requirement means nothing the
first time a record is added carelessly.

### The MIL-HDBK-5J allowables pack

Eight records are A- and B-basis design allowables from MIL-HDBK-5J, the last edition of the
handbook, which is a US Government work approved for public release. It is a curated slice:
2024-T3 sheet and 2024-T351 plate, 7075-T6 sheet and 7075-T651 plate, each at A-basis and
B-basis, each for one stated thickness range, longitudinal grain direction, room
temperature.

| Record | Thickness | Fty / Ftu (ksi) | Table |
| --- | --- | --- | --- |
| `MIL5J-2024-T3-SHEET-A` / `-B` | 0.010-0.128 in. | 47 / 64, 48 / 65 | 3.2.3.0(b1) |
| `MIL5J-2024-T351-PLATE-A` / `-B` | 0.500-1.000 in. | 48 / 63, 50 / 65 | 3.2.3.0(b1) |
| `MIL5J-7075-T6-SHEET-A` / `-B` | 0.040-0.125 in. | 70 / 78, 72 / 80 | 3.7.6.0(b1) |
| `MIL5J-7075-T651-PLATE-A` / `-B` | 0.500-1.000 in. | 70 / 77, 72 / 79 | 3.7.6.0(b1) |

A screen that uses one of these records says so on every entry it produces, whether the
entry passes or fails: which basis, which table, which condition, and that the handbook has
been superseded.

```text
[PASS] padeye net tension: safety factor ... [MIL5J-2024-T351-PLATE-B yield strength is
  B-basis, MIL-HDBK-5J Table 3.2.3.0(b1) (T351 plate, 0.500-1.000 in., Fty L direction, room
  temperature); MIL-HDBK-5J is superseded by MMPDS (Battelle); values a regulator will
  review should come from the current MMPDS edition]
```

The provenance trail in an evidence bundle carries the same note beside each source. MMPDS,
the handbook that replaced MIL-HDBK-5, is not free, so its values are not here. A value from
the old edition is a sound screening number, but it is not the value a regulator expects,
and the note is there so nobody has to remember that. The values are pinned against the handbook
columns in `tests/test_mil_hdbk_5j.py`, not against the data file, so a transcription typo
fails the suite.

## A fatigue curve says the same thing, and one more

A fatigue curve carries its own version of the basis question, and it bites harder.
`CurveSurvival` says whether a curve is a **mean fit through the data** or a **design
curve** at a stated survival level — `95% survival`, or the mean-minus-two-standard-
deviations convention EN 1993-1-9 and IIW curves are drawn at. Reading the mean as the
design curve hands back exactly the margin that offset was there to provide — how much life
that is depends on the dataset's own scatter, which is why the curve says which it is
instead of quoting a factor. A mean curve asked for a design answer returns nothing:

```python
from anvilate.standards import CurveSurvival

record.allowable_stress_range(cycles=2_000_000, required_survival=CurveSurvival.P97_7)
# None — the curve is a mean fit
```

A record carries four things and cannot be built without any of them: the curve, the
survival level, **what it was measured on**, and where it came from. The third is the one
tables usually drop. A polished rotating-beam specimen and a welded joint are both "steel
fatigue data" and neither substitutes for the other, so geometry, loading mode,
environment, temperature and the stress ratio R are all required fields. R in particular:
the difference between an R = 0 and an R = −1 curve is the entire subject of mean-stress
correction, and a curve that does not say which it is cannot be corrected. A welded-joint
curve that is genuinely R-independent — residual stresses dominate — says so with a flag
rather than by inventing an R, and declaring both is refused, because guessing which one
was meant would put a mean-stress correction on a curve that already includes one.

And the curve declines outside the cycle range its method covers, rather than extrapolating.
The EN 1993-1-9 nominal-stress curve expressed in this schema returns nothing below 10,000
cycles, where the standard sends you to a strain-based assessment instead — while the bare
formula will happily evaluate there. **A power law run past the end of its method returns a
number that looks exactly like data.**

The dataset half is a license record too: `DatasetProvenance` requires a DOI or a URL,
because a fatigue curve nobody can retrieve is a number somebody typed.

The first pack is `default_weld_fatigue_records()`: four welded-joint campaigns, an SM50B
steel cruciform and friction-stir butt joints in 6082-T6, 2024-T4 and additively
manufactured Scalmalloy, copied point for point from a CC BY 4.0 compilation
(doi:10.6084/m9.figshare.29254265.v2). Run-outs are kept beside the failures and left out
of the fit. The compilation publishes
points, not curves, so each record's curve is a **mean** fit (ASTM E739, log N on log Δσ)
over the cycle range the specimens cover and no further. It answers a mean question and
declines a design one. Each record credits the dataset and the paper the campaign was first
reported in, which is what its licence asks.

`record.check(stress_range=..., cycles=..., required_survival=..., required_safety_factor=...)`
turns a record into a scorecard entry. The safety factor is on stress range, the entry's
`reference` cites the dataset release and the paper, and its detail says the curve is
test-data-backed and through how many specimens, so it reads differently from a value a method
estimated. A design-survival requirement on a mean curve, or a life outside the tested range,
is `not_evaluated` with the reason, never an extrapolation.

## Every bundled table says what it may be redistributed under

A table bundled in the package travels with it, so whatever the data is licensed under, a
redistributor inherits. Each of the thirty-seven bundled datasets — the dimension tables, the six industry profiles, the
materials seed, the MIL-HDBK-5J allowables pack, the welded-joint fatigue pack, the ISO 286
and ISO 2768 tolerance tables, the process-capability estimates — declares a name, a
version, the source it was read from, an SPDX licence identifier, and the date it was
retrieved. Thirty-six are CC0-1.0: the *values* are facts, and no source standard is
redistributed. MIL-HDBK-5J is itself a US Government work approved for public release.
One is CC-BY-4.0: the welded-joint fatigue pack, whose test points come from a CC BY
compilation. Its one condition is credit, and every record it yields carries the dataset's
DOI and the paper each campaign was first reported in.

A gate in the suite reads every one of them and fails the build on a licence that is not
redistributable inside an MIT package, a retrieval date that is not a date, or a missing
version — with a companion test that mutates a dataset each of those ways and requires the
gate to catch it. A dataset with no source at the dataset level (the materials table, whose
properties each cite a different publication) has to carry one on every record instead.

**The sweep is over what the wheel ships, not over where datasets live.** It used to walk
`standards/data` and `tolerance/data` — the two directories every dataset happens to sit in
today — so a `.csv` beside a module, a `.json` payload, or the allowables pack that
`expand-open-design-data` will add under `analysis/data` would have shipped with no licence
record and nothing would have noticed. Now every file inside the package that is not Python
must be a dataset with a redistributable licence or an exemption with a written reason, and
there is exactly one exemption: the agent skill, which is this project's own prose about its
own library. An adversary test writes an unlicensed data file into the installed package and
requires the sweep to see it.

Here they are, so that "what is in this package and under what terms" is a question you
answer by reading rather than by grepping. Every cell is read back out of the dataset
blocks themselves by `test_the_dataset_table_is_the_datasets_own_metadata`, so a table that
drifts from the files — a version bumped, a dataset added, a licence changed — fails the
build rather than going stale in a document.

| File | What it is | Version | Licence | Retrieved |
| --- | --- | --- | --- | --- |
| `standards/data/bearings.yaml` | ISO 15 deep-groove ball bearing boundary dimensions | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `standards/data/cap_screws.yaml` | ISO 4762 (DIN 912) socket-head cap screw head dimensions | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `standards/data/dowel_pins.yaml` | ISO 2338 parallel-pin dimensions | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `standards/data/edition_differences.yaml` | AISC, Comparison of ANSI/AISC 360-22 to ANSI/AISC 360-16 (Desch and Gudhibandi), https://www.aisc.org/media/myzl4doa/2022-to-2016-spec-comparison.pdf | 0.2.0 | CC0-1.0 | 2026-10-08 |
| `standards/data/en_channels.yaml` | EN 10365:2017 Tables 11 and 13 channel dimensions; UPE 120-400 and UPN 100-400 single-channel section properties as tabulated by Stahlwerk Thueringen; UPE 80-100, UPN 50-80 and UPN 380 properties, and every size's shear centre, by ArcelorMittal's Orange Book | 0.4.0 | CC0-1.0 | 2026-12-01 |
| `standards/data/en_equal_angles.yaml` | ArcelorMittal Orange Book, Equal leg angles - L, Section properties - Dimensions and properties (Eurocode 3 - UK National Annex), table of 2023-11-07 | 0.1.0 | CC0-1.0 | 2026-12-09 |
| `standards/data/en_hollow_sections.yaml` | EN 10210-2:2019 circular, square and rectangular hollow section dimensions (hot finished, Annex A/§A.3), as tabulated by eurocodeapplied.com | 0.3.0 | CC0-1.0 | 2026-12-01 |
| `standards/data/en_unequal_angles.yaml` | ArcelorMittal Orange Book, Unequal leg angles - L, Section properties - Dimensions and properties (Eurocode 3 - UK National Annex), table of 2023-11-08 | 0.1.0 | CC0-1.0 | 2026-12-09 |
| `standards/data/en_universal_beams.yaml` | EN 10365:2017 Table 7 universal beam dimensions, with the root radius, which EN 10365 does not specify, read from a producer's own datasheet | 0.2.0 | CC0-1.0 | 2026-12-01 |
| `standards/data/en_universal_columns.yaml` | EN 10365:2017 Table 8 universal column dimensions, with the root radius, which EN 10365 does not specify, read from a producer's own datasheet | 0.2.0 | CC0-1.0 | 2026-12-01 |
| `standards/data/en_profiles.yaml` | EN 10365:2017 hot-rolled I and H section dimensions, as tabulated by eurocodeapplied.com (IPE, HEB, HEM) and prontubeam.com (HEA) | 0.2.0 | CC0-1.0 | 2026-12-01 |
| `standards/data/en_steel_grades.yaml` | EN 1993-1-1:2005 Table 3.1 nominal values of yield strength f_y and ultimate strength f_u for hot rolled structural steel, as tabulated by eurocodeapplied.com | 0.1.0 | CC0-1.0 | 2026-12-01 |
| `standards/data/extrusions.yaml` | T-slot profile geometry (Bosch Rexroth / Misumi HFS common metric convention) | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `standards/data/gear_modules.yaml` | ISO 54:1996 Table 1, normal modules for cylindrical gears (series I and II) | 0.1.0 | CC0-1.0 | 2026-12-08 |
| `standards/data/hex_bolts.yaml` | ISO 4014 / ISO 4017 hexagon-head bolt and screw head dimensions | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `standards/data/hex_nuts.yaml` | ISO 4032 style-1 hexagon nut dimensions | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `standards/data/iec_flanges.yaml` | IEC 60072-1:2022 Table 2 flange-mounting dimensions | 0.1.0 | CC0-1.0 | 2026-12-01 |
| `standards/data/iec_frames.yaml` | IEC 60072-1:2022 Table 1 foot-mounting dimensions | 0.1.0 | CC0-1.0 | 2026-12-01 |
| `standards/data/materials.yaml` | per-record citations — every property cites its own publication | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `standards/data/mil_hdbk_5j.yaml` | MIL-HDBK-5J (31 January 2003), Tables 3.2.3.0(b1) and 3.7.6.0(b1), L direction | 0.1.0 | CC0-1.0 | 2026-09-25 |
| `standards/data/metric_clearance.yaml` | ISO 273 metric clearance holes | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `standards/data/metric_thread.yaml` | ISO 261 / ISO 724 metric threads | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `standards/data/nema_frames.yaml` | NEMA ICS 16 stepper frame mounting dimensions | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `standards/data/pipe_schedules.yaml` | ASME B36.10M welded and seamless wrought steel pipe dimensions | 0.1.0 | CC0-1.0 | 2026-08-17 |
| `standards/data/weld_fatigue.yaml` | A Dataset of Fatigue Properties for Welded Joints (Deng et al., figshare, 2025) | 0.1.0 | CC-BY-4.0 | 2026-10-08 |
| `standards/data/washers.yaml` | ISO 7089 plain washer dimensions (normal series, 200 HV) | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `tolerance/data/iso2768_angular.yaml` | ISO 2768-1 general tolerances (angular dimensions) | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `tolerance/data/iso2768_linear.yaml` | ISO 2768-1 general tolerances (linear dimensions) | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `tolerance/data/iso286_deviations.yaml` | ISO 286-1 fundamental deviations (shaft letters d/e/f/g, k, m/n/p, r/s <= 50 mm, u <= 18 mm) | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `tolerance/data/iso286_grades.yaml` | ISO 286-1 standard tolerance grades (IT grades) | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `tolerance/data/process_capability.yaml` | DFM screening estimates (typical finest achievable tolerances) | 0.1.0 | CC0-1.0 | 2026-07-08 |
| `standards/data/profiles/spaceflight.yaml` | GSFC-STD-7000B (2021-04-28, administratively extended 2026-04-24) and NASA-STD-6016C w/Change 1 (2023-11-15), https://standards.nasa.gov | 1.0.0 | CC0-1.0 | 2026-11-21 |
| `standards/data/profiles/transport-aircraft.yaml` | 14 CFR Part 25, eCFR current text, https://www.ecfr.gov/current/title-14/chapter-I/subchapter-C/part-25 | 1.0.0 | CC0-1.0 | 2026-11-21 |
| `standards/data/profiles/medical-device.yaml` | 21 CFR Part 820 (Quality Management System Regulation, effective 2026-02-02), https://www.ecfr.gov/current/title-21/chapter-I/subchapter-H/part-820 | 1.0.0 | CC0-1.0 | 2026-11-21 |
| `standards/data/profiles/industrial-machinery.yaml` | Regulation (EU) 2023/1230 on machinery, https://eur-lex.europa.eu/eli/reg/2023/1230/oj | 1.0.0 | CC0-1.0 | 2026-11-21 |
| `standards/data/profiles/automotive.yaml` | practice-based defaults; no public document governs these records | 1.0.0 | CC0-1.0 | 2026-11-21 |
| `standards/data/profiles/consumer-product.yaml` | 16 CFR Part 1500, eCFR current text, https://www.ecfr.gov/current/title-16/chapter-II/subchapter-C/part-1500 | 1.0.0 | CC0-1.0 | 2026-11-21 |

Fetched data is not in that table, because none of it is in the package. Two recipes ship:
the MUSE benchmark's case index (CC BY 4.0, pinned to a commit rather than a branch, since a
leaderboard benchmark moves and a published score has to name the version it was measured
against), and the AISC Shapes Database v16.0 workbook (`LicenseRef-AISC-Terms`). What ships
is the publisher URL and the digest, never either payload.

## A named profile is a cited section

A structural member can name its section rather than declare its properties:

```yaml
element_type: beam_member
element_params:
  section: IPE 200
```

The 90 IPE, HEA, HEB and HEM profiles of EN 10365 ship in `standards/data/en_profiles.yaml`
as their five dimensions: depth, flange width, web and flange thickness, and root radius. A
name resolves in any case, with or without a space, hyphen or underscore, and in EN 10365's
own spelling of the H series (`HE 300 A` is `HEA 300`, `HE 300 B` is `HEB 300`, `HE 300 M` is
`HEM 300`). Resolving a name makes no network call. The section properties are computed from those dimensions
with the root fillets included (`CrossSection.rolled_i_section`). The plate-built I shape
leaves the fillets out and is 4% short on the area of an IPE 200. A test holds every bundled
profile to the published tabulations' own area and second moments: IPE to 0.1%, HEB and HEM
to 0.03%, and HEA to 0.5% because that tabulation rounds its areas. The evidence bundle records the section as a
`section` source with the dataset's citation. A name the table does not hold is refused with
the profiles it nearly named, and any other section is declared by its properties.

The 662 EN 10210 hollow sections — 245 circular (`CHS D / t`), 159 square (`SHS b / t`) and
258 rectangular (`RHS h x b / t`) — ship in `standards/data/en_hollow_sections.yaml` as their
designations alone: the name *is* the geometry, so there are no separate dimensions to
disagree with it. `CHS 273 / 5`, `CHS273x5` and `chs 273 / 5` all resolve to the same section,
and `RHS 100x200 / 8` normalises to `RHS 200x100 / 8` (depth ≥ breadth). A circular annulus's
area and second moment are computed exactly; a square or rectangular box takes the
hot-finished EN 10210-2:2019 §A.3 corners (outside radius 1.5·t, inside 1.0·t, derived from
the wall), where the inside radius is independent of the outside one and not the AISC
`corner − wall` rule, and its second moment is the major y-y axis. A test reproduces a
published area and inertia for one section of every diameter, every side and every depth, to
0.25%.

Three bars need no table, because each is its own dimensions in millimetres: a flat bar,
`FLAT 50x10` (breadth across the load by depth along it); a round tube, `TUBE 60x4` (outside
diameter by wall); and a square-cornered box, `BOX 100x50x4` (breadth, depth, wall). Each is
read in any case and spacing, as a profile name is: `tube 60 X 4` is `TUBE 60x4`. The
section screened and the solid drawn are the same shape, and no `section` source is recorded
for one: it came from the document. The box is the one welded from four plates. A rolled
hollow section rounds its corners and has a little less metal, so declare that one by its
properties.

A rolled channel, `C10X30` or `MC18X51.9`, resolves from the same fetched AISC workbook as
a W-shape, and its strong axis is computed from the four dimensions that workbook gives it:
depth, flange width, web thickness and flange thickness. The corners are sharp, so the area
and both strong-axis moduli come out between 1.8% low and 0.2% high against the tabulated
values over all 72 C and MC rows, and low on at least 64 of them. Its shear centre is
computed too, `e = 3·t_f·b²/(6·b·t_f + h·t_w) − t_w/2` from the back of the web, which holds
the workbook's own `eo` column within 0.65%; the uniform-thickness `3·b²/(h + 6·b)` misses
those rows by 23% on average and is not used for a rolled channel.

A channel is a beam only. The weak-axis second moment a column buckles about is deliberately
absent from the section: it turns on how the rolled flange tapers from root to toe, which
those four dimensions do not say, and modelled as sharp rectangles it comes out up to 30%
*high* — the unconservative direction. A `column_member` or `beam_column_member` given a
channel is refused with that reason rather than screened on the strong axis by fallback. A
channel beam is screened in bending, deflection and shear, and carries one more entry,
`twist`: a transverse load that misses the shear centre twists the section, and the entries
beside it are pure bending. It is NOT_EVALUATED until the member declares a
`twist_restraint` — `through_shear_centre`, so no torsion is applied, or `restrained`, so
the twist is held — and then it passes on that declaration and says that is what it rests
on. Neither is a section property, so neither can be read off the table.

A rolled single angle, `L8X4X1` or `L6X3-1/2X1/2`, resolves from the same workbook, its
longer leg named first and its fractions kept as the Manual writes them. Its legs are not
tapered, so all of its properties follow from three dimensions: area within 1.4%, both
geometric second moments within 2.5%, and — because an angle has no axis of symmetry unless
its legs are equal, and then only the diagonal — its principal axes, from the eigenvalues of
its inertia tensor. The minor principal second moment holds the workbook's `Iz` within 6.1%
and the radius of gyration from it holds `rz` within 2.8%, and `tan(α)`, the slope of that
axis, within 1.2% — 0.11% on average, which is what confirms the orientation rather than the
magnitudes. An equal-leg angle comes out at exactly `tan(α)` = 1, its diagonal.

Those five bands are measured against the workbook's own columns over all 137 angle rows, by
a test that runs only once the workbook has been fetched — `anvilate fetch aisc-shapes
--consent`, with `ANVILATE_FETCHED_DATA` pointing at the cache. The workbook is not
redistributable, so the published side of the comparison is not in this repository and an
ordinary offline run skips that test. The computed side needs nothing: an angle's properties
follow from its three dimensions, which is why `tan(α)` = 1 on an equal-leg angle is held by
the metric equal-angle tests, which do run offline.

An angle is a column only. A single angle bent in the plane of a leg curves about both
principal axes at once and deflects out of the load plane, so the `M/S` these screens compute
about a leg reads under the real stress; the single-angle flexure clause of AISC 360-16
Chapter F covers that case and is not implemented, so a `beam_member` or
`beam_column_member` given an angle is refused with the reason. A `column_member` is screened, and on the right axis: the section states its minor
principal moment, so the least radius of gyration is the diagonal's — 0.844 in for an L8X4X1,
where the weaker leg alone would say 1.02 and over-state what the strut carries.

Pipe is a table, not a dimension pair: an NPS 4 pipe is 114.3 mm across, not 4 inches, and
the wall a schedule carries is a tabulated entry. A member names it the way a pipe run does,
`section: NPS 4 SCH 40`, and the bundled ASME B36.10M schedule table gives the outside
diameter and nominal wall the section is computed from, and the evidence bundle records that
table as the section's source. A nominal size or schedule the table
does not hold is refused with its neighbours rather than interpolated. Pipe is read from
that standard and not from the AISC Shapes Database's Pipe rows, whose tabulated areas do
not follow from their own outside diameter and design wall: on 18 of the 51 rows the two are
more than half a percent apart, and `Pipe20XS` is 3.4% apart. A section computed from
dimensions cannot be held to an area that does not come from them.

A section declared by its properties is drawn only when it says its shape, which a tube or
a box built with `CrossSection.hollow_circular` or `hollow_rectangular` does, in any units:
it records its `outside` and `wall_thickness`. Three bare properties are screened and not
drawn.

A hollow beam gets one check a solid one does not. The bending check holds the extreme fibre
to yield, and a thin wall buckles before it gets there, so `wall local buckling` holds the
beam to the moment AISC 360-16 Chapter F lets its wall carry (§F8 for a round tube, §F7
for a box). A wall thinner
than those clauses cover is reported as not evaluated, never as a pass.

A hollow column or beam-column gets `wall slenderness`. The column curve's stress is
multiplied by the whole area, which is right while the wall is not a slender element: a
round tube's `D/t` up to `0.11·E/F_y`, a box wall's `b/t` up to `1.40·√(E/F_y)` (AISC 360
Table B4.1a). Past that only part of the area is effective, which is not computed, so the
entry is not evaluated and the card is not a pass.

AISC W-shapes and rolled HSS use the same named-section path without redistributing AISC's
workbook. A rectangular HSS is written depth, breadth, wall (`HSS6X4X1/4`) and bends about
its strong axis; a round one is diameter and wall (`HSS6.000X0.250`). Each is computed from
its dimensions and design wall, a rectangular one with an outside corner radius of twice
the wall and flats of the outside less three walls. Both conventions were solved out of the
workbook's own columns, and a test holds all 714 HSS rows to its tabulated areas, second
moments and plastic moduli on a machine that has fetched it. Pipes, channels and angles
are not read: the pipe table disagrees with its own dimensions by up to 3%, and a channel
or an angle does not bend the way these screens assume. You
consent to the download once, from the shell:

```bash
anvilate fetch aisc-shapes --consent
```

or from Python, stating the retrieval date yourself:

```python
from anvilate.standards import fetch_aisc_profile_table

fetch_aisc_profile_table(retrieved="2026-09-27", consent=True)
```

Either one downloads the publisher's AISC Shapes Database v16.0 workbook, verifies its
pinned SHA-256 digest, and stores the workbook and provenance sidecar in the local Anvilate
data cache. A spec can then write `section: W12x26`; later runs resolve it offline from the
verified cache. Anvilate reads the depth, flange width, web thickness, flange thickness and
design k-distance, derives the root radius, and computes the section properties. It does not
copy AISC's tabulated properties or substitute a nearby shape. Without the cached workbook,
the check is `NOT_EVALUATED` and tells the caller how to fetch it or declare a locally sourced
section. The workbook is recorded as `LicenseRef-AISC-Terms`, non-redistributable, and never
ships in an Anvilate release.

## Data this library may read and may not ship

Not every useful table is redistributable. A publisher's section database, a benchmark's
case archive, a registration-gated materials set: free to download, not free to bundle.
Those are fetched to your own machine once and read offline from then on, and
`anvilate.fetch` is that flow with three refusals in it.

**Consent is an argument, not a default.** A library cannot ask, so it does not guess: a
fetch happens only when the caller states that the user agreed, and otherwise the refusal
names the URL, the source and the licence — which is what somebody needs in order to be
asked.

**A payload that is not its digest is not the dataset.** The checksum is verified before
anything is cached and again on every read, so a truncated download, a mirror serving
something else and a file edited in the cache are all refused rather than parsed. A failed
fetch leaves nothing behind.

**The cache says where its contents came from.** Beside each payload sits a provenance
record — the URL, the digest, the licence, whether it is redistributable at all, and the
retrieval date. The date is the caller's to state: nothing in the package reads the clock,
because an evidence bundle's digest has to rebuild identically. A payload whose provenance
sidecar is missing is refused too; data whose origin the cache cannot state is data nothing
should cite.

A fetch stopped partway through caching cannot leave such a cache behind: the sidecar and
then the payload are each written to a temporary file and renamed, and the payload is what
marks a record as fetched. An interrupted fetch reads as not fetched, and the next one
starts over.

These raised refusals are also structured. `ConsentRequired.remedies` names the dataset
download, says to obtain explicit consent, and identifies the user reviewing the publisher
URL and licence as the authority. `IntegrityError.remedies` distinguishes a bad download
from a stale or incomplete cache: verify the recipe and payload before retrying the former;
delete and refetch the named cached payload and provenance sidecar for the latter. Their
exception messages and `RuntimeError` compatibility remain unchanged.

**An attribution licence is a condition, not a formality.** CC BY 4.0 grants the use in
exchange for the credit, so the flow that fetches the data is the one that can state it:
`attribution()` turns a provenance record into the credit line — source, URL, licence,
retrieval date — and says outright when a source is one this project may read and not
ship. Releases carry the recipe and the digest, never the payload.

## If a citation looks wrong

Report it. A wrong citation is worse than none, because it converts an unverified number
into a confidently-sourced one — the exact failure this library treats as the serious
kind.

## The basis is enforced, not just recorded

A strength value carries a **basis**: a typical value sits in the middle of the scatter —
roughly half the material is weaker than it — while a specification minimum is the floor the
producer guarantees. For 6061-T6 that is 276 MPa against 240.

Recording the distinction was half the job, and for one release it was the only half: every
pack check read `record.yield_strength.quantity` directly, so a check citing a published
clause consumed a mean strength silently, and nothing downstream could tell. **A check that
cites a clause now demands a design allowable**, because the clause is written on the
strength the material is sold with:

```python
member = TensionMember(
    name="tie", material="AA-6061-T6", load=Quantity.parse("50 kN"),
    gross_area=Quantity.parse("500 mm**2"), net_area=Quantity.parse("450 mm**2"),
)
screen_tension_member(member, required_safety_factor=1.67)
# [NOT_EVALUATED] tie gross yielding: not evaluated — AA-6061-T6 yield strength is typical
#   (ASM Aerospace Metals — 6061-T6), and this check requires at least specification minimum
```

Every check the screen would have produced is still named. A consumer looking for "gross
yielding" has to find it saying it could not run, rather than find nothing — which would be
its own kind of silence.

Sixteen of the twenty-five bundled materials carry a specification minimum or an A- or B-basis
allowable and screen unchanged. The other nine — five of the six seed aluminium alloys, both
heat-treated steels, the bearing bronze and the titanium, whose handbook tables are means —
refuse until either the
database gains a value on the right basis, or the caller declares that this screen accepts a
typical one:

```python
screen_tension_member(member, required_safety_factor=1.2, required_basis=AllowableBasis.TYPICAL)
# [PASS] tie gross yielding: safety factor 2.76 vs required minimum 1.20
#   [screened against a typical strength for AA-6061-T6, which the caller declared]
```

The declaration lands on **every entry the screen produced**, including the ones that passed.
An opt-in that produced an ordinary PASS would put back exactly the silence the gate removed.
