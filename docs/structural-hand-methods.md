# Structural hand methods

**The lightweight-structures checks an aerospace stress report is built from, each read from
a public-domain primary document and pinned to it.** These are analysis-library functions:
they return numbers, and [margins of safety](margin-of-safety.md) turns them into a review
table under a cited factor set.

| Module | What it gives you | Function to start with |
| --- | --- | --- |
| `laminate` | A ply stack's ABD matrix, each ply's strains and stresses under running loads, and first-ply failure by maximum stress, maximum strain and Tsai-Wu | `laminate_response`, then `first_ply_failure` |
| `random_vibration` | A breakpoint spectrum's overall Grms, Miles' response at a mount's natural frequency, the 3σ load, and its combination with a quasi-static load | `random_vibration_load` |
| `preloaded_joint` | NASA-STD-5020B preload bounds from the tightening method, separation, ultimate and yield margins with separation-before-rupture decided, and slip | `preload_bounds`, then `preloaded_joint_margins` |
| `lugs` | A lug's axial, transverse and oblique allowables by the Air Force Stress Analysis Manual's method, with each chart coefficient declared where it was read | `lug_axial_allowable`, then `lug_oblique_allowable` |
| `fastener_group` | In-plane load shared over a bolt pattern by stiffness or shank area, eccentricity included, then each fastener's NASA-STD-5020B shear-tension interaction and pull-through | `fastener_group_loads` |
| `sandwich` | A sandwich panel's local modes: intracell dimpling, face wrinkling, shear crimping, core shear and insert pull-out, each with how conservative its coefficient is | `sandwich_local_modes` |
| `crippling` | Gerard's closed-form crippling stress of formed and extruded thin-walled sections, by their corners and flanges | `gerard_crippling_stress` |
| `plasticity` | A Ramberg-Osgood curve fitted at F_0.7 and F_0.85, and the plasticity-corrected column and plate buckling stresses | `RambergOsgood.from_secant_points`, then `plastic_plate_buckling_stress` |
| `shell_buckling` | The NASA SP-8007 knockdown for a thin cylinder in axial compression or bending, and the knocked-down buckling stress | `cylinder_design_buckling_stress` |

## What each one refuses, and why

- **A laminate with some strengths but not all five.** A criterion run on four would read
  the fifth as infinite. Strengths also need the basis they were declared on, and every
  verdict names it. A lamina with no strengths gives stresses and "not evaluated", never a
  pass.

### A strength ratio is only a margin if its strengths are allowables

A lamina states its `strength_basis`, and the verdict classifies it: **A** or **B** (the
statistical lower tolerance bounds CMH-17-1G §8.3.5 defines, computed as x̄ − K·S), **mean**,
or **declared** — anything else, such as the name of a test report. Spellings are folded on
case, hyphens and inner spaces, so `A`, `a basis` and `A-Basis` are one declaration; a basis
the vocabulary does not know is `declared` rather than guessed at, because reading
`B-basis per NCAMP RP-123` as plain `B` would credit the strengths to a bound nobody checked.

| Basis | Is a ratio on it a margin on a design allowable? |
| --- | --- |
| A | yes — no more than 1% of the population is expected to fall below it |
| B | yes — no more than 10% |
| mean | **no** — it is the sample average, so half the population is below it |
| declared | **no** — the bound is whatever the named report says, and that is not read here |

A mean-basis verdict says so in words rather than printing "mean" and leaving the reader to
infer it: a ratio of 1.2 on mean strengths is not 20% of margin on a value the population is
expected to exceed. A stack is on design allowables only where **every** ply is — the ratio
is the minimum over the plies, and the weak one can be the one that governs — and the verdict
names the ply indices responsible.
- **A natural frequency outside the declared spectrum.** The spectrum states no level
  there, and extrapolating a slope past its last breakpoint is a guess. Q is required:
  the load grows with √Q, so a default would be an assumption about someone else's mount.
- **A default preload uncertainty for a separation-critical joint.** NASA-STD-5020B Table 3
  gives defaults only for joints that are not separation-critical. A separation-critical
  joint needs torque-tension tests, and gets the envelope of their 90/95 and measured
  variation. Friction above 0.2 on cleaned uncoated metal, or 0.1 on anything else, is
  refused too: the standard does not credit more without a test. There is no default
  load-introduction factor either, because the standard gives none.
