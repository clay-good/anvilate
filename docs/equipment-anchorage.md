# Equipment anchorage: which coefficients are yours

A machine bolted to a slab needs two numbers nobody can look up for you and one
calculation that is pure geometry. This page says which is which, so you know what to
declare and what the tool will not invent.

## The force, by the edition that governs it

The building code's nonstructural-component chapter gives the horizontal design force on
the equipment itself. **ASCE/SEI 7-22 rewrote the equation**, so the same unit on the same
slab has two different design forces depending on what your jurisdiction adopted. Both
forms are implemented and each names its own edition on every result.

| Edition | Equation | Clause |
| --- | --- | --- |
| ASCE/SEI 7-16 | Fp = 0.4·S_DS·a_p·(1 + 2z/h)·W_p/(R_p/I_p) | Eq. 13.3-1 |
| ASCE/SEI 7-22 | Fp = 0.4·S_DS·I_p·W_p·(H_f/R_μ)·(C_AR/R_po) | Eq. 13.3-1 |

Both are held to the same two bounds, which did not change between the editions: not
required to exceed 1.6·S_DS·I_p·W_p (Eq. 13.3-2), not less than 0.3·S_DS·I_p·W_p
(Eq. 13.3-3). Every result says which of the three produced it, so a force at a bound is
never mistaken for the equation's own answer.

## Yours, ours, and nobody's

