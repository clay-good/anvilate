# Adding a check to the analysis library

Seven rules. Each one exists because breaking it produces a number a reader would
believe. Where a rule has a gate, the gate is named — and where it does not, that is
said plainly rather than implied.

## 1. Say where the formula came from

Every public check names its source, in its own docstring or its module's. A source is
a token from [`docs/api/citation-authorities.txt`](api/citation-authorities.txt): a
standards body and clause (`AISC 360-22 §F2`), a handbook (`Roark`), or the eponym of
the relation itself (`von Mises`, `Paris-Erdogan`, `Terzaghi`). Naming the method *is*
a citation here, because it tells a reader exactly which relation was implemented.

```python
# Yes — the reader can go and check it.
"""The NDS §3.7.1 column stability factor C_P (the Ylinen column equation)."""

# No — beautifully explained, and unverifiable.
"""The stress in the member, which is the load over the area."""
```

**Gate:** `test_every_new_public_check_names_its_source`. It is a ratchet in both
directions: a new uncited symbol fails, and a symbol on
[`uncited-symbols.txt`](api/uncited-symbols.txt) that has since been cited fails too, so
the recorded debt cannot go stale. Do not add yourself to that list — it is a record of
work owed, not an opt-out. About 23% of the surface is still on it.

## 2. Take and return dimensioned quantities

Inputs are `Quantity`, dimension-checked at the top of the function; outputs are
`Quantity` in a stated unit. A bare float crossing this boundary is how a millimetre
becomes a metre.

```python
_require(shear_force, "[force]", "shear_force")
b = width.to("m").magnitude          # convert once, at the edge
...
return Quantity(magnitude=stress / 1e6, unit="MPa")
```

Two traps this library has actually been bitten by, both worth knowing before you write
your first conversion:

- **`.to("K")` on a temperature *difference*** carries the 273.15 offset into a delta.
  In a cubic correlation that was a factor of 22,701. Use the delta helpers.
- **`.to("Hz")` on an angular rate** silently drops the 2π. Rotational speeds go through
  `angular_speed_rad_per_s` / `count_rate_per_second`; no `.to("Hz")` survives outside
  `units/rotation.py`.

**Gate:** none, beyond review. This is the rule with the least automated cover.

## 3. Anchor the number to something worked outside the code

A test that re-derives the formula from the code pins nothing. Anchor to a hand
calculation, a published worked example, or an independent numerical method, and state
the intermediates so a reviewer can follow.

The half-sine shock spectrum is the pattern: it is a derivation, not a transcription, so
its test integrates the ODE it claims to solve and compares, at seven values of τ/T. The
NDS anchors state the whole hand solution in the docstring and assert its numbers.

**Put the population floor before the finding, not after it.** A gate that compares what
it discovered against something recorded — a manifest, an inventory, a declared set —
inflates its own finding when the discovery breaks: an AST walk that stops finding tests
makes every recorded pairing "unexercised", and the gate then blames 123 pairings for a
broken reader. The floor that would have named the real cause never runs. Order the
assertions from "did the measurement happen" to "what did it find", floor the quantity
the discovery produces (not the one the file holds), and attack each assertion separately
to check the message you get names the mutation you made. A sweep of this suite found the
rule broken in exactly two places, both of that comparison shape; the other sixteen
late floors are correctly placed backstops on findings that go vacuously empty.

**Also assert what the number is not.** A verdict is not a value: a check tested only on
its PASS/FAIL is unpinned, and mutation testing here has repeatedly found safety
coefficients that could be doubled with a green suite.

## 4. Pair a design inverse with its forward check

If you ship a solver for "what thickness do I need", it must land the forward check at
exactly the required margin when you feed its answer back in. Test the round trip.

```python
hint = entry.repair_hint                      # solved by the inverse
repaired = screen(part.model_copy(update={"thickness": hint.corrective_value}))
assert repaired.safety_factor == pytest.approx(required)   # exactly, not "better"
```

**And check that the round trip can fail.** A loop closed through a function that is the
previous step's algebra rearranged holds for *any* value: an exhaust temperature turned
back into the efficiency it was built from tests the two functions against each other and
nothing against the conversion under test. Ask what the return leg reads that the forward
chain did not supply; if the answer is nothing, find a reader that takes an independent
input, or refuse the pairing and record why in `docs/api/design-inverses.txt`.
`test_every_recorded_pairing_notices_a_wrong_answer_from_its_inverse` sweeps all of them:
it gives each inverse a wrong answer and requires some test to notice.

A repair hint without a closed-form inverse may name a direction instead — but a
direction is a claim about the function's shape over its whole domain, so **sweep it
before you declare it.** "Flatten the slope" is false above 45°, where the infinite-slope
driving term peaks and the factor of safety turns back upward. Scope the claim to where
it holds and emit nothing outside it. Silence is a legitimate answer.

## 5. Ship a runnable example

Every analysis module is named by at least one script under `examples/`, and every
script under `examples/` is executed by `tests/test_examples.py`. An example nobody runs
is an example nobody notices breaking.

An example earns its place by teaching something the API reference cannot: the mount
chosen for vibration that makes a transport shock *worse*, the joist that passes dry and
fails wet, the post whose "reassuringly firm" pad sits at resonance.

**Gates:** `test_every_module_has_a_runnable_example` and
`test_every_example_is_executed_by_this_file`.

## 6. Change the public surface deliberately

The public API is enumerated in
[`docs/api/analysis-public-surface.txt`](api/analysis-public-surface.txt) and every
module declares `__all__`. Adding a symbol means adding a manifest line in the same
commit; removing one is a breaking change.

The cross-cutting layers that sit on top of the scorecard — `derivation`, `evidence`,
`explore`, `gdt`, `interop`, `loads`, `review`, `uncertainty`, `verification` — keep the
same contract against their own manifest,
[`docs/api/core-public-surface.txt`](api/core-public-surface.txt), and each needs a
`- :mod:` bullet in the `anvilate` package docstring the way an analysis module needs one
in `anvilate.analysis`'s.

And the subpackages — `export`, `packs`, `report`, `skills`, `spec`, `standards`,
`tolerance`, `units` — keep it against
[`docs/api/subpackage-public-surface.txt`](api/subpackage-public-surface.txt). That file
is new as of 2026-09-09, and the gap it closes is worth knowing about: the core gate
enumerates `pkgutil.iter_modules(...)` and keeps `not m.ispkg`, so it walked past every
package. Two thirds of the library grew its surface with a diff and the rest grew it as
a side effect — 445 public names, including all 24 discipline-pack screens and every
model they take.

**Gates:** `test_public_surface_matches_manifest`,
`test_package_aggregate_matches_module_alls`, `test_every_module_declares_its_public_surface`,
`test_no_exported_symbol_shadows_its_own_module` (a function named after its own module
shadows it, and the other gates structurally cannot see that), the five `*_core_*`
gates that hold the same line for the top-level modules, and
`test_the_subpackage_public_surface_matches_its_manifest` with
`test_the_manifest_contract_reaches_every_package_in_the_library` — the second reads the
manifest files rather than the enumerator, because checking the enumerator against
itself is a tautology that cannot fail.

## 7. Never bundle someone else's allowables

Copyrighted table values — code allowable stresses, species design values, detail
categories — are always the caller's to supply. Anvilate composes, cites, and screens;
it does not redistribute the table.

The consequence is a rule, not a disclaimer: **a check with no allowable reports
`NOT_EVALUATED`, never `PASS`.** Same for a zero demand, a NaN, a missing rating.

```python
if adjusted_bending_value is None:
    return ScorecardEntry(name=name, status=CheckStatus.NOT_EVALUATED,
                          detail="not evaluated — no NDS reference design value supplied")
```

A gap also says why it is one and what would let the check run. When a safety factor
cannot be formed, pass the reason to `ScorecardEntry.from_safety_factor` as `unavailable=`.
Name the input that is zero or missing, and the field to declare:

```python
safety = capacity / load if load > 0 else None
ScorecardEntry.from_safety_factor(
    "pile capacity", computed=safety, required=2.0,
    unavailable="the pile's applied_load is zero, so there is no demand to screen; "
    "declare the axial load it carries as `applied_load`",
)
```

Without a reason, the entry reads "safety factor unavailable", which is true and gives the
reader nothing to act on. `tests/conftest.py` fails the run naming any library call that
builds such a gap without `unavailable=`. It is floored on the number of reasoned sites it
saw, so an uninstalled collector cannot pass for a clean library. If your function rewrites
`detail` afterwards, keep the reason ahead of your figures on the not-evaluated path.

Where the allowable depends on a condition, carry the condition with it. `AllowableStress`
holds the temperature its value was read at and refuses in both directions, because a
200 °C allowable used on a 400 °C line is a quarter too high and the arithmetic cannot
tell.

Dimension tables that are *not* copyrighted (ISO 2338 pins, ASME B36.10M pipe schedules)
are bundled with a provenance record, and retrieved rather than recalled.

---

## A whole discipline, not one check

The rules above are for a check. A new **discipline** — a tenth pack — is a manifest as well:
what the module is, which standards its checks cite, which element tags it covers, and the
screens it exports, each held against the pack itself by a gate. See
[discipline modules](discipline-modules.md) for the contract and the order to build it in.

## The rule behind the rules

Every one of these is the same rule wearing different clothes: **a check must not be able
to report a green it did not earn.** When you are unsure whether something needs a guard,
ask what a reader would conclude if the code silently did the wrong thing — if the answer
is "they would believe it", it needs the guard.

Two corollaries worth internalizing:

- **When you guard one operand, guard the others in the same commit.** Four separate
  findings in this codebase have been a NaN or zero check applied to one side of a
  comparison and not the other.
- **A sweep's own claim of completeness is the thing to re-verify.** "These five were the
  only sites" has been wrong more than once. Re-grep.

### A non-finite input is refused, not compared

**A public analysis function refuses a NaN or an infinity rather than answering one, and
the gate holds that over most of the surface — not all of it.** It is held by
`test_no_analysis_function_answers_a_non_finite_input_with_a_number_or_a_crash`, which binds
1,608 of the library's 1,911 public functions and substitutes each poison value one
parameter at a time. The remaining 303 are not exempt — they are unreached, which is a
different thing, and the share is itself gated by
`test_the_probe_population_covers_the_share_of_the_surface_it_claims_to`. It has to be:
the binder builds a call out of a function's own declarations, so a guard it cannot talk
its way past drops the function silently. Those dropped functions are not left alone:
`test_a_function_the_binder_cannot_call_still_refuses_a_non_finite_input` hands each one a
call it refuses on its own terms, poisons one argument at a time, and requires it to still
refuse. Unreached was where a NaN did its damage, because the refusal that kept the binder
out is a comparison and every comparison with NaN is False: a Siegert flue loss and the NDS
combined bending-compression ratio both answered a NaN with a NaN. A screen that takes declared records, such as a
harness crossing or an outgassing record, is handed one built from the record's required
fields alone, with every optional field at its default, because that is the record a user
writes first. A flag is handed ``False``, which is how binding flags found twenty-five
functions taking ``passive="false"`` or ``plane_strain=None`` as true, or false, by Python's
truthiness. They now refuse anything but a ``bool`` through one shared ``require_flag``. Thirty-eight — every bearing defect frequency,
every flywheel stress, the gear mesh frequencies, the pump displacements, the cutting
speeds — sat outside all three probes because the refusal of a bare `Hz` for a rotational
speed is a `ValueError` the binder had no reader for, and a floor on the population's
*size* cannot see a hole. If you add a refusal in a new style, teach the binder to read
it.

Write `require_finite(value, name="value")`, not a comparison. **Every comparison with NaN
is False**, so `if x <= 0: raise` is a no-op against one — and what happens next is rarely a
NaN coming out the other end:

- `max()` and `min()` **drop** the poisoned candidate rather than propagating it, so the
  governing envelope comes back complete, smaller, and green;
- `base ** nan` is exactly `1.0` when the base is `1.0`, so the NaN vanishes — that is how a
  compressor reported 100% volumetric efficiency and a bearing a rating life of 1;
- a boolean predicate answers **False**, which is a definite claim: `is_self_locking` said a
  brake does not grab, for a friction coefficient nobody supplied.

An infinity is the other half and it usually crashes rather than lying, with the wrong
exception type: `int(inf)` is an `OverflowError`, and a divide by a quantity an infinity
drove to zero is a `ZeroDivisionError`. Neither is the `ValueError` your docstring promises.
Order matters — `require_finite` goes **above** any coercion, or the refusal you wrote is
unreachable for exactly the input it describes.

`_require` (48 modules) and `_check` (166) both call it for you on a `Quantity`. A bare
`float` or `int` parameter has no helper, so it is the one you have to remember: a count, an
exponent, a ratio, a coefficient.

A count of parts (bolts, leaves, luminaires, piles, electrons) takes
`n = require_count(n, name="n")` instead. It runs `require_finite`, then refuses a value
that is not a whole number; 3.0 passes as 3. An `int` annotation enforces nothing, and
2.5 bolts would otherwise pass every range guard and interpolate smoothly between two
real designs. The range (at least one, at least two) stays your own check. A ratio that
only looks like a count, such as a drum's flange width over its rope diameter, is not one.
`test_every_count_the_binder_can_call_refuses_a_fraction` passes 2.5 to every `int` slot it
can reach; a slot that legitimately takes a fraction joins `_FRACTIONAL_BY_NATURE` in
`tests/test_guard_sweep.py` with the reason beside it.

Convert with `.to(unit)` before you take a ratio. A bare `.magnitude` is in whatever unit
the caller chose, and two of them divided disagree by the factor between those units:
`shear_buckling_check_needed` read a 1 m web over a 10 mm plate as 1/10.
`test_every_answer_is_the_same_in_any_unit_of_the_same_quantity` re-spells each argument the
binder passes (mm for m, psi for Pa) and requires the same answer. It cannot see a threshold
its probe values never cross, such as `rolled_i_flexural_buckling_curve` taking S355 written
in Pa for S460, so `test_no_analysis_function_hands_back_a_parameters_raw_magnitude` refuses
`return value.magnitude` on a parameter outright.

## Finding a constant nothing pins

A module-level constant can be correct, exported, documented, and still have nothing
holding it to its value. The sweep that finds them: in a scratch copy, replace every
`NAME = <number>` in `analysis/` with a `float` subclass that records its own reads, run
the suite once, and list the constants no test ever read. Then mutate those individually
and confirm the suite still passes.

Run at 230 module-level constants, that sweep returned **one**:
`impact.SUDDENLY_APPLIED_FACTOR`. The formula it summarizes was well covered — `h = 0`
gives `K = 2` — but nothing tied the *public name* to the function, so the library could
have exported a wrong constant with every function correct. It is pinned by the property
now: the constant must equal what `impact_factor` returns at zero drop height, for any
static deflection.

**Check that the scratch copy is green before believing any of it.** The first run of this
sweep used a copy holding only `src/` and `tests/`, so 525 tests failed on the missing
`examples/` and `docs/` regardless of any mutation — every batch was "killed" and the sweep
reported perfect coverage while measuring nothing. Copy the repo with `git archive HEAD`
and run the suite once before mutating anything.

## A skipped gate is a gate that did not run

Several tests skip when an optional package is absent — `jsonschema` for the published
contracts, `ezdxf` for the DXF export, `lxml` for the two interchange schemas. Locally
that is the point: the packages are optional. In CI they are not, because the dev extra
installs them, so a skip there means a check quietly stopped running while the build
stayed green.

`tests/conftest.py` fails a CI run (anything with `CI` set) that skips a test for a
missing import, unless the package is one only the *scheduled* jobs install. That
allow-list is held against the workflow itself by
`test_the_ci_skip_gate_allows_exactly_what_the_scheduled_jobs_install`, so an entry no
job backs — which would excuse a skip forever — fails the build instead.

## Finding the guards nothing has ever run

A line-trace of the suite says **around 52% of the roughly 7,000 `raise` sites in the imported modules
never execute** (the share was traced when there were about 6,700). Most are dimension and positivity checks whose absence a reader would
notice. The subset worth hunting is the one whose *condition carries a domain constant* —
a Poisson's ratio that cannot reach 0.5, an angle range a formula's geometry requires, a
correlation's validity floor. Those are the library's own statements about where a formula
stops applying, and an inverted comparison in one reads exactly like a correct one.

To run the instrument, measure once with `coverage` and then read the AST:

```bash
coverage run --source=src/anvilate -m pytest -q
```

Load the run with `coverage.Coverage(); cov.load(); cov.get_data().lines(path)` for the
reached set, then walk each module for `ast.Raise` nodes whose line is not in it, keeping
the ones whose nearest enclosing `if` compares against a numeric literal other than 0 or 1,
or against an UPPER_CASE name. That is the unpinned set. (An earlier version of this page
described rewriting every raise site through a `sys.settrace` recorder; the coverage run
gives the same answer in one command and without a scratch copy of the tree.)

Two things will otherwise fill the result with false positives, and both were learned by
getting them wrong. **Follow the call that validates.** Ten modules check a fraction
through a private `_fraction(value, name)`, so a scan that stops at the function body
reports every one of them as unguarded — 48 hits, 44 of them false, with the one real hole
buried in the middle. **And accept any bound, not just the one you expected**: a correct
`0 < accel_fraction <= 0.5` reads as a hole to a scan that only recognises a comparison
against 1.

That sweep found 38 on 2026-08-25; `tests/test_domain_guards.py` took it to 2, and both
survivors were recorded as safety nets no input can reach, asserted as such rather than
left as an unexplained gap. **One of the two was mis-declared, and re-measuring on
2026-08-29 is what found it.** `involute_angle`'s residual check was excused because it
"fires only if Newton fails to converge", and the solver is a *bracketed* Newton — it
cannot fail to converge. It converges onto whatever the bracket allows, and past a certain
argument that is the bracket's own top end: 89.9999999999427 degrees, the same answer for
every such argument. What actually stops it is the residual check, at a threshold the
arithmetic fixes rather than the author — one ulp of φ near the pole moves tan(φ) by sec²φ
times that, so the finest residual a double can express crosses the 1e-9 relative tolerance
around inv ≈ 5e6. A finite, non-negative argument reached the guard the whole time. **An unreachable-by-construction claim is a claim**, and the reason
it survived a year is that it reads as the conclusion of the analysis rather than as part
of it. One survivor is left. **Re-run the trace after writing the tests, not before.** Six of the
first twelve survivors turned out to be reached through a *different* guard than intended —
a bearing whose contact angle never got as far as its own check because the rotational
speed was refused first, one malformed fastener position caught by the "at least two"
rule. A guard reached through another guard is still unpinned, and only the second trace
says so.

One defect fell out of it: `eccentric_weld_group_peak_stress` checked that each segment was
a pair and then indexed each *point* without checking, so a malformed endpoint raised
`IndexError` — which a caller catching `ValueError` does not catch.

## The refusal a bare number gets

The library's whole premise is that it takes dimensioned quantities. So the single most
likely way to call it wrong is to pass a number — and until 2026-08-29, **1,524 of the
1,741 public analysis functions probed answered that with**

```text
AttributeError: 'float' object has no attribute 'has_dimension'
```

That is the guard calling a method on the thing it was checking. It names no parameter, no
expected dimension, and no library; it reads as an internal slip, which is what it was. The
function two lines down had a perfectly good sentence ready — `moment must be a
[force]*[length] quantity` — and no input could ever reach it.

**The instrument is three lines and needs no fixtures.** For every public function, bind
every required parameter to `1.0` and call it:

```python
kwargs = {p.name: 1.0 for p in signature.parameters.values()
          if p.default is inspect.Parameter.empty}
```

Returning is fine — a dimensionless correlation legitimately takes plain floats. Raising is
fine. What the sweep looks for is *which class*, and the answer partitioned into four
families, each one a different guard written a different way:

| Family | Count | What it looked like |
| --- | --- | --- |
| The dimension guard | 1,509 | `AttributeError: no attribute 'has_dimension'` |
| A sequence parameter given a scalar | 26 | `TypeError: object of type 'float' has no len()` |
| A model parameter given a scalar | 15 | `AttributeError: no attribute 'safety_factor'` |
| A `TypeError` where every sibling guard raises `ValueError` | 3 | `dead must be a Quantity load effect` |
| A count given a float | 1 | `'float' object cannot be interpreted as an integer` |
| A table lookup on a caller's key | 1 | `KeyError: 1.0` |

1,555 of the 1,741 functions probed. The other 186 were already right: 113 returned a
result (a dimensionless correlation legitimately takes plain floats) and 73 already refused
with a `ValueError` naming the parameter.

Two of those families were already known one layer down: `eccentric_weld_group_peak_stress`
was fixed in an earlier sweep for raising `IndexError` on a malformed endpoint, for exactly
this reason. What that fix could not see is that the same mistake was library-wide.

**Two things worth copying from the repair.** 212 of the guards were *textually identical*,
which is what made a mechanical pass safe — and measuring that before editing is what turned
"212 files" from a scary number into a boring one. And the pass has to know whose name to
put in the message: an early version wrote `{name}` inside scorecard functions, where `name`
is the *check's* name and not the parameter's, so `aluminum_compression_scorecard` refused
a bad stress in the name of the scorecard entry. The gate caught it, because it requires the
refusal to name a parameter the caller actually passed.

Three refusals that named the wrong thing fell out of the same requirement, all of them
predating the sweep: `_bend_geometry` hardcoded `"inner_radius"` and two of its callers spell
that parameter `initial_bend_radius`; a bimetal layer check said `alpha` where the parameter
is `alpha_1` or `alpha_2`; and `fiber_mode_count` refused in terms of `V`, the symbol its
formula uses, rather than `v_number`, the argument.

### Where it stands

`tests/test_contract.py::test_every_public_analysis_function_refuses_a_bare_number_by_name`
runs the sweep over the whole public surface on every CI run, and none of it raises anything
but a `ValueError` naming a parameter. The split on 2026-08-29 was 1,628 refusing and 113
returning a result; the gate deliberately does not pin those two counts — they move with
every function added — only the property and a *floor* on how many functions it probed,
because the third way a gate like this goes wrong is covering nothing and saying so in
green.

### The same probe, pointed the other way

