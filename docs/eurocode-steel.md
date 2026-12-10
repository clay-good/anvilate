# Eurocode 3 steel: what is built, and what each number is

Four modules implement EN 1993-1-1's path from a cross-section to a member: classify it, take
the resistance its class entitles it to, reduce that for buckling, then combine bending with
compression. Two more cover EN 1993-1-8's joints. All are closed form, unit-typed, and cite
their clause.

| Module | Clause | What it answers |
| --- | --- | --- |
| `anvilate.analysis.en1993_classification` | §5.5, Table 5.2 | Is this section class 1, 2, 3 or 4? |
| `anvilate.analysis.en1993_resistance` | §6.2 | What can the cross-section carry? |
| `anvilate.analysis.en1993_buckling` | §6.3.1, §6.3.2 | What can the member carry? |
| `anvilate.analysis.en1993_interaction` | §6.3.3 | What can it carry with a moment on it as well? |
| `anvilate.analysis.en1993_bolts` | EN 1993-1-8 §3 | What does a bolted connection carry, by its category? |
| `anvilate.analysis.en1993_welds` | EN 1993-1-8 §4.5.3 | Is a fillet weld adequate, by its declared method? |

## The chain, on one section

```python
from anvilate.analysis.en1993_classification import PartStress, rolled_i_section_class
from anvilate.analysis.en1993_resistance import compression_resistance
from anvilate.analysis.en1993_buckling import (
    EuropeanBucklingCurve, flexural_buckling_resistance,
)
from anvilate.units import Quantity

Q = Quantity.parse
section, web, flange = rolled_i_section_class(
    height=Q("340 mm"), width=Q("300 mm"), web_thickness=Q("12 mm"),
    flange_thickness=Q("21.5 mm"), root_radius=Q("27 mm"),
    yield_strength=Q("355 MPa"), stress=PartStress.COMPRESSION,
)                                                        # class 1, web and flange alike
compression_resistance(area=Q("170.9 cm^2"), yield_strength=Q("355 MPa"),
                       partial_factor_m0=1.0)            # N_c,Rd = 6066.9 kN
flexural_buckling_resistance(
    area=Q("170.9 cm^2"), yield_strength=Q("355 MPa"), partial_factor_m1=1.0,
    slenderness=0.75, curve=EuropeanBucklingCurve.C,
)                                                        # N_b,Rd = 4207.6 kN
```

Buckling takes 30.6% off what the cross-section could carry, and the curve is the design
decision: at a slenderness of 1.0 curve a₀ keeps 0.725 of the squash load and curve d keeps
0.467 — **55% apart** on the same member. Two worked examples are in
[`examples/eurocode_section_classification.py`](../examples/eurocode_section_classification.py),
[`examples/eurocode_beam_column_resistance.py`](../examples/eurocode_beam_column_resistance.py)
and [`examples/eurocode_member_buckling.py`](../examples/eurocode_member_buckling.py).

## Which numbers are yours

