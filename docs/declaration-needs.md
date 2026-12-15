# What the build needs next

Every refusal in this library is right on its own. A screen that invents a value it was not
given is the silent green the whole tool exists to prevent. The cumulative effect, on a
first run, is a card of "not evaluated" entries and no obvious next move — the same friction
from the other side. Rigor nobody can drive is not rigor.

So a check that could not run states what it needed, and the needs report collects those
statements into one list.

## What you get

```python
from anvilate.needs import needs_report
from anvilate.screening import screen_spec

report = needs_report(screen_spec(spec))
len(report)                       # how many declarations the build is waiting on
report.items[0].need.declaration  # "element_type" — the field a document would state
report.items[0].leverage          # how many screens supplying it would unblock
report.items[0].unblocks          # the checks it would resolve, named
report.tied()                     # items grouped by leverage; a group of two or more is a tie
print(report)                     # the list, with the leverage caveat printed above it
```

A `Need` names the declaration the way a document writes it (`constraints.min_safety_factor`),
what the value is in one phrase, its dimension and the units it accepts when it is a
quantity, and where an acceptable value may come from: a standard, a bundled database
record, a measurement, or the user's own statement.

## The rules

| Rule | What it means |
| --- | --- |
| The screen states its own gap | A need is carried on the not-evaluated entry that wanted it, so the report is built from what a check declared and never from a parse of its detail line. |
| A check that ran has no needs | Naming a need on a passing, failing or over-margin entry is refused at construction: it would send a reader to supply a value that changed nothing. |
| One declaration, one item | Two checks waiting on the same declaration merge into one item naming both, because the engineer's next action is one edit. |
| The count is shown beside the order | Items are ordered by how many screens they unblock and print that number, so the ordering is checkable rather than asserted. |
| Ties are ties | Items unblocking equally many screens are reported as tied, in the order the screens ran. |
| Leverage is not importance | Every rendering says so. A declaration unblocking one safety-governing check can matter more than one unblocking six secondary screens, and nothing here can tell which is which. |
| A passing card still reports its gaps | A pass computed over a subset of the checks is not a complete answer. |
| Nothing is inferred | The report never supplies a value, weakens a refusal, or changes a verdict. |

## On the command line

`anvilate check` prints the unevaluated count under the card — zero included, so a complete
card says so positively — and the report indented below it when anything is missing. `--format json`
carries the same thing per spec under `needs`, present with an empty `items` list when
nothing is missing. Neither changes the verdict or the exit code.

## What applies to this document

`what_applies(card)` answers the question before the needs report does: every screen the
document reaches, and for each whether it runs now, is deferred by the declared screening
depth, or needs something, with the declarations it needs:

```python
from anvilate.needs import what_applies

print(what_applies(screen_spec(spec)))
# 2 screens apply (1 runs now, 1 needs, 0 deferred)
#   T1 analytical: needs element_type, element_params
#   material resolution: runs now
```

A screen that could not run and names no typed need shows the reason its own check gives.

## Profiles: many declarations in one action

Answering the report one value at a time is the other half of the friction. A `Profile` is a
cited, versioned set of declarations — an environment, a shop practice, a handling case —
bound in a single action:

```python
from anvilate.profile import Applicability, Profile, SuppliedValue
from anvilate.units import Quantity

coastal = Profile(
    id="ENV-COASTAL", version="v2.1",
    citation="ISO 12944-2 C5-M, company practice EP-3",
    applicability=(Applicability(context="ambient temperature",
                                 minimum=Quantity(magnitude=253.15, unit="K"),
                                 maximum=Quantity(magnitude=323.15, unit="K")),),
    supplies=(SuppliedValue(declaration="environment.corrosivity", value="C5-M"),
              SuppliedValue(declaration="manufacturing.min_wall",
                            value=Quantity(magnitude=6.0, unit="mm"))),
)

binding = coastal.bind({"ambient temperature": Quantity(magnitude=300.0, unit="K")})
binding.declarations()   # every value the profile supplies, in one mapping
binding.attribution()    # per declaration: "profile ENV-COASTAL v2.1 (ISO 12944-2 …)"
tightened = binding.override("manufacturing.min_wall", Quantity(magnitude=8.0, unit="mm"))
tightened.attribution()["manufacturing.min_wall"]  # "user override of profile ENV-COASTAL v2.1"
```