Bind every required parameter to a `Quantity` with an absurd dimension instead of a bare
number, and the mirror mistake shows up: a caller told that everything here is a `Quantity`
wraps the parameters that are *not* quantities — a ratio, a count, an angle in degrees.
**213 functions answered with the interpreter's own sentence**, `'<' not supported between
instances of 'Quantity' and 'int'`.

Those were not 213 defects. `Quantity` defined no ordering, no arithmetic and no numeric
conversions at all, so the interpreter was answering for it every time — and the throwing
sites were a 170-way long tail with no dominant shape, so the mechanical pass that fixed the
bare-number families would not have worked here. Defining the operators to refuse, in one
file, fixed all 213 and could regress nothing: every one of them raised before.

The trade is real and is stated in the gate: an operator does not know the parameter it was
reached through, so it names the mistake and the number to pass instead rather than the
argument. Requiring a parameter name would have been requiring the 170 call sites.

**Measure the shapes before choosing the repair.** The same census that made 212 files a
boring number here said the opposite, and both answers came from the same five-line script.

## Finding a rendering nobody has looked at

A `__str__` is what a user sees when they print an object, and it is the easiest thing in
the package to write and never check. The instrument is the coverage run again, pointed at
a different node type:

```bash
coverage run --source=src/anvilate -m pytest -q
```

then walk each class for a `__str__`, `render` or `summary` and ask whether **any** line of
its body appears in the reached set. On 2026-08-29 that was **34 of 80 never executed** —
strings shipped to users that no test, example or doc block has ever printed.

Rendering them by hand found four defects in the twenty-five that were cheap to construct,
and they are one family: **the rendering drops the field that tells two different objects
apart.**

| Rendering | What it dropped | Why it mattered |
| --- | --- | --- |
| `AngularTolerance` | the shorter leg | ISO 2768-1 bands the tolerance *by* it, so two tolerances from different legs printed identically |
| `FieldOutcome` | `detail` | "the candidate did not parse" and "does not carry this field" both printed `expected X, got —` |
| `FADAssessment` | `toughness_is_estimate` | the scorecard downgrades a PASS to NOT_EVALUATED on that flag; printing the assessment showed the same margin either way |
| `Citation` | the separator it was parsed with | guessed from the edition's *length*, so `ASME B31.3-2022` rendered as `ASME B31.3 2022` |

**Two ways to narrow the search, and both need eyes at the end.** Grep for a `__str__` that
omits a boolean field the class declares — six hits, one real. The other five encode the
flag where the reader already sees it: an ISO 286 deviation renders its designation, whose
*case* is the hole/shaft flag; a datum renders the Ⓜ that `is_feature_of_size` gates; a
certificate reaches its flag through `signature_line()`, which a source scan cannot see.
And for a parse result, **make the round trip the assertion** — `str(parse(text)) == text`
over the library's own strings. That one found a defect nobody would have written a case
for: `29 CFR 1926` read as the year 1926.

### It is a ratchet now, not an audit

The paragraphs above describe something that happened once, and that is exactly how the
count went back up: renderings kept being added that nothing ever called. A fifth defect was
sitting in one of them. `BTH1Allowables` carries five allowable stresses, printed three, and
called `tension_gross` **"F_t"** — the one name ASME BTH-1 gives to *two* of them, F_t on the
gross section and F_t on the net. A reader was shown an unlabelled value with no way to tell
which, and the net-section allowable, which is what a lug's net-tension check is judged
against, was printed nowhere. Same family as the four above: the rendering drops what tells
two things apart.

So the suite wraps every `__str__` this package defines and records which were called. One
that nothing calls has to be recorded in
[`docs/api/unrendered-strings.txt`](api/unrendered-strings.txt), and the rule fails in three
directions: a rendering nothing calls that is not on the list, a listed rendering that is now
called (strike it off), and a listed name that no longer defines a `__str__` at all. The list
can only shrink.

**Paying one off is one line in a test**: build the object and read what it prints against
what it carries. Fifty-seven of them came off in one go, because an enum's rendering needs no
fixture — every member is already constructed. They are held to two properties rather than to
fixed strings: a member that renders as blank, and **two members of one enum that render
identically**, which is the audit's own family in enum form. `TimberProperty` is the one that
would hurt — `F_c` and `F_c_perp` are different NDS allowables, and a collision there prints a
parallel-to-grain value under a perpendicular-to-grain name. Do not assert a fixed string — walk the fields and require each value to
appear, which is what caught the two the BTH-1 rendering was dropping.

### The list is empty

The remaining 21 needed a constructed object, and
[`tests/test_unread_renderings.py`](../tests/test_unread_renderings.py) builds one of each
through the real producers. It asks the BTH-1 question as a property rather than by eye:
**move one field and the rendering has to move with it.** A field that stays invisible is
either rendered or named in that file's `_SUMMARISED` table with the reason it is a working
number — an intermediate area summed into a total, a limit state behind a governing value —
and a second rule strikes any exemption the rendering does in fact reach, so the table cannot
become the escape hatch. Two more were not summaries:

| Rendering | Carried and printed nowhere |
| --- | --- |
| `BeamBendingResult` | `max_moment`, which its own docstring calls the number a reviewer checks first |
| `RivetedJointStrength` | `joint_strength`; efficiency is a ratio, so a 28 kN joint and a 280 kN joint rendered alike |

That file also asserts `docs/api/unrendered-strings.txt` is still empty, so the next unread
rendering is paid off rather than parked.

What the rule does *not* catch is a **branch** of a rendering nobody takes. It is class-level
because that is where all seven defects were, and a branch-level rule needs construction
fixtures for cases the library has never produced — which is what the fixtures above now are
for the two branches that had never run: `AluminumCompressionStrength` appending " in the
weld-affected zone", and the `short by` half of the two reinforcement verdicts.

## The bound a parameter's own name fixes

Re-measuring in August 2026 with a coverage run rather than a trace put 129 of the
still-unreached guards in a single family: a parameter whose *name* already fixes its
range — an efficiency, a mole fraction, a coefficient of utilization, a heat-capacity
ratio, a count of shear planes. They all exist for the same mistake, and it is one
keystroke: a percentage where a fraction belongs. `0.85` typed as `85`, the 0.6 weld
factor typed as `6`. The value is a well-formed float in the right units, so without the
guard it travels straight through the formula and comes back as a capacity a hundred
times too large.

So: **if a parameter is named for a bounded quantity, bound it.** Ten modules already
carry a private `_fraction(value, name)` for the (0, 1] case; use it, or write the
comparison inline. `tests/test_fraction_guards.py` trips 40 of these guards one at a time
and then passes a value just inside each bound, because a guard that refuses everything
passes a refusal test exactly as well as a correct one.

That file is also the ratchet. It re-derives the census from the source — following a
parameter into the helper it is validated by, which is the whole difference between a
census and a list of false positives — so a new function taking one of these parameters
without a guard fails there rather than shipping.

**The census is static, and that is a limit worth knowing.** It reads the source and asks
whether a guard is *written*; it cannot ask whether one is ever *evaluated*. A line-trace of
the suite is what answers that, and it found eight guards that existed and had never run —
five functions share the heat-exchanger `capacity_ratio` bound and only one of them was ever
called with a bad value, and the radiation case passed its slip as `emissivity_1`, so the
`emissivity_2` guard two lines down returned before it could refuse anything. All eight were
correct. They are cases now, because an unrun guard is an unevaluated comparison and an
inverted one reads exactly like a correct one. If you add a bounded parameter to a function
that already has a sibling guard, add the case too: the census will not tell you.

**And the message has to enforce what it says.** A refusal test cannot see the difference
between `(0, 1]` and `[0, 1]`: both refuse 85, and only one refuses a zero efficiency. So a
third gate reads every guard whose message names a closed interval — 240 of them — and
requires the comparison above it to accept exactly that set. It needs no fixture, it covers
the 32 interval guards no test reaches, and it is the check that catches an off-by-one bound
or an inverted chain, neither of which a call-and-refuse test can distinguish from a correct
guard. Two guards are compound rather than bare chains and are exempt with their reasons. **5 parameters are exempt**, each with
the reason its name lies about its range: a spectral efficiency is bits per second per
hertz, a molar absorptivity (in two functions) is tens of thousands, a heat pump's
seasonal efficiency is its COP of 3 to 4, and excess air routinely runs past 100%. An exemption that turns out to be
guarded after all fails as stale.

Writing it found one hole: the AISC J2.4 weld shear fraction guarded positivity and not
its upper bound, so `6` for `0.6` returned ten times the weld capacity with every other
check satisfied — the unsafe direction for a screen to be wrong in.

## Verifying the install, which no test can do

Every test in this suite runs against `src/`. So does every example. A dataset that stopped
being *packaged* would keep passing here and fail for the first person who `pip install`ed
it — the materials database raising on a lookup that works for every contributor.

`test_every_bundled_dataset_lives_where_the_wheel_will_carry_it` holds the mechanism: the
wheel target ships one whole package directory, every dataset is under it, and any key that
could narrow it (`exclude`, `only-include`, `artifacts`, `force-include`, `sources`) is a
failure rather than something to interpret. That is structural, and it is as far as an
offline suite can go: building a wheel fetches the backend, and this suite runs with the
socket layer closed.

The rest is a manual check, worth running before a release and after any change to
`pyproject.toml`:

```bash
python3.11 -m venv /tmp/fresh && /tmp/fresh/bin/pip install .
/tmp/fresh/bin/anvilate --version
/tmp/fresh/bin/anvilate check path/to/spec.yaml
/tmp/fresh/bin/python -c "
from anvilate.standards import default_materials_db
print(default_materials_db().get('ASTM-A36').name)"
printf '%s\n' '{"jsonrpc":"2.0","id":1,"method":"initialize"}' | /tmp/fresh/bin/anvilate-mcp
```

The material lookup is the line that matters: it reads a bundled YAML file, which is the
thing an editable install and a source-tree test run both hide. The last line covers the
*other* console script, which is a second delivery path with its own way to break. Run at
HEAD the lookup returns `ASTM A36 structural steel`, the twelve `standards/data` and five
`tolerance/data` files are present in `site-packages`, a pack screen runs on the installed
wheel, and the MCP server answers `initialize` with the 2026-07-28 revision.

CI runs the agent's half of this on every push: the `wheel-install` job builds the wheel,
installs it with the README's extras into an environment that has never seen the checkout,
and runs `tools/wheel-check/readme_steps.py` from outside it. That script starts the
installed `anvilate-mcp`, lists the parts, builds and draws a mounting plate, writes its
STEP file, screens a lifting lug, and holds `anvilate check` to the same verdict. It refuses
to pass on an editable install or from inside the repository.

**Two traps if you run it without a network.** `pip install .` fetches the build backend and
the runtime dependencies, so the offline substitute is to build the wheel once
(`python -m build --wheel`) and install it with `--no-index --no-deps`, copying `pint`,
`pydantic`, `pydantic_core`, `yaml`, `typing_extensions`, `typing_inspection`,
`annotated_types` and `platformdirs` into the fresh `site-packages` by hand.

Do **not** reach the dependencies by putting the repository's `site-packages` on
`PYTHONPATH` instead. The editable install lives there, and `importlib.metadata` will find
*its* `METADATA` rather than the wheel's — so `metadata("anvilate")["Summary"]` returns
whatever `pyproject.toml` said when the editable install was made, and the half of this
check that exists to catch stale packaging metadata silently verifies the artifact you were
not testing. It reported the old `Summary` and the old `Keywords` for a wheel that carried
the new ones. The unambiguous read is the zip itself:

```bash
python3 -c "
import zipfile; z = zipfile.ZipFile('dist/anvilate-0.0.1-py3-none-any.whl')
name = [n for n in z.namelist() if n.endswith('METADATA')][0]
print(z.read(name).decode())"
```

Both console-script *targets* are resolved in the suite —
`test_every_declared_console_script_resolves_to_a_callable` imports each module and requires
the attribute to be callable — so a renamed entry point fails here rather than at a user's
first run. What the manual pass adds is that the command is actually on `PATH` and that the
data it reaches for is actually in the wheel.

## Finding a capability nobody can discover

A capability that ships, is tested, and appears in no documentation fails no test — every
test passes. Only a contract gate over the *component list* finds it.

`tests/test_building_services_docs.py` holds the pack half permanently: every module under
`anvilate/packs` must have a documentation page and a test file, with the missing items
enumerated, which is what `discipline-packs` asks for in as many words. It found four —
`noise_exposure`, `lighting`, `ventilation` and `electrical` — all shipping and cited and
none of them mentioned anywhere a user would look.

The same question for top-level modules is a manual sweep, because the signal is weaker:

```bash
python - <<'PY'
import pathlib, pkgutil
import anvilate
docs = " ".join(p.read_text(errors="ignore") for p in pathlib.Path("docs").rglob("*.md"))
readme = pathlib.Path("README.md").read_text()
for info in pkgutil.iter_modules(anvilate.__path__):
    name = info.name
    if name.startswith("_"):
        continue
    if f"anvilate.{name}" in docs or f"anvilate.{name}" in readme or f"`{name}`" in readme:
        continue
    print(name)
PY
```

Run at HEAD it named six and five were false positives — `cli`, `derivation`, `evidence`,
`review` and `tolerance` are all documented, by pages that describe the capability without
importing the module by path. The sixth, `anvilate.specbench`, was real and is documented
now. **Read the output as a list to check by hand, not as a list of gaps**, which is why
this one is not a test.

## A sweep whose detector was narrower than its premise

**Numbers narrated in `examples/` docstrings.** The ratchet in `test_examples.py` requires
every example quoting a figure to call `_assert_narrates`, which checks each narrated number
against a computed value **in both directions** — a quoted figure with nothing behind it
fails, and a computed value no figure uses fails too. Perturbing a sampled docstring number
in four examples failed the suite every time, and this sweep was recorded as clean.

It was not. The premise is "a figure the prose quotes as a result"; the detector counted a
figure only at **two** decimal places or more, so `212.6 MPa` and `139.7 N` — results, read
out as results, on the library's public teaching surface — were invisible to the gate that
exists to catch exactly that. Widening it to one decimal place, where the integer part has
two or more digits, put **68 example tests into failure at once**: a measurement, not a
change anybody can land in one go. So the gap is written down instead.
`docs/api/example-figures-unchecked.txt` lists every figure the widened detector sees and
no test yet proves, it may only shrink, and **a listed figure the example can already prove
fails the gate** — so the list cannot drift into an excuse. It opened at 89 examples and 158
figures, after a first payment of 64 examples whose own entry points already returned the
value and 19 more that the narrow detector had left with no figure gate at all. It stands at
**72 examples and 117 figures**, paid in 41 figures without one example changing: nine quote
a constant the example declares (a deflection limit, a forcing frequency, a waterline), which
the test now passes in as a given so the prose is tied to the input it reads out; three were
hidden only because the value pool read the top level of a return while those entry points
answer with a nested dict, a tuple, or the figure signed one way and quoted the other; and the
rest were figures the screen already *prints* — a deflection against its limit, a mode against
its floor — which the rendered pool reads and the computed pool does not, so their tests moved
to `_assert_narrates_rendered` (four were already on it and listed anyway). A third payment
on 2026-12-08 took it to **58 examples and 96 figures**, and was the first that had to read
the examples to find the value behind the figure: a universal joint's speed fluctuation
quoted as a percentage, the second of two critical crack lengths, a radius of gyration the
bar's own dimensions give — and one figure the prose had simply written wrong (17.2 kg of
air per kg of fuel, where the library computes 17.3), which is the drift the ratchet exists
to find.

That payment also closed the hole in the sentence above. "A listed figure the example can
already prove fails the gate" was true only where the test names its values one by one: the
narrated-figure check subtracts the ledger entry before it reads the pool, so for the two
batch helpers — which harvest the pool from the example itself — an entry was a hole in the
gate for as long as it stood, and nothing noticed when the example grew the value that
filled it. `_assert_ledger_still_owes` now reads the excused figures against that pool. The
sweep found nothing to strike, which is the answer an empty gate always gives, so it was
proved the other way: listing a figure one example already computes fails that example.

The lesson generalizes: read what a sweep *claims* to detect against what its
detector *matches*, not against its findings — and when the sweep comes back empty, a
claim in prose is still only a claim.

## Two sweeps that came back clean

Both were run at HEAD and found nothing. Recorded so the next person spends the afternoon
somewhere else.

**Every example's printed output, not just its exit status.** `test_examples.py` runs every one
of them and asserts they exit zero, and `_assert_narrates` checks the figures a docstring
quotes — but nothing looked at the rest of what they print. Run them all and grep the
output for `nan`, `inf`, `None`, and exponents past 1e15: ten lines matched and every one
is legitimate — a carrier density of 1e22 /m³, a photon flux of 2.5e15 /s, the
Prandtl-Meyer angle at infinite Mach, and prose containing the word "none". The one bare
`None` is `best('mass')` on a 20-point grid budget that finds nothing feasible, which is
the point that example is making.

**Numbers quoted in `src/` docstrings.** 720 distinctive figures in function docstrings; 39
are neither a numeric literal in their own module nor named anywhere in `tests/` or
`examples/`. Every one spot-checked is a derived coefficient the docstring states alongside
its exact form — `33/140 ≈ 0.236`, `72/56 = 1.286`, `ξ = 1 − 1/√3 ≈ 0.423`, the Rayleigh
ratio at the ν the sentence names — so the prose carries its own derivation and a gate would
be re-deriving what the sentence already shows.

A gate over the arithmetic those sentences state was written and thrown away: eleven claims
of the form `a/b ≈ c` across the whole package, seven of them real and all seven correct,
and the four "failures" were the regex reading `1/√3 ≈ 0.577` as `√3 ≈ 0.577`. At that
corpus size the pattern is likelier to be wrong than the prose is, which is the point at
which a gate stops paying.

## Finding a published constant nothing pins

The public-surface manifests say a symbol exists. They do not say anything exercises it.
Cross the manifests against every identifier appearing in `tests/` and `examples/`:

```bash
python - <<'PY'
import pathlib, re
symbols = [
    line.strip()
    for manifest in ("core", "analysis")
    for line in pathlib.Path(f"docs/api/{manifest}-public-surface.txt").read_text().splitlines()
    if line.strip() and not line.startswith("#")
]
named = set(
    re.findall(
        r"[A-Za-z_][A-Za-z0-9_]*",
        "\n".join(f.read_text() for d in ("tests", "examples")
                  for f in pathlib.Path(d).rglob("*.py")),
    )
)
for symbol in symbols:
    if symbol.split(".")[-1] not in named:
        print(symbol)
PY
```

At HEAD that is 54 of 2,019. **Most are not defects**: a result type like `HertzContact` is
returned by a tested function and reached by attribute access, never by name. The subset
worth reading is the **constants**, and the way to settle one is to change it and run the
tests — indirect coverage through a caller counts, and only a mutation tells you whether
there is any.

Doing that at HEAD found one: `BELLEVILLE_PLATEAU_RATIO`, √2, published and used nowhere
but its own module's prose. Changing it to √2.2 failed nothing.

**Pin a constant by its property, not its digits.** Its docstring already said what it is —
"dF/dy = 0 first acquires real roots there" — so the test samples the load-deflection curve
either side: rising everywhere below the ratio, touching zero at it, turning over above.
That reads as an argument rather than as a magic number, and it also catches a change to the
curve the constant describes, which asserting √2 never would.

### Where it stands

Every constant on the 54 was mutated at HEAD. **One was unpinned** —
`BELLEVILLE_PLATEAU_RATIO`, fixed above. The other nine are pinned through a caller and
need nothing: `BALL_BEARING_LIFE_EXPONENT`, `BEARING_WEIBULL_SLOPE`,
`NUT_FACTOR_AS_RECEIVED`, `DEFAULT_POISSON_RATIO`, `UNIFORM_WEAR`, `RELEASED_DIRECTORY`,
`DCC_NAMESPACE`, `SI_NAMESPACE`, and the three `*_CITATION` strings, which are rendered into
documents that tests read.

The remaining 44 are result types — `HertzContact`, `ThinWallStress`, `BeamBendingResult`
and their kin. They are exercised by every test of the function that returns them; being
named is not the same as being reached, and this sweep can only see the first.

## Renderings nobody has looked at

Point a coverage run at `__str__` / `render` / `summary` bodies rather than at raise sites:

```bash
.venv/bin/coverage run --source=src/anvilate -m pytest -q
.venv/bin/coverage json -o /tmp/cov.json -q
```

then walk each class and ask whether **any** line of the method body is in the executed
set. On 2026-08-30, **30 of 81 never ran**. The narrowing step is mechanical: parse the
class, list its declared fields, and report the ones the method body never names. Twenty
of the thirty drop at least one field, and most of those are legitimate — a summary is
allowed to summarise. What you are looking for is narrower:

> **the field that tells two different objects apart.**

Render two instances that differ *only* in the dropped field and compare the strings. That
is also the test to leave behind, and it fails for the right reason. Three came out of the
thirty:

| Class | What printed alike |
| --- | --- |
| `ThickWallStress` | A closed cylinder and an open one at the same pressure. The longitudinal stress is the entire meaning of `closed_ends`, and it is zero on one of them — `ThinWallStress` prints the same quantity. |
| `LifterDevice` | Two lifters rated alike and weighing differently. The self weight is what the upper attachment sees on top of the rated load, and BTH-1 screening turns on that difference — the documented example is a bail that passes rated and fails rated-plus-self-weight. |
| `VerificationItem` | An item standing behind one check and the same item standing behind three. `driving_checks` is what the class's own docstring calls the link the matrix exists to make. |

A rendering that never executes is not covered by "the suite is green": nothing asserted
the old strings, so nothing failed when they changed. That is the point of running the
coverage pass rather than reading the methods — each of the three reads like a reasonable
summary and is obvious the moment two instances print side by side.

## Finding a docs page whose numbers nothing checks

The existing ratchet asks whether a page's *filename* appears in a test. That is a
substring gate: a page can be named in a test that never reads a number off it. The
stronger question is behavioural — **change a number on the page; does anything fail?**

Re-runnable sweep, one page at a time:

```bash
python - <<'PY'
import re, subprocess, pathlib
DOCS, TESTS = pathlib.Path("docs"), pathlib.Path("tests")
DISTINCTIVE = re.compile(r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+\.\d{2,})(?![\w])")
text = {p: p.read_text() for p in sorted(TESTS.glob("*.py"))}
for page in sorted(DOCS.rglob("*.md")):
    files = [str(p) for p, t in text.items() if page.name in t]
    original = page.read_text()
    match = DISTINCTIVE.search(original)
    if not files or not match:
        continue
    old = match.group(0)
    new = old[:-1] + ("7" if old[-1] != "7" else "3")
    page.write_text(original[: match.start()] + new + original[match.end() :])
    try:
        run = subprocess.run([".venv/bin/python", "-m", "pytest", *files, "-q", "-x"],
                             capture_output=True, timeout=600)
    finally:
        # `git checkout`, not the cached text. Restoring from a variable restores to
        # whatever the file said when this run started — and if a previous run was killed
        # mid-page, that is a mutation. The first version did exactly that, took a stale
        # mutation as the original, and left fifteen pages dirty.
        subprocess.run(["git", "checkout", "--", str(page)], check=True)
    print(f"{'CAUGHT' if run.returncode else 'MISSED'}  {page.name}: {old} -> {new}")