| | Who supplies it |
| --- | --- |
| **a_p, R_p, C_AR, R_po** | **Yours.** These are the rows of Tables 13.5-1 and 13.6-1, which are copyrighted and are not bundled. Each arrives as a `TabulatedCoefficient` carrying the table it was read from, and a coefficient with a blank citation is refused rather than used. |
| S_DS, I_p | Yours: the site's spectral acceleration and §13.1.3's importance factor. |
| H_f, R_μ | Computed, from §13.3.1.1 and §13.3.1.2 — the attachment height over the roof height, the structure's approximate period, and its R and Ω_0. |
| The vertical force | Computed: 0.2·S_DS·W_p (§13.3.1.6), the one term no coefficient reduces. |
| The anchor forces | Computed, two ways. By [rigid-base statics](walking-working-surfaces.md#the-post-base-and-the-two-anchors-a-hand-pulls-out) from your mass, centre of gravity, footprint and anchor pattern; or, where the equipment sits on a declared **base frame**, from that frame's solved support reactions. Either way, **no friction relied on**. |
| The **concrete's** capacity in tension | Computed, by [ETAG 001 Annex C](#the-concrete-side-a-cone-and-a-pull-out) §5.2.2.4: the cone, its area ratio, and the edge, shell-spalling and eccentricity factors. The partial factor comes from the anchor's declared installation safety class. |
| The **concrete's** capacity in shear, and the two together | Computed, by the same Annex C: pry-out off the far side (§5.2.3.3) and the edge cone breaking out through a free face (§5.2.3.4), then the interaction of §5.2.4. The partial factor here is 1.5 flat — γ₂ is 1.0 in shear whatever the installation class. |
| An anchor's **own** capacity | Yours, from its European Technical Assessment: N_Rk,p for pull-out, and the steel failure of the bolt, which is a fastener check and not a concrete one. |

A non-seismic load — a declared wind pressure on rooftop equipment, a machine's own
dynamic force, an impact allowance — is a load case on the same anchors, and §13.3.1.7
says the larger governs the strength design. So the seismic force goes in as one case
among them, and the answer comes back as the *case* that governs, not just its magnitude:
a wind case that sizes the bolts does not suspend the chapter's seismic detailing.

## What the arithmetic was checked against

ASCE 7 is behind a login and secondary pages disagree with each other about which form
belongs to which edition, so neither was used. The 2022 form is read from
[FEMA P-2082-1, the 2020 NEHRP Provisions](https://www.fema.gov/sites/default/files/2020-10/fema_2020-nehrp-provisions_part-1-and-part-2.pdf),
whose replacement text for §13.3.1 is what ASCE/SEI 7-22 adopted. The 2016 form and both
bounds are read from [NIST GCR 18-917-43](https://doi.org/10.6028/NIST.GCR.18-917-43),
the ATC-120 report behind the rewrite.

That report also tabulates Fp/Wp for archetype buildings, which is what pins the code.
For its four-storey steel ordinary concentrically braced frame with an
unlikely-resonance component, the implementation reproduces **every** published cell of
the row — 0.80, 0.65, 0.51, 0.37 and 0.30 at z/h of 1, 0.75, 0.5, 0.25 and 0 — and each
again after the report's own Ω_0 = 1.5 anchor factor. The last cell is the only published
value anywhere in the report that exercises Eq. 13.3-3's floor.

**One deliberate difference.** ATC-120 recommended a cap of 2.0·S_DS·I_p·W_p; the
Provisions enacted 1.6, which is what is applied. The report's Table 4-13, which prints
its values uncapped, gives 3.21 for that archetype's roof with an elastic component, and
that figure is reproduced too — so the equation is pinned uncapped and the cap applied to
it is the enacted text's, not the recommendation's.

## What the rewrite does to a real base plate

[`examples/roof_cabinet_component_force_by_edition.py`](../examples/roof_cabinet_component_force_by_edition.py)
puts a switchgear cabinet on that archetype's roof. Nothing about the cabinet changes and
the design force goes from 2,256 N to 7,520 N — a factor of **3.33**. It is not the height
term: H_f at the roof is 3.49 against the older linear rule's 3.0, and the building's
ductility factor of 1.34 works in your favour. It is the component. The 2016 equation
credited a cabinet with R_p = 2.5 of its own ductility; the 2022 one asks whether the
cabinet resonates with the building and, for one that does, multiplies by C_AR/R_po.

Two secondary findings from the same example are worth carrying into a real calculation.
The 2022 force is the **cap**, not the equation, so Eq. 13.3-2 is what sizes the anchors
on an ordinary roof-mounted cabinet. And the concurrent vertical force buys only 3.5% more
anchor tension here, because on tall equipment on a tight bolt pattern the weight was
resisting under 15% of the overturning moment to begin with: the lever is everything, and
the repair is the pattern.

## On a base frame, the frame is the better declaration

A skid, a stand or a bolted base frame can go through
[frame analysis](frame-analysis.md) instead: declare its nodes, members and supports, solve
it, and `frame_anchor_demand(frame, solution)` reads each support's reaction as the anchor
demand under it. Uplift is a **negative** vertical reaction — the support holding the frame
down — and the shear is the resultant of the two horizontal ones.

**The two routes agree.** On a four-support skid they give the same governing tension to the
last digit: 16.625 kN either way for one worked case, and 13.687 kN either way once the post
is moved off centre. A direct-stiffness solve and a lever-arm hand calculation are different
models of the same hardware, so their agreement is a check on both.

What the frame route buys is therefore not accuracy — it is that the structure is declared
**once**. The pattern route has to be *told* the centre of gravity, the resultant and the
height they act at; the frame derives all three from its own nodes and loads. Moving that
post is the illustration: the frame knows, and the pattern has to be told again.

One thing it reports that the pattern cannot: a support that declares a **rotational
restraint** carries a moment, and a single anchor bolt is a pin and does not take it.
`FrameAnchorage.restrained` names those supports. The fact comes from the declaration and
never from the size of the reaction — a pinned skid's corners come back with about
10⁻¹⁴ N·m of solver noise, and reading the magnitude named all four of them.

## The concrete side: a cone and a pull-out

A demand on its own is half an answer, so `analysis.concrete_anchorage` screens it against
the concrete. In tension, two failures, and the smaller governs:

- **The concrete cone** — a wedge of slab breaking out around the anchor — by the concrete
  capacity method as EOTA publishes it, **ETAG 001 Annex C §5.2.2.4**:
  N⁰_Rk,c = k₁·√f_ck,cube·h_ef^1.5 with k₁ of 7.2 cracked and 10.1 non-cracked, then the
  area ratio A_c,N/A⁰_c,N for edges and overlapping cones, ψ_s,N for the nearest edge,
  ψ_re,N for shell spalling and ψ_ec,N for an eccentric resultant.
- **Pull-out** — the anchor coming out of its hole — for which Annex C prints no equation
  at all: N_Rk,p "is given in the relevant ETA". So it is declared, as a
  `DeclaredAnchorResistance` carrying the anchor and the assessment it was read from.

γ_Mc is γ_c·γ₂ = 1.5 × the installation-safety factor, which is 1.0, 1.2 or 1.4 in tension
by the system's class (§3.2.2.1). Three things come back NOT EVALUATED rather than
answered: a load that is not predominantly static (§1.3 — **seismic included**, which is
the common case here and the reason to read this line twice), concrete outside C20/25 to
C50/60 (§1.2), and an anchor spacing past s_cr,N, where the cones do not overlap and the
group is not one anchorage.

**And the shear half**, which is the one that usually decides. Annex C gives two more
failures:

- **Concrete edge failure** (§5.2.3.4) — a half-pyramid 3·c1 wide and 1.5·c1 deep breaking
  out through the free face the load pushes at:
  V⁰_Rk,c = k₁·d_nom^α·h_ef^β·√f_ck,cube·c1^1.5, with k₁ of 1.7 cracked and 2.4
  non-cracked, α and β from (5.7b) and (5.7c), then the area ratio A_c,V/A⁰_c,V, ψ_s,V for
  a second parallel edge, ψ_h,V for member thickness, ψ_α,V for a load angled away from
  the perpendicular, ψ_ec,V for an eccentric resultant and ψ_re,V for edge reinforcement
  in cracked concrete. **c1 is raised to the power 1.5**, so it is the lever: two thirds of
  the edge distance leaves 59% of the resistance.
- **Pry-out** (§5.2.3.3) — the cone levered out of the side *opposite* the load, which
  Annex C reads straight off the tension cone as k·N_Rk,c, with k of 1 below 60 mm of
  embedment and 2 above it. At exactly 60 mm the source gives neither, so that one depth
  comes back NOT EVALUATED naming the gap rather than picking a side of a factor of two.

Then **§5.2.4 brings the two directions together**: β_N^1.5 + β_V^1.5 ≤ 1 in the accurate
form (5.9), with the conservative β_N + β_V ≤ 1.2 of (5.8c) reported beside it. This is
where an anchorage that passed both directions on their own fails — on the worked example
in `examples/skid_anchors_in_a_slab_edge.py` the tension factor is 5.22 and the shear
factor 7.34, and the two together are 3.81.

**γ_Mc is not the same number in the two directions.** §3.2.2.1 prints γ₂ twice: 1.0, 1.2
or 1.4 by installation safety class in tension, and simply 1.0 for shear. So the
installation class does not reach a shear check at all, and the shear functions here take
no argument for it.

**The four failures are catalogued.** A column base plate is an anchorage into concrete by
definition, so the tension cone, pull-out, pry-out and edge breakout are now modes in the
failure-mode catalogue keyed on `base_plate`, and the two screens declare them on their
entries. What that buys: `anvilate` screening a declared base plate used to answer its
concrete bearing and say nothing at all about its anchors, and the coverage report now
names the four things nobody looked at. See [what the card did not
check](failure-mode-coverage.md).

**Why ETAG 001 and not ACI 318.** Chapter 17 is built on the same model and is what a US
project cites, but its coefficients are paywalled, and the freely readable pages stating
them disagree by what looks like a unit-system mix-up: one gives k_c of 24 and 17, another
17 and 10. A coefficient that cannot be cited to the edition it claims would pass this
library's citation gate while resting on a calculator page, so the US route stays out. The
two are not interchangeable, and the scorecard entry names the code that answered.

## What is not here

- **Shear with a lever arm** (§5.2.3.2(b)), where the anchor bends as well as shears, and
  a group whose individual shear loads point different ways under torsion (§5.2.3.3, which
  replaces the group check with the most unfavourable anchor).
- **Splitting**, which turns on ETA minimum dimensions (§5.2.2.5 and §5.2.2.6), and the
  **steel failure** of the anchor itself (§5.2.2.2 and §5.2.3.2(a)), which is a bolt check.
- **The narrow-member refinements** of §5.2.2.4(f) and §5.2.3.4(i), where c1 is replaced
  by a smaller c'1 to recover resistance the general equations give away. Leaving them out
  is conservative, not wrong.
- **ACI 318 Chapter 17**, for the reason above. An anchorage designed to Chapter 17 is not
  screened by what is here.
- **Post-installed anchor capacities** beyond the cone, which are product-specific and
  gated on an evaluation report. Those stay user-declared with the report cited.
- **The coefficient tables**, deliberately and permanently.
- **Any statement of code compliance**, or of which edition your jurisdiction adopted.