| Rule | What it means |
| --- | --- |
| Applicability is checked, not documented | Binding outside the profile's own stated range is refused naming the value and the bound. A bound the context does not state is refused too: an applicability nobody checked is an applicability nobody has. The raised refusal's structured remedy names the profile and contexts and points to a cited profile that covers them. |
| Every value is attributed | A profile-supplied value carries the profile's id, version and citation wherever it appears, so a number that governs a verdict never reads as one the engineer stated. |
| An override is the user's, and keeps what the profile said | The profile's value stays beside the override, so a reader can see what changed and from what. Overriding a declaration the profile never supplied is refused. |
| A profile supplies declarations only | It does not screen, weaken a refusal, or change a verdict. |

### Applying a profile to a document

`binding.apply(spec)` returns the document with every value the profile supplies filled in:

```python
shop = Profile(
    id="SHOP-STRUCT", version="1.0.0", citation="the shop's structural practice, rev C",
    applicability=(Applicability(context="plate thickness",
                                 minimum=Quantity(magnitude=3.0, unit="mm"),
                                 maximum=Quantity(magnitude=25.0, unit="mm")),),
    supplies=(SuppliedValue(declaration="constraints.min_safety_factor", value=2.0),),
)
applied = shop.bind({"plate thickness": Quantity(magnitude=10.0, unit="mm")}).apply(spec)
applied.constraints.min_safety_factor.origin     # Origin.PROFILE_SUPPLIED
applied.constraints.min_safety_factor.rationale  # "profile SHOP-STRUCT 1.0.0 (the shop's …)"
```

The value lands with the origin `profile_supplied` and the profile named in its rationale;
an override lands as the engineer's own (`user_stated`), naming the profile value it replaced.
Every check judged against a profile-supplied required minimum or upper band says so in its
own line — `… vs required minimum 2.00 — the required minimum was supplied by profile
SHOP-STRUCT 1.0.0 (…)` — which is the sentence the terminal, the calculation report and the
evidence bundle all print. The bundle also carries the document itself, origin included.

Three things are refused, each naming the declaration:

| Refused | Why |
| --- | --- |
| A field that cannot record an origin | Only a provenanced field (`units`, and `constraints`' `max_mass`, `min_safety_factor`, `max_safety_factor`, `max_cost`) has somewhere to say where its value came from. Anywhere else the value would read as one the engineer stated. |
| A value the document already states | A profile fills what is missing. Replacing what the engineer wrote would make their number read as the profile's; override the binding instead. |
| A path the document does not have | A value put nowhere is a value silently dropped. |

## Declared screening depth

A document can say how deep it wants to be screened, so an early-concept run is a short
honest card rather than a long red one:

```yaml
acceptance: {tiers: [T1_analytical, T2_dfm], depth: concept}
```

`concept` screens the part and what it is made of — the element's pack checks, the
references they resolve, the loads and their combination, the bounds the document states.
`detailed`, the default, adds the work that only makes sense once the drawing exists: the
toleranced dimensions against the process floor, the stack-up chains, the geometric
tolerances, and the interfaces this part publishes.

| Rule | What it means |
| --- | --- |
| A deferral is its own status | `out_of_depth` is neither a pass nor `not_evaluated`: "I chose not to screen that yet" and "I could not screen that" are different facts, and no surface renders them alike. |
| Both counts, always | The card, `anvilate check` and the calculation report state the unevaluated count and the out-of-depth count separately, zeros included, so a complete card says so positively. |
| A deferral blocks nothing | The exit code is unchanged and the verdict is not a failure — but a card whose only blemish is a deferral rolls up as `out_of_depth`, never as `pass`. |
| Deferring is never an improvement | `anvilate diff` treats a check that stops running as a regression, whether it became `not_evaluated` or was deferred: declaring a depth must not be a way to silence a failing gate. Only `out_of_depth → pass` is an improvement. |
| The deferral says how to undo it | Each out-of-depth entry names the declaration that would have driven the check and the depth that would run it. |
| The default changes nothing | A document that declares no depth is screened exactly as before. |

### Going deeper names its price and its return

```python
from anvilate.needs import deepening
from anvilate.spec import ScreeningDepth

change = deepening(spec, ScreeningDepth.DETAILED)
change.newly_run        # the checks that now produce a verdict, named
change.newly_required   # the needs those checks add that the shallower screen never had
print(change)           # "concept -> detailed: runs 3 more check(s), needs 1 more declaration(s)"
```

Both halves, because a raise has a return and a price: reporting only the needs makes a
deeper screen read as a new wall, and reporting only the checks makes it read as free. A
raise to the depth already declared, or to a shallower one, is refused rather than reported
as a change of nothing.

## The refusals that state nothing

Thirteen of the screening module's thirty-six refusals state a need today. The rest are listed
in [`docs/api/refusals-without-needs.txt`](api/refusals-without-needs.txt) with a cause per
site, because not every refusal has a declaration behind it: some report a capability this
library has not built (T0 geometry, T3 FEA, a published contract that needs built geometry),
some answer a declaration that is present (every declared wall clears the minimum), and some
are corrections rather than gaps — the document said something and it did not resolve, which
a needs item would misdescribe as a value nobody supplied.

A gate in `tests/test_needs.py` reads the refusals off the module's syntax tree and fails a
NOT_EVALUATED entry that neither states a need nor appears in that file, refuses a line for a
site that no longer exists, and carries a population floor so a refactor cannot turn it green
by emptying it. A second assertion is a one-way ratchet on how many refusals state their
needs.

The same gate reads every other module that builds a refusal. Outside screening, the library
has 145 more, and 104 state a need today: every screen that stops for a value names it, with the
dimension and units to write it in where it is a quantity. The optomechanics screens name the
gap a shock is judged against or the pressure differentials a window sees (which an
environment profile's ambient pressure bounds). The timber screens name the adjusted NDS
design value, the B31.3 screen the Table A-1 allowable, and a structural pack screen the
material property its design allowable could not be read for. The screens that take a
computed accounting (a DSM strength, a UG-37 area balance, a FAD point) name the function
that makes it. The three assembly screens a document's `assembly` block reaches name the path
it writes: `assembly.parts[].insertion`, `assembly.adjustments[].access` and
`assembly.inspections[].access`. A check built from a safety factor that could not be
computed carries its caller's need too: every one of the library's calls that says why a factor
is missing (`from_safety_factor(unavailable=...)`) also says what to declare, and a test holds
the next one to it. A pack screen with no load names `element_params.load`; a strength screen
with no allowable names `allowable`.

The other 41 are excused by name in the same file, each with its cause. Most are not gaps: a
budget or a dependency chain waiting on a check whose own entry states the need, a correction
of a value the caller did supply, an answer (zero demand, a wall the allowances consume), or a
capability this library has not built. The backlog is empty, and a per-module ceiling in
`tests/test_needs.py` keeps it that way: a new refusal that states nothing, in any module,
fails the build until it states its need or is excused with a cause.
The sweep sees a refusal however it is spelled, whether as a status keyword,
a status chosen in a branch and held in a local, or an `update` dict on a copy. Every unit a
declared need offers is also parsed and checked against the dimension it states.

## Raised refusals

A `NOT_EVALUATED` result remains data on a scorecard. A raised refusal now has a parallel
structured contract in `anvilate.refusal`: each `Remedy` names the action, its concrete
subject, and the source or authority the caller should use. `RefusalError` refuses to exist
without at least one such record. Its message remains plain text for people and existing
callers; `remedies` lets a program present the next step without parsing that text.

The export gate, MCP argument handlers, dataset-fetch policy, intent compiler, Spec IR
version/reference front door, and cited-data validity gates are the migrated raised boundaries.
`ExportRefused.remedies` tells the caller to apply the explicit override to the export
blocked by the named checks, using the export policy and those checks. An MCP handler that
rejects an argument raises the same structured contract internally; the synchronous and task
transports render those records back to the established JSON-RPC remedy strings, so existing
clients do not see a wire-format change. `ConsentRequired` names the dataset download and the
person who must authorize it; `IntegrityError` names the cached or downloaded dataset and the
publisher recipe used to recover it. `CompilationCandidateError` names the malformed backend
response and schema; `CompilationFailure` names the backend/model candidate and its recorded
validation errors while retaining `ValueError` compatibility. `UnsupportedSchemaVersion`
points from the declared schema to a supporting release or reviewed current schema;
`UnknownReferenceError` points from the rejected identifier to the injected live registry and
its nearest entries. `SpecValidationError` turns every schema or YAML issue into a typed
remedy naming the exact field or parser position and the current Design Spec schema or YAML
syntax as its authority; CLI and MCP consumers retain their established repair strings.
Material-basis, profile-applicability, and ranged optical-property
refusals name the exact property or profile that cannot be used and the cited record, profile,
or catalogue range that can replace it. Tolerance-range refusals now cover the whole family:
ISO 2768 linear and angular lookups, ISO 286 grades and zones, fit-clearance bounds, and
process-capability lookups all identify the rejected input and the standard table, design
declaration, or process dataset that can repair it while retaining `ValueError` compatibility.
Unit refusals follow the same contract across quantity parsing, dimensional validators, and
Digital Calibration Certificate D-SI expressions: each identifies the rejected quantity,
unit, token, prefix, or exponent and points to the originating document, declared field
dimension, bundled unit registry, or PTB D-SI mapping that supplies the correction.
The complete geometry family follows the contract too. Optional-runtime and unsupported-
pattern errors, STEP/3MF exchange artifacts, measured-interface confirmation and checks,
audited-pattern construction, viewport arguments, geometry queries, and their CLI adapters
name the rejected artifact, declaration, candidate, or argument and the schema, source CAD
model, cited requirement, audited pattern, or supported grammar that can repair it.
The complete lifting-mechanics input family is structured as well: invalid sling angles,
leg and rope-part counts, sheave efficiency, lead-sheave count, winch drum geometry,
spooling counts, drive torque, rope properties, and sheave geometry identify the rejected
argument and point to the rigging plan, measured geometry, drum or reeving drawing,
manufacturer data, or cited load case that supplies its correction.
Every shared boolean branch selector across the analytical layer is structured too. The
25 call sites reject truthy strings and numeric stand-ins by naming the exact flag and the
engineering declaration that decides it: a boundary condition, load case, drawing, service
record, manufacturer configuration, or governing design basis.
The complete belt, roller-chain, worm-drive, and gear input families follow the same contract.
Their 135 refusal sites identify the rejected force, speed, geometry, tooth count, material
property, rating factor, train layout, or operating duty and point to the drive or gearset
drawing, manufacturer catalogue, material/traction data, rating basis, shaft-speed declaration,
operating load case, or governing drive equation that can replace it.
The complete compressible-flow input family is structured too. Its 27 refusal sites identify
the rejected flow state, gas property, nozzle geometry, discharge coefficient, or shock condition
and point to the operating case, cited thermodynamic data, nozzle drawing, or flow-test record
that can replace it.
The complete shaft-torsion input family follows the contract at all 42 refusal sites. Rejected
loads, speeds, section dimensions, material properties, fatigue factors, and design margins point
to the operating case, dynamometer record, shaft drawing, material certificate, or governing
fatigue calculation that supplies the correction.
The complete spring-analysis family is structured at all 39 refusal sites. Coil, leaf,
Belleville, and spiral-spring refusals identify the rejected load, travel, rate, geometry,
material property, or end condition and point to the operating case, spring drawing,
manufacturer catalogue, material record, or governing spring design basis.
The complete combustion-analysis family follows the contract at all 39 refusal sites. Fuel
composition, air and flue-gas conditions, heating values, thermochemical properties, and loss
assumptions point to the ultimate analysis, calibrated operating measurements, fuel certificate,
property record, or governing combustion model that supplies the correction.
The complete geometric-optics family follows the contract at all 36 refusal sites. Imaging
distances, apertures, wavelengths, refractive indices, dispersion data, and focus criteria point to
the optical drawing, calibrated setup, lens catalogue, glass or spectral record, or governing
optical design basis.
The complete universal-joint family follows the contract at all three refusal sites. Invalid shaft
misalignment angles point to the driveline drawing or measured operating geometry that supplies
the correction.
The complete acid-base and chemical-equilibrium families follow the contract at all 11 refusal
sites. Buffer concentrations, thermochemical properties, and absolute temperatures point to the
formulation, calibrated concentration record, cited property record, or reactor operating case.
The complete Geneva and Scotch-yoke families follow the contract at all 10 refusal sites. Station
counts, center distances, crank radii, and drive speeds point to mechanism drawings, indexing
requirements, selected crank geometry, operating cases, or calibrated speed measurements.
The complete piezoelectric and strain-gauge families follow the contract at all nine refusal sites.
Material coefficients, transducer geometry, measured loads, gauge factors, and bridge-arm choices
point to datasheets, certificates, drawings, calibrated records, or the bridge wiring configuration.
The complete photon, Compton-scattering, and atomic-spectra families follow the contract at all 21
refusal sites. Wavelengths, energies, optical power, scattering geometry, ion species, and quantum
levels point to spectral requirements, calibrated sources or setups, and transition definitions.
The complete polarization and Fresnel families follow the contract at all 16 refusal sites. Optical
intensities, refractive indices, incidence angles, and total-internal-reflection conditions point to
attenuation requirements, photometer records, glass certificates, layouts, or calibrated setups.
The complete adhesive-joint and coating families follow the contract at all 11 refusal sites. Joint
geometry, loads, bond strength, film thickness, and volume solids point to drawings, load cases,
product or qualification records, coating specifications, and calibrated film-gage records.
The complete process-capability and tolerance-stack families follow the contract at all nine refusal
sites. Specification limits, statistical spread, and dimension-chain contributors point to product
drawings, control plans, qualified capability studies, and approved tolerance worksheets.
The complete accumulator and tank-flow families follow the contract at all 15 refusal sites. Vessel
volume, pressures, duty models, tank geometry, liquid levels, and discharge coefficients point to
catalogues, operating cases, drawings, calibrated measurements, or orifice records.
The complete riveted-joint and O-ring families follow the contract at all 19 refusal sites. Joint
geometry, rivet counts, material allowables, seal sizes, and gland dimensions point to drawings,
material specifications, approved stress records, manufacturer catalogues, or gland-design tables.
The complete mass-energy, gravitation, and circular-motion families follow the contract at all 21
refusal sites. Masses, reaction energies, nuclide identity, body and curve geometry, speeds, traction,
and gravity point to inventories, calibrated records, physical models, drawings, or test data.
The complete work-energy, impact, and friction families follow the contract at all 20 refusal sites.
Mass properties, loads, motion, travel, gravity, drop cases, elastic response, interface properties,
and ramp geometry point to approved records, drawings, analyses, specifications, or calibrated tests.
The complete living-hinge, ball-screw, and governor families follow the contract at all 18 refusal
sites. Hinge geometry and material strain, screw load, lead and efficiency, governor speed, height,
and masses point to drawings, catalogues, requirements, datasheets, load cases, or calibrated records.
The complete ASCE load-combination, AISC compactness, and beam-foundation families follow the
contract at all 19 refusal sites. Load effects, steel properties and section limits, foundation
response, beam properties, and reactions point to models, records, specifications, tables, or reports.
The complete casting, shear-spinning, and thermoforming families follow the contract at all 24
refusal sites. Foundry geometry and trials, spinning stock and tooling, and formed-part areas,
sheet gauges, walls, and draw ratios point to drawings, CAD, process plans, or calibrated records.
The complete extrusion, forging, and rolling families follow the contract at all 32 refusal sites.
Billet and pass geometry, material flow properties, efficiencies, friction, press loads, and mill
speeds point to drawings, certified tests, qualified trials, process plans, or calibrated records.
The complete injection-molding, centrifugal-casting, and casting-gating families follow the contract
at all 31 refusal sites. Mold and gating geometry, machine setup, thermal and melt properties,
temperatures, spin speed, fill time, and discharge data point to drawings, plans, or calibrated trials.
The complete broaching, grinding, and EDM families follow the contract at all 29 refusal sites.
Tool and cut geometry, material allowables, removal rates, wheel and feed speeds, spindle power,
electrical settings, pulse timing, and erosion data point to drawings, schedules, or calibrated trials.
The complete drilling, electrochemical-machining, and laser-cutting families follow the contract at
all 40 refusal sites. Tool and kerf geometry, workpiece cutting and thermal properties, spindle
limits, electrical and electrolyte settings, feed schedules, and laser setup point to drawings,
material records, datasheets, qualified plans, or calibrated trials.
The complete conventional-machining family follows the contract at all 18 refusal sites. Part and
tool geometry, cutting parameters, finish requirements, workpiece cutting properties, spindle
settings, and Taylor tool-life data point to drawings, setup schedules, datasheets, or qualified
trials.
The complete weld-design, arc-welding heat-input, and resistance-welding families follow the
contract at all 40 refusal sites. Joint and nugget geometry, loads, electrode and base-metal
properties, code factors, electrical settings, heat input, chemical composition, and spot-weld
schedules point to drawings, governing analyses, certificates, qualified procedures, or calibrated
equipment records.
The complete sheet-metal and wire-drawing families follow the contract at all 39 refusal sites.
Flat-pattern, bend, blank, punch, die, and wire geometry; material formability and strength;
press, drawing, stripping, lubrication, and springback factors; and drawing stress point to part
drawings, certificates, qualified trials, bend tables, or approved process schedules.
The complete electroplating and shot-peening families follow the contract at all 24 refusal sites.
Coating thickness and plated area, bath chemistry and coating-metal properties, electrical cycles,
peening media and impact flow, exposure time, and target coverage point to coating specifications,
drawings, qualified process records, calibrated equipment, or verified coverage tests.
The complete wear and corrosion families follow the contract at all 34 refusal sites. Contact load,
sliding duty, wear allowances, tribology data, coupon exposures, electrochemical tests, material and
alloy properties, wall inspections and retirement limits, and cathodic-protection inputs point to
operating records, drawings, test reports, certificates, integrity assessments, or approved designs.
The complete Hall–Petch and creep families follow the contract at all 21 refusal sites. Grain size,
friction stress, strengthening coefficients, target yield, service temperature and duration,
Larson–Miller master-curve data, operating spectra, and rupture-life blocks point to metallography,
material certificates, creep tests, cited curves, approved service records, or integrity assessments.
The complete elastic-constant, axial-response, and stress-combination families follow the contract
at all 34 refusal sites. Elastic properties, section geometry, design factors, load-case stresses,
stress-concentration data, and allowable strengths point to material certificates, drawings,
verified load cases, or cited property and concentration references.
The complete reinforced-concrete family follows the contract at all 41 refusal sites. Concrete and
reinforcing properties, section geometry, bar layouts, factored actions, service-load crack-control
inputs, and ACI factors point to batch reports, certificates, structural drawings, reinforcement
schedules, verified load cases, or the governing ACI 318 criteria.
The complete cold-formed-steel family follows the contract at all 24 refusal sites. Plate geometry,
material properties, AISI coefficients, gross-section yield values, elastic buckling results, DSM
strength objects, and the prequalified geometry limits point to profile drawings, mill certificates,
the governing AISI S100 criteria, approved yield calculations, or cited finite-strip analyses.
The complete masonry and prestressed-concrete families follow the contract at all 22 refusal sites.
Masonry geometry, prism strength, reinforcement, applied and allowable stresses, prestressed-section
geometry, tendon force and profile, transfer or service actions, and rupture strength point to
structural drawings, test reports, reinforcement and stressing records, governing analyses, or the
cited TMS 402 criteria.
The complete aluminum family follows the contract at all 56 refusal sites. Section geometry, alloy
and temper properties, buckling constants, ADM factors, member demands, heat-affected properties,
and completed strength screens point to drawings, mill certificates, cited ADM tables, project and
welding specifications, load analyses, or the governing Aluminum Design Manual criteria.
The complete NDS timber-analysis family follows the contract at all 66 refusal sites. Member and
bearing geometry, reference and adjusted design values, factor selections, applied forces and
stresses, stability inputs, and completed interaction screens point to timber drawings, grade or
material records, cited NDS Supplement tables, verified load analyses, or the governing NDS criteria.
The timber reference-record and beam-pack layers follow it at all 19 refusal sites too. Provenance,
property values, adjustment-factor applicability, beam geometry and loading, record consistency,
creep and bearing declarations, and factor chains point to the same drawings, records, analyses,
and cited NDS criteria; a pack-level wrapper preserves a structured repair instead of flattening it.
This is progress toward the interaction-quality
requirement, not a claim that every Python `ValueError` has been migrated; ordinary validation
exceptions remain the open inventory.

## Status

This is the consolidated report and its CLI rendering
(`openspec/changes/add-declaration-completeness`, group 1),
with the thirteen screening refusals that state a need today, and the library's others counted
above. A profile's record, binding,
applicability check and overrides ship too (group 2), and so does applying a binding to a
document with every profile-sourced value marked through the spec, the card, the calculation
report and the bundle (2.3, 4.3). The declared screening depth and the depth-raise report
ship too (group 3).
