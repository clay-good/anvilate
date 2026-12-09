# Typed repair feedback

A scorecard says whether each check passed. Typed repair feedback says what to do
about the ones that did not — and flags the ones that passed by too much. All of
it is computed deterministically from the analysis library, never guessed.

Three pieces, all opt-in and backward compatible:

## Repair hints on a failing check

A failing check can carry a `RepairHint`: the governing parameter (by its stable
name), the direction that improves the margin, and — when the check has a paired
design inverse — the exact value that lands it at the required margin.

```python
from anvilate.scorecard import Direction, RepairHint, ScorecardEntry

# A design inverse solved for the sheave diameter that meets the allowable at SF 1.5.
hint = RepairHint.solved(
    "sheave_diameter", direction=Direction.INCREASE, value=509.3, unit="mm",
    provenance="minimum_sheave_diameter_for_bending_stress",
)
entry = ScorecardEntry.from_safety_factor(
    "wire bending over the sheave", computed=0.74, required=1.5, repair_hint=hint,
)
print(entry.repair_hint)   # increase sheave_diameter to 509.4 mm
```

The line says 509.4 for a solve of 509.3, and that is deliberate. `solved` stores the
value a part in 10^12 past the boundary so it cannot land on the failing side of a float
comparison, and a line is written on the side its direction needs: the last significant
figure steps up rather than back onto the solve. Applying the nearest four figures instead
left 118 of the 315 repairs the corpus produces still failing.

When no inverse exists but the check is monotonic in a known parameter, use
`RepairHint.directional(...)`: it names the parameter and direction and omits the
value rather than inventing one. A hint only rides on a `FAIL` entry — it is
dropped from a passing check even if you pass one.

### Which field to apply

A hint carries two numbers, and they answer different questions.

| Field | What it is | Use it for |
|---|---|---|
| `corrective_value` | the solve, plus a part in 10^12 | re-solving, comparing hints, anything arithmetic |
| `applied_value` | the figure every rendering writes | **writing into a document** |

`corrective_value` is 36.000000000036, which is the number the hint is correct about and
not a number that belongs in a drawing. `applied_value` is 36.01: four significant figures,
stepped onto the side the direction needs. Both are in `unit`, and both serialise, so an
agent reading the JSON over MCP is told which figure to write rather than left to round the
other one — rounding it to the nearest four figures is below the solve half the time.

Repair turns from a search into a single solve: apply `hint.corrective_value` and
the forward check lands at the required margin — and passes. `RepairHint.solved`
places the value one part in 10^12 into the passing side rather than exactly on the
boundary, because a check passes on `computed >= required` and a screen re-run at a
corrective value recomputes its safety factor down a different arithmetic path than
the solve came up. Landing on the boundary leaves the verdict to float noise, and
that is not hypothetical: the base-plate hint solves t·√(required/SF), and the square
root left the repaired plate at a safety factor of 1.9999999999999996 against a
required 2.0 — the fix this library named was itself a `FAIL`. See
[`examples/sheave_repair_from_inverse.py`](../examples/sheave_repair_from_inverse.py).

### A provenance is a noun phrase, because the report supplies the article

The rendered line is `repair: increase free_length to 173.2 mm — from the solid length plus
the required multiple of the travel used`. The report writes `— from the `, so a provenance
that begins with its own article renders "from the the resistive half of the drop", and a
provenance that is a *sentence* renders "from the τ falls monotonically with wire diameter".
Both have shipped, both were found by reading an exported artifact rather than by any
assertion, and both are gated now — the second by the tell that a semicolon joins two
independent clauses and a noun phrase has no use for one.

### A hint has to be one you can act on

The inventory says *which* parameter each screen names. What it cannot say is whether the
hint a caller receives is usable, so every repair hint the suite builds is swept at session
end: it rides a `FAIL` and nothing else, its corrective value is a finite number, it says
where the value came from, and — the one that was wrong — **its unit is one this library can
parse**. A tooth count was labelled `teeth`, which is a word and not a unit, so a consumer
converting the value raised on a number that was otherwise correct. A dimensionless
value — a count, a ratio — carries no unit at all, which is what the luminaire count and the
isolator frequency ratio already did.

### The loop closes on the document, not only inside the inverse