PY
```

It runs the suite once per page, so it is a sweep you run deliberately rather than a gate
in CI. Start from a clean tree and check it afterwards, because a killed run still leaves
one page mutated — the one it was on:

```bash
git status --short docs/
```

Run at HEAD it found two pages arguing from figures nothing checked. `typed-callouts.md`
quotes "a safety factor of 2.52 against 1.08" — the whole argument of the page, stated
twice — while the example asserted only its own Marin factors, so the two numbers a reader
takes away were joined to nothing. `analysis-interop.md` quotes "416,231 times larger
(25.4⁴)", which is not a fixture at all but a conversion the unit layer can do.

### Where it stands

Run at HEAD: **25 of 33 pages caught, 8 missed, and all eight are accounted for.** Before
re-running it in the hope of finding work, read this list:

| Missed | Why it is not a defect |
| --- | --- |
| `export-targets.md`, `valid-is-not-correct.md`, `research/*` (2) | External figures — package versions verified by hand, a paper's own results. On the allow-list in `test_contract.py`. |
| `agent-skill.md` | "governs over one at 99.99%" is rhetoric. Blocking outranks utilization at *every* utilization, so the figure carries no claim; the ordering is gated instead, and the test says why the number is not. |
| `evidence-attestation.md` | The prose quotes `pint 0.24.4` as the stale version a hand-written BOM once attested. A historical example, not a live claim. |
| `thermal-screening.md` | Was "the block states inputs with no computed result beside them". That was true of the block the sweep perturbed and false of the page: the isolator entry further down prints five computed figures, and they are gated now. |
| `timber-screening.md` | "§3.10" is a clause number. The number pattern cannot tell one from a value; two-decimal clause references are the sweep's standing false positive. |

Two limits to hold in mind when reading a CAUGHT: the sweep perturbs each page's **first**
distinctive number only, so a page it clears may still carry unguarded figures further down;
and it runs only the test files that name the page, so a gate living elsewhere is invisible
to it.

## Past the first figure, which is where most of them were

The first limit above is the whole finding. Running the same sweep over **every**
distinctive figure — 344 of them across 32 pages — came back **161 caught, 149 missed**,
and the missed ones were not the leftovers of the caught pages: they were the second half
of an argument whose first number happened to be gated.

Three shapes came back, and only the first is a defect in the usual sense:

1. **The coefficient inside a formula the page prints.** `0.41·B_c/D_c`, `0.25·f'm`,
   `S_u/(1.20·N_d)`, `ρ = (1 − 0.22/λ)/λ`, `F_cE = 0.822·E'_min/(l_e/d)²`. A page that
   prints the formula is claiming it is the one that runs, and the coefficient lives
   nowhere else on the page. The repair is not to compare it to a constant — it is to
   **evaluate the page's own text** and hold the result against the function, which
   catches a coefficient in the wrong row as well as one that moved.
2. **The other half of a rendered block.** Every one of these pages showed a scorecard
   block and a test read one line of it — a safety factor, an allowable — leaving the
   status word, the citation, `required minimum 1.00`, and the clause naming the governing
   limit state attached to nothing. Compare the block **record by record** against the card
   that produced it. That is one assertion loop and it covers every field at once.
3. **A tolerance one ulp too loose.** `approx(1.15, abs=0.02)` against a page stating two
   decimals admits the last digit changing. Match the tolerance to the precision the page
   prints, or the gate exists and does not hold.

And two shapes that are *not* defects, both of which the sweep will report forever:

- **A last-digit change to a large number is below the page's own rounding.** Perturbing
  `686,000 cycles` to `686,007` is a relative change of 1e-5, and a gate that allows the
  three significant figures the page states is right to ignore it. Read a MISSED on a
  6-or-more-digit figure by hand before treating it as work.
- **Narrated history.** `docs/calculation-reports.md` quotes the *wrong* output a fixed bug
  used to print. Nothing in the library should reproduce those, and a gate that pinned them
  would be pinning the bug.

### Where the all-figures run stands

Every gap it found is closed, and each gate was proved by mutating the claim it covers —
about 120 mutations, page side and library side. What is left, and why none of it is work:

| Left MISSED | Why |
| --- | --- |
| `1910.95`, `1926.251`, `§3.10` | Regulation and clause numbers. The pattern cannot tell one from a value; this is the standing false positive. |
| `686,000` / `2,850,000` / `34,700,000` cycles, and the moment and second moment in `calculation-reports.md`'s narrated example | Six or more digits, so the sweep's last-digit change is a relative 1e-5 — under the rounding the page states, and the gates allow exactly that rounding. The same substitution on `citations.md` *is* gated, because that page tells a reader to multiply it out. |
| Everything on `calculation-reports.md` after line 150 | Narrated history: the *wrong* output fixed bugs used to print. Pinning it would pin the bug. |
| `pint 0.24.4`, `pydantic 2.9.2`, the CLI's toolchain line | Version strings in worked output — external, and stale on purpose where the prose says so. |
| The `1234.56789` half of the record-precision sentence, `P(below 2.00)`, `util 0.94` | Illustrations with no case defined above them, so the figure feeds both sides of any comparison. Each gate's docstring says which figures it does not hold; see "an assertion that cannot fail" below. |

Running it over every figure costs ~380 test runs. Spread the pages over independent copies
of the tree (`git archive HEAD | tar -x -C worker/`) and run six at once — but **hold a
tree for the whole page**, since a thread pool hands out threads in completion order and
two pages mutating one copy is silent nonsense rather than an error. Group-testing the
page first (mutate every figure at once; only split if something fails) pays only on pages
where nothing is gated, and costs more than it saves on the rest.

Both are gated now, and both gates read the page rather than a copy of it. Where a page
states inputs *and* a result, rebuild the case from the page's inputs. Where the page's
block *is* the output, state the inputs in the test and compare — reading the values back
out of the rendered block makes the page its own fixture, and it will then agree with
itself however far it drifts.

## The same design, written in two unit systems

Every check here takes dimensioned quantities and converts internally, so the unit the
caller writes should not be able to change the answer. That is a property a sweep can
check, and nothing was checking it.

The sweep: wrap every function in `anvilate.analysis`, `anvilate.standards` and
`anvilate.tolerance`, record one real call each during an ordinary suite run — **1,542
functions** — then replay each recorded call with every argument converted to US customary
base units (`pint`'s `ureg.default_system = "US"`, so a metre becomes a yard and a newton a
pound·yard/s²) and compare the two results field by field. Same physical inputs, different
spelling, and the answers must agree.

One disagreement came back, and it opened a class:

    DIFFER  analysis.coupling.flange_coupling_bolt_count: 4.0  vs  5.0

**An integer count is the answer to a division, and the division is done in floating
point.** 2000 N·m over a 100 mm bolt circle on 5 kN bolts is exactly four bolts; write the
same radius in feet and the quotient is 4.000000000000001, and a bare `ceil` buys a fifth
bolt. Four functions had the shape, and the sweep only reached the first — the other three
take plain floats or fit exactly in metric, so no conversion moves them:

| Function | The exactly-fitting case | Was | Is |
| --- | --- | --- | --- |
| `broaching_teeth_in_cut` | a 6 in workpiece at a 0.5 in pitch | 11 | 12 |
| `flange_coupling_bolt_count` | 2000 N·m, a 100 mm circle in feet, 5 kN bolts | 5 | 4 |
| `minimum_teeth_to_avoid_undercut` | φ = 30°, k = 0.5 (2k/sin²φ = 4) | 5 | 4 |
| `minimum_sprocket_teeth_for_chordal_variation` | the target a 23-tooth sprocket meets | 24 | 23 |

The broaching one is the one that matters: teeth in cut sets the instantaneous cutting
force, so the undercount reported a load 8% below the one the broach actually carries. The
other three err upward, which is harmless in the part and still wrong in the answer.

So: **a whole count comes from `_counting.whole_count_ceil` or `whole_count_floor`, never
from `math.ceil` or `math.floor`.** They snap a ratio within a relative 1e-9 of an integer
onto it and round only what genuinely falls between two — a tolerance far below any
engineering resolution and far above what a conversion and a division accumulate. Pin the
new count on the exactly-fitting case, on a case that truly falls between two integers, and
where the inputs carry units, on the same design written two ways.

Two more results the sweep reported, and neither is a defect. `laminar_boundary_layer_
thickness` and `laminar_skin_friction_coefficient` refused the converted call: their test
input sits *exactly* on the Re = 5·10⁵ transition, so a conversion moves it across a guard
that is correctly there. And `half_sine_shock_amplification` takes `int((1+β)/(2β))` on a
bound that is an integer whenever ρ is a half-integer — ρ = 2.5 computes it as
2.9999999999999996 — but the dropped endpoint is `sin(2πρ)`, which is exactly zero at every
ρ that makes the bound whole, so the term it loses never governs the maximum. Reach the
survivor before writing the excuse; both of these were reached.

### The same harness, pointed at inert arguments

Once every function's real call is recorded, the cheap follow-up is to **nudge each argument
and require the answer to move**. A parameter that is accepted, validated and then never
read is a parameter a caller will believe went into the number.

Run it as written and it reports 143 arguments. Almost all are the fixture's fault, not the
code's, and two rules cut it to **11**:

- **Record four *different* calls per function, and report a parameter only if it is inert
  in every one.** One recorded call is often at a degenerate point — `slider_crank_
  displacement` at top dead centre is zero for any crank radius, `sunset_hour_angle` at the
  equinox is 90° at any latitude — and the parameter is read perfectly well a millimetre
  away.
- **Nudge by ±40%, not 1%.** A parameter that only matters in another branch (`web_thickness`
  in `aisc_plate_girder_flange_stress` reaches the answer through k_c, which a *compact*
  flange never consults) needs a nudge big enough to cross the branch. Take a refusal as a
  reaction: an argument that a guard rejects is an argument that is read.

Of the 11 survivors, ten are the same two shapes one layer down — a classification that a
40% move does not reclassify, or a load combination the recorded case is not governed by.
The one real finding: `bearing_fundamental_train_frequency` and `bearing_ball_spin_
frequency` require a `number_of_rolling_elements` that neither formula contains. The cage
turns at one rate and an element spins at one rate however many elements the bearing
carries; the count is taken so that all four defect frequencies share one set of inputs and
one validation. That is a good reason and it was written nowhere, so both docstrings now say
it and a test pins it — the two ignore the count exactly while BPFO and BPFI scale with it.

Note for the next run: `int` arguments need their own nudge. Scaling an `int` by 1.4 and
rounding is what crosses a band; adding one almost never does, and a threshold parameter
will report inert for that reason alone.

### And once more, for outcomes nothing can produce

Third question for the same recorded calls: **which declared outcomes can no input reach?**
Sweep every numeric argument over 10⁻³ to 10³ around its recorded value, collect the enum
members the functions actually return, and subtract from the members the enums declare.

Read the report with one distinction in hand, because it decides which lines are work:

- An enum that is an **input vocabulary** — `ModuleScope`, `ToleranceClass`, `ServiceClass`,
  `CurveSurvival` — is chosen by the caller, not computed, so a numeric sweep can never
  reach its members and reports them all. Not findings.
- An enum that is an **output classification** is a claim about what the screen can tell
  you, and a member nothing produces is a claim the library cannot honour.

One of those came back. `AluminumLimitState.LATERAL_TORSIONAL_BUCKLING` had **no producer,
no consumer, no test and no docs line** — `grep` over the whole tree found its declaration
and nothing else. `aluminum_compression_strength` computes three states and returns the
smallest, so no input could ever report it, and a caller matching on it wrote dead code. It
is gone, and `_CASES` in `test_aluminum_formulas.py` is now a totality gate: every member of
the enum must be the expected mode of a row, and every row is a case that runs. Beam
lateral-torsional buckling *is* screened — `aluminum_lateral_torsional_moment`, ADM §F.4.2 —
it simply answers with a moment rather than a compressive stress, which is why it never
belonged in this enum.

## The gate that stopped at the package boundary

Section 6 above says changing the public surface is a deliberate act with a diff, and the
gates that enforce it covered `anvilate.analysis` and the top-level modules. Eight
sub-packages had none — and asking the obvious question of each (does the package publish
what its modules declare?) found four that had drifted:

| Package | Withheld | Why it matters |
| --- | --- | --- |
| `units` | `AmbiguousRotationalSpeedError`, `AmbiguousCountRateError`, `OffsetTemperatureError`, and the five converters that close those traps, plus `build_registry` | The package published its unit-error family and not these. You cannot `except` what you cannot import, so telling an ambiguous rpm from any other unit error meant reaching into `anvilate.units.rotation` — a path under no contract at all. |
| `standards` | `WeldDetailCategory`, `WeldStressKind`, `EN1993_NORMAL_DETAIL_CATEGORIES` | The whole EN 1993-1-9 detail-category vocabulary, while the curve function that consumes it was published. |
| `spec` | `Interface` | The discriminated union a caller annotates with, next to both of its members. |
| `spec`, `units` | `Envelope`, `require_finite` | The other direction: published by the package while the module defining them called them private. |

Three gates now, and the shape of the third is the point. **Only the forward direction is
asserted** — every symbol a module declares must be published by its package — because a
package may legitimately re-export from outside its own modules, as `anvilate.report` does
with `Derivation`. The reverse half is covered by a separate gate that every `__all__` name
resolves, which is worth having on its own: `__all__` is checked by nothing at import time,
so a stale name breaks `import *` and nothing else.

`export` and `packs` are exempt, and the exemption is held to its story: 463 example imports
come from `anvilate.units` and none from `anvilate.packs` itself — a pack is addressed by
submodule. So a namespace package must publish **nothing**, which is what keeps the
exemption from becoming a half-aggregating package where some symbols are re-exported and
the rest are invisible.

## A summary line is not a scorecard

`examples/README.md` is a curated index of 183 of the examples, and its entries quote the
numbers that make each one worth reading: "collapses the margin to 3.28", "runs 7.38 MPa
past the 6.5 MPa allowable". Nothing checked those numbers against anything, so the obvious
sweep is to run each named example and look for its claimed figures — matched at the
precision the entry itself states, since `11.6 mm` is a correct rendering of `11.574`.

**249 of 414 decimal claims were nowhere in the example's own output.** Not because they
were wrong. Because of this:

    scorecard FAIL (3 checks); governing: tension plus sheave bending vs breaking strength

That is the whole of what `hoist_sheave_bending.py` printed, and the index for that file
quotes five safety factors — every one of them on an entry the example computed and threw
away. `Scorecard.__str__` is one line on purpose and its docstring says why; `print(card)`
is the lazy path straight to it, and **100 of the 158 examples that print a card took it**.
A reader who ran one was told something failed and not which check.

`Scorecard.report()` is the other call — the entries' own renderings above the summary's
own, nothing computed — and those hundred sites now use it. Unmatched claims fell from 249
to **62**, and the residue is a different thing: intermediate quantities (`7.38 MPa`, a
groove pressure) that the example computes and no entry carries. Those are per-example work,
not one fix.

The gate is in `test_examples.py` and reads the *printed text*, not the objects, because the
objects were always right: a summary claiming three checks must have three entry lines above
it. It also asserts that at least 150 examples print a card at all, so a change to the
summary's wording fails loudly instead of quietly gating nothing.

## A map that has to decide, and the three drafts of its gate

`scorecard._STATUS_RANK` carries the house rule in a comment on itself. It replaced an
if-chain whose bare `return 0` handed `OVER_MARGIN` the passing rung, so an over-engineered
check lost every tie-break and the card named the wrong governing one. The repair was to make
the map **total over its enum** and let a new member be a loud `KeyError` at the one place
that has to choose. Two other modules copied the comment.

A convention held by comments is not held. `margin_of_safety._STATUS_ORDER` broke it: three
of six statuses, subscripted once, and the result compared only against zero — so a
two-answer question was being answered by a partial ranking, with `KeyError` waiting for the
first row carrying any of the other three. `_row` could not produce one, but `MarginRow.status`
is typed as the whole enum, so a row built directly, or one new branch, would have found it.
It is now the named function `_evaluated_first`, which is what the sort actually wanted.

**The census is worth more than the fix, and getting it right took three drafts.** Each draft
accused correct code, and each time the code was right and the detector was wrong:

| Draft | What it flagged | The guard it could not see |
| --- | --- | --- |
| 1 | every partial enum-keyed map, 26 of them | most are *membership* sets — `_CARRIES_TANGENT_PLANE` is a set of names and partial by nature |
| 2 | 8 maps that are subscripted | a validator refusing with `support not in _MOMENT_CHECKS` makes the later subscript safe |
| 3 | 5 maps | an explicit branch — `member.support is Support.OVERHANG` dispatches away before any `Support`-keyed map is read |

The fourth draft passes with **no exemptions at all**, which is the result worth having: the
gate is not an exemption list wearing a gate's clothes.

**The relaxation was checked against the bug before being believed.** Each refinement makes
the census accuse less, and the third one — excusing any member the module compares against
by identity — could easily have excused the real defect too. It does not:
`margin_of_safety` compares no `CheckStatus` member by identity anywhere, so `_STATUS_ORDER`'s
three gaps stay uncovered. That was verified by putting the bug back and watching the census
fail on it. A gate relaxed until it passes is worse than no gate, because it reports safety.

The detector's four shapes are pinned directly in `test_the_detector_tells_the_four_shapes_apart`,
since none of them is visible in the census's own green result.

## A constant nobody reads

A constant in this library is rarely a convenience. It is a refusal's `source=` — where a
corrected value comes from — or a `_CLAUSE_*` naming the clause a number is cited to, or the
table a check consults. So a module-private constant **nothing reads** is a claim made and
not made: the text sits beside the live ones, reads as though it were in force, and is not.
Ruff cannot see it. F841 is local scope, and a module-level name is never "unused" to it, so
there was nothing at all between a leftover and the source.

Twenty-four of them, found by reading every module's own loads out of its syntax tree and
subtracting everything any file under `src/`, `tests/`, `tools/` and `examples/` imports or
reads as an attribute — which is how a private name leaves its module, and the only two ways
it can. The sweep is deliberately wide in the direction of mercy: a constant one test
imports is in force.

Two were struck in the same change, both superseded leftovers whose comments described a
mechanism that is **no longer there** — which is the part worth noticing, because the comment
still reads as documentation of how the code works:

- `dcc.py`'s `_SI_PREFIX` anchored a regex scan for a measured value's line number, with six
  lines explaining the bug it avoided (`<dcc:value>` in the identification block, pointing a
  reader at a serial number instead of a measurement). The scan was replaced by a pull parser
  that tracks the open-element stack and checks the path — exact where the regex was
  positional, and carrying its own note about the same hazard.
- `context.py`'s `_STEP_SUFFIXES` was superseded by the `_READ` table, which carries every
  suffix and what each one reads.

The remaining 22 are [`docs/api/unread-constants.txt`](api/unread-constants.txt), one line
each with its kind and what it was for, and the gate in
[`tests/test_unread_constants.py`](../tests/test_unread_constants.py) reads it **both ways**:
a constant nothing reads and that is not listed fails by name, and a line whose constant is
now read — or gone — fails too, so the list cannot stand still while the code moves
underneath it. The count may only shrink.

**One of the 22 is not a leftover.** `en1993_bolts.py`'s `_PRELOADED = ("B", "C", "E")` says
which EN 1993-1-8 categories require a preloaded bolt, and so a class 8.8 or 10.9 one. That
is a rule of the standard, written down and applied nowhere: no function in the module takes
both a category and a bolt class, so a category C connection screened with a preload the
caller computed for a class 4.6 bolt is not refused. The `rule` kind exists in the ledger to
keep that line distinguishable from the sources and citations around it — it is the kind to
read first, because the deadness of the constant is the smaller half of what it says.

An empty sweep is what this gate returns on a clean tree, so its mechanism is pinned on
sources whose answer is known: a planted constant nothing touches is found, and four that are
read — in the module, by an import, under an alias, and through the module object — are not.
Both ends were then proved on the real tree, by adding a leftover and by reading a listed
constant inside an existing function.

## A property is not a load

A load has a sign, and often a meaning for it: a compressive axial force, a reversed torque,
an attractive charge. A **property** does not. So `negate one argument and see what happens`
is two questions, not one, and the second has a right answer independent of the subject: a
negative modulus is not a softer material.

Negating one argument at a time across every public analysis function the guard-sweep harness
can reach — 3,111 arguments — sorts into four answers: 2,817 refused, **127 negated**, 107
changed some other way, and 59 came back unchanged. The 127 are not all wrong. `coulomb_force`
with one charge negated is an attractive force and the sign is the answer;
`buck_output_voltage` and `capacitor_charge` are the same. Deciding per function whether an
answer should carry a load's sign is design and not a defect, so it stays a measurement — but
a measurement nothing holds is one the next change can move without anybody seeing it, which
is what [the census below](#the-census-that-holds-the-rest) is for.

**Inside it is a class with no judgment in it.** Nineteen arguments that name a material
property took a negative value, and what came back was worse than a sign error:

| function | property | answer |
| --- | --- | --- |
| `critical_crack_length` | `fracture_toughness` = −50 MPa·√m | **19.8944 mm**, exactly what +50 gives |
| `cylinder_axial_buckling_stress` | `elastic_modulus` = −200 GPa | −1210 MPa critical stress |
| `euler_buckling_load` | `elastic_modulus` < 0 | a negative critical load |
| `yield_safety_factor` | `yield_strength` < 0 | a negative factor, which reads as a failure |
| `sutherland_viscosity` | `reference_viscosity` < 0 | a negative viscosity at temperature |

The first row is the one to look at. K is squared in the formula, so the sign does not survive
to the answer: the function does not return something odd, it returns **the right number from
the wrong input**, and nothing downstream can tell. A zero property is the same class — a zero
modulus gave a critical stress of exactly 0 MPa, and a zero toughness a crack length of 0 mm.

Seventeen of the nineteen are fixed here, each module gaining the `_require_positive` its
geometry operands already had (torsion.py and beam.py took this fix for a zero diameter first).
The two that stay are `hall_voltage` and `hall_carrier_density`: their argument is a
`flux_density`, which matched a name pattern and is a field with a direction.

[`tests/test_property_sign_sweep.py`](../tests/test_property_sign_sweep.py) holds the class
from now on, through the same harness: every property-like argument it reaches must refuse a
negative **and** a zero, with a remedy naming that argument. It found that far more functions
already guarded their properties than the sweep first reported — the first draft demanded a
remedy whose subject *is* the argument, and this package's convention is a subject that lists
several (`"force, diameter, thickness, and elastic_modulus"`), so the gate looks for the
argument as a word inside it. Reverting the seventeen fixes brings back 35 accepted values,
which is how the gate was proved rather than by its green result.

### One sign, two right answers

The dead-constant sweep ([above](#a-constant-nobody-reads)) turned up
`torsion._require_torque_magnitude`, a function whose docstring states a real defect —
"`shaft_diameter_for_torque` rejects a negative torque outright; the forward functions
accepted it and returned a negative stress or a negative twist" — and which nothing ever
called. It was right about the defect and would have been wrong to apply as written, because
it is keyed on `torque` and torsion answers two different questions with it:

- A **peak shear stress** is a magnitude. A peak of −18.9 MPa is not a stress, and it divides
  into a negative safety factor that reads as a failure while the number behind it is not a
  stress at all. All eight stress functions now take the magnitude.
- A **twist angle** is signed. A reversed torque twists the shaft the other way, and that is
  the answer, not noise. The twist functions are left alone.

`shaft_von_mises_stress` was already sign-free, because it squares the torque. The module's
inverse stays stricter than its forward functions — it refuses a negative torque rather than
reading its magnitude — on the grounds that a refusal is a missing answer and not a wrong one.
The dead function's other half, a refusal of a **zero** torque, is not landed: a load case
that does not twist the shaft has a peak shear stress of zero, and that is true.

### The rule that was written down and applied nowhere

The dead-constant ledger's `rule` kind had one entry, and it left the list the way that kind
is meant to: by having its rule applied, not its constant deleted.

`en1993_bolts._PRELOADED = ("B", "C", "E")` says which EN 1993-1-8 categories preload their
bolts, and so need a class 8.8 or 10.9 one. Nothing read it. The reason it stayed missing is
worth more than the fix: it is the **only** rule in that module needing both halves of the
declaration, and no function had both. `preload_force` sees the class and not the category;
`slip_resistance` saw the category and a `preload` in newtons. So the module did refuse a
preload for a class 4.6 bolt — to the caller who asked it for the preload. The caller who
brought a figure from a torque-tension test or a supplier's data, declared category C, and
asked for a slip resistance got one. A force says nothing about the bolt it came from.

`preloadable_class_for_category` is that check, and `slip_resistance` now takes the bolt
class for the same reason it already required the category. The test walks the **product** of
the two enums — all five categories against all seven classes — rather than the pairs that
occur to a reader, and closes the loop against the other end of the rule by checking that the
classes `preload_force` will serve are exactly the preloadable ones. Six mutations were tried
on it: dropping E from the rule, allowing 8.8 alone, turning the refusal off, unwiring it from
`slip_resistance`, widening it to every category, and pointing the remedy at `category`
instead of `bolt_class`. Each fails.

### The census that holds the rest

Three findings came out of negating one argument at a time — seventeen material properties
that took a negative value, eight torsion functions that reported a signed peak stress, and a
twist angle that was right to keep its sign. Then the measurement had nothing holding it. The
next change to a formula could move an argument from `refused` to `signed`, or quietly start
reading a load as a size, and no test in the repo would notice; the three findings would have
to be rediscovered by running the sweep again and remembering what it said last time.

So the sweep is a committed census: [`docs/api/load-sign-response.txt`](api/load-sign-response.txt),
written by `tools/audit/load_signs.py`, one line per argument —
`module.function | argument | response` — where the response is `refused`, `magnitude`
(the same answer: read as a size, or squared out of the formula), `signed`, `other`, or
`shape`. It is **not** a rule. There is no right answer to "what should a negated charge do",
and a file that pretended otherwise would be an exemption list wearing a gate's clothes.
What it holds is that nothing moves silently. 3,111 arguments, in 10 seconds.

Its gate, [`tests/test_load_signs.py`](../tests/test_load_signs.py), has three independent
ends, because a census has three ways to lie:

1. **The page is what the library does today** — regenerate and compare, which catches both a
   stale page and a hand edit.
2. **The rows that carry a judgement are named**, not left in a count. A census of 3,111 lines
   passes whatever it says, so the way to defeat end (1) is to change a formula and regenerate
   the page; it then agrees with itself perfectly. Both of this session's fixes were put back
   *and the page regenerated*, and the pinned rows caught each one.
3. **The floor and the resolvability** — at least 3,000 arguments reached, every row naming a
   public function and one of its own parameters. The binder reaches what it can reach, so a
   harness that broke would write a short file and agree with it.

## One module, two answers about the same sign

A census answers the question it was asked. The useful thing about having one committed is
that it can be asked a *second* question, by joining it with itself.

Take [`docs/api/load-sign-response.txt`](api/load-sign-response.txt), group its rows by
module and argument, and look for an argument that one function of a module **refuses** a
negative value for while another function of the same module accepts one. Twenty-one
arguments were split that way. Fourteen rows of the census moved as a result:

- `illumination.lumen_method_illuminance` returned a **negative illuminance** for a negative
  luminous flux, while the module's own inverse, `lumen_method_luminaire_count`, had always
  refused a non-positive Φ, and `diffuse_surface_luminance` refuses to be *handed* a negative
  illuminance. The module had decided; one function of five never said so.
- Three of the four readers of a bolt `preload` accepted a negative clamp force.
  `bolt_load_in_joint` refuses it, by way of its separation check — a joint whose clamp starts
  below zero is already open. `joint_separation_load` returned a negative separation load, and
  `torque_for_preload` a negative tightening torque, which is not an instruction a shop can
  follow.
- `fracture.stress_intensity_factor` returned a **negative K** for a compressive remote
  stress. Under compression the crack faces close and carry the load; there is no crack-tip
  singularity to amplify. `strain_energy_release_rate` then squared that K back to a positive
  energy release rate for a crack that is not growing, and `crack_tip_opening_displacement`
  divided *that* by a yield strength. The module's `critical_crack_length` and
  `crack_tip_plastic_zone_size` had both already decided the question.
- Four `gear` forms rated a tooth on a **signed** tangential load, beside a fifth,
  `agma_contact_stress`, that refuses one — and says why in a comment: σ_c grows with the
  square root of the load. The bending forms have no square root and so said nothing. A
  reversed drive returned a negative root stress, which clears any allowable it is screened
  against, and the two sizing inverses returned a negative module: a tooth size no cutter can
  make. Reversing the drive loads the other flank of the same tooth, so the rating is the same.
- `weld.fillet_weld_leg_for_load` told its caller, in the text of its own refusal, that
  `fillet_weld_throat_stress` "refuses outright" a sign-reversed load. It did not. It returned
  a negative throat stress, which clears every allowable. The throat carries the load either
  way it is applied — which the element sign sweep had already **declared**, in
  `_DIRECTION_FREE`: "a fillet weld's throat shear does not depend on its direction". The
  screen implemented that by reading the magnitude of the stress it was handed, so the card
  was right and the declaration passed; the stress function underneath kept the sign. It is
  the magnitude now, the refusal message says what is true, and `screen_welded_connection`
  shows the figure the formula used, so its substituted line evaluates to the stress printed
  under it.

### A split is a question, not a defect

The remaining 13 splits are right, and the same module being inconsistent is the *reason*
they are right. `torsion.shaft_diameter_for_torque` refuses a reversed torque because it is
sizing a shaft; `shaft_torsional_stress` reads the magnitude because a reversed torque is the
same peak shear; `shaft_twist_angle` keeps the sign because which way the shaft turns is the
answer. Three answers, one parameter, one module, all correct.

So those 13 are a ledger with a written reason each —
[`docs/api/split-sign-decisions.txt`](api/split-sign-decisions.txt) — and
[`tests/test_split_sign_decisions.py`](../tests/test_split_sign_decisions.py) is its gate:

1. **Both ways.** An unlisted split fails, and so does a listed entry that is no longer one.
   A reason cannot outlive the thing it explains.
2. **Each reason names a function from each side.** This is the one check that makes a reason
   specific rather than an essay about signs: naming what refuses *and* what does not forces
   the writer to have looked at both, and leaves the next reader somewhere to go.
3. **The entries that carry a judgement are pinned**, and so is the closure of the fourteen.
   The ledger is hand-written while the census is generated, so the way to defeat end (1) is
   to revert a fix, regenerate the census, and write a fresh entry for the split that reopens.
   That was done, for the lumen method, and end (3) caught it.
4. **The detector is tested on four censuses it has to read correctly**, including the one
   that matters: the same argument name in two different modules is two arguments, not a
   split. `current` reaches eleven modules that share nothing but the word, and ten of them
   refuse a negative one; keyed on the argument alone that would read as one large split
   instead of the two real ones, in `dc_circuit` and `hall_effect`.

The cap only comes down. A new split is a question to answer, not an entry to add.

## The worked line that contradicts the card above it

A scorecard screens a magnitude. `strength_scorecard` reads the size of the stress it is
handed and `deflection_scorecard` the size of the deflection, which is right — a reversed
transverse load bends the beam just as hard, and five element fields are declared
direction-free on exactly that ground in
[`tests/test_element_sign_sweep.py`](../tests/test_element_sign_sweep.py).

The **derivation** printed under the verdict went on carrying the signed figure. Negate a
signed field across the element corpus and twenty-two cards contradicted themselves:

| the card said | the worked line under it ended at |
| --- | --- |
| `deflection 2.963 mm vs limit 16.000 mm` | δ = −2.96296 mm |
| `safety factor 9.38 vs required minimum 2.00` | σ_b = −26.7 MPa |
| `safety factor 0.67 vs required minimum 2.00` | σ_p = −375 MPa |
| `safety factor 144.25 vs required minimum 2.00` | τ = −1 MPa |

Nothing noticed, because each half was self-consistent. The card screened a magnitude; the
line substituted its own inputs correctly and evaluated to its own printed result. The
disagreement exists only *between* them, which is the same place the last chunk's findings
lived.

The fix is `_screened_magnitude` in `anvilate.packs.structural`, used by the four screens
whose limit states are sizes — the beam member (bending, shear and deflection), the bolted
connection (bolt shear and plate bearing), the lifting lug and the welded connection. The
analysis functions underneath keep their signs, because a direct caller asking
`cantilever_end_load` for a deflection wants to know which way the beam went. It is the
screen, which has already decided to read a size, that computes one.

### A screen that accepts its element and then refuses

The same sweep, pushed harder, found a second thing. A repair hint runs only on a FAILING
entry, so no card the corpus screens as declared reaches one. `screen_welded_connection`
asks `fillet_weld_leg_for_load` for the leg that would meet the margin — and that inverse
refuses a non-positive force. So a weld that **failed** under a reversed load raised out of
the screen, losing the FAIL its own card had already reached along with the repair beside it.

Three more came from the other direction: `feeder.reactance`, `retaining_wall.vertical_load`
and `beam_member.load_position` were declared in `signed_fields`, which exempts a field from
the model's own refuse-a-negative guard on the ground that its sign means something. Nothing
downstream accepted the sign — every offset-load case refuses a position outside (0, length),
and the voltage-drop and overturning relations refuse a negative reactance and a negative
surcharge. The declaration bought nothing but a worse error: the same refusal, two layers
down, out of a screen that had already accepted the element, instead of from the model that
knows the span and can name the field with its own remedy.

[`tests/test_card_derivation_agreement.py`](../tests/test_card_derivation_agreement.py)
holds both: no card prints a negative figure as the result of a line it screened the
magnitude of (one exemption, `pump_duty / NPSH margin`, because a negative margin is
cavitation and the card reports the same signed figure), and a screen that accepts its
element returns a card. Four mutations prove the first end and two the second.

### The third end, written and thrown away

A `ScorecardEntry` carrying a `comparison` states the figure it measured, so comparing that
figure's sign against the worked result's looked sharper than reading the result alone. It
**cannot fail.** Both numbers come from the same quantity — `deflection_scorecard` is handed
`result.max_deflection` and the derivation is built from `result.max_deflection` — so they
can only disagree if someone takes the magnitude of exactly one, which is not a mistake
anybody makes. It passed every mutation that broke the gate beside it. A gate that cannot
fail is worse than no gate, because the next reader counts it; it is written up here instead
of shipped.

## A repair you cannot act on

A failing check carries a repair hint, and where an inverse exists the hint names the
*value* that lands the required margin: "increase `plate_thickness` to 14.1 mm". Two gates
already held those values — that the lever is recorded in
[`docs/api/repair-levers.txt`](api/repair-levers.txt), and that some test would notice if
the number were 5% wrong. Neither can tell whether the number **works**: a hint can be a
correct solve of the wrong relation, and every test that asserts the number still passes.

[`docs/api/design-inverses.txt`](api/design-inverses.txt) states the contract for an
inverse — "an inverse's answer, fed back into its forward check, lands EXACTLY at the
required margin". A repair hint is that claim one layer up, so it gets the same treatment:
drive each corpus element into FAIL at three required factors, set the field the hint names
to the value it gives, and screen again. 107 hints across 22 element types. Two did not
land, and a third looked as though it had not:

- **A lever that stops being one.** `screen_bolted_connection` solves the edge distance
  from R_n = 1.2·l_c·t·F_u, which is linear in the clear distance. But §J3.10 takes the
  *lesser* of that and the 2.4·d·t·F_u bearing-deformation cap, which the edge distance does
  not move at all. Applying the hint took the clevis from 1.76 to 2.56 against a required 6
  — a detailer who cut the plate to it would find the check still failing. Both terms are
  linear in the plate thickness, so that is the knob once the cap governs. The screen's own
  code says "§J3.10 takes the lesser" two hundred lines above the hint that ignored it.
- **A repair that breaks something else.** At a required factor of 20 the bolt-shear hint
  asked for a 72.8 mm bolt in a plate with 30 mm of edge distance — a hole through the plate
  edge, which the model also refuses. And a bigger bolt *shortens* the clear distance the
  tear-out is linear in, which the module's own comment says in so many words: "a bigger
  bolt makes tear-out worse". Directional, with the edge named.

The third case is the one worth writing down, because the obvious fix was wrong.
`screen_shear_plate` solves a net shear area of 6,250 mm² on a plate whose gross area is
smaller, and `ShearPlate` refuses a net section larger than its gross one — so the edit
could not be entered **on its own**. I capped the solve at the current gross area and made
the hint directional there. Four tests in `tests/test_structural.py` then failed, and one
of them, `test_each_tension_limit_state_solves_its_own_area`, states the contract I had
just broken: the card carries a hint for the gross section *beside* the net one, and the
pair is meant to be entered together. A ceiling on today's gross area is a wrong answer
dressed as a safe one. The cap came out, and instead the gate falls back — where a single
edit is refused, it applies every solved hint on that card at once and asks the same
question of the result. Four hints land only that way, and a floor asserts that at least
one still does, so the branch cannot quietly become dead code.

Only the bolt case needed the third required factor to appear. One factor would have missed it,
which is why [`tests/test_repair_round_trip.py`](../tests/test_repair_round_trip.py) sweeps
3, 6 and 20: a hint's branch can depend on how far short the check falls, and that is
exactly where the cap was hiding. Five mutations prove the gate: each of the two fixes put
back, two solves made 5% short — the one case the existing value sweep already covered, so
that the new gate is known to subsume it rather than assumed to — and the all-together
fallback switched off.

## One card, two values for one field

The round trip above asks whether each hint lands its own check when it is **the only edit
made**. That is not the question a caller asks. An agent holding a failing card applies the
repairs it was given, and `repair_hints()` is one hint per *check* — so a 10 mm cover plate
failing bending and flatness at once hands back 28.6 mm and 13.2 mm of the same
`thickness`. Whichever the caller writes last, the other check is still failing, and every
test on both values passes, because each value is a correct solve of its own check.

Grouping the corpus's hints by `(element, parameter)` found ten pairs doing it: the lifting
lug, the bolted splice, the gear mesh, the transmission shaft, the guardrail, the shaft key,
the ventilation zone and the cover plate. It is the same lens as the sign census two
sections up — a page the library already produces, asked a *second* question by joining it
with itself.

The resolution is `Scorecard.governing_repairs()`: one repair per parameter, the largest
value where the direction is to increase and the smallest where it is to decrease. A
directional hint governs over a solved one on the same parameter, because it is the
statement that no single value reaches the margin and a value beside it would contradict
that. 32 multi-lever cards over 13 element types then clear every failing check whose lever
the set carried a value for.

Two survive it, and both are real couplings rather than wrong solves:

- **Pulled both ways.** A compression spring's `solid-height clearance` wants a longer
  `free_length` and its `lateral buckling` a shorter one. The spring's own hint already said
  so in words — "against which the clearance check pulls the other way" — and nothing on the
  card carried it. There is no governing value, so the parameter is named as contested and
  no hint for it is returned: the pair is reported apart from the repairs for the same reason
  `completeness()` reports its two counts apart.
- **A repair the other repair undoes.** A lighting installation solves
  `input_watts_per_luminaire` down to 5.87 W, which lands the margin exactly — at the
  declared count of 20 luminaires. The illuminance check on the same card asks for 114 of
  them, and the density is count × watts ÷ area, so applying both leaves 1.05 against a
  required 6. Making one check's lever depend on another check's repair is a design change,
  not a fix.

Both are in [`docs/api/coupled-repairs.txt`](api/coupled-repairs.txt), which the gate reads
both ways: an unlisted coupling fails, and so does a listed one that no longer couples. Each
reason has to name the two checks by the names that appear on the card, because a coupling
between two checks explained in terms of one explains nothing. Six mutations prove it,
including the governing pick swapped for the first hint, `max` swapped for `min`, and a
contested parameter handed a value anyway.

The surface that mattered was `journey.next_steps`, which is what an agent follows: a `set`
step per failing check, in card order. Ten (element, lever) pairs in the corpus got two of
them for one field — the transmission shaft got three — and a step list is applied in order,
so the value that survives is the last. In five of the ten pairs -- eleven of the
twenty-four (pair, required factor) cases -- that last value was not the governing one, so
the agent's final write undid the repair it had made two steps earlier, and both values
were individually correct and individually tested. The steps are one per lever now, with the
other claims on that lever stated beside the value as a fact about the card rather than a
promise about the result; a contested lever gets a single step naming both checks.

The calculation report had the same shape of problem one layer further out. It prints a
repair under each failing check, which is right — the line belongs to the check — but a
reviewer holding a report with two checks on one lever reads 28.6 mm on one page and 13.2 mm
on another and is left to work out which to cut to. The margin summary now closes with the
governing set, one line per lever, and names a contested lever rather than printing one of
the two values. Both renderings carry it from one definition, because a summary correct in
the text and missing from the HTML is a bug this repo has had before.

The first draft of that sentence said **six** of the ten. It was read off a probe that
printed one required factor per pair and never looked at the others, and it went into three
pages and a commit message before anything recomputed it. The number is five pairs, and
eleven of the twenty-four (pair, required factor) cases. A count written in prose has no
gate unless something recomputes it, so `test_the_count_the_pages_quote_is_the_count_the_corpus_holds`
measures it from the cards and a second test asserts the pages still say it — a pinned
number whose prose has moved on pins nothing.

## The one line a reader acts on, in the wrong units

The US calculation report for a lifting lug printed `t = 0.472 in` under the check, and
then, two lines down, `repair: increase thickness to 16.01 mm`. Every figure on the page is in
the document's declared system because each surface asks `ReportSection` for it — the
verdict, the worked calculation, the glossary of inputs — and the repair hint was the one
that did not. It is also the only line on the page a detailer acts on, and `16` is a
plausible number of inches.

Four surfaces print a repair and all four did it: both forms of the report, the evidence
bundle's check block, and `anvilate check`. The fix is one definition, `RepairHint.rendered
(system=...)`, which the four now call. It keeps four significant figures rather than
falling to conventional precision, for the reason the hint's own `__str__` does: a hint is a
target to round up from, not a measurement, and `render()` would have written the lug's
0.6299 in as 0.63 in — below the value that lands.

Underneath it was a second fault that had never fired. Two places recovered "the unit this
system reads a quantity in" by splitting `render()`'s answer on its last space. That is
right for `"0.630 in"` and returns `"2"` for `"6.20 in ** 2"`, so the first scorecard
comparison carried in an area, a section modulus, a moment or a power density would have
raised `could not read the unit '2'` out of the renderer of a document rather than printing
it. Nothing had failed because no check in the library carries one today: an instrument that
harvested every `Comparison` built across 936 tests found sixteen units and every one of
them simple. `units.system_unit` is that question asked once, and a sweep holds every
comparison and every hint the element corpus produces against both systems, so the next
compound unit lands on a test instead of on a reader. Seven mutations prove the pair,
including the split idiom put back and the hint's precision dropped one figure.

## Two systems in one equals sign

Rendering the repair hint through the declared system raised the question of how many other
figures never went through it. A declared system converts **per dimension** — `UnitSystem`
names one unit for a length, a force, a stress, a moment, an area and a handful more, and a
dimension it does not name is printed in whatever the screen wrote it in. Inside an
otherwise-converted substituted line, that is two systems in one equals sign.

A sweep of every quantity the element corpus renders — every comparison, every derivation
input, every result, 400-odd quantities across 20 dimensions — asked it of all of them at
once. Eight dimensions came back unmapped and visible on a US page: a US pump report printed
`1000.00 kg/m³ · 9.81 m/s² · 0.0500 m³/s · 787.402 in / 0.7`, a US footing printed
`18.00 kN/m³` beside `0.00290 ksi`, a US cover plate printed `94.20 kg/m²` beside
`280.11 kip·in`, and a US gear mesh printed `C_p = 190.27 MPa⁰⋅⁵` above a stress in ksi.
Three earlier audits had each found one of these on its own. The difference is that each of
those read one page; this one asks the population, so the answer is a count rather than an
example.

The eight are a density, a unit weight, an areal density, a velocity, an acceleration, a
volumetric flow, a power density and the square root of a stress. They share a trap worth
writing down: they belong to the **metre family**, not the millimetre one. `length_unit` is
mm and `area_unit` is mm², because a structural section modulus divides by them — but
nobody writes a density in kg/mm³ or a flow in mm³/s, so these eight name m and m³ and the
US side names ft and ft³. A pack whose sum mixes the two therefore still pins its units: a
ventilation zone adds a flow per person to a flow per unit area, and ft/s · in² is not
ft³/s — it is out by 144 — so pinning three units beats converting to three that compose no
better. Both comments that explain those pins used to say the system had no unit for a
volumetric flow. It does now, and the reason had to be rewritten rather than deleted.

What is left unconverted is written down with its reason in
[docs/api/unconverted-dimensions.txt](api/unconverted-dimensions.txt): a duration, a
frequency, an ampere, a volt, an ohm, a watt, a lumen and an illuminance. Each is a
decision. US practice writes a duration in seconds, minutes and hours, as the OSHA
noise-dose tables do; every US electrical code states its limits in amperes; an illuminance
*does* have a US convention, the footcandle, and the registry defines no footcandle — the
spelling that converts is `lm/ft**2`, which is not what a US lighting document calls it, so
printing `37.16 lm/ft²` where a reader expects `37 fc` trades one unfamiliar figure for
another.

The ledger is read both ways: a dimension that reaches a rendered quantity and is neither
mapped nor listed fails, and a line listed for a dimension that is now mapped fails too. A
pre-existing gate on the prose page was already asking the same question from a hand-written
list of five dimension names, and four of its five entries had just become wrong — the gate
itself told me so, in its own failure message, including the part about checking whether the
pack that pinned its units still needed to. Rather than keep two lists of the same facts, it
now asks what the ledger cannot: whether the **page** still agrees with the ledger, by
reading the count the page quotes. Adding a mapping takes a line out of the ledger, and the
sentence a reader acts on now fails until it is corrected with it.

## The number nobody applies

`tests/test_repair_round_trip.py` has fed every solved repair hint back through its own
screen for a while: the hint's answer, put into the element it came from, has to land the
margin it promised. It applies `hint.corrective_value`, the stored float.

Nobody applies that. A detailer applies the four significant figures on the page, and an
agent applies the string in the step. **Applying the figure a surface prints, rather than
the float behind it, left 118 of the 315 cases that sweep reaches still FAILING** — every
one of them a line whose own reason called itself the repair. `increase diameter to
28.65 mm` for a solve of 28.65188969577009 is below the solve, and rounding to the nearest
four significant figures is below it half the time by construction.

The rounding that fixes it already existed. `journey._rounded` was written when exactly
this was found in an agent's step — "an agent that set the diameter to exactly what the
step said got the same FAIL back" — and it was never moved to the hint, so the four
surfaces that print the hint itself (both forms of the report, the evidence bundle and
`anvilate check`) kept the nearest figure. `scorecard.written_value` is that rounding in
one place, and the journey now calls it rather than keeping a second copy: a step that
rounded differently from the page beside it would be a second answer to one question.

Two details decide whether it works:

- **Round in the unit the figure is printed in, not the one it was solved in.**
  300.0000000003 mm is 11.81102 in, whose nearest four figures are 11.81 in — 299.974 mm, a
  part in 10^4 short rather than the part in 10^12 the stored value allows for. Rounding in
  millimetres and converting afterwards passes the SI half of the sweep and fails the US
  half, which is why the gate reads both declared systems.
- **No allowance for the margin nudge.** `RepairHint.solved` stores the value a part in
  10^12 past the boundary, so a hint solved at a round 16 mm is stored as 16.000000000016
  and is now written `16.01 mm`. Giving that part back — to keep the rounder figure — was
  tried, and three repairs failed with it: a ventilation airflow solved at exactly
  247.5 L/s is 0.2475 m³/s, whose own nearest four figures ARE the exact solve, which is
  the float boundary the nudge exists to clear. A figure over-specified by one unit in its
  last significant figure is a conservative error. A figure that lands back on the boundary
  is the bug.

The gate is the old sweep's question asked of what the line says, in both systems, and the
mutation that proves it is the one-line `:.4g` it replaced: putting the nearest figure back
reports all 118 by name.

One thing was considered and not done. The step an agent applies is still written in the
hint's own unit on a document that declares the other system — `set element_params.thickness
to 36.01 mm` under a US spec. Unlike a report, a step is applied to a document whose
quantities each carry their own unit, so there is no reader to mislead and nothing to
convert for: the edit is exact as it stands. Converting it would add a conversion to every
agent edit to make the step look like the page.

## The number in the payload, not just on the page

Rounding the printed repair figure onto the safe side fixed five surfaces, and left the one
that matters most here untouched. Anvilate is driven by an agent over MCP, and what an agent
receives is the card's JSON:

```json
{"parameter": "thickness", "direction": "increase",
 "corrective_value": 36.000000000036, "unit": "mm"}
```

That is the only number in the payload, and it offers a consumer two ways to go wrong:
write it as it stands, into a drawing, or round it — which is rounding to the nearest four
significant figures and is below the solve half the time. The step the journey emits says
`36.01 mm` correctly, but a caller reading the card rather than the steps never sees it.

So the hint says which figure to write, in the field: `applied_value`, a `computed_field`
because the MCP surface IS the reader and a conclusion reachable only by calling Python
does not reach an agent holding JSON. `__str__` formats it, so the line and the field are
one answer rather than two, and the round-trip sweep applies the serialised field as a
fourth reading beside the stored float and the two declared systems.

Five published schemas embed `RepairHint` — the scorecard, the evidence bundle, the node
card, the CLI output and the step-interface candidates — so all five versions move and all
five are frozen under their new numbers. A version nobody froze is a version a client
cannot pin, which is the half of the contract gate that a regenerate cannot satisfy.

## Twenty-nine ledgers, and the three nobody read backwards

A ledger here is a file under `docs/api/` that records debt or a decision, read by a test
both ways: an unlisted case fails, and a listed case that is no longer debt fails too.
There are 29 of them. The question nobody had asked was whether each is really read in
both directions, and the only sound way to ask it is to **append one spurious entry to each
and run the tests that name it.** A word-matching probe over the test sources said ten were
one-directional; the mutation said three, and the probe had been wrong in both directions —
it missed gates that load their tool by path and gates that live in `conftest.py`.

Twenty-six caught the spurious entry. The three that did not:

**`citation-authorities.txt` took a new token in silence**, and the citation gate matches a
token as a SUBSTRING of a docstring. So an uncredited token is not dead weight, it is a word
that will satisfy the gate the first time anybody writes it for any reason, with no source
named. Reading the file the other way — every token must credit at least one symbol — struck
**seven**: AWWA, CSA, `EN ISO`, JIS, Mischke, Vesic and `Wen-Yu`, crediting not one symbol
between them. Three of the seven appeared elsewhere in `src/`, which is how they looked
alive: AWWA and JIS in registries with nothing to do with citation, and `Wen-Yu` in a scope
refusal naming the correlation this library does *not* implement. The unaccented `Vesic` sat
beside the accented `Vesić` that does the crediting.

**`module-cited-symbols.txt` took a new line in silence**, and its own header says it
"should shrink, never grow" — so a new public check with no citation of its own could be
waved through by listing it. Two directions close it: every entry must still BE debt, and
the count may only come down. The first direction found **twenty entries that are no longer
debt** — `axial.*` and `boundary_layer.*` now carry their own `Source:` line and were never
struck off.

That gate needed a second draft. Its first read `Stokes' creeping-flow limit` and `the
Johnson noise voltage` as citations and told me to strike five entries that are not paid at
all. The repo already owns that distinction — `_only_names_a_quantity`, written for the
eponym gate — and the new gate has to apply it the same way. An eponym is a person and a
quantity, and a gate that cannot tell them apart will cheerfully pay debt that is still owed.

**`split-sign-decisions.txt` looked safe and was not.** Its parser read a top-level line
only when a `|` was in it and let every other one fall through to the reason branch, so a key
written without its separator became 102 characters of the PREVIOUS entry's reason. Sixteen
entries in, sixteen out, both halves of the gate green, and one entry wearing somebody else's
reason — which also clears the 160-character floor on its behalf. Two more parsers of the
same shape are now strict, and one of them had a reset that could not run: `coupled-repairs`
tested `line.startswith("##")` after it had already skipped every line starting with `#`, so
a reason written under a new section heading would have attached to the entry above it.

`tests/test_ledger_parsers.py` holds the property rather than the three cases: a line the
parser cannot read is refused, appending an entry changes nothing already parsed, and a
section heading ends the entry above it. The next ledger written in this shape starts gated.

## The constraint the document declares and no check uses

Driving the repair loop end to end through the MCP surface — `run_validation`, read the
step, apply it, `run_validation` again — turned up something the loop itself was fine with.
To make an example fail I raised `constraints.min_safety_factor`, and for two of the seven
example specs nothing moved. At a declared **50** the Eurocode beam and the NDS joist still
reported every check judged against **1.0**.

That is correct, and it is the kind of correct that needs saying. A unity check does not
take a required safety factor: the code's partial factors (`gamma_M0`) and adjustment
factors already carry the margin, so judging the utilization at 2.0 would count the margin
twice. The number is deliberately not applied. What was missing was any sign of it. A
reader who writes `min_safety_factor: 2.0` on a Eurocode spec got a PASS judged at 1.0 and
nothing on the card to say their own bound was not the one used.

The module already names this shape, one function away. Above `target_safety_factor`:

> A spec that states the band and an element whose screen cannot use it is the
> silent-drop shape this module spends its length refusing, so it is an entry rather than
> a quietly ignored field.

`max_safety_factor` was generalised for exactly this reason — it is applied to every entry
rather than only the screens that happen to take the argument. Its sibling was left alone,
because the answer there is not to apply the number but to report it. So `_attributed`,
which already annotates an entry whose bound came from an industry profile, now adds one
more note when the document's declared minimum is above what the entry was judged against:
the figure used, the figure declared, and where the figure used came from.

The restriction matters as much as the note. It fires only when the entry's own factor is
**below** the declared minimum. A check stricter than the document asked for has met the
bound and then some, and a note there would read as a warning about a check that is doing
more than it was told. Three mutations prove the pair, including the comparison reversed.

The loop that found it closes, by the way: the padeye at a required 6 returns
`{"set": "element_params.thickness", "to": "36.01 mm"}`, and writing that back gives a
clean card on the second call.

## The backlog item that was half built

Five chunks in a row came out of auditing surfaces the library already had, so the next
question was whether anything in the written backlog was actually buildable. The pending
list said eighteen openspec changes had unchecked tasks, and a summary of earlier sessions
said they were all blocked on the owner. Reading two of them, that was wrong — not about
the blockers, which are real, but about what the unchecked boxes contain.

`add-design-optimization` task 1.1 reads *"Study schema: `search` strategy beside
`sweep`"*. Five of its seven phase-1 tasks were ticked, including the search itself, the
benchmarks, and the spec diff. The unticked 1.1 was not waiting on anything: a study
document could ask for `evolutionary` or `local`, and `anvilate.explore` had sweep sampling
for a *space*, but the study's own variables could not be swept at all. A reader with three
numbers and eight values each could only ask a stochastic search to look at a box small
enough to enumerate, and take `BEST_FOUND` for an answer.

So `SearchStrategy.SWEEP`: the full-factorial product of each variable's declared steps, in
declared order, evaluated until the grid is covered or the budget runs out. It needed no
new document shape, no new result type and no dependency — the strategy is already a word
in the study document, and the points, the diff, the neighbourhood check and the summary
all work on whatever filled them.

Two things were worth more than the loop itself. The first is the refusal: a sweep over a
continuous variable with no declared `step` is refused. `SearchVariable.step` already had a
default — 1% of the range, used by the neighbourhood check — and quietly sweeping a hundred
points per variable off a default nobody wrote is the same silent-drop shape by another
name. A step for *moving* is not a grid anybody asked for.

The second is the claim. A sweep that reaches the end of its grid has evaluated every
design the study declared, which is a stronger thing to be able to say than `BEST_FOUND`,
and `exhaustive` says it — in the label, *and* as a field on the summary, because the label
is prose and a structured reader branches on a field. It is scoped carefully: it is a claim
about the *study*, not the design space. The grid is as fine as the steps the document
declared. A sweep the budget cut short claims nothing at all; it is a search that happened
to enumerate.

Six mutations prove the five tests, and one of them was caught by a gate that already
existed: `SearchPoint.origin` is a pattern listing where a point came from, so the first
sweep refused to record its own points until `grid` joined the list.

The same chunk's own third surface was behind by one field. `StudySummary` got `exhaustive`
beside `confirmed`, and `anvilate study --format json` prints a document of its own, which
had `confirmed` as a field and the grid claim only inside the prose label. Three surfaces
carry this result; a reader of any one of them branches on fields. So `StudyOutput` carries
it too, and cli-output went 1.81.0 to 1.82.0 -- a reminder that its `SchemaId` and
`SchemaVersion` literals are embedded in the schema it publishes, so bumping the version
constant alone regenerates a document that disagrees with itself.

## A third reason a search stopped

A search result already said which budget ended it: `exhausted` for the evaluations,
`timed_out` for the wall clock, both rendered in the label. A person pressing Ctrl-C is a
third reason, and folding it into either of the two would have been wrong in the direction
that matters -- a reader quoting *stopped by its wall-clock budget* for an interrupted run
would be describing a budget nobody set. So `interrupted` is a field of its own, on the
result, on the summary and on `anvilate study --format json`, beside the other two for the
same reason the grid claim is: the label is prose, and a structured reader branches on a
field.

The two hooks go in one place each. `progress` is reported from `evaluated`, the single
funnel every strategy's batch passes through, so one call site covers the sweep, the
evolutionary loop, the local refinement and the neighborhood check. `stop` is read inside
`time_left`, beside the clock, which is the only place a search is allowed to end: an
evaluation already running belongs to the caller's own function, and a search that returned
before its seeds would report a claim about the design space for a caller changing its mind.

Seven mutations prove the gates, and the one that survived the first draft was the one about
a *second* Ctrl-C. The handler puts the previous one back as soon as it has set the flag, so
someone who means it now is not made to wait out the current batch -- but the test asserted
only that the handler had been replaced by the end, which the command's own `finally` does
anyway. It now records what the handler did while the search was still running.

The chunk also caught its own first use of a digest. The three surfaces that are not a
document each got a version and a digest in the commit before this one, and the doctor
report's digest was taken over its wire model's whole JSON schema -- which embeds the CLI
output contract's `schema` and `schema_version`. Adding a field to `study` moved the CLI
envelope, and the gate reported that the *doctor* report had changed. That is the exact
coupling the surface was given its own version to escape, so the digest now drops those two
properties, and a test moves the envelope's version to prove the digest stands still.

## A suppression's reason is a claim

`# noqa: S310 - the recipe's validator requires https` sat on the dataset downloader's
`urlopen`. The validator does require it — of the URL in the recipe, which is the only URL
that rule can see. Every URL after the first one is the server's choice, and urllib's
redirect handler permits `http`, `https`, `ftp` and a bare scheme, so a download could be
followed off https and the comment said it could not.

A silenced check is a check somebody argued away, and the argument is the part nothing
tests. This one was true of the first hop and false of the rest; it is now an opener whose
redirect handler refuses any scheme but https, with the final URL checked as well for a hop
no handler saw. The digest still catches substituted bytes either way -- what was wrong was
not the safety of the download but the claim the code made about it.

The refusal is the library's own, `TransportRefused`, and not urllib's `HTTPError`, for two
reasons that turned out to be one: a person running `anvilate fetch` should not meet a
traceback from a module they did not call, and the refusal list reads a message from a
raise's first argument, which `HTTPError`'s is not -- so the first draft pushed the count of
messages nobody can read from 119 to 121 and failed a floor at 120. The floor was right.

The fix broke a gate next door, which is worth recording too: a test asserted the literal
string `from urllib.request import urlopen` to prove the network stack is imported inside
the transport and not at module scope. The claim was about import-time side effects; the
detector was a spelling. It now holds every line mentioning `urllib` to being indented,
which is the claim, and is indifferent to which function does the importing.

## An excused line's reason, and the two that were measurements

The suppression above was a lint; the same question asked of coverage found fifty-one
`# pragma: no cover` lines, four of them bare. A bare directive is a check argued away with
no argument at all, so every one now carries a reason on its own line -- two words is the
floor, because *annotations only* is a whole argument for a `TYPE_CHECKING` block and one
word is not an argument for anything.

Two of the reasons were not about their own line but about a population, and those are the
ones worth measuring rather than reading:

- `packs/_guarded.py` walks a nested input model refusing negative and non-finite
  quantities, and stops at depth 4 because *no input model nests this deep*. True today
  with two levels of spare: the deepest registered element is a plate at 2, `outline` then
  `holes`. Past the cut-off the walk returns and checks nothing, which is how this guard
  has already failed once -- it tested `BaseModel` before `Quantity`, recursed into the
  quantity and checked everything to no effect. A test now measures the registry's deepest
  element against the cut-off read out of the function's own source.
- `evidence.py` raises `AssertionError("unreachable")` after its component-provider loop.
  It is unreachable, and not for the reason the line suggests: the fallback calls
  `components.get(ref)`, and `components` is the FIRST provider, whose `has_component` is
  the same dict lookup. A ref `get` would return was returned by the loop. The argument is
  an ordering, so a test holds `providers[0]` to that database -- reorder or drop the
  triple and a known component crashes where it used to resolve.

Three mutations: a pragma stripped back to bare, the guard's cut-off lowered under the
measured depth, and the first provider deleted.

## A palette checked against one of its two surfaces

The report sheet's colours were already held to WCAG AA in both schemes, and to ΔE ≥ 20
apart under three colour-vision simulations -- a good gate, over a set somebody typed: the
four status colours, the body ink, the accent. The sheet paints text in two more, the muted
greys that carry the uncertainty note, the source line, the domain line and the view
captions, and nothing held those. They clear the bar today at 5.2 and 5.7 to one, so a
palette edit could have taken the small print under it while every named colour still
passed. The variables now come from the stylesheet's own `color:` declarations.

The ratios are all against the page ground, which makes them complete only because the
banded fill is painted on exactly one thing: the header table's label cells, whose text is
the body ink at 17:1. (Spelling those three as CSS custom properties here would read to the
docs auditor as three command-line options that do not exist, which is its job.)
That premise is asserted beside them. A rule painting a second surface under coloured text
would leave the contrast check passing and incomplete, and an incomplete check is the harder
kind of stale -- the same reason the depth of a nested-input walk is measured rather than
believed, two sections up.

A third test pins the contrast helper itself against WCAG 1.4.3's own worked values, `#777`
on white at 4.48 and `#767676` at 4.54. A formula that returned 21 for every pair would have
passed all three gates above, and nothing had held it.

## A dispatch whose last branch was the absence of the others

Three of the coverage reasons in `screening.py` are universals, and chasing the second one
found the only live defect in the set. `combination_set` resolved the four ASCE 7 bases with
an if-chain whose tail was the ASD seismic set, reached by elimination. All four had tests.
A fifth name added to the field's `Literal` — §2.3.6's overstrength combinations are the
obvious next one — would have been screened against ASD seismic factors under its own name,
and every one of those tests would still have passed. A wrong answer carrying a citation,
which is the one outcome this library is built to refuse.

The tail now names itself and raises if it is ever reached. The gate resolves every member
of the `Literal`, read off the annotation, and holds each to the exact basis string of the
set it returns, so a new member fails until it has a branch and a line. Reaching the tail at
all took `model_construct`: the field refuses an unknown name, and this library's
`model_copy` re-validates rather than trusting an update, so both ordinary doors are shut.

The first universal — "every pack screen returns at least one check" — is true across all 53
registered screens, and the test that looked like it held it could not. The fallback for an
empty card is itself an entry, so `screen_spec(spec).entries` is truthy whether a screen
returned checks or nothing at all, and the catalogue test asserts exactly that truthiness.
The claim is now measured by calling each screen with its own example, and the fallback has
a test of its own and no longer needs excusing from coverage.

## A guard with no width, on the quantity a sweep walks into

`anchor_pattern_demand` refuses the load direction exactly across a line of anchors: their
spread along the load is zero, so nothing resists the moment. Correct, and it guards a
quantity that grows without limit on the approach rather than only at the point. The guard
is exact; the singularity is continuous. Anything that *searches* over directions will
therefore step past it — and `governing_anchor_direction` sweeps 720 of them.

Two anchors 100 mm apart, 5 kN of weight, 2 kN laterally at 500 mm: the sweep skipped the
exact perpendicular, took the step half a degree off it, and returned a governing tension
of 1.14 MN. Three orders of magnitude out, as the worst case of a clause that says "in any
direction", with the clause cited. The pragma excusing the sweep's own `worst is None`
branch said a two-anchor pattern refuses before reaching it. It did not refuse; it answered.

A collinear pattern has no worst direction at all — the supremum is not attained — so the
sweep now refuses the geometry before stepping through it. The distinction worth keeping is
degeneracy against thinness: a 400 x 2 mm pattern divides by a 2 mm lever and the 249 kN
that comes out is real statics, checked here against the closed form. Dividing by a lever
that goes to zero over the sweep is not an answer, and a mutation that widens the refusal
into a judgement about aspect ratio fails that test.

The lesson generalises past this module: when a guard tests for exact degeneracy, ask what
calls it. A single caller stating one direction gets the right answer or a refusal. A caller
sweeping a continuum gets neither.

## The same pairing, measured across the library

One defect of a shape worth measuring is worth measuring everywhere. The anchorage find was
a pairing — an exact guard and a caller that searches — so a sweep over all 5,084 functions
looked for it: a loop that steps a number (a `range`, a `linspace`, or a convergence `while`)
calling a function that refuses an exact degeneracy. It reports exactly one pair, the one
already fixed, and that pair is now a shrink-only ledger with its answer written beside it:
the sweep refuses a collinear pattern before it steps. A second pair arriving is not
necessarily a defect, but it is the shape that produced one, so it has to be read.

The detector took three drafts, and the first two are the instructive part:

1. It matched the source spelling `1e-9`. `ast.unparse` writes `1e-09`, so it missed the one
   guard that mattered and reported three unrelated refusals in the same function — a
   detector that appeared to be working on the very case it was blind to.
2. It matched `<= 0` as a substring, which is also how `<= 0.05 * span` begins. A bound with
   five percent of width read as exact.

Both drafts would have passed a test that only asserted the ledger was empty. What holds
them is the third test in that file: the detector must still find the known pair, and must
find *that* guard by its text, not merely something in the same function.

Beside it, a smaller one from the last claim on the list. `_senses` in the drivetrain walks
the meshes assigning rotation senses, and its `for ... else: break` is excused because
`derive_flow` refuses a train whose graph does not close. It does refuse — and nothing in the
suite had ever made it. A claim resting on a guard the tests never fire is a claim about
code nobody has run; a train whose second stage hangs on shafts the input does not reach now
fires it by name.

## A refusal's message is a bound, and the guard has to enforce it

About half this library's raise sites have never fired in the suite, and writing a test for
each would be a long way round. The shorter way is the reading that has worked all week: a
refusal's message states a bound, so ask whether its guard enforces that bound. A message
claiming the endpoint is excluded over a guard that admits it is a false statement about
behaviour, and no test that merely checks the refusal fires can see it -- the refusal does
fire, for every value except the one the sentence is wrong about.

`thermodynamic_efficiency` was the case. The message said "ΔG and ΔH must be negative (a
spontaneous, exothermic reaction)" and the guard refused `dg > 0 or dh > 0`. So ΔG = 0 --
equilibrium, no work available -- passed, and zero over a negative ΔH is a NEGATIVE zero in
IEEE 754. A dimensionless efficiency, published as 0 to 1, came back as -0.0 under a
sentence saying that case could not arise.

The value was right and only the spelling and the sentence were wrong, which is why the fix
is both: equilibrium is an answer rather than a refusal, so the message now says what the
guard enforces and the return adds a zero to shed the sign. Refusing ΔG = 0 instead would
have been a missing answer where a correct one exists.

The sweep over all raise sites finds two guards of this shape. The second is reconciled
rather than fixed: `axial_force is the design compression N_Ed and is positive in
compression` states a sign convention, and a §6.3.3 member in pure bending has N_Ed = 0 and
a utilisation of 0, so the sentence is true of the guard.

Two classes of guard look like the defect and are not, and both are read out of the sweep by
structure rather than listed as exceptions: one that handles zero in another clause of the
same test (`x < 0 or (x == 0 and not allow_zero)`), and a compound guard whose message names
which parameters may be zero ("must be positive and bearing_length non-negative"). Without
the second rule the sweep reported twenty-four guards, twenty-two of them correct and
precisely worded.

## A published range is a contract, and a rotor that beat the ideal disk

A docstring saying "Returns the dimensionless efficiency (0 to 1)" is read by an agent
deciding whether a value needs scaling and by a person deciding whether it looks right.
Forty public analysis functions publish that range, and nothing held them to it.

`figure_of_merit` broke it. FM = P_ideal/P_actual is the hover efficiency of a rotor against
the actuator-disk ideal, and the ideal is a LOWER bound on induced power — so the ratio is at
most 1 by the definition of the ideal. A 20 kN, 11 m rotor at sea level has an ideal hover
power of 185 kW; state 93 kW, which is one mistyped unit away, and the function returned
FM = 2.000, a rotor hovering on half the power momentum theory says is the floor. Its own
docstring calls that impossible, and the test beside it asserted `0 < fm < 1` for one example
and called it a rule. `heat_exchanger_effectiveness_from_temperatures` refuses the identical
shape — a ratio against a theoretical limit — in those words, so this now does too.

The instrument is a sweep over every function the probe binder can call: evaluate it at its
bound call, then scale one argument at a time across six decades, and require every float
that comes back to be inside the range its docstring publishes or the call to refuse. It
counts what it evaluated — 387 numbers from 36 functions — because a sweep that called
nothing would report nothing and read as a clean bill of health.

Attribution was the hard part, and the second draft threw away the defect. A range written
after a parameter's name belongs to that parameter: "``emissivity`` ε (0 to 1)" is an input's
domain, and eleven of the fifty-one are written that way. Excluding a range with a parameter
name anywhere in the preceding sixty characters also excluded `figure_of_merit`, whose text
reads "...the ``disk_area`` A: FM = (T^{3/2}/√(2·ρ·A))/P. It lies between 0 and 1" — the
parameter belongs to the formula and the range to the result. Proximity is not attribution,
so a parameter owns a range only within a short span and no sentence break.

Beside it, a smaller sweep on the same principle: does a refusal's message quote the number
its guard compares against? "At least 2" over a `< 3` is wrong by one and silent. Five guards
in the library quote a different number, and all five are written over a transform of the
quantity the sentence names — cos θ for an angle in degrees, radians for degrees, 1 − e·f for
e·f — so each is reconciled by a line rather than changed. Two drafts of that reader were
wrong in the direction that matters: `-1.0` parses as a negation of 1, and after fixing that,
`ast.walk` visited the operand again so the set held both 1 and −1 — which would have matched
a sentence quoting 1 against a guard testing −1.

## The same bound, four spellings, and a threshold nothing pressed on

The sweep above reads "(0 to 1)". That is not the only way this library writes a ceiling
down: `eta_c <= 1`, `cannot exceed 1`, `always <= 1`. A claim the gate cannot read is a claim
nothing enforces, so the gate now reads all of them — forty-four functions, four of which cap
the return without stating a floor, because "cannot exceed 1" says nothing about how low a
second-law efficiency goes and the gate should not invent a promise.

Three kinds of sentence look like a cap and are not one, each pinned by its own words:

| Sentence | Why it is not a ceiling on the return |
| --- | --- |
| `h/t_w <= 1.10*sqrt(k*E/F_y)` | a slenderness limit; and 1.10 is not 1 |
| `f_b/F_b <= 1` | an acceptance criterion — above 1 is the overstressed member the function exists to report |
| `K_s <= 1` beside a radius in millimetres | a parameter's domain, and the return is a length, not a number |

Everything the widened gate newly covers is honest: the two second-law efficiencies refuse
beating the reversible ideal, the two isentropic efficiencies were fixed earlier, and K for a
braced frame approaches 1 from below as G grows. Reporting that is the result.

The finding was in the gate itself. Because the library is truthful here, nothing it returns
presses on the ceiling — so lifting the enforced ceiling from 1 to a billion left every test
passing. A gate whose threshold no input touches is a number nobody checks. The comparison
now lives in `_outside_its_bound`, which a test walks across both edges — 1.0 in, 1.0 + 1e-12
out, −0.0 out when a floor was promised and in when only a ceiling was — with values no
analysis function has to supply.

Two notes on the mutation harness, since both cost real time. It kept its backup at a fixed
path, so three mutations in one shell command shared it: one restore wrote back a copy
another had already mutated, the mutation was left in the working tree, and the next anchor
"was not found" because the file was in the previous mutation's state — the shipped sweep sat
at a ceiling of 1e9 for half an hour. Each run now takes a unique backup and verifies the
restore by checksum. And zsh does not word-split an unquoted parameter, so a `-k` filter
passed as one argument became one nonexistent path and the run collected nothing; a run with
no summary line now says so instead of printing an empty verdict.

## A remedy naming a keyword the caller cannot pass

`Remedy`'s three fields exist so a caller can act on a refusal "without parsing prose". The
guard sweep already required that a subject name *some* parameter of the function — and one
right name satisfies that while a second is wrong, so three correct names hide a fourth.

Two gates already read these subjects statically — `test_remedy_subjects.py` outside
`analysis/`, `test_refusal_remedies_analysis.py` inside it — and both ask whether a subject
resolves *where it is written*. Neither can ask whether it resolves for the caller who
received it, which is a different function.

Over the wider population (every function `_uniformly_callable` can build a succeeding call
for, each argument pushed negative and to zero, 4,374 refusals), exactly three subjects name
something the called function has no parameter for, and all three are one shape: a refusal
raised inside a helper and left to escape. `round_hole_punching_force(hole_diameter=…)`
delegates to `shear_cutting_force(cut_length=…)`, so a bad thickness comes back naming
`cut_length`; `window_pressure_focus_shift(differential=…)` delegates to the circular-plate
deflection, whose argument is `pressure`; the aluminium local-buckling helper names
`elastic_modulus`, which this caller supplies inside `properties`. A helper cannot know its
caller's spelling. The three are recorded, downward-only, and a fourth fails the run.

**Two premises of mine were wrong before they were right, and both failed quietly.**

The first was backwards. "A subject should name every parameter its message blames" reported
526 refusals across 218 functions — and the idiom it flagged is the right one:

```python
for subject, magnitude in (("velocity", v), ("characteristic_length", d)):
    if magnitude <= 0:
        raise _refusal(
            "velocity and characteristic_length must be positive",
            subject=subject,
            source=_vortex_shedding_input_source(subject),
        )
```

The message states the shared **rule**; the subject names the one input that **broke** it.
That is the better design, and it is what a caller acting on the structured field needs. The
property worth holding is the opposite one, and the library already keeps it: break exactly
one argument and the subject names that argument, in 4,400 of 4,410 measured refusals. The
ten exceptions are pair orderings (`hot must exceed cold`) and overflow levers, where there
is no single violator to name.

The second read the parameter list off the **bound arguments** instead of the signature. A
parameter with a default is absent from the call and present in the function, so eight
functions were reported as naming a keyword they do have. Three kinds of subject also look
like a list of names and are not one, each now pinned by its own words: one carrying the
offending value (`the lead_angle value -2.0`), one that is an unpunctuated noun phrase
(`carbon mass fraction`), and one naming no parameter at all (`the bundled table and its
edition`). A list is punctuated — that is what tells it from a phrase.

And the new gate had the flaw this file described a day earlier. Every phantom the library
currently has is reconciled, so the reporting branch never ran, and deleting it passed
everything. The decision is now `_is_unreconciled`, pressed on from both sides by a label the
library does not have.

## The documents a reader copies

Thirty-four spec documents ship under `examples/`, and the README tells a reader to run one.
`test_element_sign_sweep.py` sweeps the element corpus in `packs/element_examples.json`,
which is a different artifact; nothing swept the shipped documents. They are the ones
somebody edits.

`screen_spec` answers a bad element parameter with a NOT_EVALUATED entry rather than a raised
refusal — it declines instead of guessing. A decline that does not say *which* field is wrong
leaves a reader with a document and no line to look at, so each of 767 ordinary corruptions
(a negative magnitude, a unit written `mm2`, a magnitude deleted, a string where a number
goes) now has to come back naming the field it touched. Every one of them does, and the
sentence quotes the value and offers the repair: `width: unknown unit 'mm2': a trailing digit
is not read as a power`.

Two answers are accounted for rather than required, and both are read off the document:

| Case | Why | How it is known |
| --- | --- | --- |
| five documents state no `constraints.min_safety_factor` | every screen of them declines on that ground before it reads a parameter | the document's own `constraints`, not the decline's wording |
| a padeye still passes at −61 kN | a pin load is along the lug's axis whichever way the scalar is written | `test_element_sign_sweep._DIRECTION_FREE`, imported rather than restated |

That second one is worth dwelling on, because it looked exactly like a defect: a lifting
padeye with a load of −61 kN screens to `pass` with safety factors of 6.56 and 3.28, and the
factor moving from 6.67 proves the magnitude 61 was used and the sign dropped. The repo had
already decided it, in writing, with its cause — and for the two checks performed, net
tension and pin bearing, both magnitude-driven, the reasoning holds. **Grep the tests for the
symptom before calling it a bug.**

Four of this gate's own drafts were wrong, and every one failed toward passing:

- it read `note` on a scorecard entry. The field is `detail`. `note` is absent, so 147 of 148
  declines "said nothing" — a detector that cannot pass, and one that cannot fail is the same
  mistake wearing the other sign.
- it measured the parse stage. `parse_spec` accepts a negative width by design and
  `screen_spec` declines it; 280 corruptions read as silently accepted because the sweep
  stopped one stage early.
- it compared field paths part by part against a `loc` the library reports joined, so
  `('units','value')` never matched `'units.value'`.
- the two excuses above were branches nothing pressed on, so deleting either passed
  everything, and the kind-coverage floor read its expected set back out of the ladder it was
  checking — a census regenerating its own answer. The kinds are written out now.

## The claim I nearly reported as wrong by an order of magnitude

Continuing the sweep from counts to quantitative claims, one on `docs/eurocode-steel.md`
looked wrong:

> A `tan(α)` 5% out moves the **weak-axis** rotation by at least 2.5% on every row, and the
> strong-axis one by as little as 0.014%

I rotated the published principal moments through α and through 1.05·α and measured how far
the result moved. The weak axis came out at 2.95%, comfortably over the claimed 2.5%. The
strong axis came out at **0.21%, fifteen times the claimed 0.014%** — and the page's own
explanation, that `I_y` "sits at a stationary point of the rotation" near α ≈ 8°, is not
true of `I_y = I_u cos²α + I_v sin²α`, whose derivative is `(I_v − I_u)·sin(2α)` and is zero
only at 0° and 90°. Two independent reasons to think the page was wrong.

It is not. **I measured the wrong thing.** The page is about the identity that holds each
published row to itself, and what it states is that identity's RESIDUAL: the rotation at a
wrong α against the row's **published** `I_y`, not against the rotation at the true α. Those
differ, because the published figure is rounded and the two errors partly cancel. Under the
right model: 2.5242% and 0.0136%, which is "at least 2.5%" and "as little as 0.014%" to the
digits the page prints.

What saved it was reading the repo's own implementation of the identity rather than trusting
my formula. The existing test does exactly this computation, with two-sided bounds, and its
comment records that it had already been attacked — a one-sided `>` there survived being
replaced by `> 0`. So the claim was well held; what nothing held was the page's restatement
of it, the numbers in the test and the numbers a reader sees being free to drift apart. That
link is the only thing added, with a comment on which of the two quantities is meant, because
computing the other one makes the page look wrong by an order of magnitude.

Two lessons, and the second is the one I keep relearning: a quantity named in prose can be
one of several things a reader could compute, so find the code that computes it before
calling it wrong; and when the numbers disagree, the instrument is the first suspect, not the
claim.

## A page whose arithmetic was consistent and whose every number was wrong

`docs/failure-mode-coverage.md` said:

> Six of the 29 element classes this build screens reach a catalogued mode. The other 23 are
> listed in `docs/api/uncatalogued-elements.txt`

Twelve of 53 reach one, and 41 are listed. **All three numbers were stale**, and the reason
nobody caught it is the reason it is worth writing down: 6 + 23 = 29, so the sentence was
internally consistent the whole time. A reader checking it against itself would have found
nothing wrong. The ledger beside it is held to the registry both ways by a ratchet, and the
ratchet's own comment records the list rising 23 -> 38 -> 42 while the prose kept saying 23.

Found by mutation, which is the only instrument that answers "is this gated?". Every number
in the docs that looked like a count of something countable, changed one at a time, with the
tests that read that page:

| claim | page | gated? |
| --- | --- | --- |
| `Six ... 29 ... 23` | failure-mode-coverage | **no** — and all three wrong |
| `these 192 rows` | eurocode-steel | **no** — correct today |
| `32 rows from the Orange Book` | eurocode-steel | **no** — correct today |
| `132 checks` | discipline-modules | yes |
| `32 multi-lever cards across 13 element types` | repair-feedback | yes |
| `108 rows over 18 nominal sizes` | process-piping | yes |

Most candidates the regex offered were not counts at all: `ISO 286`, `Chapter 12 tables`, a
`part-in-10^12` guard, `15978` as a module code. The ones that survived reading are above.

Three numbers corrected, and three gates added where there were none — the two angle counts
as well, which are right today. That is the point: so was the coverage page once.

The coverage gate checks the three counts against the registry, the catalogue and the ledger
separately, and then checks the page's own arithmetic as well, with a comment saying that the
arithmetic is the weaker claim and cannot replace the other three. The angle gate reads the
unequal count as a split by publisher, the way the page states it, so a row moving between
the Orange Book and British Steel cannot hide in an unchanged total.

## Five lenses on the newest screens, and why four of them were weak

Nine screens were added in the last thirty days, so they have had the least adversarial
attention: the three Eurocode ones, the four walking-working ones, the galvanic couple and
the timber connection. Five lenses, in order, and **no library defect**. Recording them
because the instruments were the interesting part -- four of the five could have returned
zero for the wrong reason, and a future session re-running one and believing it is the risk.

**1. Can a gate's population dry up?** Both halves of the core-install gate had passed while
sweeping almost nothing, so: 35 tests in this suite assert that a swept list is empty. A
pytest plugin traced the first line of each sweep's loop body and counted executions. All 35
visit a non-empty population today, 0 visited nothing. Clean, and the measurement is the only
reason that sentence is worth anything.

**2. Does a value the declaration accepts break the arithmetic?** From a good call for each
screen, every numeric field pushed to 1e300, 1e12, 1e-300, 0 and -1. 100 attempts, 46 refused
by the declaration, **54 ran a screen to completion**, 0 crashes. The tally is the point: a
sweep where the declaration refuses everything finds nothing and looks identical to this.

**3. Is a declared field one no check reads?** Push a field to an absurd value; if no verdict
moves, nothing reads it. 24 pushes left every verdict unchanged -- and **not one is a
finding**. Most are correct by construction: a vanishingly small load still passes, more
clearance still passes. The instructive one was `fixed_ladder.height`, inert at huge, big and
tiny. `height` is read, and does drive a FAIL above 24 ft -- but only when
`fall_protection` is NONE, and the base ladder declares a system. **A push cannot move a
verdict another field already satisfies**, so this lens says nothing unless the base is the
one where the rule is live. That makes it much weaker than it looks.

**4. The same question statically.** Every declared field of every element model against the
names the library reads. First draft counted a field as read if its name appeared in any
string anywhere, which almost anything satisfies -- near-vacuous. Tightened to attribute
reads, it found four: `Clevis.pin_allowable_shear`, `Clevis.allowable_tension`,
`SheetMetalBracket.flange_a` and `flange_b`. All four are live, reached through a tuple of
names and `getattr` (`_FLANGES`, `not_lengths`, and `_clevis_check(allowable=...)`).
**Dynamic access defeats an attribute census**, which is this lens's standing false positive.

**5. A rule with only one end.** `stair.riser_height` at 1e-300 moved nothing. A standard
stair has `MAX_RISER` and no minimum, which is faithful to 1910.25(c)(2); a ship stair has a
band, 6.5 to 12 in. Checked both ends on a ship stair: 2 in fails, 20 in fails, 8 in passes,
and 2 in on a standard stair passes. The asymmetry is deliberate and the code says why.

No change shipped. A gate for a problem that is not there would answer the question the next
person should go and ask, which is the mistake two sections below this one.

## Four of fourteen commands never reached their work

The MCP half of the core-install gate had been vacuous for seven of thirteen tools. The CLI
half, in the same file, was never checked. It was vacuous for four of fourteen:

| command | the gate passed | what the library said |
| --- | --- | --- |
| `study` | the spec | `the following arguments are required: study` |
| `fetch` | `--list` | `unrecognized arguments: --list` -- no such flag exists |
| `read` | a path outside the context folder | `'plate.dxf' is not a file` |
| `view` | `--output v.png` | `the sheet is HTML; name it .html` |

Each is a BAD REQUEST, exit 3, which the sweep accepted: it asserted only that no command
answers exit 5 or leaks a `ModuleNotFoundError`, and a command that refuses the arguments
does neither. Three more (`parts`, given a path where it wants an element type) were the same
shape.

What fixes it is not better invocations -- it is a test that can tell. **An invocation that
is a bad request with the extra INSTALLED is a mistake in the test file, not a fact about the
library**, because exit 3 there can only mean the arguments were wrong. So each invocation is
now run twice: once with everything installed, where it must not be a bad request, and once
with the kernel blocked, which is the question the gate exists to ask.

That premise test is cheap to state and it found all four. It also means the next person to
add a subcommand cannot satisfy the gate with an invocation the command rejects.

Two further things the rewrite needed:

- **`confirm` cannot be swept at all.** It refuses anywhere but an interactive terminal,
  because a confirmation is a person's. It is named in a `_NOT_SWEPT` map with that reason
  rather than quietly dropped, so the coverage test still accounts for every subcommand the
  parser has.
- **The output directory had to stop being shared.** With one folder for the whole module,
  the second test to write `b.step` was refused for "output already exists" -- the gate
  failing on its own leftovers. The context root is shared; the output path is per-test. I
  had made this exact mistake in a throwaway probe earlier and still wrote it into the gate.

No library defect came out of any of this. `anvilate view` on a core install writes the HTML
sheet and reports `bp1: pass (not drawn)`, which is the right answer; `parts` needs no
geometry at all.

## A zero-occurrence gate, and the rule it stated twice

Having found one gate of mine exercising six of thirteen tools, the next question was which
of the others were worth as little. The shape most likely to be: a gate asserting a count of
**zero**. It passes identically when the library is clean and when its pattern is wrong, and
it had no meta-test.

```python
if "SetTraceLevel" not in source:
    continue
```

The pattern turned out to be right -- `Message_Printer` has exactly one setter, which I
checked by reading `dir(Message_Printer)` rather than trusting the memory of writing it. But
the rule was too narrow. `Message_Messenger` has four printer operations, `AddPrinter`,
`RemovePrinter`, `RemovePrinters` and `ChangePrinters`, and a `RemovePrinters()` with no
restore is exactly the bug that gate was written for, in a spelling it could not see.

So the rule is now a chokepoint over the whole family read off the API: these five calls
appear nowhere in the library except inside `_kernel_printers_off`, which is the one function
that puts the state back. Keyed on the enclosing **function**, not the file -- a sibling in
`geometry.py` doing its own removal would pass a rule about which module may touch this.

Three things make it mean something:

- **The chokepoint's own audit.** A single permitted site that leaked would satisfy the rule
  perfectly, so one test walks `_kernel_printers_off` and asserts the restore is inside a
  `finally`. An earlier fix in this library once called `__enter__()` with no `__exit__`,
  which would never have restored anything -- worse than the bug it replaced.
- **A meta-test per spelling**, five of them, because the rule asserts an empty list.
- **Severity stays banned everywhere, guard included.** Widening a rule is only a
  strengthening if the old claim survives it, and the old claim was "nowhere, full stop".

**And then the meta-test was wrong in the same way the gate had been.** My first version
stated the permission rule twice -- once in the gate, once inline in the test -- so mutating
the gate's copy left every test green. The mutation reported no verdict and I nearly read
that as noise. One function holds the rule now, called by both, and mutating it fails the
meta-test. A test that re-implements what it is checking is checking itself.

## My thirteen-tool sweep exercised six

Two commits ago I replaced a hand-written list of two commands with a population read off the
parser, and wrote that the repair "is not more care; it is to stop writing the list." The MCP
half of that same gate still had a hand-written table, and three separate things in it were
wrong:

- it indexed `mcp._DISPATCH` by every name in `tool_catalog()`, but `run_fea_validation` is
  served by `_TASK_DISPATCH`, so the lookup raised `KeyError` -- and the assertion was only
  that the raised type was not `ModuleNotFoundError` or `ImportError`, so it **passed having
  called nothing at all**;
- it passed `artifact` where `export_artifact` requires `format`, and `path` where
  `read_cad_file` requires `source`, so both refused the arguments and never ran;
- it passed `sha256:0000...`, a handle in no store, so five more tools refused the subject
  before doing anything.

Six of thirteen tools were genuinely exercised. The gate read like thirteen, and it was green,
and it had been green while `build_combination` was answering -32603.

Nothing new in the library came out of this -- the honest sweep found zero internal errors,
and the three tools that still refuse do so precisely, naming a kind mismatch: the handle
"names a 'built-geometry', and a 'screening' was asked for." The defect was entirely in my
own test, which is worth a section because a vacuous gate is worse than no gate: it answers
the question you would otherwise go and ask.

**What the rewrite does differently.** Arguments come from each tool's own `input_schema`.
Calls go through the real server over stdio rather than through a dispatch dict, so a
task-dispatched tool routes the way it really does. A module fixture publishes one subject of
each kind while the extra is present -- the only way it can be published -- and the sweep
reads it back with the extra blocked, which is the arrangement `store.py` describes when it
speaks of "an operator pointing several instances at one directory." Each subject-taking tool
is tried against every published handle, so the gate needs no second table saying which tool
wants which kind.

**And one test does nothing but check the sweep is not vacuous.** It asserts that every tool
got far enough to answer for itself -- that no tool's every attempt came back "is not in the
subject store", "not a file inside a context folder", or the kind mismatch. A separate test
then checks what the answers were. Splitting the two is the point: the first is the one that
fails when the second has stopped meaning anything.

Both shapes of the original mistake are mutation-tested: a handle in no store, and arguments
the schemas do not name.

## A capability named after half of what it does

The record said both things at once:

```python
Capability(name="DXF writer", extra="export", module="ezdxf",
           purpose="writing and reading DXF drawings")
```

`install_remedy` renders the **name**, so `anvilate read` on a DXF without the extra said
"DXF writer is an optional capability, not installed" to someone who was reading. Half true,
and the wrong half for what they were doing -- a reader could fairly conclude the message was
about some other feature and that reading ought to work. The `purpose` field has said
"writing and reading" since it was written, but only `anvilate doctor` renders that one.

Fixed by naming it for both. The gate is a rule over all four records: a capability whose own
name claims one direction must not have the other in its purpose. One of the four was wrong;
`geometry kernel` claims no direction, and `IFC writer` and `PDF reader` each do only what
they say.

The meta-test matters more than usual here, because the rule has two ways to pass without
meaning anything: a name claiming no direction, and a name claiming both. It checks the
known-bad record, a one-way record, and a neutral one. A third test pins the premise the rule
rests on -- that it is `name` and not `purpose` that reaches a refusal.

## One file, one missing kernel, two exit codes

With the geometry kernel absent and one sound STEP file:

```text
anvilate interfaces plate.step  ->  exit 4, "install it with `pip install 'anvilate[geometry]'`"
anvilate verify     plate.step  ->  exit 4, the same
anvilate read       plate.step  ->  exit 3
```

Exit 3 is "your request was wrong." The file was fine. Two more surfaces said the same
thing: `anvilate read` on a DXF without ezdxf, and `anvilate export --artifact ifc` without
IfcOpenShell. Every message was already correct and already carried the install command --
only the number a script branches on was wrong, which is the half a human reading the
terminal never sees.

Two causes, and the first is the one I had just finished gating. `_read_step_geometry`
imported build123d with no `_kernel()` call, so it leaked a bare `ImportError`, and the
context reader -- reasonably -- restated that as "this file cannot be read." Its two sibling
readers raise `GeometryUnavailable`. That makes four STEP readers and the fourth one wrong
again; the order gate from the previous commit only sees functions that *call* `_kernel()`,
and this one never did.

The second cause is that a missing extra had no type of its own. The IFC writer raised
`_IfcInputError` -- the input error type -- for "IfcOpenShell is not installed," which says
nothing about the input. The DXF reader raised `ContextError`, which means "this file cannot
be read."

**The marker is mixed in, not swapped in.** `CapabilityUnavailable` is a new base, and each
module's capability refusal now inherits it *beside* the type it already was:

```text
GeometryUnavailable(CapabilityUnavailable, GeometryError)
ContextCapabilityUnavailable(CapabilityUnavailable, ContextError)
_IfcCapabilityUnavailable(CapabilityUnavailable, _IfcInputError)
```

Replacing the type instead would have been a quiet way to break things far away: the MCP
server maps `ContextError` to INVALID_PARAMS, so a refusal that stopped being a `ContextError`
would have stopped being matched there and come back as -32603 -- trading a wrong exit code
on one surface for an internal error on another. There is a test whose whole job is that both
bases are still present.

The surfaces then catch `CapabilityUnavailable` *before* their document handler, which is the
same ordering the whole chunk is about.

**The gate reads the extras out of `pyproject.toml`.** Having just been caught writing a
population by hand, I did not write this one either. `dev` and `pdf` are named as the two with
no probe, with the reason -- `pdf`'s only entry point, `extract_requirements_from_pdf`, is
exported and called by nothing, so no surface can reach its refusal -- so adding a surface
for it fails the test until a probe exists.

**Two negatives worth recording.** Blocking `ezdxf` to test the export extra reports the
*geometry* kernel missing, because build123d itself requires ezdxf: that extra cannot be
absent on its own while geometry is present, so the whole column was an artifact of the
instrument and not a finding. And `anvilate export --artifact step` with `meshio` blocked
"failed" only because my probe reused one output directory across runs and the file was
already there. Both looked like results for a few minutes.

## My own gate named the two I had found

The commit before this one fixed the `_kernel()` ordering and shipped a gate for it. The
behaviour half of that gate tested `anvilate build` and `anvilate combine` -- the two
commands I had found by hand. The parser accepts fourteen.

`anvilate check` on a *product* document was still answering:

```text
anvilate check: internal error: ModuleNotFoundError: No module named 'build123d'
```

Placing a product builds its leaves, and `product.py`'s `assemble` imported build123d with no
`_kernel()` call at all -- one of the forty-two functions the first sweep had reported as
importing the extra without a guard, and dismissed as unreachable without one. It was
reachable, through a surface. Fixing the import was not enough either: `_check_product`
catches `(ProductError, yaml.YAMLError, OSError, UnicodeDecodeError)`, so a correct
`GeometryUnavailable` would have escaped it too. `_combine_product` already caught it and
answered exit 4. Two edits, one on each side.

This is the third time in two days that a fix claiming to cover a population covered the
members I had already looked at. The repair is not more care; it is to stop writing the list.
Both gates now derive their population from the library:

- the CLI sweep reads the subcommands off `_build_parser()`, and a companion test asserts
  that every one has an invocation here, so a fifteenth command fails the gate until someone
  adds one;
- the MCP sweep reads `tool_catalog()`, with the same companion test.

What each command *should* answer differs -- exit 4 for a capability it needs, 3 for a
request it cannot serve, 0 where geometry was never required -- so the sweep asserts only the
one answer none of them may give: never exit 5, never a raw `ModuleNotFoundError`, never a
traceback. Three commands get a second, stricter test that they name the extra and the
install command.

Cost: 37 tests, 22 seconds, because each one launches a subprocess with the extra blocked.
That is about 3% of the suite's wall clock for the only configuration in which this whole
class of bug is visible.

## A guard called one line too late, twenty times

`geometry._kernel()` exists to answer a core install. It imports the extra inside a `try` and
raises `GeometryUnavailable` carrying `pip install 'anvilate[geometry]'`. Twenty of the
twenty-one builders that call it looked like this:

```python
def build_plate_flange(flange: parts.PlateFlange) -> BuiltGeometry:
    """A disc on z = 0 with its bore and bolt circle cut from the top."""
    from build123d import Cylinder

    geometry._kernel()
```

The import is on the line above the guard, so it raises `ModuleNotFoundError` first and the
guard never speaks. `anvilate combine` answered:

```text
anvilate combine: internal error: ModuleNotFoundError: build123d
```

and **exit 5**, the code reserved for a defect in this library, for an install the project
documents as supported: `dependencies` is pint, pydantic and pyyaml, `geometry` is an extra,
and the comment above that extra says the core stays dependency-light. It now answers exit 4
and the install command, which is what `anvilate build` always did.

`_kernel()` is marked `# pragma: no cover - exercised without the geometry extra`. That
pragma is the whole explanation. The guard was written, called in twenty-one places, and in
twenty of them could not fire — and nothing failed, because the one configuration that would
have shown it is the one configuration no test ran.

**A second, quieter half.** With the order fixed, `build_combination` still disagreed with
`build_part`: TOOL_UNAVAILABLE from one and INVALID_PARAMS from the other, for the same
missing extra. `GeometryUnavailable` is a `GeometryError`, so it was caught by

```text
except (SpecValidationError, UnsupportedSchemaVersion, GeometryError) as failure:
```

whose own comment says "both are the user's document being wrong" — true of the two named
beside it, and false of the one that arrives by inheritance. `build_spec` already lets
`GeometryUnavailable` through for exactly this reason, with a comment saying the remedy is to
install the extra and not to edit the spec. The lesson was learned once and not carried to
the sibling path. No edit to `parts[].spec` installs a dependency.

**How this one was found.** Not by the detector that found the last one, but by following its
negative. Chasing an unguarded `parse_combination` led to `_built_combination`, which turned
out to be protected by content addressing — the store verifies a hash, so a hand-edited
record cannot resolve at all. That closed the route and left one live question: what *does*
reach a pattern builder without the extra? Sweeping all thirteen MCP tools on a blocked
install gave exactly one `-32603`, and its traceback named the line.

The gate is keyed on **the order of the two lines**, not on whether the guard is called. All
twenty were calling it. A gate asserting the call's presence would have been green on every
one of them.

Two gates, because either alone is weak. The static sweep reads cheaply over every module and
would catch a twenty-first builder written the old way. The behaviour tests run the CLI and
the MCP tools in a subprocess with the extra blocked at `sys.meta_path`, which is the only
way to see the bug in a suite that has build123d installed — and they are what proves the
static rule is about something. Reverting one builder's two lines fails all three.

## The draft in the folder, blamed on the document you asked about

A product document can reference another product, so both `check` and `combine` read every
`*.product.yaml` beside the one named on the command line. `load_product` reports the field
that is wrong but not the file it read, and both callers label whatever the load raises with
the path the caller asked about. Leave a half-finished draft in the folder and:

```text
anvilate check: .../stage.product.yaml: the product document is not valid
                at definitions.0.identity: Field required
```

`stage.product.yaml` has that field. The broken file is `draft.product.yaml`, which is not
named anywhere, and the reader goes looking in the wrong document for a defect it does not
have. Not a crash, and not a wrong exit code — a refusal that points at the wrong file,
which costs the same time to chase.

The sibling is now named where it is known, in the sweep that reads it, so the message says
whose fault it is and still gives the field to fix.

**How this one was found.** The lens that produced today's other defects was *one caller of N
doing it right*, so rather than keep applying it by hand I wrote it down as a detector:
functions called at three or more sites in the library where most call sites sit inside a
`try` and one or two do not. The asymmetry does not say which is wrong, only that the callers
disagree about whether the call can fail — which is enough to know what to read. Fourteen
functions came back; `load_product`, with two callers catching
`(ProductError, yaml.YAMLError, OSError, UnicodeDecodeError)` and a third catching nothing,
was this.

Worth recording what the same detector got wrong, because it sets the price. `render_ifc`
had the strongest signal of the fourteen — three guarded callers, one bare — and the bare one
is reachable only by a product whose every element has an IFC mapping, which no shipped
document is, because a better pre-check in that very function enumerates the unmapped ones
first. The gap there is real but latent, and demonstrating it would mean authoring a
two-hundred-line fixture to show a missing-optional-dependency path, so it is recorded here
rather than fixed on spec.

The counter-test is the other half, as usual: a broken document with no sibling at all must
still name itself and must **not** be called a neighbour's fault. Relabelling every refusal
would otherwise pass the first test. And a third test holds the floor, since this sweep is
how a product resolves another product: stop reading siblings, or refuse on the first one,
and the feature breaks rather than the bug.

## The twin of the thing I had just fixed

Having fixed the assembly writer's unrestored trace level, the honest next move was to sweep
for the shape rather than trust that one instance was all of it. A pass over every mutation
of process-global state in the library — OCCT's `Interface_Static` and messenger, the C
locale, the recursion limit, warnings filters, logging, numpy's error state, the RNG seed,
`os.environ`, `sys.path` — turned up twelve, five of them with nothing putting them back.

Four were fine, and saying why matters as much as the find:

| site | verdict |
|---|---|
| `cli.py` and `mcp.py` `main` | `dup2` to the null device in a `BrokenPipeError` handler, as the process exits |
| `units/registry.py` `build_registry` | `define` on a registry the function has just constructed, not a shared one |
| `_kernel_printers_off` itself | the restoring guard; the detector flagged its own `RemovePrinter` |

The fifth was real: **`_write_step_shape`, the single-part STEP writer, had the identical
unrestored trace level.** I had fixed one writer and left its twin, in the commit directly
before, having written down "grep for the operation, not the wrapper" as the lesson of the
commit before that. Measured the same way: `['Message_Info']` before `write_step`,
`['Message_Fail']` after.

Both writers now use the guard, and `SetTraceLevel` appears nowhere in the library. That is
what the new gate asserts — zero occurrences, naming `_kernel_printers_off` as the thing to
use instead. A population gate is cheap to write when the answer is "none", and this one
exists because the two sites that set this value both forgot it.

The per-writer tests are each written beside the schema test they mirror, since the asymmetry
between a restored value and an unrestored one on adjacent lines is the whole signal.

## Two globals set, one put back

The assembly writer set two pieces of process-global state and restored one of them. The
STEP schema is put back in a `finally`, and a test has held that since it was written. Its
neighbour, two lines above, set every OCCT printer's trace level to `Message_Fail` and left
it there for the life of the process:

```text
before the write: ['Message_Info']
after  the write: ['Message_Fail']
```

This is a library. One assembly write quietly downgraded the OCCT logging of whatever
application had imported it, and nothing put it back. The tell was the asymmetry: the same
`try` block carefully restores the value on the line above.

It was also the weaker of two mechanisms for one job. Lowering the severity still lets a
failure through, and a failure is exactly what prints — onto descriptor 1, where the caller's
JSON-RPC or `--format json` document goes. So rather than add a second restore, the write now
uses the guard the rest of the library uses, which takes the printers away and puts them
back. A sound write printed nothing either way, measured at the descriptor, and the file it
produces is byte-for-byte the same size.

The test is written the way the schema test is written, which is the point of finding it this
way: set a value the library does not use, write, and require it still to be there. It also
checks the printers are back **on** the messenger and not merely at the right level, since a
guard that forgot to re-add them would leave that list short rather than wrong.

## A refusal filed as a verdict

`anvilate verify` has three things it can say, and it used to give the wrong one for a broken
file. `FAIL  STEP integrity` means a part was read and its geometry disagrees with the
properties it declares. A refusal means no part was read. The command folded every
`GeometryError` into `"status": "fail"` and exit 1, so a truncated export reported a failed
integrity check — and a pipeline reading that exit code sends someone to inspect geometry
the tool never managed to parse.

The same command answers 3 for a malformed attestation envelope, and `read` and `interfaces`
answer 3 for the very same STEP file. The odd answer was this one, and nothing in the suite
pinned it, which is why it reads as an oversight rather than a decision.

What makes the two tellable apart is a type, not a message. `UnreadableExchangeFile` is
raised where the kernel rejects the file outright, and `verify` catches it ahead of the rest:

| the file | the answer |
|---|---|
| verifies against its own properties | `PASS`, exit 0 |
| reads, but its declared volume is edited | `FAIL`, exit 1 |
| the kernel cannot parse it | refused on stderr, exit 3 |

**All three are asserted together, and the middle one is the reason.** Narrowing a verdict is
easy to overdo, and a change that refused everything would satisfy any test that only checked
the broken files. The counter-test is a file that reads perfectly well with one digit of its
declared volume changed, which must still be a `FAIL` — and mutating the fix into "refuse
every geometry error" is caught by exactly that test and no other.

Keying on the exception type rather than on the message matters here for a reason this
codebase has hit before: both meanings are raised with the same class and distinguished only
by the `subject` sentence, so a discriminator written against that text would be a gate keyed
on prose that any later rewording silently breaks.

## Four readers, and three fixes that each claimed to cover them all

The fix below says all three readers of a STEP file come through `_read_step_geometry`. That
was wrong twice over, and the way it was wrong is the useful part.

`read_step_validation_properties` makes its own kernel call, so moving the guard into
`_read_step_geometry` never reached it, and the corruption survived on the command most
likely to be piped into something:

```text
$ anvilate verify truncated.step --format json | jq .
parse error: Invalid numeric literal at line 1, column 1
```

The ANSI-coloured parser error arrives as the **opening bytes of stdout**, so the document a
pipeline parses is not a document.

Then, having written down "grep for the operation, not the wrapper", doing that found two
more: `_assembly_solids`, reached from a product definition whose `reference.file` names a
STEP assembly — a live route to the JSON-RPC stream, measured at 133 bytes on descriptor 1 —
and the read-back inside `_write_assembly`, which parses a file the library has just written
and so prints only when the write went wrong, onto the descriptor carrying the message that
reports it.

Four calls parse a STEP file. The guard is on all four.

**The gate is the point, not the fix.** Three rounds of this each ended with a claim about a
population, and each claim was wrong, because each was assembled by grepping for the
wrapper's name — which cannot see a sibling that reimplements the work. So the gate is
written against the operation: every `ReadFile` call anywhere under `src/anvilate` must sit
inside a `_kernel_printers_off` block, or the test names the file and line.

Two details in it are deliberate. It keys on the **call**, not on the reader class: a reader
constructed inside the guard and read outside it would satisfy a rule about where it was
built and still corrupt the stream — and the first draft, which did key on the class, passed
the `combination.py` site where only the read had been wrapped. And it has a meta-test that
feeds it a bare read, a guarded read, and the lock-and-guard pairing the library actually
writes, because a detector nobody has watched fail is not evidence.

## A half-written drawing, reported as our own bug

The same sweep, widened. Having fixed the stream, the obvious next question was whether the
other formats behaved: the tool reads STEP, DXF, STL and 3MF, each through a different
reader. Nine malformed files -- a truncated head for each format, and each format empty --
went through the real stdio transport in one session. Eight were refused properly, naming
`source`. One was not:

```text
half-header.dxf   -32603  read_cad_file raised StopIteration: .
                          That is a defect in anvilate rather than ...
```

`-32603` is JSON-RPC for "the server broke", and that sentence is the library's own words for
a fault that is its own. For a half-written drawing. ezdxf scans the header for the version
it has to decode by, with a bare `next(tagger)`, and a file whose header stops before that
tag ends the scan by raising `StopIteration` out of `readfile`. It is neither a `DXFError`
nor a `ValueError`, so it passed a handler that catches both and travelled all the way out.

An **empty** DXF raises `DXFError` and was refused correctly all along, which is why this
needed a file that is malformed rather than absent -- the shape a real interrupted export
has.

`StopIteration` now sits beside the other three. Two things are worth noting about the
repair. The first draft left the message ending at a dangling colon, because
`str(StopIteration())` is empty and the sentence interpolated it; the cause is known exactly,
so it is named instead ("its header ends before the version tag the reader decodes by"), with
a generic fallback for any other empty-message failure. And the gate asserts the whole
population, not the one file: every malformed CAD file must come back as `-32602` naming the
argument, never `-32603`, with no message ending at a colon, and the session must answer a
`tools/list` after all nine. A reader that starts leaking some other exception trips it.

## The kernel writes where the protocol speaks

The CAD kernel writes its parser diagnostics through OCCT's process-global printers, which
go to the C++ side of file descriptor 1 — not to the caller's `sys.stdout`, so no
Python-level redirect reaches them. A STEP file that is truncated, or is not STEP at all,
makes it print 133 bytes of ANSI-coloured complaint there:

```text
**** ERR StepFile : Undefined Parsing: Line 4: Incorrect syntax ... ****
```

That descriptor is the one `serve_stdio` writes JSON-RPC on. So a user who pointed an agent
at a broken CAD file — a half-finished export, an interrupted download, a `.step` that is
really something else — did not get the refusal and the working session this tool is careful
to give them. They got a protocol stream with the kernel's complaint spliced in where a
message belongs, and the session ended there. A valid file prints nothing, which is why a
suite that reads sound files never saw it.

**The library already knew.** `detect_step_interfaces` has taken the printers away for its
own call since the JSON case was found, under the STEP lock, with a comment saying exactly
why. It was one of three readers. Interface detection, integrity verification, and the
context reader behind the `read_cad_file` MCP tool all go through `_read_step_geometry`, and
only the first was covered — so the finding is not about OCCT, it is one call site solving a
problem its siblings also had. The guard now lives in `_read_step_geometry`, which is where
all three meet, and the call site that used to arrange it for itself no longer needs to.

The gate runs the real stdio transport in a subprocess, because an in-process test cannot
tell a redirected descriptor from a working one. Its first test proves the hazard instead of
assuming it: it runs the kernel's reader with the printers in place and requires bytes on
descriptor 1. If OCCT ever stops printing, or starts printing to stderr like a well-behaved
library, that test fails and says the rest of the file proves nothing.

Worth noting what the fix does NOT do. The lock is not reentrant, so nothing already holding
it may call the reader; the three call sites are sequential, not nested, and the docstring
says so. And an earlier draft of this fix protected the stream at the other end, in
`serve_stdio`, by handing the protocol a private descriptor. That works, and it guards
against any library's stray writes — but it is a second mechanism for a job the library had
already chosen a mechanism for, and it leaves the CLI and library callers exposed. Fixing
the reader fixes every caller.

## One keystroke, and a force is reported as a moment

`csv.DictReader` files everything past the header under its restkey and leaves a short row's
tail as `None`. A reader that takes its cells by name sees neither, so a row with one field
too many was read as though it were whole, with the extra quietly dropped.

That is the shape a decimal comma makes. `1,5` written for `1.5` splits one number into two
cells, and every column after it is then read from its neighbour — in a grid-point force
file, a force lands under `mx` and is reported as a moment. One keystroke, no complaint, and
the free-body balance the whole import rests on is computed from the wrong columns.

The library already had the check, in one reader of four: `fmea.py` refuses with
`if None in raw`. `read_interface_forces`, `read_region_peaks` and the compliance substance
list did not. That is the useful shape of this find — not a discovery about CSV, but one
reader doing it right and three not, which no test could see because each reader was tested
on its own.

`csv_row_fault` in `_models.py` names the fault and the caller raises it in its own refusal
type:

| row | answer |
| --- | --- |
| 13 fields under a 12-column header | `has 13 fields where its header has 12, with '0' left over; a decimal comma splits one number into two cells and shifts every column after it, so look for a '1,5' written for '1.5'` |
| 11 fields | `ends early: it has no mz field, where its header has 12` |

The short row was already refused, but as `mz '' is not a number` — which blames the one
column the reader happened to run out at, and sends a reader looking at the wrong cell.

A sweep presses all twelve columns of the force table against seven ways to break a cell, and
pins which pairs are legitimately accepted: `case`, `interface` and `point` are labels, so a
region named `nan` is a region. That expected set is written out rather than derived — a set
computed from the reader would agree with whatever the reader happens to do.

## A thread the table could not find, in the library's own example

ISO 261 gives one coarse pitch per nominal diameter, and the designation rule is that *that*
pitch may be omitted: `M4` and `M4x0.7` are one thread. The bundled table keyed only the
short form, so the long form — which is what a drawing usually carries — raised
`UnknownThreadSizeError` for a thread sitting in the table.

`examples/standoff.spec.yaml` writes `thread: M4x0.7`. The library could not resolve its own
shipped example, and nothing noticed, because `Standoff.thread` is a free string no check
reads. Both of its neighbours say so in a comment — `PipeRun.designation` and
`RollingBearing.designation` each record "no check reads it… the drawing asks for it" — and
both of those *are* resolved by the geometry, which refuses a designation naming no bundled
pipe or bearing. The standoff's thread is read by nothing at all, so it was the one place a
bad designation could sit unchallenged, and a bad one was already sitting there.

`MetricThreadTable.get` now tries the exact key first and then the coarse-pitch spelling, so:

| asked | resolves to | why |
| --- | --- | --- |
| `M4`, `M4x0.7`, `M4x0.70` | `M4` | one thread, pitch stated or omitted |
| `M12x1.5` | `M12x1.5` | an exact key wins; the fine entry is not shadowed |
| `M12x1.75` | `M12` | M12's coarse pitch, written out |
| `M4x0.75` | refused | no M4 at that pitch |

No fine entry in the table restates a coarse pitch (M12's coarse 1.75 against fine 1.25 and
1.5; M8's 1.25 against fine 1.0), so the two rules cannot collide.

**The refusal needed its own correction.** My first wording told a caller asking for
`M4x0.5` to "write M4 or M4x0.7", which reads as *your pitch is not a thread*. M4×0.5 is a
real fine thread in ISO 261; this table just does not carry it. It now says what the table
holds — "this table carries M4 at its ISO 261 coarse pitch 0.7 mm… and no other M4 pitch" —
and claims nothing about the pitch asked for. A refusal is a claim like any other.

### The other half: the thread is published, so it is checked

Resolving the spelling fixed the lookup, not the hole in the contract — a standoff could
still declare `thread: NOT-A-REAL-THREAD` and nothing would object. The deciding fact is
that `geometry.py` serializes `thread` beside the hole's diameter in the feature an agent
reads over MCP. A designation naming no thread is therefore a wrong answer carried to a
consumer, which is the one thing this library is built not to do, and its siblings were
already held to exactly that standard.

`Cut.__post_init__` now resolves any thread it is given, which is the single choke point:
every tapped feature in the library arrives through `features.through_hole` and its
neighbours, so a standoff's own thread and a hole's thread nested in a list are both covered
by one check, and both refusals name the feature's tag and carry a `Remedy` whose subject is
`the thread of <tag>`. Every thread designation in the repository — eleven distinct ones
across `src/`, `tests/` and `examples/` — resolves, so the check landed without changing a
single existing result.

Deliberately not changed: `M10X1.5` with a capital X is still refused. The anchor here is
the pitch-omission rule, and a case-folding rule is a separate question with its own
evidence; widening a lookup on a hunch is how a table starts accepting things nobody checked.

## Two refusals out of one door, and only one of them translated

A product definition and a combination part each carry a whole DesignSpec. `parse_spec`
refuses a bad one in two ways — `SpecValidationError` for a field, `UnsupportedSchemaVersion`
for the document's own version — and both are the user's document being wrong. Both host
documents caught the first and let the second through.

So the same mistake got two different answers depending on where the spec sat:

| `anvilate_spec: 12345` | Message | Exit |
| --- | --- | --- |
| a spec on its own | `anvilate_spec must be a quoted version string; got 12345. Unquoted, YAML reads 1.10 as 1.1…` | 3, a bad document |
| the same spec inside a product | `internal error: UnsupportedSchemaVersion: …` | 5, "an unexpected internal error" |

Exit 3 tells a user to fix their file; exit 5 tells them anvilate is broken. Unquoting a
version is one of the two or three commonest things to get wrong in YAML — the sibling
comment in `load_spec_yaml` records a tab in the indentation arriving as a stack trace for
the same reason. Both doors now say `'cart-frame/deck' cannot be built: anvilate_spec must be
a quoted version string`, with exit 3, naming the node and the field.

`tests/test_embedded_spec_doors.py` takes the two refusal kinds from `parse_spec` itself
rather than listing them, so a third would join the sweep instead of slipping past, and
checks the exit code and that the message names both the part and the field.

**A third site is fixed and not exercised, which is worth stating plainly.** `_interfaces`
translates the same pair when a variant substitutes a definition carrying a spec, but
reaching it needs that substitution *and* a mate end naming a hole or feature tag on the
substituted part — and every mate kind that accepts holes refuses that pairing at its own
validation first. Four attempts to build such a document were all turned away earlier in the
pipeline. The translation is kept for symmetry, a mutation of it survives, and the comment
there says so. A fix nobody exercised is a fix nobody has checked.

While extending the shipped-document sweep for this, its own glob turned out to be too
narrow: `examples/*.spec.yaml` plus `examples/parts/*.spec.yaml` reached 34 of the 36 and
skipped `context/plate_from_drawing.spec.yaml` and `third_party_module/hanger_rod.spec.yaml`
— the two that exercise something the others do not. It is `rglob` now. A directory list is a
claim about the tree; the tree is the tree. The third-party one brought a third accounted-for
decline with it: an `element_type` no loaded module has registered declines naming the
element type and listing the 53 it does have, which is the right answer and says nothing
about any field.

## One reader, two branches, two vocabularies

Reading the study document's variable list for the sweep above, the two branches do not
answer a mistake the same way. A table-bound variable with a mistyped key is refused in the
library's words -- *a table variable takes name, table, field and step* -- and a plain one
was handed to pydantic, which says *Extra inputs are not permitted*. That message names
neither the keys a variable takes nor the one the reader meant. The Design Spec's own front
door has translated it for a long time, with a did-you-mean: the study document had not.

The keys a variable takes are now read off `SearchVariable.model_fields`, so the message
cannot drift from the model, and the top-level refusal -- which did list the keys it did not
know -- gained the same did-you-mean.

One of those suggestions is not a spelling. `anvilate.explore.Parameter` has `steps`: how
many values a grid takes across the range, so 5 means five values. A search variable has
`step`: the size of one. The two subsystems are documented on the same page, a letter apart,
with opposite meanings, so `steps` in a study variable gets a sentence saying which is which
instead of being told it nearly spelled the other.

Four mutations, including the suggestion cutoff raised until nothing matches, which is the
way a did-you-mean quietly stops working.

## A table the backlog said was missing

`add-design-optimization` 1.2 asks for choice variables bound to bundled tables, and its
note said the preferred-module and stock-thickness tables were not bundled. The modules are
ISO 54's, which is a paid standard -- and the publisher's own preview PDF of the 1996 second
edition carries the whole of Table 1, the way the IEC 60072 frames were read.

Reading it had one trap worth recording. `pdftotext -layout` returned the table truncated:
series I ending at 32, series II at 36. Rendering the page and looking at it shows three
more rows -- 40, 45, 50 -- and the values are 1996 OCR of a scan, so `15F`, `259`, `495` and
`(675)` in the text layer are 1,5, 2,5, 4,5 and (6,5) on the page. A web search for the
table, run first, returned three different truncations of it from secondary sources. The
picture settled all of it.

The module 6,5 carries the standard's own word: *the module 6,5 of series II should be
avoided*. It is recorded with `avoid: true` rather than dropped, because deleting it would
make the table disagree with its source and leave a study that wanted it no way to ask. A
search variable bound to the table offers it with the warning in the row it cites, and
`next_preferred_module` -- which rounds a sizing calculation up to a module somebody sells a
hob for -- skips it: from 6.1 mm it answers 7, not 6,5.

Wiring the third table also retired a two-entry dispatch written as a condition:
`document["bearings"] if table == "bearings" else document["frames"]` had nowhere for a
third table's record key to go, so the key moved into a map beside `TABLES`, and a test
walks every table and field there and resolves it.

## Two censuses of one set, and the one that counted was shorter

`docs/citations.md` says *each of the thirty-five bundled datasets* and lists all of them,
the six industry profiles and the five tolerance tables included. `bundled_datasets()` --
the function an **evidence bundle** pins its data with -- returned 24. It walked
`standards/data` one directory deep and did not look outside its own package, so the
profiles under `standards/data/profiles/` and the ISO 286, ISO 2768 and process-capability
tables under `tolerance/data/` were pinned by nothing.

Both numbers had a gate. The page's gate walks everything the wheel ships and reads each
`dataset` header, which is why the page was right; the pin's own walk was never held to the
same set, and nothing compared the two. So a report named 24 of the 35 tables its numbers
came from, and the other eleven -- a NASA-derived profile that decides a screening verdict,
an ISO 286 deviation table that decides a fit -- could change their bytes without a version
bump and without a provenance change. That is the whole of what a pin is for.

The walk is now recursive and covers both data directories, and `file` is the
package-relative path: two tables in different directories can share a name, and the page
has keyed its rows on the path all along. The gate is the comparison that was missing --
every shipped table has a pin, and every pin names a table that ships -- and it fails on
the old one-directory walk, on a walk that does not recurse, and on the bare file name.

## Ten counts mutated, three gated

The last chunk found a page and a function stating one set, with only the page's statement
held. The obvious follow-up is a sweep: change a number a page states, run the suite, and
see whether anything notices. Ten of them, picked for naming a set the library can compute.

Three failed, which is the gate working: `45 elements` on the agent-surface page (generated
from the live surface), `132 checks` on the modules page, and the README's public-symbol
count. Four were false positives my own grep produced and the reading caught -- *ISO* `286
tables` across a line break, *S*`460 rules`, NDS *Chapter* `12 tables`, and a `"12 checks, 2
tests"` that is an illustration, not a census. A count-phrase detector finds a standard's
number and a chapter's number as readily as a count.

That leaves three real ones, on three pages.

**The shipped industry profiles, said twice and held by neither.** `citations.md` and the
README each say six. `bundled_profiles()` returns seven, because `GENERAL` is built into the
library rather than shipped as a file, so the gate subtracts it and holds both sentences to
the files.

**A floor restated as a figure.** `tests/test_governing_repairs.py` carries `_CARDS = 32`,
`_ELEMENTS = 13`, `_REPAIRS = 46`, asserted as `>=` with the comment *floors, so the sweep
cannot agree with itself by reaching nothing* -- and those same numbers are written as exact
values in three pieces of prose: the module's docstring, the ledger header, and
`docs/repair-feedback.md`. A floor is the right assertion for "the sweep still reaches
something"; it is the wrong one under a sentence that asserts a value. The sweep could reach
35 cards and all three would go on saying 32 with every gate green. The floors stay, and an
equality now sits beside them whose message names all four places to update. The page's own
sentence, which had no gate at all, is read against the measured pair.

The measured figures are 32, 13 and 46 today, so nothing was stale -- this chunk closed the
way they could go stale without anything failing.

## Eleven stale figures behind a gated claim

`docs/declaration-needs.md` makes the same claim thirty-eight times, once per family of
analysis modules: *the complete X family follows the contract at all N refusal sites*. The
claim is gated -- every refusal in the library either states its need, is excused by name,
or sits on a backlog the gate holds at zero. The figure N was not gated at all.

The figures encode a census the page never names. Counting `raise` statements in the modules
each sentence is about reproduced twenty-six of the thirty-six exactly, which is what
established the definition; ten had drifted as refusals were added. Most by one. Shaft
torsion read 39 against 42, the riveted-joint and O-ring families 11 against 19, and the NDS
timber analysis 57 against 66. The drive families' 130 is 132.

A sentence cannot be mapped to its modules by its own words -- "geometric-optics" is
`optics.py`, "riveted-joint" is `rivet.py`, "conventional-machining" is `machining.py` -- so
the mapping is written down and read in both directions: a sentence with no entry is a
figure nothing measures, and an entry whose sentence has been reworded is a gate on a claim
nobody makes.

One sentence is in neither list but named in an exemption with its reason. "The timber
reference-record and beam-pack layers follow it at all 19 refusal sites" points at layers I
could not pin to a module set: `standards/timber.py` and `packs/timber.py` are 37 raise
sites between them. A mapping invented to make a number come out is a gate that proves its
own premise, so the sentence is listed as unmapped, and the gate still requires it to exist.

## A module nobody cuts

`screen_gear_mesh` solves its two module hints at the margin, and they are right: 3.71 mm
for bending, 4.50 mm for pitting. Neither is a module a hob exists for. The figure is the
one a reader acts on, and acting on it means going to look up what the standard lists.

The hint keeps the solved value. It is the least module that clears the check, and this
screen cannot know the gear is one ISO 54 covers -- the standard excepts the automotive
field, and a shop does cut a special module -- so substituting a catalogue value would be
the library deciding something it has no basis for. The next listed module is reported
beside it instead: *solved at the margin; ISO 54:1996 series I lists 4 mm next*.

Series I, because the standard asks for preference to it. The gear-mesh hints alone cannot
prove the clause was read from series I -- 3.71 and 4.50 reach 4 and 5 in either series --
so the series is gated at 3.2 mm, where series I says 4 and series II says 3.5. A module
coarser than the table drops the clause rather than clamping to its last row: a mesh needing
60 mm is not repaired by the 50 mm that is the table's end.

## Which levers are bought, not machined

The gear-module fix generalises: a hint on a lever that comes from a catalogue should name
what the catalogue lists. The census is small -- every `RepairHint.solved` parameter in the
library against the bundled tables -- and it found two more candidates and ruled both out.

`dynamic_load_rating` and `static_load_rating` on the bearing screen look like the same
shape, and are not reachable: `bearings.yaml` carries ISO 15 boundary dimensions and says in
its header that load ratings are manufacturer-specific and deliberately omitted. There is no
bundled rating to name a bearing from.

`bolt_diameter` was reachable, through the ISO 261 table, with two conditions the module
case did not have. The check carries an AISC clause, so the catalogue is only known to apply
when the declared diameter is itself a listed coarse size -- 12.7 mm is a half-inch bolt
declared in millimetres and gets no clause. And the tension check gets none either: both
bolt checks model a plain bar of the declared diameter, which is right for a shear plane
through the shank, while an M12's thread stress area is 84.3 mm² against a 12 mm bar's
113 mm², so a reader who bought the named thread and re-declared its nominal diameter
against tension would be 34% optimistic.

One mutation survived: reading fine threads as well as coarse. Every fine size in the
bundled table shares a diameter with a coarse one and a tie breaks on the designation, so
the filter cannot be observed today. The premise is pinned instead -- add a fine-only
diameter and the test says to gate the filter directly.

## Carried into the card, and not into the step

Two hints now name what a catalogue lists, and both clauses were invisible where they
mattered. The provenance rides in the structured card -- `model_dump()` carries it, the MCP
and CLI payloads carry it -- but the next step an agent performs read *set module = 4.505
mm* and nothing else. The field was carried and not rendered at the one surface that acts.

Every solved step now ends with its hint's provenance, and so does every directional one,
where the sentence is the whole content of the step. Seventy-seven solved steps across the
element corpus, all of them carrying it, longest 235 characters.

The gate holds the ceiling as well as the presence. `reason` is a cited field, so pydantic
refuses it past 1,024 characters -- far past the point where a step stops being read -- and
a clause that grew into a paragraph would pass that refusal. 400 is the ceiling the gate
holds, and tripling a provenance is one of the mutations.

One correction to the gate itself: keyed on one provenance per lever, it reported nine
false positives. Where two checks claim the same lever, `governing_repairs` collapses them
and the step carries the governing hint's sentence, which is not the last one declared. The
gate reads the set of sentences offered for that lever.

## Properties published, section refused

`add-eurocode-steel-pack` 1.4 held channels on two blockers: the weak-axis handling, and "a
citable dimension-plus-A/I tabulation for each". The second one fell. Stahlwerk Thueringen
publishes the EN 10365 UPE table with every section property, and `UPE 120` through
`UPE 400` now carry them.

The extraction is checked by arithmetic rather than trust. Three identities hold across the
table and none of their right-hand sides is stored: `i_y = sqrt(I_y/A)`, `i_z = sqrt(I_z/A)`
and `W_el.z = I_z/(b - y_s)`. All twelve rows satisfy all three within 0.17%, which is both
the check on the reading and what fixes the meaning of the centroid offset -- the distance
from the outer face of the web, not from the centroid of anything, which no column heading
said. The gate holds the band at 0.2% as well as the identities, so a future row cannot
pass by sitting just inside a loose tolerance.

Two things are deliberately absent. No plastic modulus, because the source's own footnote
says its `W_pl.y` "applies only if two or more channels are combined in such a way to form a
doubly symmetric cross-section" -- a single channel's it is not. And no cross-section:
`EnChannel.section` refuses, with the shear centre as the reason, because the screens take a
section that bends about its strong axis and a channel bent in the plane of its centroid
twists. Publishing the properties and refusing the section is what keeps a caller from
getting a bending-only card for a member that would also be in torsion.

The citation needed splitting. The dimensions are the standard's tabulation and the
properties are a second publication of it, so the records cite `dimensions_source` and
`properties_source` separately while the dataset's `source` summarises the file for the
provenance page -- the page's gate holds that row equal to `source`, so the two could not
simply be swapped. One mutation found that: citing the properties to the dimension table
passed the channel tests, because the test that holds them apart has no "channel" in its
name and the filter had skipped it.

## The footnote that governs the radius

The channel properties went in yesterday with a `root_radius` cited to EN 10365. The
producer's catalogue -- the identified publication, Edition 12 (2026), which also carries
the page the first reading came from -- footnotes that column on both the UPE and the UPN
page: flange and web radii "vary from manufacturer to manufacturer and are therefore not
specified in accordance with EN 10365", and one so specified is "intended solely for the
calculation of nominal values for static properties and must not be used for any other
purpose".

So the citation was wrong in a way the value is not: it attributed to a standard a number
that standard does not give, and a reader detailing a cope from that field would be using a
figure its own publisher rules out. The radius now cites the properties publication and
carries the condition in its own `condition` string. That is the second time in two chunks
that a footnote decided what a column may be -- the first was the plastic modulus, which is
a paired section's and so is not bundled at all.

UPN 100-400 came from the same catalogue, and two of its printed figures disagree with
their own rows: `UPN 320`'s i_y against sqrt(I_y/A), and `UPN 400`'s W_el.z against
I_z/(b - y_s), by 1.0% and 0.7%. ArcelorMittal's Orange Book prints both the same way, so
the reading is not the problem. Each is recorded as a named disagreement with the second
identity that confirms the stored value, rather than folded into a band wide enough to hide
it -- and the band each family keeps is its own, 0.2% for UPE and 0.5% for UPN, which is
what the mutation that widened a centroid offset ran into.


## The dimension the standard leaves out

EN 10365 holds the British universal beams and columns beside the continental IPE and HE
series, and the bundled tables had held their dimensions for a week without any of the 132
sizes being screenable. The missing piece was one number: the root radius r, which EN 10365
does not specify, because it varies between producers. Without it there is no section --
a rolled I is not three rectangles, and its four root fillets are 4% of an IPE 200's area.

A producer's own dimensions-and-properties datasheet gives r, and gives it next to the I_y
and I_z that check it: the bundled dimensions plus that radius reproduce the datasheet's own
second moments to the last digit it prints, in 225 of 232 comparisons. That is what makes a
radius read from a datasheet evidence rather than a guess, and it is why the published
figures are stored as the strings the datasheet prints -- the precision is a property of the
printed text, so a test can tell a disagreement from a rounding. The seven comparisons that
fall outside the printing are the two deepest UB families, where the standard's depth and
the datasheet's differ by 0.1 to 0.3 mm; each is bounded on its own rather than widening the
band for all 232.

The second finding came from the same table. The datasheet publishes an area column too,
and for a dozen sizes it is up to 2.2% above the one EN 10365 tabulates -- on
`UC 254x254x73`, 95.2 cm^2 against 93.1. Neither publisher made a transcription error: the
datasheet's column is the geometric area, and the standard's is mass-consistent. Area times
steel's density reproduces the tabulated mass per metre to 0.05%, and the geometric area
runs up to 2.2% above it. An area 2% high is a compression capacity 2% high, so a universal
section carries its tabulated area and `RolledProfile.section` reads that, while the second
moments stay the geometry's -- each number from whichever source its own evidence supports.
Nothing moved for the continental profiles, which carry no tabulated area because there the
geometry reproduces the standard's to 0.03%, and a test pins that too: an IPE's section is
still exactly `rolled_i_section`'s.

The sizes no bundled datasheet covers have no radius, and refuse. The refusal is the
chunk's third gate, because it is the one a card meets: it reaches `resolve_profile` and the
Eurocode pack as a refusal naming `element_params.profile`, not as a section built on an
estimated fillet.

## The table that corrects a model

The angles were the last family task 1.4 named as missing, and the reason to bundle them
turned out not to be the dimensions. An equal angle's principal axes lie across its legs,
and the minor one is what a single angle buckles about; the repo already models that from
the legs alone, anchored on AISC's 137 imperial L rows, where the second moments land
within 2.4%. Against the 192 published metric rows it reads the geometric second moment
between 0.5% and 4.7% HIGH -- high on every one of them, because a sharp corner has neither
the heel fillet nor the toe radius, and the metric sections are thinner relative to their
legs than the population the claim came from. A second moment read high is capacity a
bending check would spend, so where a published row exists the published row is what the
screen reads, and the model's docstring now states the bound over both populations.

The three identities that hold each row to itself are worth writing down, because they
earned their place twice in one sitting. The trace of the inertia tensor is the same on the
geometric axes as on the principal ones, so `I_u + I_v = 2*I_y` for equal legs; `W_el.y` is
`I_y/(h - c)`; and `i = sqrt(I/A)` on all three axes. One row failed all three at once:
`L 200x200x16`, whose `I_y` the first publisher prints as 2,430 cm^4 where its own `i_y`
says 2,345, its own `W_el.y` says 2,346, and its own principal moments say 2,350. A second
publisher prints 2,342 in a row that is consistent throughout. So that row is read from the
second publisher and cites it: one publisher per row, named in the row where it is not the
file's. The same identities cleared the remaining 191 rows within 1%, and the two
exceptions they did find are printed masses, not areas -- in both the area is the figure
`I_y/i_y^2` confirms, so the mass is the odd number and is kept as printed.

That is the difference between this and the UPN disagreements of two days ago. There, two
printed figures disagreed with their rows by 1.0% and 0.7% and a second publisher printed
the same two figures, so the reading was sound and the tables disagreed with themselves.
Here the second publisher disagreed, and three of the row's own numbers agreed with it, so
the cell is simply wrong and the row moves publisher. A disagreement is only evidence once
you know which side the rest of the row is on.

## Which half of the check is doing the work

The unequal angles needed a gate on a number no identity obviously touches: `tan(α)`, the
published angle between the geometric axis and the principal one. Two identities reach it —
rotating the principal moments back through α must reproduce `I_y` and must reproduce `I_z`
— so the first draft asserted a wrong α fails them. It did not. On `L 200x100x14` a
`tan(α)` 10% out moved the strong-axis rotation by 0.62%, inside the 1% band the rounding
needs.

Measuring the sensitivity instead of assuming it gave the useful fact. A 5% error in α moves
the weak-axis rotation by at least 2.5% on all 35 rows, and the strong-axis one by as little
as 0.014%: near α ≈ 8°, `I_y` is at a stationary point of the rotation, because the
derivative carries a factor of `sin(2α)`. So `I_z` is what pins the angle, and the gate says
so — it asserts the weak-axis identity catches the error everywhere AND that at least one
row's strong-axis identity does not, which is what keeps the sentence honest when someone
reorders the table.

This is the second time in three chunks that one of two symmetric-looking checks turned out
to carry all of it. The universal-beam root radius was the first: a 0.5 mm error shows in
`I_y` on all 116 sizes and in `I_z` on none, because the fillets sit beside the web. The
lesson generalizes to any gate written over a pair: measure both halves before claiming the
pair, and write down which half is blind, because that is the half a later change will be
tempted to rely on.

## A refusal test that cannot see which refusal fired

`pytest.raises(ValueError)` passes on any ValueError. This library raises hundreds of them,
so a bare expectation cannot tell the guard it is about from a different guard, from a typo
in the test's own setup, or from a refusal added later in the same call. It goes green
either way, which is the shape of a check that has stopped checking.

An AST census put 304 of the suite's 3,698 refusal expectations in that state -- the rest
either named their message or named an exception class narrow enough to be its own message.
Reading 304 call sites to guess each intended message would have been slow and wrong in
places. What worked instead was asking the suite: one instrumented full run with
`pytest.raises` wrapped to record, for every unmatched expectation, the message it actually
caught. Then a codemod inserted a phrase from that message.

The phrase matters more than it looks. "must be positive" appears in hundreds of this
library's refusals, so a `match=` built from the longest available words can pin nothing.
The codemod scores candidate phrases on whether they name something -- a word with an
underscore, which is how this library writes a parameter -- and only then on length, so the
inserted expectation reads `match="fin_surface_area must be a"` rather than
`match="must be a"`. 219 sites closed that way; all 5,469 tests in the 47 files they touch
pass with the new constraints, which is the proof each phrase is the message that site
really catches.

The 85 that remain are in `docs/api/unmatched-refusal-expectations.txt` as a shrink-only
ledger. Every one is a loop: a parametrized sweep, a table of bad rows, a zero-sweep over
every parameter in turn, where the messages differ per iteration and one `match=` cannot
cover them. Paying such a line off means asserting inside the loop on the message for that
input, not deleting the loop.

Two things this does **not** catch, worth saying so the gate is not trusted past its range.
It reads the expectation, so it cannot see an assertion that is merely *weak* rather than
unfalsifiable -- replacing a measured band with `> 0` leaves the suite green, and only
mutating the subject finds that. And a census over the suite's own assertions can never
catch the deletion of one: nothing inside a suite notices a gate that is no longer there.
The planted-site test beside the ledger is the answer to the narrower version of that
problem -- it proves the detector still bites on each shape it claims to read, because an
empty result and a blind detector look identical from the ledger's side.

## An assertion on the absence of a word

A sweep that stops part way through its grid must not claim it covered the grid, and the
test that held that line asserted `"grid" not in result.label`. That was the same thing as
the real property only while the label had exactly one grid sentence, and that sentence was
the claim. Adding a wall-clock budget meant the label gained a *second* grid sentence
saying the opposite -- *stopped by its evaluation budget before the end of the grid* -- and
the old assertion failed on a result that is exactly what it was written to demand.

A word is not a claim. The assertion now reads `"the whole declared grid was evaluated" not
in result.label` and, beside it, that the label says the budget cut the sweep short: the
claim that must not be made, and the one that must. This is the general shape of a gate as
wide as one idiom -- it passes while only one form of words exists, and it is the next form
of words that discovers which one was actually being tested.

The budget beside it had a second trap. A wall-clock budget asserted against the real clock
is a test of the machine: it passes or fails on how fast this computer evaluates a design,
and it cannot say *where* the search stopped. `run_search` takes its `clock` as a parameter
for that reason, and the tests drive a counter that advances a fixed step per reading, so
the stopping point is exact and the same on every machine. The flag is read once more
between the search and the neighborhood check, which is what makes it mean "the budget
ended the *search*" -- the check is not budgeted, because a best design nobody checked
would be reported *not locally confirmed*, a claim about the design rather than the clock.

## A skip the code under test can switch on

Forty-five tests skip on every local run, and reading them grouped was worth the one run it
cost. The whole decomposition, which took two attempts to get right:

| Skips | Decided by | Covered where |
| --- | --- | --- |
| 11 | a dependency absent here | CI installs `lxml` and `xmlschema` by name; `pyNastran` has its own job because it pins NumPy below 2; so do `sectionproperties` and `pycufsm` |
| 16 | an environment variable | a schema directory (CycloneDX, ReqIF, QIF), `ANVILATE_ALLOW_NETWORK=1`, the consented AISC workbook, the scheduled STEP referee's file |
| 14 | **the code under test** | nothing -- the subject of this note |
| 4 | a deliberate structure | two gap registries that are empty on purpose, and `anvilate.mcp`'s nested-JSON-Schema exemption |

The first writing of this section said "thirty-one are environment-gated" and stopped there.
That is wrong twice: the environment accounts for 27, and the remaining 4 went unmentioned
because the figure came from adding up a truncated view of the output instead of summing the
output. Finding out why 31 was wrong is what turned up the last row, so the error paid for
itself -- but a census that cannot survive being re-added is not a census.

The four are sound, each for a reason written where it is decided. `cli._UNBUILT` and
`cli._NEEDS_GEOMETRY` are `{}` and say so at the definition: "empty now that every command
has a backed path; kept as the declaration the CLI/MCP parity gate reads." Their two tests
parametrize over them, so pytest reports an empty parameter set -- a dormant gate that will
run the moment either registry gains an entry, and `EXIT_UNBUILT` itself is exercised by
five other tests. `anvilate.mcp.ToolDefinition` is exempted from the frozen-container census
because its fields hold arbitrarily nested JSON Schema documents, where freezing the top
level would read as a guarantee it does not make; that module holds them with a fresh
catalog per call and a deep copy on the way out.

The other fourteen are a different kind. `declares no closed form`, eight in the plate
formulas and six in the beam deflections, and nothing about the environment decides them:
the **code under test** does, by returning `None` for a formula. A skip keyed that way lets
the code switch off its own gate.

The plate suite had already thought about it halfway:

    if symbolic is None:
        assert result.underived is not None, "a case with no formula must say why"
        pytest.skip("declares no closed form")

So a formula that vanishes with nothing said about it fails. The beam suite had no such
line, and now does. What neither had is the **population**: the completeness censuses above
them hold that every load case is in the table, not that it still ships a formula. A case
that traded its closed form for an `Underived` -- the honest-looking change -- would leave
the per-case test skipping by design, which is precisely what the fourteen existing skips
do, and no number anybody reads would move.

Both populations are now pinned by name, with the kind of absence as well as the count, so a
fifth plate case or a seventh beam case fails, and so does one that stops declaring a
formula for some other reason.

Two things the measurement corrected. The eight plate skips are not the tabulated-coefficient
cases they look like from outside: they are `NUMERIC_RESULT` -- the annular plates scan for
their peak, and the Navier and centred-patch solutions are converged double sine series over
the odd harmonics, which is not an expression to evaluate. And a first attempt to prove the
new gate earns its place removed a formula crudely, without supplying the `Underived`; three
existing tests caught that, because it trips the honesty guard. The gap is narrower than the
first mutation suggested, and naming it narrowly is the point.

## The same pair, one module over, disagreeing both ways

The fix below has a shape worth reusing: a cheap predicate beside an authoritative call,
where the authoritative one refuses for a reason the cheap one never reads. Looking for
other instances found `AssemblyOrder`, and it was wrong in both directions.

`feasible` read `order`, `cycles` and `interferences`. `entry()` -- the same question, as a
scorecard check -- reads `undirected` first of all, because a part that declares no insertion
direction is one "nothing can be said about". And the solver puts such a part **into the
order anyway**, by declaration sequence, since no constraint mentions it:

    assembly_order((Part(name="housing", insertion=PLUS_Z), Part(name="shim")))
    order      ('housing', 'shim')          <- shim is in it
    feasible   True
    entry()    not_evaluated -- "shim declares no insertion direction, and a part is
               never treated as insertable from anywhere"

So an assembly came back feasible holding an order nothing can carry out. Two undirected
parts out of two did the same. Nothing in the package reads `feasible`, so only a caller
ever saw it -- and `feasible` was the one property in that class with no docstring, which is
roughly how it drifted.

In the other direction, an assembly of **no parts** reported `entry()` PASS: "a valid order
exists" over nothing at all. That is the rule `Scorecard.status` keeps for a card with no
entries, and `DraftSpec.release` keeps for an empty draft, and this surface did not keep it.

Three of five shapes disagreed. Both halves are fixed -- `feasible` reads the same four
conditions in the same order, and `entry()` answers `not_evaluated` for an empty assembly --
and the test holds the agreement, so a sixth condition added to either alone fails it.

Worth noting what the measurement corrected: the guess going in was that an assembly of
entirely undirected parts would produce an empty order and so read `feasible=False` by
accident. It produces a full order. A constraint solver with no constraints to apply does
not decline, it just emits the input order.

The new branch then failed two gates nobody had mentioned, and both were right to fail.
`tests/test_needs.py` sweeps the AST for **every** NOT_EVALUATED scorecard entry in the
library and requires each to carry `needs=` -- the declaration path a caller must fill, what
it takes, and where the value may come from -- or be excused by name. A not-evaluated entry
without one tells a reader that something is missing and not what to supply, which is half
an answer. So the empty assembly now names `assembly.parts`. The second gate is the count
on `docs/declaration-needs.md`, which is prose and carries the sweep's own totals, so adding
one entry moved 139/102 to 140/103.

Adding a NOT_EVALUATED entry therefore costs three things, not one: the entry, a `Need`
beside the module's others, and the page's counts.

## The cheap answer and the real one disagreed

`DraftSpec.summary()` is one line a reader gets for free; `DraftSpec.release()` is the call
that actually hands values to a pipeline. `release` refuses for four reasons, and `summary`
counted three of them -- unconfirmed values, a field with disagreeing values, a field with
two bounds. Its own comments say why it bothers: a summary printing "releasable" over a
draft `release` refuses is worse than either on its own, "because the reader believes the
cheap one".

The fourth reason has no count. `release` ends with

    released = {v.field: v.quantity for v in self.confirmed()}
    if not released:
        raise ...  # "That is not a clean sheet, it is an empty one"

An empty draft -- a document of prose where nothing was labelled, or every value rejected,
or every one informational -- clears all three counted gates, because zero unconfirmed, zero
conflicting and zero split is what "clean" looks like from the outside. So:

| | before | after |
| --- | --- | --- |
| `summary()` | `0 values ... 0 confirmed ... releasable` | `... blocked: nothing confirmed to release` |
| `release()` | refuses | refuses |

The fix is the fourth gate, placed after the other three so the summary names the same
reason `release` would raise first.

What is worth more than the fix is the gate shape. A test for the empty draft would hold
one case; the test written instead holds **the agreement**, across seven drafts that between
them trip every gate -- nothing extracted, one unconfirmed, one confirmed, every value
rejected, a field with two values, a field with two bounds, an unconfirmed environment --
and asserts `"releasable" in summary()` exactly when `release()` succeeds. A fifth gate
added to `release` without a matching word in `summary` fails it.

Its premise assertion was wrong on the first writing: it claimed two of the seven release
cleanly, and one does. The shape meant to trip the split gate had been written with two
different field names (`load_min`, `load_max`), which is two ordinary fields and no split at
all; a field carries two bounds only when the constraint is on the value side (`Load: 50 kN
maximum`). The count is now the list, so the next person to add a shape has to say which
answer it reaches.

## How far a gate reaches, measured rather than assumed

`to_html` escapes user text at about twenty places and gets every one right: a report whose
title, project, preparer, revision, standards, assumptions, view notes, check name, check
reference, repair provenance and input legend are all `<script>alert(1)</script>&"q"` comes
out with nothing raw and the text and PDF surfaces still holding it verbatim, which is
correct -- printing `&lt;` to somebody reading a submittal would be the opposite bug.

The gate for that was `test_html_is_self_contained_and_escapes_user_text`, and it builds its
report with `sections=()`. It holds the title. Removing `escape()` from the check name left
all 413 tests in the ten files that render a report green; what caught it was a CLI test
about escaping a spec name -- a different subject, in a different file, that someone could
reasonably rewrite without ever opening the report code.

So the new test fills every field at once, including a check section and its input legend.
What matters more than the test is the method, because the first version of it was wrong
twice:

- It asserted that `onerror=` never appears. But `&lt;img src=x onerror=y&gt;` is correctly
  escaped and still contains the characters `onerror=`, which carry nothing to escape. An
  assertion that cannot distinguish escaped from unescaped is not a gate. `<`, `>`, `&` and
  `"` are the whole question.
- Its docstring claimed to cover "every user-supplied field". Then each escape call was
  removed in turn to see what the test actually caught, and it caught four of them. The
  claim became a measured list plus the reasons for the rest: the not-run paths want a check
  that did not run, the typeset legend wants a section carrying a derivation, and
  `fallback_label` is the library's own label with no user text reaching it.

A gate's reach is a claim like any other. Removing the code it defends, one call at a time,
is the only way to know it -- and writing the docstring first is how you end up asserting
something you have not checked.

The STEP writer, swept the same way, needed nothing. `geometry._step_string` doubles the
apostrophe and the backslash and writes anything outside 0x20-0x7E as the standard's
`\X2\hhhh\X0\`, or `\X4\` beyond the BMP; its docstring records the bug that taught it
(a name `C:\X\E9` read back as `C:é`). Breaking the astral branch fails
`test_a_part_name_survives_the_step_file_exactly[emoji]`, a case written on purpose.

That is worth recording next to the ToUnicode gap above: of the three surfaces that carry a
user's text out of this library, STEP and the JSON wire both gate a character above U+FFFF
by name, and only the PDF text layer did not. The gap was an oversight in one place, not a
house style -- which is the sort of thing only a sweep across all three tells you.

## A correct function with nothing defending it

The two fixes above came from asking where a character class stands in for identity. The
same sweep reached the PDF writer, and there the code was **already right** -- which is
worth saying, because the interesting part is what was missing anyway.

`calculation-reports.md` promises that no character is lost: one this package has never
written draws as an empty box and still reads back as itself through a ToUnicode map. That
is what makes a part named in another script identifiable in a report at all -- the page is
boxes, and the text layer is the only place the name survives. Measured, the promise holds:
Japanese, Cyrillic, a character above U+FFFF, a combining pair, and 300 distinct CJK
characters spanning two 256-glyph Type 3 fonts all read back verbatim through pdfminer.

Then the gate was attacked rather than trusted. `_utf16be` is

    cleaned.encode("utf-16-be").hex().upper()

and the spelling most people would write instead is `f"{ord(char):04X}"` -- shorter, looks
right, and wrong above U+FFFF, where a CMap counts in pairs and U+1F600 is `D83D DE00` and
not `1F600`. **That substitution passed every other test in the PDF file.** The repo already
gates surrogate pairs on the JSON wire and gates the lone-surrogate half of this very
function's docstring; the astral half had nothing.

Two tests, no production change: one pins the pair for `U+1F600` and `U+20000` at both the
function and the text layer, one pins the readback for a name in another script and for 300
distinct characters, which also holds the font paging. The paging mutation
(`extras[:256]`) was caught before and now fails two tests instead of one.

The lesson is the ordering. "Is the code right?" and "would I find out if it stopped being
right?" are different questions, and a clean answer to the first is the easiest way to
forget to ask the second.

## The same erasure, one module over

`safe_stem` was not the only place a character class stood in for identity.
`ingest._normalize` turns a requirement sheet's label into a field name, and it replaced
every character outside `[0-9a-z]`. For a label written in another script that erases the
thing the label is named for and keeps whatever Latin qualifier sat beside it.

A sheet stating a maximum pressure on one line and a maximum temperature on the next, each
labelled in Japanese with `max` beside it, gave **both** the field name `max`. `conflicts()`
groups by `(field, bound)`, found two values under one field, could not convert a
temperature into bar — and the code is right that "the conversion failure IS the
disagreement" — so it reported one field contradicting itself.

That one fails closed: no value is lost and neither silently wins. It is a sheet that cannot
be read rather than a wrong answer, and the difference matters when deciding how alarmed to
be. It is still a defect: the person is told their pressure disagrees with their temperature.

The fix is the character class, and the whole of it is that `[\W_]+` means "not a letter or
a digit **in any script**". On an ASCII label that is exactly what `[^0-9a-z]+` was, down to
collapsing a run, so `a__b` is still `a_b` — which is the premise the second gate asserts
separately, over `Design Load (max)`, `MAX-PRESSURE (bar)`, `a__b`, `  spaced  ` and
`x1_y2`. A label with no letter or digit at all, `***: 50 kN`, still normalizes to nothing
and is still recorded as an `UnparsedLine`.

Two notes on writing this up, both mistakes made twice:

- The examples went into the module docstring first, and the PDF-glyph and ASCII-spelling
  censuses failed again — a docstring is an `ast.Constant`, so the package then contains
  characters it must draw and spell. Examples belong in the test file.
- `\W` inside a docstring is an invalid escape sequence. The censuses `ast.parse` the
  module, so they caught that too, which is a second job they quietly do.

## A part named in another script wrote over its neighbour

Every file a tool writes is named from the part: `safe_stem(built.name)` gives the stem for
the render, the STEP, the study record, the review manifest and the part sheet, and
`write_output` replaces a file of the same name on purpose, so a rebuild updates its outputs
instead of accumulating them.

`safe_stem` substituted anything outside `[A-Za-z0-9._-]` and fell back to `part` when
nothing was left. For a name written in another script, nothing is ever left:

| name | stem, before | stem, now |
| --- | --- | --- |
| `基板ブラケット` | `part` | `part-b88eea50` |
| `歯車ケース` | `part` | `part-eedba215` |
| `Крепление` | `part` | `part-b6cbeb84` |
| `轴承座` | `part` | `part-f6e27ba4` |
| `Lamé` | `Lam` | `Lame` |
| `bracket` | `bracket` | `bracket` |

So two parts named in Japanese wrote `part.step`, `part-iso.png` and
`part.review.manifest.json` over each other, and the second build left no trace of the
first. Nothing refused and nothing warned: each call reported the path it wrote, and both
reported the same one. A name a user writes in their own script is not a mistake — this
suite screens a part called `基板ブラケット` on purpose, two sections up.

Two changes, each gated on its own:

- Where a name carries **a letter or a digit in any script** and nothing survives the
  substitution, the stem is `part-` and eight hex of the name's digest. Distinct per name,
  and identical on every rebuild of the same part, which is what "stable names replaced on
  rebuild" has to mean.
- The name is **NFKD-folded** first, so an accent is folded rather than dropped: `Lamé` is
  `Lame`, not `Lam`, which was also the stem a part actually called `Lam` would get. A
  full-width `Ａ` folds to `A`, and pure ASCII is unchanged.

A name with nothing to identify it — blank, whitespace, only dots or dashes — is still
`part`, because two of those are not two parts. `_` survives as itself: it is in the safe
set, `strip("-.")` does not take it, and that was its stem before this change too.

One consequence worth stating: an accented name's stem changes once, so the next build
writes `Lame.step` and leaves any old `Lam.step` behind. Nothing reads those files by name
except a person.

## Exit 5 is a promise about whose fault it is

`parse_yaml` wraps `RecursionError` and nothing else, so every other YAML error passes
straight through it. `yaml.ReaderError` descends from `YAMLError`, not from `ValueError`,
and two doors caught `ValueError` and let it escape.

`anvilate study` on a spec saved as UTF-16 printed this and exited **5**:

    anvilate study: internal error: ReaderError: unacceptable character #x0000

Exit 5 is the code for the library breaking. Seven sibling doors return 3, a bad request,
for the same file. The reader of these codes is an agent: 5 tells it to retry or file a bug,
3 tells it to fix its input, and only one of those ends with the file fixed.

`load_product` had the same hole with a different ending. Its docstring promises that "a
file that is missing or will not read is refused naming the path and the definition that
references it"; a referenced sub-product saved as UTF-16 came back as a bare
`yaml.reader.ReaderError`, carrying neither the path nor the definition, as a type no caller
of that function handles.

What made the hole hard to see is that half of it worked. `NestingError` is declared
`(ValueError, yaml.YAMLError)` on purpose, so a document nested too deep *is* caught by a
loose `except ValueError` — and a document with a NUL in it is not, through the very same
handler.

So the rule, which the sibling doors already followed:

> A handler that catches `UnicodeDecodeError` has admitted that the file comes from outside
> and may be malformed. It must also catch `yaml.YAMLError`.

Bad bytes and bad syntax are one event — a caller's file is not what it claims — and a
handler that answers one and not the other answers whichever arrives first.
`test_a_handler_that_admits_bad_bytes_also_admits_bad_yaml` walks the AST of every module
for that pair. Its population is four: `combine`, `study`, one export path, and
`load_product`. Two of the four were the defects above, and reverting either fix fails the
gate with the file, the line, and the exception list it settled for. The other `parse_yaml`
call sites parse text already in hand, where no `UnicodeDecodeError` can arise, which is why
that exception is the right key for "a door onto someone else's file".

## A refusal that named the wrong cause

Three doors read a CSV the caller wrote: the substance list in `compliance.py`, and
`read_interface_forces` and `read_region_peaks` in `cae.py`. All three decoded with
`utf-8-sig` and refused a `UnicodeDecodeError` with "is not UTF-8 text".

That answers a file which will not decode. It does not answer the one that decodes into
nonsense. UTF-16 saved WITHOUT a byte-order mark is ASCII interleaved with NUL, which is
valid UTF-8, so nothing raised on the decode and `csv.DictReader` got this header:

    ['c\x00a\x00s\x00', '\x00n\x00a\x00m\x00e\x00', ...]

The reader then refused the file for having no `cas` column. Its first column IS `cas`. A
refusal that misnames its cause sends the caller to edit a header that was already right,
which is worse than saying nothing.

With a mark it did refuse, but with no encoding named and no remedy -- while `cli.py`'s
`_not_utf8` has said both at the spec door all along, with the reason written down: the
commonest way to arrive at one is not a hostile file, it is a document saved as "Unicode"
from Notepad. `_claims_a_spec` beside it searches raw UTF-16 bytes for the same reason.

So `csv_encoding_fault` sits beside `csv_row_fault` in `_models.py`, returning the sentence
and leaving each caller to raise in its own type, as that one does. Measured across seven
files at the substance-list door:

| file | before | now |
| --- | --- | --- |
| UTF-8 | loads | loads |
| UTF-8 with a mark | loads | loads |
| UTF-16 with a mark | "is not UTF-8 text" | names UTF-16 (little-endian), says re-save as UTF-8 |
| UTF-16 without one | "has no cas column" | names the NUL byte and the likely encoding |
| UTF-32 either way | as UTF-16 above | names UTF-32 |
| Latin-1 | "is not UTF-8 text" | unchanged, which is right |

Two details worth keeping. `codecs.BOM_UTF32_LE` begins with the whole of
`codecs.BOM_UTF16_LE`, so a check testing the shorter mark first calls every UTF-32 file
UTF-16 -- telling the caller the wrong thing about their own file, which is the failure the
change exists to stop. And `codecs.BOM_UTF8` is deliberately absent from the table, because
`utf-8-sig` takes that mark on purpose; a mutation adding it fails the two tests that say a
UTF-8 file with a mark must still load.

All three doors are gated, not one. `tests/test_csv_row_shape.py` exists because the row-shape
check lived in one of four readers and not the others, and this is the same shape of omission.

## What a character becomes on a stream that cannot carry it

The CLI installs a codec error handler, so a terminal that can encode only ASCII still gets
readable output instead of an exception: `§J8` becomes `Sec.J8`, an em dash becomes `--`. The
table's own comment states the standard it is held to -- "Spellings a reader understands, not
`?`" -- and it had drifted from what the package prints.

Four failures under `LANG=C`, all from the library's own rendered output:

| printed | was | now |
| --- | --- | --- |
| `MPa⁰⋅⁵` (a unit) | `MPa??5` | `MPa^0.5` |
| `0.85·f′c` (ACI) | `0.85*f?c` | `0.85*f'c` |
| `χ_LT` (EN 1993) | `?_LT` | `chi_LT` |
| `drop the Ø` (a GD&T refusal) | `drop the ?` | `drop the dia` |

The last one is the reason this is worth fixing rather than noting: a refusal that cannot name
the character it is asking the caller to remove has stopped being a refusal.

The gaps were family-shaped rather than random. `²` and `³` were spelled and `⁴` was not,
which is a moment of inertia. Subscripts were absent entirely. Of the Greek alphabet only `π`
and `Δ` were there. `·` was spelled and `⋅` was not.

**Getting the population right took three tries, and the repo already had the answer.**
Scanning the source for non-ASCII found 133 unmapped characters and was useless: nearly all
of them are in comments, which nothing prints. Reading the committed renderings under
`docs/api` -- the library's own output -- found 26, of which 14 were unmapped, and that is
what produced the table above. But `tests/test_report_pdf.py` already defines the right
population, in `_package_characters()`: string constants plus shipped data, which is what the
package can actually emit. Its gate,
`test_every_character_the_package_writes_has_a_real_glyph`, requires every one of them to draw
as a real glyph in the PDF rather than as the visible box.

That gate is what failed on the first draft of this change, and it was right to. The draft
listed two dozen Greek capitals that this library never prints; a table entry is a string
constant, so each one entered the census and demanded a PDF glyph. `⇒` and `∕` were caught the
same way -- both live only in comments, and tabling them claimed the package prints them. So
Greek is now a rule over `unicodedata` names rather than a table, which spells the whole
alphabet while adding no character to the package, and combining marks are a rule too.

`test_every_character_the_package_writes_has_an_ascii_spelling` is the twin of the glyph gate,
over the same population: 168 characters, every one spelled. The rendered-output gate stays
beside it, because the package's own constants are not the whole surface -- `µ` arrives from
pint and `θ` from a screen's card, and neither is a constant in this package.

Three things the implementation forced:

* **A run is one exponent.** The handler is given the whole unencodable run, so `MPa⁰⋅⁵`
  spells as `MPa^0.5`. Per character it would be `MPa^0*5`, a product where there is an
  exponent, and a misleading rendering is worse than a missing one.
* **The dot operator is ambiguous**, a decimal point inside an exponent and a product in
  `a⋅b`, so a run counts as an exponent only when it holds a character that can be nothing
  else. A first version required a digit instead, which spelled `Iₓₓ` as `I_x_x`.
* **Two characters that look identical.** `∆` U+2206 INCREMENT is not `Δ` U+0394 GREEK
  CAPITAL LETTER DELTA, and the package writes both. The same trap as the two micro signs,
  which the table had always handled, and the two dot operators, which it had not.

Two of my own errors are worth recording. A docstring claimed `σ₀₂` spelled as `sigma_02`
while the code produced `sigma_0_2`; the code was fixed, since grouping was the better
behaviour, but the docstring had asserted it first. And the Greek rule silently swallowed
`μ`: U+03BC was in the table as `u` because `μm` is micrometres, and a rule that spells every
Greek letter by name turned it into `mum`. An entry removed by a sweep is not the same as an
entry nothing needed.


### The text is the caller's, not ours

A part name, a material name and a note are free text in a Design Spec, so the stream this
library degrades carries words nobody here chose. Two properties hold over the whole Basic
Multilingual Plane and a few astral characters: a spelling is always pure ASCII, and it never
raises. The second is the one worth stating, because this code runs while the CLI is printing
a verdict, and an exception there loses a run that had already finished.

A spec named `基板ブラケット — Lamé` on an ASCII stream reports
`??????? -- Lame: PASS` and exits 0. The Japanese has no ASCII spelling and is not supposed
to; `?` is the documented last resort, reached by returning rather than by throwing. The em
dash and the accented letter still come through. A part name outside Latin-1 is a Tuesday,
not an attack.

Three mutations: the last resort raising instead of returning, the fallback leaking the
character it cannot encode, and `_degrade_gracefully` not reaching the real streams. The last
is what proves the end-to-end case tests the wiring and not just the handler.


### The JSON path does not degrade, and two things see to that

The asymmetry is the point: a person reading text is better served by `Sec.J8` than by an
exception, while an agent parsing JSON needs the characters back. The same spec that prints
`??????? -- Lame` as text returns `基板ブラケット — Lamé` exactly under `--format json`, with
pure ASCII on the wire.

Two independent mechanisms hold that, and which one does the work was worth measuring rather
than assuming:

* `json.dumps` defaults `ensure_ascii` to true, so the document is all `\u` escapes before any
  stream handler sees it. Instrumenting `json.dumps` showed one call on this path, at
  `cli.py`'s `payload` dump, taking the default.
* `anvilate-json` would escape a document that arrived unescaped.

Breaking the first alone leaves the test passing; the gate fails only when the handler is taken
off the stream too. So the end-to-end test is on the outcome, and the handler is pinned
separately -- necessarily, because with `ensure_ascii` in place nothing in production reaches
it. `_surrogates` had no test at all, and an astral character is the half worth having one:
JSON has no single `\u` for U+1F600, so it goes out as the surrogate pair a parser reassembles.

Three attempts at the "both guards broken" experiment were invalid before one was not, and the
reason outlives the result: the first regex matched `json.dumps(document, ...)` while this path
calls `json.dumps(payload, ...)`, and the text anchor for that line matches nine places in this
file. **A mutation that did not apply reports as a passing test, which reads exactly like a
property that holds.** Instrument the call to find the site, then patch the line by number.

## The package root imports nothing, and that is worth a gate

Measured on this machine, three numbers:

| invocation | cost |
| --- | --- |
| `python -c pass` | 14 ms |
| `import anvilate` | 14 ms |
| `import anvilate.cli` | 471 ms |

`src/anvilate/__init__.py` is 220 lines of module map, `from __future__ import annotations`,
and `__version__`. It imports nothing, so the package root is free, and a caller that only
wants the version never pays for the model graph. `anvilate.cli` is where the cost lives:
`-X importtime` puts it at `cli` -> `_cli_output` -> `attestation` -> `evidence` -> `spec.ir`,
which pulls `anvilate.units` (114 ms, pint 51 ms of it) and the analysis package.

That 471 ms was examined for a lazy-import fix and left alone. The one suspicious edge --
`spec/ir.py` importing `analysis.duty_cycle` -- is load-bearing: `DutyEvent` and
`BasquinCurve` are pydantic field annotations, which pydantic resolves when the class is
built, and `MeanStressCorrection.NONE` is a field default. Deferring them means
`model_rebuild()` and a fragile two-phase model graph. The cost is the price of defining the
models, not a defect, and anything else is an owner's architectural call.

What did come out of the measurement is that the free root is an unguarded property.
`test_importing_the_package_root_pulls_in_nothing` holds it, by asserting which modules land
in `sys.modules` rather than by timing anything -- a duration assertion measures the machine
it runs on. It needs a subprocess, because by the time the suite reaches that file nearly
everything is already imported.

Adding one line to `__init__.py`, the kind that reads as a courtesy:

    from .spec import DesignSpec

pulls in **295 submodules** -- nearly every `anvilate.analysis.*` module, through `spec.ir` --
and takes `import anvilate` from 14 ms to 291 ms. Every consumer pays it, including one that
imports the package only to read `__version__`, and pint and pydantic land in their process
whether they touch a quantity or not. The failure names eight of the 295 and counts the rest,
because a traceback carrying all of them buries the fact the reader needs.

## A parametrized gate with no cases

`tests/conftest.py` already says the principle, and enforces half of it: "A gate that skips
is a gate that did not run." In CI it fails the run when a test skipped because a package the
dev extra promises was missing — the quietest silent green there is.

A census of the suite's 45 skips, by reason, turned up two it could not see:

    SKIPPED [1] tests/test_cli.py:359: got empty parameter set for (command)
    SKIPPED [1] tests/test_cli.py:524: got empty parameter set for (artifact)

An empty `parametrize` list is the purest case of that principle — pytest collects the test,
reports it skipped, and nothing it asserts runs — and it is not a missing optional package,
so the import rule is blind to it.

These two are honest. Both sweep a list of operations the library had not built yet
(`_UNBUILT`, `_UNBUILT_ARTIFACTS`), and both lists are empty because everything on them was
built; the emptiness is itself held, by
`test_the_unbuilt_list_is_the_specs_own_minimum_minus_what_is_backed`, so if either list grows
an entry the parametrized gates start running again. What was missing is any way to tell those
two apart from a gate nobody populated. In a report of 45 skips they read identically.

So `_EMPTY_PARAMETER_SETS_ALLOWED` excuses exactly those two, by test function name, and any
other empty parameter set fails the session wherever it runs — not only in CI, because an
empty list is not a package that may legitimately be absent from a developer's machine. The
rule is positive evidence, so a `-k` run that collects neither site is not a failure.

An allow-list keyed on a name rots when the name changes, which is what
`test_every_allowed_empty_parameter_set_names_a_test_that_exists` is for: rename either test
and the entry would silently excuse nothing, leaving the next empty parameter set at that name
unreported.

Three mutations, each caught: a new empty `parametrize` in a scratch test file (exit 1, the
site named); an entry dropped from the allow-list (the real site reported); and an excused
name misspelled (the existence gate fails).

One method note. The first attempt to confirm the exit code read `$?` after a pipeline, which
is `tail`'s status and not pytest's — the same mistake as reading `check | head` as a verdict.
Run the command without a pipe when its exit code is the thing being measured.

## Three surfaces were reproducible across processes, and the files were not

The library pins every clock it writes, so that identical content is identical bytes: STEP's
`FILE_NAME` header and `export/ifc.py`'s `_TIMESTAMP` both name the fixed instant
`2000-01-01T00:00:00`, and every 3MF zip entry carries the ZIP epoch (`export/threemf.py`,
`_EPOCH`). That is deliberate, and the reason byte reproducibility is answerable here at all.

It was also almost entirely ungated. What held it before:

- the attestation digest, a bundle digest and a report, each re-derived in a separate
  interpreter under three hash seeds;
- `test_the_same_tolerances_give_the_same_bytes`, which writes a STEP twice and compares the
  bytes — in **one** process.

The attestation suite says itself why the second is weak: "Comparing two digests inside one
process is nearly a tautology: it shares the module state, the dict insertion orders, and one
PYTHONHASHSEED." Nothing held the pins, and nothing held the other six published formats,
whose digests are recorded in manifests and bundles — so the provenance depended on a property
no test asserted.

`test_every_published_artifact_reproduces_across_hash_seeds` exports all seven formats in two
interpreters under different hash seeds and compares the bytes. It is keyed on the CLI's own
`_ARTIFACTS`, so a format added there joins the sweep instead of being quietly left out, and
it asserts that separately from the agreement — a sweep that exported nothing would otherwise
pass by agreeing on nothing. Cost: 5.2 s, two subprocesses rather than fourteen, because
interpreter startup is most of an export.

**The pins need their own test, and this is the interesting part.** A byte comparison cannot
be trusted to catch a writer that switched to the wall clock: two exports seconds apart can
land in the same second and agree by luck, which is a race and not a gate.
`test_the_writers_that_embed_a_time_pin_it` therefore looks for the sentinels themselves — the
fixed instant in the STEP and IFC headers, and `(1980, 1, 1, 0, 0, 0)` on every 3MF zip entry.
Switching either writer to `datetime.now()` fails it on the first run, whatever the clock said.

Four mutations, each caught: the IFC timestamp made live; the 3MF entries given
`time.localtime()`; the sweep's population narrowed to one format; and a per-process `hash()`
value spliced into the STEP header, which is the dependence the whole thing exists to find.

## Every test file passes alone

The suite has only ever run in one order. `pytest-randomly` is not a dependency of this
project, in CI or in the dev extra, and CI runs a plain `pytest -q` — so nothing has ever
shuffled the order, and `-p no:randomly`, which this page used to pass in the mutation recipe
above, disables a plugin that is not installed. pytest accepts it silently. It has been
removed from the recipe, because a reader copying it learns a flag that does nothing here.

That matters more than it sounds, because the library keeps a lot of process-global state to
be fast: 42 `lru_cache`d callables, 24 of them bundled standards tables holding their rows in
mutable dicts. That is the substrate order-dependence grows in, and a fixed order would hide
it.

So it was measured directly, which is stronger than shuffling: **all 241 test files pass
alone**, each in its own process. A file that passed in the full run and failed by itself
would be a file that needs something an earlier file left behind; there are none.

That leaves which test runs first *inside* a file, and the whole suite reversed answers both
at once: `tools/reverse_order.py` is a pytest plugin that reverses the collected order, opted
into with `-p reverse_order` and needing nothing installed.

    PYTHONPATH=$PWD/src:$PWD/tools .venv/bin/python -m pytest -q -p reverse_order

Every item reversed, the suite passes with the same counts as the forward run. It prints how
many items it reversed, so a run that silently collected nothing cannot be read as a pass —
the failure mode that made the first version of the cached-table sweep above useless.

What is still not covered: an arbitrary shuffle, as opposed to the one reversed order, and a
reordering CI job. At roughly a quarter of an hour for the 236 single-file processes, whether
that belongs in CI is the owner's call, not a thing to add quietly.

The count is held by `test_every_test_file_is_counted_where_the_page_claims_it`, because a
number in prose has no gate.

## A cached table is one object, so what it hands out is shared

`default_pipe_schedule_table()` is wrapped in `lru_cache`, holds its 108 ASME B36.10M rows in
a plain mutable dict, and hands the same table to every caller for the life of the process.
Twenty-four of the bundled tables are like this. If one of their accessors returned that dict
— or a derived list it kept — then one caller's `.append(...)` would be the starting state of
every screening that followed, a corrupted standards table with nothing to say where the
extra row came from.

None of them does. All twenty-four build a fresh container per call, usually because the
accessor is a `sorted(...)` over the dict. `test_no_cached_table_hands_out_the_container_it_keeps`
is what keeps it that way, and it checks the two different ways the property can break:

- the accessor returns the container the table keeps, caught by identity against everything
  in the table's `__dict__`;
- the accessor returns something else whose mutation survives into the next call, caught by
  editing what it handed back and asking the loader again.

The second is the one worth having. The plausible regression here is not someone returning
`self._pipes`; it is someone noticing that `designations()` sorts 108 keys on every call and
"fixing" it by caching the sorted list on the instance. That is not the internal dict by
identity, and only the second check sees it.

Two details the gate needs that are easy to miss. It clears every loader's cache in a
`finally`, because the probe mutates what it is handed: a gate that found a leak and left it
there would hand the poisoned table to every test that ran after it. And it skips the methods
pydantic's `BaseModel` contributes — `.dict()`, `.schema()`, `.copy()` — which are deprecated,
raise warnings, and are not this library's accessors anyway.

**The first draft of the sweep found nothing, and was wrong rather than reassuring.** It
looked for mutable values among a table's pydantic `model_fields`, and `PipeScheduleTable` is
not a pydantic model at all — it is a plain class with a `_pipes` attribute. Every one of the
twenty-four tables came back clean because none of them was ever looked at. The floor in
`test_the_shared_table_sweep_reaches_the_tables_it_claims_to` is a separate test for exactly
that: 24 accessors over 20 tables, 20 of them holding a mutable container internally. Narrowing
the sweep back to pydantic models fails it.

## A shared guard names one caller's parameter

`subject=` is how a refusal tells an agent which input to correct, so a subject that names
something the caller cannot pass is a repair nobody can apply. Across 3,000-odd literal
subjects the library gets this right everywhere it is written beside the parameter it names.
It went wrong in the one place the name is written *away* from the signature: a private
guard shared by two front doors that spell the same quantity differently.

The ASME UG-32 head form is one function serving an ellipsoidal head, which takes a
`diameter`, and a torispherical one, which takes a `crown_radius`. Its positivity refusal
said `"pressure, diameter, crown_radius, and allowable_stress"` — so whichever head you
called, the repair named a parameter you could not pass. The form already threaded the
caller's own name through for its dimension check (`length_name`), which is what makes the
defect legible: the name was available and the subject did not use it. The same shape sat in
`rc_beam_nominal_moment`, whose steel is `steel_area` while the two sections that share its
stress-block guard take `tension_steel_area`.

The sweep that finds this reads two ways, and only the second found anything:

- a function's own literal subject against its own parameters — clean everywhere, so it
  lands as a ratchet at zero;
- **a private helper's literal subject against every same-module caller's parameters**,
  which is where a name can be wrong for one caller and right for another.

Pointing the same sweep at the helpers it had skipped found four more, in two further
shapes. A guard shared by a function that is **given** a quantity and one that **computes**
it named the computed one for both: the nucleate-boiling pair drive Rohsenow from opposite
ends, and two wall sizers told the caller to correct the `wall_thickness` they had just
returned. There the subject is not a near miss but the wrong lever — `t = SF·p·r/S` makes
`r/t = S/(SF·p)`, and `t = p·D/(2·(S·E + p·Y))` makes `t/D = p/(2·(S·E + p·Y))`, so the
dimension cancels out of the ratio and cannot move it at all. And a guard shared by a
function taking a scalar and one taking a **collection** of them named the scalar:
`open_section_torsion_constant` takes `rectangles`, `composite_curved_beam_stress` takes
`strips`, `render_plate_3mf` takes `objects`. A fifth, in the leaf-spring geometry, was a
prose paraphrase — "width and thickness" for `leaf_width` and `leaf_thickness`.

One trap comes with the fix. Threading the name down replaces a literal with
`subject=subject`, which no AST sweep can read: the gate goes blind to the defect the
moment it is repaired, and a caller that silently fell back would pass. So the sweep also
reads a `subject` parameter's **default** and holds it against exactly those callers that
pass none, and a runtime test pins the actual message of every front door. Mutating the
call sites back proves both halves still have teeth.

Two things the detector has to get right, and both took a draft. A subject often names a
*relation* — `"pressure, diameter, and allowable_stress must be positive"` — so it is split
into names rather than matched whole, and the Oxford comma leaves `"and allowable_stress"`,
which is the same name with a word in front. And it is scoped to functions whose arguments
are all keyword-only, this library's analysis front door: a document reader that takes one
mapping may legitimately name a key of that mapping, and a dotted subject such as
`element_params.profile` names a path in the Design Spec rather than an argument at all.
The helper itself may be positional — only its callers are held to the front-door shape,
since scoping the whole sweep to keyword-only functions skipped 495 pairs and four of the
defects. And a parameter the call site fills with a **literal** is excused: `lead_angle`
calls the shared screw geometry as `_geometry(mean_diameter, lead, 0.0)`, so its friction
refusals cannot fire from there and name nothing the caller could correct. That rule is
what keeps the gate free of an allowlist.

## A pointer in prose that goes nowhere

A refusal that says "Use `thick_wall_cylinder`, which takes the same arguments" and a
docstring that says ":func:`nds_adjusted_design_value`" are both pointers, and one that does
not resolve is a repair nobody can apply — the same defect as a path named in prose that is
not on disk, one level in. There are 1,649 of them across the package, and until this sweep
nothing checked any.

It found one: a margin docstring in the timber module sent the reader to
`nds_adjusted_value`, where the function is `nds_adjusted_design_value`.

One finding in sixteen hundred is worth saying plainly, because the interesting part is the
resolver, which took four passes and whose every intermediate failure was its own rather
than the library's. Resolving only module attributes called 69 method references dead.
Adding class attributes left six pydantic **fields** dead, because a declared field is not
an attribute of the class object. What it accepts now is a name that is a module, a module
attribute, an attribute of any class in the package, or a declared field of any model in
it — which is everything a reader of this library could actually follow. Two names resolve
as something else entirely and are listed as such: `build_part` and `run_validation` are
MCP tools, and the catalog is their gate.

The sweep has two halves, and they need separate floors. The Sphinx roles alone clear 1,400,
so a single count over both says nothing about whether the refusals are still being read —
and the remedy half, which is the one that earns the gate, matches only fourteen names.
Killing the imperative pattern left the joint floor standing, and only a floor of its own
caught it.

## A classification doing more jobs than it has names

`docs/api/underived-checks.txt` says why the `lookup` kind of an `Underived` is enforced
mechanically and `numeric_result` cannot be: a safety factor can itself be a solved
quantity, so no property of the data judges it, and the kind "rests on its stated reason,
and the reason has to say what was solved".

That last clause was true of fourteen of the library's thirty declarations and of none of
the other sixteen — and not because any of them was evasive. Reading all thirty, four other
honest answers get a reader to the same place: a number **measured** off the built geometry
by an exact B-Rep operation, a **sum or root-sum-square over a list of arbitrary length**
that the result itemizes term by term instead, the arithmetic **delegated** to a named
document, and the **greater of two evaluated branches** where which one governs depends on
the geometry. Thirteen, seven, one and one of them.

So the rule is the five, the registry says so, and a test holds every declaration to one of
them — which is what refuses the reason that file warns about, a bare "no formula here" on
a check that owes one. Two things the detector needed. A floor per class, because the five
populations are very unequal and a single total lets a small one die unnoticed: killing the
`delegated` pattern leaves 29 declarations still classified. And `root` matched only where
it is the root *of* something, because the bare word is in "root-sum-square" and called
three aggregations a solve.