| | Who supplies it |
| --- | --- |
| **γ_M0, γ_M1, γ_M2** | **Yours, every time.** They are nationally determined parameters and have **no defaults anywhere in this pack**. A partial factor that defaults silently is the one number in a resistance nobody notices is wrong. Note that §6.2's cross-section resistances take γ_M0 and §6.3's buckling resistances take γ_M1: a National Annex may set them apart. Declare them once with an [annex](#the-annex-declared-once) rather than retyping them. |
| **The buckling curve** | Yours. Which of the five curves a member takes depends on its section, grade, fabrication and buckling plane — the standard's Table 6.2, which is not bundled. What *is* bundled is each curve's imperfection factor, which the source prints as a list rather than a table. |
| **α, ψ, k_σ** | Yours, under combined bending and compression. They describe a stress distribution you computed, and the standard's own commentary says the combined case needs the neutral-axis position. Each is refused by name rather than defaulted. |
| **M_cr** | Yours. EN 1993-1-1 does not give the elastic critical moment: it depends on the support conditions, the moment diagram and where the load acts relative to the shear centre, through C₁, C₂ and k factors from the literature. |
| **λ̄_LT,0 and β** | Yours, for the §6.3.2.3 rolled-section method. The source recommends 0.4 as a maximum and 0.75 as a minimum; the recommendation is stated, not applied. |
| **The modulus** | Yours to supply, but the **class chooses which one**: W_pl for class 1 and 2, W_el,min for class 3, W_eff,min for class 4. Handing `bending_resistance` the wrong one for the class is refused, because W_pl for a class 3 section reports a plastic moment the section buckles before reaching. |
| N_cr | Computed, by `anvilate.analysis.column.euler_buckling_load`, which is already π²EI/(KL)². |
| ε, H_f, R_μ, χ, χ_LT, ρ | Computed, from the clause. |

## A member carrying compression and bending

A column with a moment on it is not a column. EN 1993-1-1 §6.3.3 couples the two through
four interaction factors and writes two inequalities, one per buckling axis — and which one
governs is not predictable from the member. Of the source's two worked beam-columns, the
IPE 360 column is governed about **z** (0.88 against 0.57) and the RHS 200x150x8 about **y**
(0.90 against 0.72). Checking one and assuming the other follows gets one of them wrong.

**Which method is yours to declare.** The standard gives two alternative sets of interaction
factors — Annex A (Method 1) and Annex B (Method 2) — developed by different groups, and
they disagree; on that hollow section the source finds Method 2 the less conservative. This
pack carries **Method 2 only**, and asking for Method 1 refuses rather than handing back
Method 2's numbers under the other name. There is no default.

**The one trap worth knowing.** `k_yy`'s bound is a ceiling and `k_zy`'s is a floor. The
expressions look alike, and on the source's own column the difference is a sixth of a
percent — unbounded `k_zy` is 0.9646 and its floor is 0.9660, so the floor governs. Taken
the wrong way the second inequality comes out 0.8773 instead of 0.8782, which is not a
difference anyone would notice. The two bounds coincide at a slenderness of 1.0 and separate
either side of it.

A **minor-axis moment** is carried too: `k_zz = C_mz·[1 + (2·λ̄_z − 0.6)·n_z] ≤ C_mz·(1 +
1.4·n_z)` and `k_yz = 0.6·k_zz` for a class 1 or 2 section, and its term enters both
inequalities with no χ_LT (lateral-torsional buckling does not reduce minor-axis bending).
These two come from SCI P364 Example 11, since the JRC report works only uniaxial members.

For a **class 3 or 4 section**, `k_yy` and `k_zy` read Annex B's elastic column instead:
`k_yy = C_my·[1 + 0.6·λ̄_y·n_y] ≤ C_my·(1 + 0.6·n_y)`, and `k_zy` with half the class 1/2
numerator. Both are read from SCI P364 Example 12, a class 3 member worked end to end.
`k_zz` and `k_yz` stay class 1 and 2 only — no class 3/4 worked example here exercises the
minor-axis pair.

**Where it refuses**, because the source does not state it and this pack does not ship a
clause it has not read: `k_zz` and `k_yz` for class 3 and 4 sections; `k_zy` below a
slenderness of 0.4, where Table B.2 branches; and `k_zy` for a member not susceptible to
torsional deformation, except the one allowance the source works — a rectangular hollow
section in compression and uniaxial major-axis bending may take `k_zy` = 0, which makes the
second inequality a pure flexural-buckling check.

Whether a member is susceptible to torsional deformation is a declaration too. It turns on
restraint, not on the cross-section: the same open I section is susceptible unrestrained and
may be taken as not susceptible when it is restrained torsionally and laterally along its
length.

## Bolted connections, by category

EN 1993-1-8 does not have *a* way to design a bolted connection; it has five, and the five
ask for different checks. Category A lets the plies slip into bearing and checks shear and
bearing. B and C preload the bolts and forbid slip — B at the serviceability limit state, C
at the ultimate one, and C does not require the shear check that B does. D and E are tension
connections. So the category is a declaration with no default, and `category_requirements`
says what each one asks for.

**Slip resistance reads a declared slip factor.** μ belongs to the *friction surface*, not
to the bolt: Table 3.7's four classes run 0.5 down to 0.2, so the same steel and the same
bolts give a **2.5x** range depending on surface preparation alone. The hole is a second
lever, costing up to 37%, and its ordering is not intuition's — a short slot parallel to the
load (k_s = 0.76) is worth more than a long slot perpendicular to it (0.70). An applied
tension relieves the preload at 0.8 per unit, and once it has spent the whole clamp the
connection has lost its mechanism, which refuses rather than returning zero.

**Three places where the source disagrees with itself**, each recorded rather than smoothed
over, because picking a reading silently would be asserting a judgement the pack never
showed:

| What | The table says | Its worked example does | This pack |
| --- | --- | --- | --- |
| α_v for a class 6.8 bolt | 0.5 | 0.6 | follows the table (117.6 kN, not 141.1) |
| f_ub/f_u denominator | — | prints 360, computes with 510 | 510, which is S355's f_u |
| k_1 for an inner bolt | 1.4·e₂/d₀ − 1.7 | 2.8·e₂/d₀ − 1.7 | **refuses** — they differ by 5x |

**The category and the bolt class are one declaration.** Categories B, C and E preload
their bolts (Table 3.2), and only classes 8.8 and 10.9 are tightened to a controlled
preload — so the pair is a check, and `preloadable_class_for_category` is the only function
here that needs both halves. It was the gap this pack had: `preload_force` refuses a class
that is not preloaded, which covers the caller who asks for the preload, and left the one
who brings a figure from a torque-tension test or a supplier and declares category C with
class 4.6 bolts. A resistance came back, and nothing in it was a slip resistance.
`slip_resistance` now takes the class alongside the category for that reason: the preload
is a force, and a force says nothing about the bolt it came from.

**Where it refuses** otherwise: a preload on any class but 8.8 and 10.9, a slip resistance
for a category that has no slip check, a preloaded category declared with a bolt that is
never preloaded, and a tension that relieves the entire clamp. The
group-of-fasteners rule and the long-joint reduction are not carried — they are properties
of a joint layout this module does not model.

## A beam on a card

`anvilate.packs.eurocode` screens a bundled IPE, HEA, HEB, HEM, UB or UC as the `eurocode_beam`
element. It takes design effects, so each check passes at a factor of one.

```python
from anvilate.packs.eurocode import EurocodeBeam, screen_eurocode_beam
from anvilate.units import Quantity

Q = Quantity.parse
card = screen_eurocode_beam(EurocodeBeam(
    name="B1", profile="IPE 400", yield_strength=Q("355 MPa"),
    design_moment=Q("120 kN*m"), design_shear=Q("150 kN"),
    shear_area=Q("42.69 cm^2"), critical_moment=Q("164.7 kN*m"),
))
```

The same beam ships as a runnable spec — `anvilate check examples/eurocode_beam.spec.yaml` —
which reads its f_y from grade S355 at the flange rather than stating it outright.

| Entry | Clause of EN 1993-1-1:2005 | Worth knowing |
| --- | --- | --- |
| section class | 5.5.2(6), Table 5.2 | it chooses W_pl or W_el: HEA 260, 280 and 300 are class 3 in S355 |
| shear | 6.2.6 | uses the A_v you declare |
| bending | 6.2.5 and 6.2.8 | reduced above half V_pl,Rd; a class 3 section there is not evaluated |
| lateral-torsional buckling | 6.3.2.2, the general method | not evaluated without M_cr, unless the beam is declared `continuously_restrained` |

γ_M0 and γ_M1 are the recommended values unless you override them with an `annex_source`.
The entries say which were used. No annex is inferred. A steel above S460, or a section that
is not bundled, is refused. Deflection, web bearing, shear buckling, minor-axis bending,
axial force and torsion are not checked.

## A hollow section on a card

`anvilate.packs.eurocode` screens a bundled EN 10210 circular, square or rectangular hollow
section as the `eurocode_hollow_section` element. A closed section does not buckle laterally,
so there is no critical moment to declare and no lateral-torsional check.

```python
from anvilate.packs.eurocode import EurocodeHollowSection, screen_eurocode_hollow_section
from anvilate.units import Quantity

Q = Quantity.parse
card = screen_eurocode_hollow_section(EurocodeHollowSection(
    name="H1", profile="CHS 219.1 / 16", grade="S355",
    design_moment=Q("120 kN*m"), design_shear=Q("150 kN"),
))
```

| Entry | Clause of EN 1993-1-1:2005 | Worth knowing |
| --- | --- | --- |
| section class | 5.5.2(6), Table 5.2 | a tube is read from d/t (limits in ε²); a box from the governing of its two walls. A class 4 section is not evaluated |
| shear | 6.2.6(3) | A_v is derived from the section — 2·A/π for a tube, A·h/(b+h) for a box — not declared |
| bending | 6.2.5 | W_pl for class 1–2, W_el for class 3. Above half V_pl,Rd the section's high-shear reduction is not carried, so bending is not evaluated |

The steel is either a raw `yield_strength` or a `grade`, read from Table 3.1 at the section's
wall thickness. The same partial-factor and S460 rules as the beam apply.
[`examples/eurocode_hollow_section.py`](../examples/eurocode_hollow_section.py) screens a CHS
and reproduces eurocodeapplied.com's published S235 resistances for it exactly, then screens an
SHS as a box.

## A column on a card

`anvilate.packs.eurocode` screens a bundled IPE, HEA, HEB, HEM, UB or UC as a compressed member — the
`eurocode_column` element. You declare the axial force and the two buckling lengths (`k·L` for
the end restraints, which EN 1993-1-1 gives no formula for); the screen does the buckling.

```python
from anvilate.packs.eurocode import EurocodeColumn, screen_eurocode_column
from anvilate.units import Quantity

Q = Quantity.parse
card = screen_eurocode_column(EurocodeColumn(
    name="C1", profile="HEB 340", yield_strength=Q("355 MPa"),
    design_axial=Q("3000 kN"),
    buckling_length_major=Q("6 m"), buckling_length_minor=Q("4 m"),
))
```

| Entry | Clause of EN 1993-1-1:2005 | Worth knowing |
| --- | --- | --- |
| section class | 5.5.2(6), Table 5.2 | a strut is classified in uniform compression, a beam-column's web under its combined axial-and-bending stress. A class 4 section is not evaluated |
| compression | 6.2.4 | the cross-section squash load N_c,Rd = A·f_y/γ_M0 |
| major-axis (y-y) buckling | 6.3.1, Table 6.2 | the curve is read from the section's h/b, flange thickness and grade |
| minor-axis (z-z) buckling | 6.3.1, Table 6.2 | always one curve weaker than y-y, so usually the governing check |

Declare a `design_major_moment` and the member becomes a **beam-column**: it is screened to
§6.3.3's interaction (Eqs 6.61 and 6.62, Annex B Method 2) in place of the pure-buckling
entries, each a utilisation that must stay at most 1. It then also takes a `critical_moment`
(for χ_LT) and the `c_my` and `c_mlt` moment factors from the moment diagram (Table B.3). Add
a `design_minor_moment` (with its `c_mz`) and the member is screened **biaxially**: the M_z
term k_yz·M_z / k_zz·M_z enters both inequalities, M_z,Rk taken on the weak-axis plastic
modulus W_pl,z. The web is classified under its **combined axial-and-bending
stress** (Table 5.2's α- and ψ-based limits), which is less onerous than the pure compression
a strut sees — so a slender-web section that is class 4 as a strut can be class 1 or 2 with a
moment on it, and then it screens. A **class 3** member screens too: M_y,Rk is taken on the
elastic modulus W_el,y (§6.2.5(2)) and k_yy and k_zy read Annex B's elastic column. What is
reported not evaluated is a **class 3 member with a minor-axis moment** (k_zz and k_yz are
carried for class 1 and 2 only) and a **class 4** member (an effective cross-section,
§6.2.5.3, is not carried). A torsional or flexural-torsional mode is the caller's to rule out. The buckling and interaction resistances take γ_M1, the cross-section compression
one γ_M0. [`examples/eurocode_beam_column.py`](../examples/eurocode_beam_column.py) screens
one IPE 360 twice, light then heavy in axial, to show the web crossing from class 1 to class
3 and the bending resistance switching from W_pl to W_el with it.

## Fillet welds, by the declared method

EN 1993-1-8 gives two methods, and `fillet_weld_utilisations` takes one as a required
argument. Both read the same three stresses on the throat, which
`fillet_weld_throat_components` resolves for an equal-leg weld.

| Method | Checks | Along the weld | Square across it |
| --- | --- | --- | --- |
| Directional, §4.5.3.2 | √(σ⊥² + 3(τ⊥² + τ∥²)) ≤ f_u/(β_w·γ_M2) **and** σ⊥ ≤ 0.9·f_u/γ_M2 | same | 1.22x stronger |
| Simplified, §4.5.3.3 | the resultant ≤ f_u/(√3·β_w·γ_M2) | same | — |

The directional check returns a utilisation for each inequality, and both must be at most 1.
The second can fail alone: S235 at σ⊥ = 288 MPa with no shear reads 0.80 and 1.11. β_w rises
with the grade and divides, so an S420 weld can be weaker than the same weld on S355.
[`examples/eurocode_fillet_weld.py`](../examples/eurocode_fillet_weld.py) works all three.

**Where the sources disagree.** The JRC report prints the second limit without its 0.9.
Gresnigt (Eurosteel 2014), who names the clause, and Dlubal's article 001469 both print it
with the 0.9. The pack uses 0.9, which is also the smaller limit. No source works a number
through that inequality. Both strengths in Gresnigt's Table 1 replay for every grade up to
S460. Its full-strength throats do too, except S420's: it prints 0.75t where its own column
gives 0.714t.

**What a pass does not cover:** minimum throat, minimum and effective length, and the
long-lap reduction. None has been read from a source, so the length you give must already be
the effective one. Grades above S460 refuse.

## A channel, and why it gets properties but no card

`UPE 120` through `UPE 400` carry their published single-channel section properties: both
second moments, both elastic section moduli, the shear area `A_vz`, the torsion and warping
constants, and the centroid's distance from the outer face of the web. Read them from the
channel table:

```python
from anvilate.standards import default_en_channel_table

upe = default_en_channel_table().get("UPE 200")
print(upe.second_moment_strong.quantity)   # 1909 cm^4
print(upe.centroid_offset.quantity)        # 25.6 mm
print(upe.second_moment_strong.citation.source)
```

Asking the same channel for a cross-section is refused, and that is the point:

```python
upe.section()
# RefusalError: UPE 200 is singly symmetric: its centroid and its shear centre are
# different points, so a moment in the plane of the centroid twists it ...
```

A channel is not the section a symmetric screen would take it for. `resolve_profile` hands
the beam and column screens a section that bends about its strong axis; a channel bent in
the plane of its centroid also twists, and a section object built from these properties
would be screened for bending alone with the torsion nowhere in the card. The properties
table says the same thing from the other end: its plastic modulus "applies only if two or
more channels are combined in such a way to form a doubly symmetric cross-section", so no
plastic modulus is bundled for a single channel at all.

What a channel is for here is a member whose properties you need — a schedule, a weight, a
stiffness, a paired section you assemble yourself. What is still missing before a channel
gets a card of its own is the torsion, not the numbers.

`UPN 100` through `UPN 400` carry the same properties, from the same publication's taper
flange page. Two of their printed figures disagree with their own rows, and both are
recorded rather than smoothed: `UPN 320`'s i_y is printed 12,1 cm where sqrt(I_y/A) is
11,97, and `UPN 400`'s W_el.z is printed 102 cm^3 where I_z/(b - y_s) is 101,3.
ArcelorMittal's Orange Book prints the same two figures, so neither is a transcription slip
here -- and in both cases the stored values are the ones confirmed by a second identity.

The radius those tables give is the manufacturer's, not the standard's, and it carries that
condition in its own citation: flange and web radii "vary from manufacturer to manufacturer
and are therefore not specified in accordance with EN 10365", and one so specified is
"intended solely for the calculation of nominal values for static properties and must not
be used for any other purpose". Detail a cope or a weld access hole from somewhere else.

**Every rolled size now carries properties.** The publication above tabulates UPE 120-400
and UPN 100-400 except `UPN 380`, a size EN 10365 lists and that producer does not roll. The
six it misses — `UPE 80`, `UPE 100`, `UPN 50`, `UPN 65`, `UPN 80` and `UPN 380` — read theirs
from a third publication, ArcelorMittal's Orange Book, and cite the table of their own
family. They carry six properties where their siblings carry nine, and the three missing
ones were dropped under one rule rather than judged size by size: **a column comes only if
the sizes both publications tabulate confirm it.** Over the fifteen shared UPN sizes 200 of
220 comparable cells agree within 1%, and over the thirteen shared UPE sizes 162 of 168 —
and in both families the cells that disagree are the *same two columns*, which is what makes
this a property of the columns and not of the sizes. `A_vz` is not in those tables at all.

The two rejected columns are worth naming, because one of them is a trap:

- **`W_el.z`** is printed to whole cm³ — "6", "5", "4" for the small sizes — which the same
  row's own `I_z` denies by up to 6%. Over the shared sizes the gap is always under one
  printed digit, the signature of rounding rather than of a different quantity, and that is
  exactly why it cannot be read as a value.
- **the "Distance e0" column is not the centroid offset** its position in the table
  suggests. Over the shared UPN sizes it runs 8% to 19% *above* the centroid offset the
  other publication prints, growing with the section, and a rectangles-and-flanges
  calculation of the centroid lands on the other one (`UPN 400`: 28.0 mm computed, 26.5
  printed, 31.6 for e0). The source's own footnote then says it outright: "e0 Is the
  distance from the centre of the web to the shear centre."

So it is carried as what it is:

```python
upn = default_en_channel_table().get("UPN 400")
print(upn.centroid_offset.quantity)        # 26.5 mm, from the web's OUTER FACE
print(upn.shear_centre_offset.quantity)    # 31.6 mm, from the web's CENTRE
```

Mind the datums — they differ by half a web thickness, 7 mm on that section, 26% of its
centroid offset — and each citation states its own. All 32 sizes that publication covers now
carry the shear centre, which is the input a channel's torsion needs, and which is the thing
still missing before a channel gets a card of its own.

## A British universal beam on the same card

EN 10365 holds the British universal beams and columns beside the continental IPE and HE
series, and EN 1993-1-1 screens them the same way, so `UB 457x191x82` and `UC 254x254x73`
go on a card exactly as `IPE 300` does:

```python
from anvilate.packs.eurocode import EurocodeBeam, screen_eurocode_beam
from anvilate.units import Quantity

card = screen_eurocode_beam(
    EurocodeBeam(
        name="B1",
        profile="UB 457x191x82",     # or "ub 457 x 191 x 82"
        grade="S355",
        design_moment=Quantity.parse("300 kN*m"),
        design_shear=Quantity.parse("250 kN"),
    )
)
```

Two things were needed before that worked, and both are worth knowing.

**The root radius is the producer's, not the standard's.** EN 10365 tabulates the depth,
the flange, the two thicknesses, the area and the mass -- and not r, which varies between
producers. A rolled I is not three rectangles: its four root fillets are 4% of an IPE 200's
area and they move both second moments, so without a radius there is no section to screen.
Each size's radius is therefore read from a producer's own dimensions-and-properties
datasheet, cited to that datasheet rather than to the standard, and checked: the bundled
dimensions plus that radius reproduce the datasheet's own I_y and I_z to the last digit it
prints, in 225 of 232 comparisons. The other seven are on the two deepest UB families,
where the standard's depth and the datasheet's differ by 0.1 to 0.3 mm, and each is bounded
in the test rather than absorbed into a wider band.

A size no bundled datasheet covers has no radius, and refuses rather than guessing one:
`UB 356x127x33`, `UB 356x127x39`, `UB 914x305x238`, the UB 914x305 sizes above 425 kg/m,
`UB 1016x305x438`, and the UC 356x406 sizes above 463 kg/m. The refusal names the lever --
`element_params.profile` -- so a card gets a gap, not a number.

**The area is the standard's, not the geometry's.** For most sizes the two agree to 0.4%,
but for a dozen of them the nominal dimensions plus four fillets come out heavy: on
`UC 254x254x73` the geometry gives 95.2 cm^2 where EN 10365 tabulates 93.1, a gap of 2.2%.
There the geometry is what disagrees with the mass. The tabulated area times steel's
density reproduces the tabulated mass per metre to 0.05%; the geometric area runs up to
2.2% above it. An area 2% high is a compression capacity 2% high, so a universal section
carries its tabulated area and the screens read that, while the second moments -- which the
publisher's own columns confirm -- stay the geometry's.

Nothing changed for the continental profiles: an IPE, HEA, HEB or HEM carries no tabulated
area, because there the geometry reproduces the standard's to 0.03%.

## An angle, and the model it replaces

`L 25x25x3` through `L 300x300x35` — 192 rolled equal-leg sizes — resolve offline with
every property published, not computed:

```python
from anvilate.standards import resolve_profile

angle = resolve_profile("L 100x100x10")       # or "l 100 x 100 x 10"
section = angle.section()
print(section.second_moment.to("cm^4"))            # 177 cm^4, as published
print(section.least_radius_of_gyration.to("cm"))   # 1.95 cm, about the minor principal axis
print(angle.citations()["minor_principal_second_moment"].source)
```

An angle has no axis of symmetry but the diagonal, so its principal axes lie across its
legs, and the axis it buckles about is neither of them. That axis is why the table is
bundled rather than derived. `CrossSection.angle` builds two sharp rectangles, and against
these 192 rows it reads the geometric second moment **0.5% to 4.7% high — high on every one
of them**, because a sharp corner has no heel fillet and no toe radius. A second moment read
high is capacity a bending check would spend. The sharp model stays where it is needed, for
a section nobody tabulates, and its bound is now stated for this population as well as for
the AISC rows it was first anchored on; where a published row exists, the published row is
what a screen reads. The one property the geometry settles exactly is the axis orientation:
`tan(α)` is 1 for every equal angle, which the model gets to the last digit.

Three identities hold each row to itself, and they are what caught the one bad cell in the
source: the trace of the inertia tensor is the same on both pairs of axes
(`I_u + I_v = 2·I_y` for equal legs), `W_el.y` is `I_y/(h − c)`, and `i = √(I/A)` on all
three axes. `L 200x200x16`'s first publisher prints `I_y = 2,430 cm⁴`, which the rest of its
own row denies three times over — `i_y` 6.16 cm gives 2,345, `W_el.y` 162 cm³ gives 2,346,
and `(I_u + I_v)/2` is 2,350. A second publisher prints 2,342 in a row that is consistent
throughout, so that row is read from the second publisher and cites it. Over the 12 sizes
both publishers cover, 91 of 96 cells agree within 0.6%.

Two printed masses disagree with their own printed areas — `L 110x110x14` (23.3 kg/m where
29.0 cm² of steel is 22.8) and `L 100x100x18` (26.2 where 32.9 cm² is 25.8). In both the
area is the figure the row's own `I_y/i_y²` confirms, so the area is what a screen uses and
the mass is kept as printed, named rather than quietly recomputed. Unequal angles are not
bundled: `L 150x90x10` still refuses.

## An unequal angle, and the axis nobody can derive

```python
from anvilate.standards import resolve_profile

angle = resolve_profile("L 200x100x12")
section = angle.section()
print(section.principal_axis_tangent)                 # 0.262, as published
print(section.least_radius_of_gyration.to("cm"))      # 2.14 cm, about the minor axis
```

35 rolled unequal sizes, `L 100x65x7` to `L 250x90x16`, resolve offline. The equal-angle
table above is bundled because a sharp-cornered model reads the magnitudes high. This one is
bundled for a different reason: the **axis**.

An equal angle's principal axes are its diagonals, at 45° to both legs, which geometry
settles exactly — the sharp model gets `tan(α)` right to the last digit. An unequal angle's
are neither a leg nor the diagonal, and the axis it buckles about is the minor principal
one, so the orientation is part of the answer. Against these 35 rows the sharp model reads
`tan(α)` 0.5% to 3.1% high and the minor principal second moment up to 4.4% high — high on
34 of the 35 — while holding the geometric second moment to 1.1% and the area to 1.3%. The
error moved from the magnitudes to the axis, which is where a strut check spends it.

Four identities hold each row to itself, and two of them are the only check there is on the
published angle: rotating the principal moments back through α has to reproduce both
geometric second moments. One of those two does all the work. A `tan(α)` 5% out moves the
**weak-axis** rotation by at least 2.5% on every row, and the strong-axis one by as little
as 0.014% — near α ≈ 8° `I_y` sits at a stationary point of the rotation, so it cannot see
the error at all. The trace identity (`I_u + I_v = I_y + I_z`) has no α in it and never
could.

Two publishers: 32 rows from the Orange Book, and three sizes (`L 200x150x12`, `15`, `18`)
that only British Steel rolls, each citing it in its own row. Over the three sizes both
tabulate, **all 45 compared cells agree within 0.6%** — so unlike the equal angles, neither
table is correcting the other here. That comparison is a record of the extraction, not a
claim a test can re-check: one value is bundled per cell, the British Steel one for these
three sizes, so the Orange Book figures it was compared against are not in the repository.
The band on the sharp model above is checked against all 192 rows, because both sides of
that one are here.

What is deliberately absent is every radius of gyration. 47 of the Orange Book's 128 `i`
cells differ from `√(I/A)` — on that row's own `I` and `A`, which the four identities
confirm — by more than their printed precision allows; the worst is `i_z` for
`L 110x70x10`, printed `2.00` against 1.951. The pattern is a two-significant-figure value
padded to two decimals. A radius of gyration is arithmetic from figures that are bundled, so
anvilate computes it rather than reading it. The back-to-back pairs are not here either:
that is an assembly, not a section.

## What the pack is checked against

Classification, resistance and buckling are read from a public document, and they are checked
against that document's own worked answers. `tests/test_en1993_golden.py` is the index of those answers:
one row per figure the report prints, naming the section it comes from, held to the number
of decimal places that section prints it to. There are 32, spread across classification,
resistance and buckling, and a reviewer asking what the pack is anchored on can read that
one table.

The tolerance on each row is derived from the printed precision rather than chosen, so a row
cannot be made to pass by widening its band — the band is a claim about what the source
prints, and a separate test checks that claim.

Two things the corpus deliberately does not do. Every row is the **2005** edition: the report
predates EN 1993-1-1:2022, and no public document reproduces the newer clauses, so the pack
makes no claim about them. And a worked χ printed to two decimals cannot pin the buckling
curve's imperfection factor to the two decimals its own table publishes — shifting curve C's
α from 0,49 to 0,50 leaves the printed answer untouched. So the five curve constants are
pinned by value against Table 6.1 directly, and the corpus records that this is where that
job is done.

## The annex, declared once

The partial factors and the two parameters of the §6.3.2.3 method are nationally determined.
`recommended_annex()` carries EN 1993-1-1's own values with their citation —
γ_M0 = 1.00, γ_M1 = 1.00, γ_M2 = 1.25, λ_LT,0 recommended as a **maximum** of 0.40 and β as a
**minimum** of 0.75 — and `national_annex` replaces any of them with a member state's:

```python
from anvilate.analysis.en1993_resistance import (
    NationalParameter, national_annex, recommended_annex,
)

annex = national_annex("UK National Annex to BS EN 1993-1-1", overrides=[
    (NationalParameter.GAMMA_M2, 1.10, "NA.2.2 of the UK National Annex"),
])
annex.overridden              # (GAMMA_M2,) — what the state chose
annex.gamma_m0, annex.gamma_m2  # 1.0, 1.1
```

**Every override needs its own citation.** A partial factor differing from the
recommendation is exactly the number a reviewer has to be able to trace, and an uncited one
is a number nobody can check. Parameters you do not override keep the recommendation and
stay marked as such, so the annex is always complete and `overridden` says precisely what
changed.

A value outside the bound the recommendation states — a λ_LT,0 above 0.40, a β below 0.75 —
is **reported, not refused**: `outside_recommendation` names it. A National Annex is
entitled to choose outside the recommendation, and the honest thing is to let you see that
it did rather than enforce a bound the standard frames as advice. A γ below 1 *is* refused,
because it divides a resistance.

Nothing reaches for an annex on its own. The resistances still take their factors as
arguments with no defaults, because a design is worked under one jurisdiction's annex and
the pack cannot know which. What this removes is the retyping, not the decision.

## Where it refuses rather than answers

- An **outstand flange asked for a bending-only class**. Table 5.2 gives it a compression
  column and a combined column and no bending-only column; an outstand with a tension edge
  *is* the combined case. Inventing the missing column would be writing a limit the standard
  does not have.
- **Two moduli at once**, or the wrong one for the class.
- **A net-section tension resistance declared halfway.** `net_area`, `ultimate_strength` and
  `partial_factor_m2` go together or not at all: computing none of them would report the
  gross section as the member's resistance.
- **A partial factor below 1**, which would report more than the characteristic value.

## Three things worth knowing before you use it

**A tube's limits go as ε², not ε.** At S355 the class 3 limit is d/t ≤ 59.58, not ≤ 73.23.
Taking the coefficients on ε instead runs exactly one class optimistic across the whole
range — and a test at S235 cannot see it, because ε and ε² are both 1 there.

**The a ≤ 0.5 cap in §6.2.9.1(5) runs unconservative if you drop it.** A larger area ratio
gives a smaller divisor and a *larger* moment resistance, so an uncapped 0.55 reports
capacity the clause does not grant. The source's second worked beam-column is exactly that
case.

**The two lateral-torsional methods choose different curves from the same geometry.** A
rolled I with h/b ≤ 2 is curve *a* under the general method of §6.3.2.2 and curve *b* under
the alternative of §6.3.2.3. The alternative is the more generous in its working range but
carries a second cap, χ_LT ≤ 1/λ̄_LT², that the general method has no equivalent of. Which
method a design uses is declared, not inferred.

## The edition, and what is not here

This is **EN 1993-1-1:2005+A1:2014**. EN 1993-1-1:2022 could not be read from here, so
nothing in the pack answers a design basis pinning it — but what became of each clause the
pack cites is now registered, and `compare_editions("EN 1993-1-1:2005 6.2.6", "2022")`
answers from it. Nine entries cover the clauses this pack pins, including the one that
matters most for a screening answer: the maximum width-to-thickness ratios for internal
compression parts changed, so a section at a class boundary here can be the next class
there. The entries, their two legs and what they deliberately do not claim are in
[Standards effectivity](standards-effectivity.md#the-other-generation-where-no-publisher-compares-them).

The standard is copyrighted by CEN and is not bundled. The clauses, equations and the
limits of Table 5.2 are read from
[*Eurocodes: Background and Applications — Design of Steel Buildings*](https://orbi.uliege.be/bitstream/2268/194798/1/Eurocodes%20Background&applications%20design%20of%20steel%20buildings.pdf),
the European Commission's JRC report from its 2014 Brussels workshop, whose tables state
that they reproduce the standard's. Nine worked results from that report are replayed in the
tests, down to their intermediate ratios — including where the report's own rounding of
λ̄ → Φ → χ makes its printed answer differ from an unrounded one, which the tests state
rather than hide.

The fillet weld methods are read from Gresnigt's paper as well, which is linked in
`en1993_welds`. All the EN 1993-1-8 checks are the **2005** edition, and EN 1993-1-8:2024 has
not been read.

The nominal f_y and f_u are a grade's, by thickness: `anvilate.standards.default_steel_grade_table`
carries EN 1993-1-1 Table 3.1 for the hot-rolled grades S235-S460, where a 60 mm S355 flange
yields at 335 MPa, not 355. The beam screen takes `grade="S355"` instead of a raw
`yield_strength` and reads f_y at the profile's own flange thickness; the card says which grade
and thickness it read.

Where this pack and the AISC one answer the same failure, the pairing is recorded in the
limit-state registry and read out in
[`docs/api/shared-limit-states.txt`](api/shared-limit-states.txt): five phenomena are
answered in both, and the rest are screened in one code only — including this pack's
lateral-torsional buckling, which the AISC beam screen has no entry for. The page is read
off the registry, so it is the coverage claim rather than a description of one.

Not implemented: §6.3.3's Method 1 (Annex A), the beam screen on sections other than IPE, HEA,
HEB and HEM, and screens for anything but a beam. The beam's entries cite
EN 1993-1-1:2005, so a design basis can be compared against that edition. The screen does not
read the basis itself: under a basis pinning another edition, its entries still carry
verdicts, and the mismatch shows up only in the design-basis check.