- **A lug coefficient read at some other lug's ratio.** K, K_n and K_tru are read off
  charts, so each is declared with the figure, the value, the abscissa it was read at and
  the span that curve covers. The screen recomputes e/D, D/w and A_av/A_br from the
  drawing: a coefficient read anywhere else is refused, and a lug whose ratio falls past
  the end of the curve is not evaluated, naming the ratio and the span. Three more cases
  come back not evaluated for the same reason — the answer is a chart this library does
  not digitize: D/t above 5 (Figure 9-2 stops there and Figure 9-3 takes over), an
  ultimate elongation below 5% (the ductility factor B of Figure 9-17), and a load more
  than 90° from the lug's axis, which the method does not cover.
- **A crippling ratio above its form's cutoff.** Above the cutoff the section fails at its
  elements' local buckling stress, which this screen does not compute, so it refuses
  rather than extrapolate. The cutoff for a Z or a channel rises with β, so hardened
  corners can bring a section back inside it.
- **A plastic Poisson ratio the caller did not declare.** The manual gives no formula for
  it, so when it is left out the result says it was taken equal to the elastic value.
- **A negative or non-finite stress on the Ramberg-Osgood curve.** The curve is fitted to
  one sign of stress, so `strain`, `secant_modulus` and `tangent_modulus` take a magnitude.
  A negative stress used to give a plastic strain of the wrong sign, or a TypeError,
  depending on n. At zero stress the secant modulus is E, where it used to divide by zero.
- **r/t of 1500 or more for the SP-8007 knockdown.** The knockdown's φ is defined only
  below 1500. A wall too thick for shell buckling (r/t below 10) is refused by the
  classical formula first.

## Where each number was checked

Every source below was read on 2026-10-17 from the document itself.