Four properties of a hint are swept at session end, and a fifth is the one a caller cares
about: *acting on it works.* Each example spec has every numeric element parameter scaled
in turn until its card fails; the corrective value is read off the card, set in the
document, and the document screened again, and the check that failed has to stop failing.
Between the solve and the second verdict sit the screen's unit conversions, its margin, its
rounding and every other check that reads the same parameter, and none of that was held.
Removing the boundary nudge above fails it on three checks of the transmission shaft, which
is exactly the defect that nudge was added for.

The hint names the lever as the *screen's* parameter — `diameter`, not
`element_params.diameter` — because the same name is the argument of the analysis function
the screen calls. `next_steps` resolves it against the document when it has one (the lever
as written, then under `element_params`, `constraints` and `acceptance`), so the step a
caller receives names the path they edit. It also writes the value at four significant
figures *on the side the lever needs*: nearest-figure rounding published a solved
28.65188969577009 mm as `28.65 mm`, and setting the diameter to exactly that returned the
same FAIL from the step that called itself the repair. The hint's part-in-10^12 guard was
being given away by the rendering.

### Every screen records whether it has a lever

`docs/api/repair-levers.txt` holds the decision for all 119 public screens.
There are 63 levers across 37 of them, and 82 recorded as having none yet — each
figure gated against the file it describes. A screen without a lever is a gap someone
wrote down, not one nobody noticed: the same contract `design-inverses.txt` holds
over the inverses.

The 30 with none are classified in that file's header rather than left as a flat list:
a demand and an allowable both computed upstream (a stress is not a knob, and the geometry
that produced it is what the screen never saw), an aggregator whose card carries its
elements' hints, or a geometry whose knob is not a number — a section is a discrete choice
from a table, and a corrective value is a float.

That classification was wrong in five of its six hardest cases when it was first written,
because it was written from the screens' names. The concrete bearing, the bolted
connection and the column member were all filed as "no single knob" and all three turned
out to have one; three pressure-vessel screens were filed there when they take a
already-computed value. The file says so.

A third kind, `aggregated`, marks a screen that FORWARDS a lever rather than computing
one: `screen_structure` dispatches each member and concatenates their entries, so its ten
rows are its members', arriving unchanged. The label exempts those rows from the
wrong-value sweep below — the value belongs to the screen that computed it — and is itself
gated, because an `aggregated` row that names a parameter no other screen offers would be
a way of ducking that sweep.

**And every solved lever's value is swept.** These gates check that a lever is recorded and
that the screen builds it; they cannot check that anyone would notice if the number were
wrong, which is a solved hint's whole claim. So `RepairHint.solved` is made to return a
value 5% off — and 5% the other way, since a test asserting only "larger than before" would
survive one direction — and some test naming both the screen and the parameter has to fail.
It found two gaps the moment it was written: a screen wired with no test at all, and an
aggregator whose pass-through nothing checked.

The gate reads it both directions. A recorded lever must actually be constructed by
that screen (resolved through the module's own call graph, because the hint is usually
built in a helper the screen calls), every lever a screen constructs must be recorded,
the `solved`/`directional` kind must match the classmethod used, and the parameter must
be a keyword argument of the screen or a field of a model it takes — walked through
lists and unions, so `screen_structure`'s levers resolve to the member models a caller
actually sets.

### Declaring a lever, and when not to

A direction is a claim about the check's behavior, so it is declared only where it
holds. The geotechnical pack is the worked case:

| Screen | Check | Lever | Kind |
| --- | --- | --- | --- |
| `screen_retaining_wall` | overturning, sliding | `vertical_load` ↑ | solved — both factors are linear in V |
| `screen_driven_pile` | pile capacity | `length` ↑ | solved — shaft friction is linear in L, end bearing fixed |
| `screen_shallow_footing` | bearing capacity | `width` ↑ | directional — B also enters q_ult, so no closed form |
| `screen_infinite_slope` | slope stability | `pore_pressure` ↓ | solved — FS is linear in u (drainage) |
| `screen_infinite_slope` | slope stability | `slope_angle` ↓ | directional, **below 45° only** |

The pressure-vessel check is the other worked case, and it shows what a solved hint
owes the reader:

| Screen | Check | Lever | Kind |
| --- | --- | --- | --- |
| `asme_b313_pressure_scorecard` | straight-pipe pressure | `nominal_wall` ↑ | solved — the B31.3 wall inverse, grossed back up |
| `isolation_scorecard` | isolator transmissibility | `frequency_ratio` ↑ | solved — the DAMPED transmissibility inverse |
| `junction_temperature_scorecard` | junction temperature rise | `thermal_resistance` ↓ | solved — `heatsink_thermal_resistance_required` |
| `screen_ventilation` | outdoor air, air changes | `provided_outdoor_airflow` ↑ | solved — both, and they ask different amounts |
| `screen_shear_plate` | shear yielding / shear rupture | `gross_shear_area` ↑ / `net_shear_area` ↑ | solved — a different area per limit state |
| `screen_tension_member` | gross yielding / net rupture | `gross_area` ↑ / `net_area` ↑ | solved — a different area per limit state |
| `screen_welded_connection` | throat shear | `leg_size` ↑ | solved — `fillet_weld_leg_for_load` |
| `screen_gusset_plate` | block shear | `net_shear_area` ↑ | solved — holding the tension area the bolt gauge fixes |
| `screen_feeder` | voltage drop | `conductor_area` ↑ | solved — the resistive half only, **and sometimes not at all** |
| `screen_feeder` | conductor ampacity | `conductor_ampacity` ↑ | solved — the line current at the margin |
| `screen_pipe_run` | head budget | `available_head` ↑ | solved — the loss the pipe consumes |
| `screen_masonry_wall` | axial, combined | `axial_stress` ↓ | solved — two answers, and the unity one can run out |
| `screen_lighting` | task illuminance | `luminaire_count` ↑ | solved — the least WHOLE count that reaches it |
| `screen_lighting` | lighting power density | `input_watts_per_luminaire` ↓ | solved — the lever the other check does not fight |
| `screen_pump_duty` | motor rating, NPSH | `motor_rating` ↑, `npsh_available` ↑ | solved — the duty's shaft power, the pump's required NPSH |
| `screen_noise_exposure` | noise dose | `exposure_duration` ↓ | solved — the permissible time at the combined level |
| `screen_cover_plate` | plate bending, flatness | `thickness` ↑ | solved — **twice**, at two different powers |
| `screen_concrete_bearing` | ACI confined bearing | `bearing_area` ↑ | solved — in whichever confinement branch the answer lands in |
| `screen_bolted_connection` | bolt shear / bearing / tear-out | `bolt_diameter` ↑ / `plate_thickness` ↑ / `edge_distance` ↑ | solved — three knobs, and the bolt fights the edge |
| `screen_column_member` | AISC §E3 buckling | `length` ↓ | **directional** — no closed inverse across the inelastic branch |
| `screen_shaft` | strength / fatigue / twist | `diameter` ↑ | solved — **three times**, at d³, d³ and d⁴, and they disagree |
| `screen_compression_spring` | coil shear / clearance / buckling | `wire_diameter` ↑ / `free_length` ↑ / `free_length` ↓ | **the same knob, opposite ways**: clearance wants a longer spring and buckling a shorter one |
| `screen_shaft_key` | key shear / side bearing | `key_length` ↑ | solved — a different length per limit state |
| `screen_rolling_bearing` | rating life / static capacity | `dynamic_load_rating` ↑ / `static_load_rating` ↑ | solved — the catalogue rating, because a bearing is selected and not machined |
| `screen_gear_mesh` | bending / pitting / contact ratio / undercut | `module` ↑ / `pressure_angle` ↓ / `pinion_teeth` ↑ | solved twice at two different powers, **directional** on the angle, and a whole count |

### A value, and the one you can buy

Two of the solved levers are not continuous. A module and a bolt diameter are bought, and
3.71 mm and 26.4 mm are neither of them a thing a supplier lists. The hint keeps the solved
value -- it is the least one that clears the check, and it is what the arithmetic says -- and
names what the standard lists beside it:

| lever | hint | and the catalogue |
| --- | --- | --- |
| `module` | `increase module to 3.711 mm` | `ISO 54:1996 series I lists 4 mm next` |
| `bolt_diameter` | `increase bolt_diameter to 26.43 mm` | `ISO 261 lists M27 next` |

And the step carries the sentence. A provenance was reaching the structured card and
nowhere in the step a caller acts on, so a journey that read *set module = 4.505 mm* was the
one place the catalogue could not be seen. Every solved step now ends with its hint's own
provenance:

    surface pitting fails; its inverse solves module = 4.505 mm (tooth-root bending asks
    3.711 mm) -- σ_c ∝ 1/m at a fixed pinion torque, solved at the margin; ISO 54:1996
    series I lists 5 mm next

A directional hint's provenance goes the same way, where it is the whole content of the
step: it says why no single value exists at all.

The screen reports rather than substitutes, because it cannot know the catalogue applies:
ISO 54 excepts the automotive field, a shop does cut a special module, and a bolted
connection detailed in inches must not be answered with an M-size. The bolt clause is
offered only where the *declared* diameter is itself a listed coarse thread -- that is how
the screen knows which catalogue the reader is in -- and only on the shear check, since both
bolt checks model a plain bar of the declared diameter and an M12's thread stress area is
84.3 mm² against a 12 mm bar's 113 mm². Past the end of either table the clause is dropped,
not clamped to the last row.

The check rates the wall a pipe can be *relied* on to have: the ordered wall less the
mill under-tolerance and the corrosion allowance. So the inverse's answer is not the
hint. `asme_b313_pipe_wall_thickness` gives the pressure-design wall the service
demands; the wall to *order* is that plus the corrosion allowance, all divided by
(1 − mill tolerance) — the same two deductions the check made, undone in the same
order. Naming the pressure-design wall would name a pipe that still fails, and a test
asserts exactly that.

The two plate rows are the case where the levers differ *between entries on one card*:
shear yielding is checked on the gross section and rupture through the holes, so a hint
that named one area for both would tell a detailer to grow the wrong thing — a wrong
answer, not a vague one.

The cover plate is the case where **one lever solves to two different numbers**. A plate's
peak stress goes as 1/t² and its centre deflection as 1/t³, so the bending check asks for
t·√(required/SF) and the flatness check for t·(δ/limit)^(1/3) — and the flatness one has no
safety factor to scale from at all, because a deflection check is a length against a
length. The cover needs the larger; a card publishing one would leave the other failing.

The two lighting rows are the case where the checks **pull in opposite directions on the
same knob**. Illuminance rises with the luminaire count and so does the power density, so a
card that answered both with the count would tell a designer to add fittings and remove
them. Each names the lever that is actually its own: a dim room needs more fittings, and an
over-budget install needs fittings that draw less for the same lumens. The count is also
the library's only **whole-number** lever — its inverse rounds up to the least count that
meets the margin, and `RepairHint.solved(..., whole=True)` skips the boundary nudge for it,
because 19.000000000019 luminaires is not an answer.

The feeder's drop row is the one where the lever can be **out of reach**. Only the
resistive half of ΔV = √3·I·(R·cosφ + X·sinφ) shrinks with the conductor; the reactance is
the run's geometry. On a reactive run the √3·I·X·sinφ term alone can exceed the whole
allowance, and then no conductor size fixes it — the answer is a different route,
power-factor correction, or a higher distribution voltage. The check keeps its `FAIL` and
offers **nothing**, because a lever that cannot reach is worse than silence. A test asserts
the ampacity hint on the same card is still there, so the silence reads as being about the
drop rather than about the card giving up.

The gusset row is the one where the solve is **not** a scaling. Block shear adds two
areas, `R_n = F_u·(0.6·A_nv + A_nt)`, so neither is the lever on its own and the tension
term does not scale with the shortfall: the answer is `A_nv = (SF·P/F_u − A_nt)/0.6`,
holding the tension plane's width, which the bolt gauge fixes. `A_nv·required/computed`
would be wrong, and by a lot.

The junction row is the only lever in the library that points **down**, and the
ventilation row is the only screen whose two checks share one knob: outdoor air and air
changes are both levered by the air delivered, and they ask for different amounts of it.
The card publishes both numbers rather than the governing one, because a designer sizing
a fan needs to see how far apart the two demands are.

The last row of the geotechnical table is the other point. The infinite-slope factor divides by γ·z·sin(2β)/2, which
peaks at β = 45°: below it, steepening costs margin, and above it the trend reverses.
"Flatten the slope" is false for a slope steeper than that, so past 45° the screen
offers no hint at all. Silence is a legitimate answer; a direction that is wrong is
worse than none. Every declaration above is pinned by a round-trip or a sweep in
`tests/test_geotechnical_pack.py`, including one test whose only job is to prove the
reversal the slope hint refuses to cross.

## Two-sided acceptance bands

`from_safety_factor` takes an optional `upper` bound. A check above it is
`OVER_MARGIN` — a pass, never a failure, never blocking export — with the excess
quantified so an over-engineered candidate is as visible as a failing one:

```python
entry = ScorecardEntry.from_safety_factor("bracket", computed=8.7, required=2.0, upper=3.0)
entry.status        # CheckStatus.OVER_MARGIN
entry.passed        # True — it met the minimum
entry.over_margin   # True — it ran past the band
```

Omit `upper` and high margins pass silently, exactly as before — the band is
strictly opt-in. [`examples/over_margin_target_band.py`](../examples/over_margin_target_band.py)
walks one padeye through all three verdicts against a 2.00–4.00 band, by pack argument and by
document. A scorecard whose only blemish is over-margin checks rolls up to
`OVER_MARGIN` and stays `passed`; a single failure still dominates.

The discipline packs expose the band the same way. `screen_lifting_lug(lug,
required_safety_factor=1.4, target_safety_factor=2.5)` flags an over-plated lug as
`OVER_MARGIN` on both limit states; omit `target_safety_factor` and it screens
one-sided as before. The helper `strength_scorecard(..., upper=...)` carries the
band into any pack check.

## Governing check and governing change

`Scorecard.governing()` returns the tightest check — the largest utilization
(required ÷ computed), the one a reviewer reads first.

**It ranks by status before utilization, and the rungs are the card's own**: FAIL >
NOT_EVALUATED > OVER_MARGIN > PASS. Over-margin used to sit on the passing rung, and it was
the one rung that mattered, because an over-margin check has a *low* utilization by
definition — that is what over-engineered means — so it lost the tie-break to every
ordinary passing check. A card reading `OVER_MARGIN` named a `pass` check as governing:

```text
padeye: OVER_MARGIN
  over_margin    padeye net tension ... exceeds target band 2.00–4.00 by 2.67
  pass           padeye pin bearing
  governing:     padeye pin bearing (pass)     # <- the one check that is not why
```

Inside the over-margin rung the tie-break inverts. The limit being passed there is the
*top* of the band, so furthest past it is the lowest utilization: the most over-engineered
check governs, not the least.

Across a revalidation, `governing_shift(previous)` reports when the reference point moved:

```python
shift = after.governing_shift(before)
if shift is not None:
    print(shift)   # governing check changed: 'bending' (util 0.94) → 'bolt bearing' (util 0.88)
```

It returns `None` when the same check still governs or when neither card carries a
safety-factor check — a quiet no-news, not a false alarm.

## Applying a whole card

`repair_hints()` is one hint **per check**, and two checks on one element can name the same
parameter with different values. A 10 mm cover plate failing bending and flatness at once
asks for 28.6 mm and 13.2 mm of the same `thickness`; a caller who writes them in order
keeps whichever came last and leaves the other check failing. Ten element/parameter pairs
in the corpus do it — the lifting lug, the bolted splice, the gear mesh, the transmission
shaft, the guardrail, the shaft key, the ventilation zone and the cover plate.

`governing_repairs()` is the set to apply:

```python
repairs, contested = card.governing_repairs()
for hint in repairs:
    print(hint)        # increase thickness to 28.65 mm   <- the value that satisfies both
print(contested)       # ('free_length',)                 <- no value satisfies both
```

One repair per parameter: the largest value where the direction is to increase, the
smallest where it is to decrease. A directional hint on a parameter governs over a solved
one, because it is the statement that *no* single value reaches the margin and a value
beside it would contradict that.

A parameter two checks pull in opposite directions has no governing value, and the second
tuple names it rather than inventing one. A compression spring is the case: `solid-height
clearance` wants a longer `free_length` and `lateral buckling` a shorter one. The two are
reported apart for the reason `completeness()` reports its two counts apart — the repairs a
caller can act on and the conflict they have to resolve are different facts.

`journey.next_steps` emits that set. It used to emit one `set` step per failing check, in
card order — and a step list is applied in order, so an agent kept whichever value came
last. In five of the ten pairs that was not the governing value, and the check the step
before it had just repaired was failing again. A contested lever now gets a single step that names
both checks and asks for the change that is not a repair.

32 multi-lever cards across 13 element types clear every check whose lever the governing
set carried a value for. [`docs/api/coupled-repairs.txt`](api/coupled-repairs.txt) holds the
two that survive it, each with the coupling written out, and the gate refuses an unlisted
one as well as a listed one that no longer couples.

## In a report

`CalculationReport` renders all three: an over-margin check shows its band and
excess, a failing check prints its repair line, and the margin summary names the
governing check. See [calculation reports](calculation-reports.md).