| Check | Source | How it is pinned |
| --- | --- | --- |
| Lamina and laminate stiffness | [NASA RP-1351](https://ntrs.nasa.gov/citations/19950009349) (Nettles, 1994), Examples 1 and 2 | Q, Q̄ at +45°, A and Ex of [0/+45]s, and B and D of [0/+45]T, to the printed figures. RP-1351 rounds ν₂₁ to 0.02 where the reciprocal value is 0.0195, which moves Q₁₁ by 0.015%. |
| Laminate stiffness, a second source | [NASA TM X-73305](https://ntrs.nasa.gov/citations/19760071127) §F1, Example 1 | A and B exactly. D to the hand calculation. The manual prints D₁₁ as 65,220 where the exact figure is 65,500, because it rounds a coefficient. |
| Ply stresses | RP-1351 Examples 3 and 6 | Mid-plane strains, curvatures, and ply stresses, held against the exact recomputation. The printed stresses come from strains rounded to three figures. |
| Failure criteria | none worked in either source | Under a single stress component, each criterion has to fail at exactly that component's strength. For Tsai-Wu, that is the root of F₁σ + F₁₁σ² = 1. |
| Spectrum integration | [GSFC-STD-7000B](https://standards.nasa.gov/standard/GSFC/GSFC-STD-7000) Tables 2.4-3 and 2.4-4 | The overall levels the tables print for their own spectra: 14.1, 10.0, 6.8 and 4.4 Grms. |
| Preload uncertainty | [NASA-STD-5020B](https://standards.nasa.gov/standard/NASA/NASA-STD-5020), approved 2021-08-06 and revalidated without change 2026-01-05, Appendix A.2 | Its 30 measured preloads (Table 6) reduce to the printed 4,721 lb nominal, 1,097 lb σ and Γ90/95 0.498, and it chooses Γ 0.353 for a joint that is not separation-critical. Three slips in the standard are recorded in the module so nobody corrects toward them. |
| Joint margins | NASA-STD-5020B Eqs. 1–19 and 86 | The standard works no margin example. Each margin is a hand calculation with every intermediate stated. |
| Fastener groups | [NASA TM X-73305](https://ntrs.nasa.gov/citations/19760071125) §B1.1.1 for the sharing rule; NASA-STD-5020B Eqs. 20 and 22 for the interaction | Statics: the shares sum to the applied shear, and their moments about the centroid to the applied moment. The interaction is checked at half of each allowable. The bending term is not included, and every result says so. |
| Sandwich local modes | [NASA CR-1457](https://ntrs.nasa.gov/citations/19700004831) (1969) §2, with the Astronautic Structures Manual §C3 | The two sources restate each other: ASM's dimpling 2.2 is CR-1457's 2.0/(1 − ν²) at ν = 0.3, and its solid-core wrinkling omits CR-1457's (1 − ν²). CR-1457's honeycomb fit sits 5% below Bartelds and Mayers' 0.86, and its 0.33 lower bound is 0.4 of the fit. Insert pull-out has no public closed form, so it is held to a declared allowable. |
| Lugs | [AFFDL-TR-69-42](https://apps.dtic.mil/sti/pdfs/AD0759199.pdf) (*Stress Analysis Manual*, August 1969) §9.3 and §9.7, with the interaction rule from [NASA TM X-73305](https://ntrs.nasa.gov/citations/19760071125) §B2.3.0 | §9.6's own worked female lug, both allowables: 1.304 × 1.46 × 0.75 × 40,000 × 1.00 × 0.50 = 28,557.6 lb in shear-bearing, which the manual rounds to 28,600, and 57,897.6 lb in net tension for the pair, which it prints as 57,898. The manual plots the oblique interaction (Figure 9-12) rather than printing it; TM X-73305 §B2.3.0 prints R_a^1.6 + R_tr^1.6 = 1 and the factor of safety 1/(R_a^1.6 + R_tr^1.6)^0.625, citing Melcon and Hoblit (1953), and the code is held to the two agreeing: the factor scales a load to an interaction of exactly 1. |
| Crippling | [NACA TN 3784](https://ntrs.nasa.gov/citations/19930084522) (Gerard, 1957), Tables 13–15 and eqs. A6, A7 and 61 | TN 3784 works no full example. It restates three of its general forms for a specific section, and the code reproduces each one: the formed angle (eq. 54), the square tube (eq. 51) and the two-corner cutoff (A8). The Astronautic Structures Manual's element method is not used, because its allowable exists only as a chart. |
| Plasticity correction | [NASA TM X-73306](https://ntrs.nasa.gov/citations/19760071126) §C2, Eq. 2 and Figs. C2-10, C2-11 | The manual prints its Ramberg-Osgood equation without the 3/7 its own definitions need: printed as is, the secant modulus at F_0.7 is 0.5E, not 0.7E. The curve here passes through both secant points exactly. The tangent modulus is checked against a numerical derivative, and each buckling stress against the equation it solves. |
| Thin-cylinder knockdown | [NASA SP-8007](https://ntrs.nasa.gov/citations/19690013955) (1968) Eqs. 4–6 and 9, retained in [NASA/SP-8007-2020/REV 2](https://ntrs.nasa.gov/citations/20205011530) as its Empirical Approach | Neither edition works an example. The printed equations are evaluated by hand, and checked against Rev 2's Figure 4-2 restatement. |

## Fracture-control candidates

`anvilate.fracture_control` checks a part against the two non-fracture-critical routes of
[NASA-STD-5019A](https://standards.nasa.gov/standard/NASA/NASA-STD-5019) w/Change 4
(revalidated 2025-09-05) that rest on numbers. These are the low-risk metallic part
(§6.2.5.a) and the sealed container (§6.1.4). Each condition comes back met, not met, or
not evaluated, with its clause.

A part meeting every condition is a **candidate**. The standard gives every classification
to the Responsible Fracture Control Board, so `classification` stays empty until
`accept(...)` records who accepted it, when, and in which record.

The other routes, low-released mass, contained, fail-safe and documented non-hazardous
failure, rest on hazard findings. The standard gives them no mass or energy threshold, so
this module does not invent one.

Not yet built from this change: lugs. Their design curves are public (AFFDL-TR-69-42), but
they exist only as charts. Bundling them means digitizing each curve and checking every
point read, which is a task of its own.
