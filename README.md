# Anvilate

<!-- mcp-name: io.github.clay-good/anvilate -->

*anvil + validate* — describe a mechanical part, get back a physics-validated pass/fail where **every check cites the code it came from**.

Anvilate runs the engineering checks you'd otherwise do by hand in a spreadsheet — bending, deflection, buckling, resonance, bolted and welded connections, pressure, tolerance stack-ups — and rolls them into one scorecard that **won't hand you a silent green**. A check it could not run says so; it never counts as a pass. Local-first and open source: no cloud, no LLM, no account.

> **Status: pre-alpha (v0.0.1).** The analytical screening core, the command line, the MCP server, and a [catalog of drawable parts](docs/parts-catalog.md) with [combinations](docs/combinations.md) of them (STEP, DXF, 3MF) work today. Plain-English requests work through your own MCP agent, which writes the spec. The wider geometry catalog, FEA, and semantic PMI described under [Where this is going](#where-this-is-going) are still being built.

## How to use it

Three steps. You talk to your own AI agent; the agent calls Anvilate.

**1. Install** (Python 3.11+)

```bash
git clone https://github.com/clay-good/anvilate.git
cd anvilate
python -m venv .venv && source .venv/bin/activate
pip install -e ".[geometry,export,pdf]"  # geometry adds B-Rep/STEP; export adds DXF; pdf reads requirement sheets
```

**2. Connect your agent** (one line, no account, no API key)

```bash
claude mcp add anvilate -- "$(which anvilate-mcp)"   # Claude Code
```

```bash
codex mcp add anvilate -- "$(which anvilate-mcp)"    # OpenAI Codex
```

**3. Ask in plain English**

> *Check an ASTM A36 lifting lug, 80 mm wide, 12 mm thick with a 25 mm pin hole, for a 50 kN load and a safety factor of 2.*

> *Design a 300 x 240 x 25 mm steel base plate for a 600 kN column load, check it, and write me the STEP file.*

> *Draw a 120 x 80 mm mounting plate, 6 mm thick, with four M6 clearance holes on a 100 x 60 mm pattern, and give me the STEP file.*

> *What parts can you draw?*

> *Bolt that bracket to the plate with two M6 screws, washers and nuts, and show me the assembly.*

> *Here is my gear reducer: two 18/36 stages, 1,500 rpm and 10 N·m going in. Build it, check the whole machine, and tell me what is still missing.*

**What you get back**

| You get | What it is |
| --- | --- |
| A verdict | Pass, fail or *not evaluated*, check by check, each with the formula and the code clause it came from. |
| A picture | The part drawn in four views from its built solid, so you can see what was made. |
| A STEP file | The solid, to open in the CAD you already use: SolidWorks, Fusion, Onshape, NX, CATIA, FreeCAD. Plates, flanges and lugs also export as a DXF cut profile, and a sheet-metal bracket as its flat blank with the bend lines marked. |
| A one-page sheet | `anvilate view part.yaml` writes the drawings and every check into one HTML file you can print or send. |
| The next step | For a whole machine: how far the design has come, and the one thing to do about it, read off the checks rather than chosen. The reducer above comes back with every whole-machine check passing and still not screened, because seven of its items are placeholders — and it says so. |

Your agent writes a short spec from what you asked, and Anvilate does the rest on your
machine. The files land in `./anvilate-out` (or the folder you name with
`anvilate-mcp --out DIR`): the picture the agent looked at, the STEP file, the sheet.
Parts go together too: [combinations](docs/combinations.md) places them by the holes and
faces they share, checks that the holes line up and the bolts are long enough, and writes
a STEP assembly. [Parts you can ask for](docs/parts-catalog.md) shows every part it draws, with a picture of
each: plates, brackets, flanges, spacers, shafts, keys, pulleys, gear pairs, bearings,
springs, tubes, rolled beams and columns, lifting lugs, gusset and shear plates, tension members, pipe runs, sheet-metal brackets,
enclosures and their lids.

**Already have drawings?** Point the server at the folder when you connect it, and ask
your agent to start from what is there:

```bash
claude mcp add anvilate -- "$(which anvilate-mcp)" --context ~/projects/gearbox
```

> *Look at the drawings in the context folder and make me a mounting plate that matches plate.dxf.*

Your agent reads the pictures, PDFs and notes itself. Anvilate measures the STEP, DXF, STL
and 3MF files for it, exactly, in millimetres, and says which unit each file was written
in. It only reads inside that folder, and it never changes a file there. DWG, IGES and
native CAD files are not read: export STEP or DXF from your CAD first.

**What it is not.** Anvilate is not a CAD system and not a certification. It gives you a
fast, cited first check and a clean file to carry into your own tools. A check it could not
run says *not evaluated* and never counts as a pass.

You can also use it with no agent at all: write the spec yourself and run the commands
below. Anvilate has no language model of its own, calls none, and sends nothing off your
machine. Other clients and the full loop are in [agent integration](docs/agent-mcp-integration.md).

## Try it

Run any of the worked examples. Each is self-contained, needs no network, and prints its result: a scorecard for the screening examples, the computed values for the analysis ones.

```bash
python examples/cantilever_bracket_check.py
```

```text
[PASS] bending yield: safety factor 1.84 vs required minimum 1.50
[FAIL] tip deflection: deflection 36.284 mm vs limit 15.000 mm
scorecard FAIL (2 checks); governing: tip deflection
```

The aluminum bracket is strong enough but too bendy — the deflection check catches what a yield-only hand check would wave through.

## Screen a part from a document

Describe the part in YAML. The required safety factor is read from
`constraints.min_safety_factor`, never invented.

```yaml
name: padeye
description: A lifting padeye on a skid frame.
units: {value: SI, origin: user_stated}
material: {ref: ASTM-A36}
manufacturing: {process: sheet_metal}
element_type: lifting_lug
element_params:
  name: padeye
  material: ASTM-A36
  width: {magnitude: 120.0, unit: mm}
  hole_diameter: {magnitude: 40.0, unit: mm}
  thickness: {magnitude: 20.0, unit: mm}
  load: {magnitude: 60.0, unit: kN}
constraints: {min_safety_factor: {value: 2.0, origin: user_stated}}
acceptance: {tiers: [T1_analytical]}
```

It ships as [`examples/padeye.spec.yaml`](examples/padeye.spec.yaml):

```bash
anvilate check examples/padeye.spec.yaml
```

```text
padeye: PASS
  pass           padeye net tension
                 safety factor 6.67 vs required minimum 2.00
                 [ASME BTH-1 §3-3]
  pass           padeye pin bearing
                 safety factor 3.33 vs required minimum 2.00
                 [ASME BTH-1 §3-3]
  pass           material resolution
                 ASTM-A36 resolves in the bundled materials database
  governing:     padeye pin bearing (pass)
  not evaluated: 0
  out of depth:  0
```

To see a part beside its checks, `anvilate view examples/base_plate.spec.yaml` writes a
one-page HTML part sheet and opens it in your browser: the part drawn in four views with
its as-built dimensions, the verdict, and every check with its clause. It is one file
with no server behind it.

See [screening a document](docs/spec-screening.md).

## Or from Python

```python
from anvilate.analysis import (
    cantilever_end_load, rectangular_second_moment,
    strength_scorecard, deflection_scorecard,
)
from anvilate.scorecard import Scorecard
from anvilate.standards import default_materials_db
from anvilate.units import Quantity

al = default_materials_db().get("AA-6061-T6")
I = rectangular_second_moment(Quantity.parse("20 mm"), Quantity.parse("10 mm"))

beam = cantilever_end_load(
    force=Quantity.parse("100 N"),
    length=Quantity.parse("500 mm"),
    second_moment=I,
    extreme_fibre=Quantity.parse("5 mm"),
    elastic_modulus=al.elastic_modulus.quantity,
)

card = Scorecard(entries=(
    strength_scorecard("bending yield", stress=beam.max_bending_stress,
                       allowable=al.yield_strength.quantity, required=1.5),
    deflection_scorecard("tip deflection", deflection=beam.max_deflection,
                         limit=Quantity.parse("15 mm")),
))
print(card)   # scorecard FAIL (2 checks); governing: tip deflection
```

Units are first-class — mix `kip`, `ksi`, `in`, `mm` and `MPa` freely.

## What's inside

- **Screening packs** for structural steel, Eurocode 3 rolled beams, cold-formed steel, aluminum, concrete, masonry, timber, geotechnical, hydraulics, pressure vessels, process piping, lifting devices, machinery, and building services — each check naming the clause it came from.
- **An analytical library** (260 closed-form modules and 2,103 public symbols, each dimension-checked and tested; 12,053 tests), with machine-readable repairs now spanning units, tolerances, manufacturing quality, geometry, casting, casting gating, centrifugal casting, injection molding, composite laminates (classical lamination theory and first-ply failure), random vibration from a declared spectrum (Miles response and 3σ loads), thin-cylinder buckling with the NASA SP-8007 knockdown, preloaded joints and fastener groups to NASA-STD-5020B, crippling of thin-walled sections (Gerard), plasticity-corrected column and plate buckling, sandwich-panel local modes, modal separation and drop screening, rainflow cycle counting and duty-cycle fatigue by event, O-ring seals across temperature, plastic retention after creep, sheet-metal bending and drawing, wire drawing, shear spinning, thermoforming, extrusion, forging, rolling, conventional machining, broaching, drilling, grinding, EDM, electrochemical machining, laser cutting, weld design, arc-welding heat input, resistance welding, electroplating, shot peening, wear, corrosion and asset integrity, Hall–Petch strengthening, creep and rupture life, elastic constants, axial response, stress combination and concentration, reinforced- and prestressed-concrete response, masonry allowable-stress design, timber member, record, stability, and dowel-type connection design (the yield limit equations), aluminum member and weld-affected design, cold-formed-steel effective-width and Direct Strength Method checks, structural load combinations, the seismic design force on a piece of equipment by the edition that governs it (ASCE/SEI 7-16 and 7-22 side by side, every tabulated coefficient declared with the table it was read from), steel compactness, elastic foundations, riveted joints, O-ring glands, lifting mechanics, work-energy, impact and friction mechanics, power transmission, living hinges, ball screws, centrifugal governors, mechanism kinematics, fundamental motion, gravitation, radioactivity, and radiation shielding, electromechanical sensors, surface engineering, fluid storage, HVAC duct and fan sizing, compressible flow, gas compression, combustion, chemical equilibria, geometric, wave, and instrument optics, quantum photonics, shaft torsion, springs, and shared branch-selector inputs; every analysis module now raises its refusals with a structured remedy naming the parameter to correct, and [a ledger](docs/api/raised-refusals-without-remedies.txt) counts the core refusals still waiting for one.
- **Drawable parts and combinations:** plates, brackets, flanges, spacers, shafts, gear pairs, bearings, rolled members, lifting lugs, pipe runs, sheet-metal brackets, enclosures and their lids, each built from one shared feature library, and combinations that place them by the holes and faces they share. A part with no strength screen says so, and its files carry the unvalidated mark. See the [parts catalog](docs/parts-catalog.md) and [combinations](docs/combinations.md).
- **Reading your existing files:** STEP, DXF, STL and 3MF measured exactly, in millimetres, inside the folder you name; a value taken from a file cites it, and one an agent read off a picture stays a draft until you confirm it.
- **Margin-of-safety tables** the way aerospace reviews them: limit and ultimate loads kept apart, factor sets read from NASA-STD-5001B, GSFC-STD-7000B and 14 CFR Part 25 with their clauses, and one governing row per check over every load case, as CSV, XLSX or a report section. See [margins of safety](docs/margin-of-safety.md).
- **DFM rules on the built solid:** inside corners and hole depth for milling, bends and hole distances for sheet metal, draft for molding and overhang for printing, against a process profile whose defaults are labelled and which a shop overrides with its own figures. See [DFM rules](docs/dfm-rules.md).
- **Reports and exports:** calculation reports (text, HTML, PDF), DXF, STEP, 3MF, QIF, and IFC for structural parts (`anvilate export --artifact ifc`, with the optional `ifc` extra) — written only when the checks pass, or stamped `UNVALIDATED`, with machine-readable repairs when geometry cannot be released.
- **Industry profiles:** your industry's or company's screening rules declared once, each cited or labeled a practice default: checks required for a class of item reach the card even when nothing triggered them, a company layer's relaxed factors are named with both sources, and every card says a profile is not a certification; six profiles ship read from public documents, and `anvilate check --profile spaceflight --item-class "flight box"` applies one ([industry profiles](docs/industry-profiles.md)).
- **Drive trains:** a product declares the machine it is over its own items, and its flow is derived at parse, so a train nothing drives or whose centre distances do not close is refused before anything is built; one declared input, and every shaft's speed, torque and power derived through the meshes with cited efficiencies; each mesh's loads applied where its gear sits, and two-bearing statics for each shaft's reactions and bending moments, which the existing bearing, shaft and key screens then run on; a helical gear's thrust reacted by the one bearing the shaft declares as locating, together with the bending couple the thrust makes at the pitch radius, which steps the moment diagram at the station and shifts both reactions — the term a spur solver has none for, and the hand decides its direction, derived from the tooth trace rather than recalled — each bearing demand sourced to the derivation it came from, and the thrust bearing's equivalent load P = X·F_r + Y·F_a derived where its support declares its own load factors and the catalogue table they were read from, withheld where it does not because a rating life is cubic in the load; the elastic curve read at every bearing and gear, against the bending limit declared on each; every turning item's envelope of revolution gauged against what it must not touch, because a clearance that holds with the machine stopped can close the moment it runs; the [worked reducer](examples/products/gear_reducer.product.yaml) derives 375 rpm and 40 N·m at its output from 10 N·m at 1,500 rpm, and the output shaft's own spec is refused if it disagrees; the gear data block — teeth, module, pitch diameter, pressure angle, helix angle and hand, profile shift, basic rack, accuracy class and the dimension it is inspected over, beside the mesh it runs in — written as the release package's `gear-data.csv` and printed on the product's assembly sheet, because a view can dimension a gear's bore and nothing about its teeth, and a field nobody declared says so rather than being filled in; a gear on no shaft or in no mesh, a shaft two paths disagree on, an undriven shaft, a center distance that does not close, a mesh whose gears are cut to different modules, a gear two meshes give two pressure angles, a mesh whose gears disagree on helix angle or share a hand, a shaft carrying a thrust that names no locating bearing, half a declared pair of bearing load factors or a pair declared on a floating bearing, a typed torque, bending moment or pinion torque the flow or the statics contradicts, and a shaft on three bearings solved by a guessed split are refused; held to Shigley's power-transmission case study end to end — the countershaft laid out from the chapter's own figure, and flow, mesh split, statics and bearing demand together landing on the 375 and 1,918 lbf reactions and the 2.8e8-revolution design life it prints ([drive trains](docs/drive-trains.md)).
- **Design search:** a seeded search -- or, for a small box, an exhaustive sweep of the grid the study declares -- over continuous, integer and sourced-choice variables for the best design found under a stated budget, feasibility decided by the scorecard, the same points on one worker or four, and every neighbor of the result evaluated before it is called locally confirmed; held within 0.05% of the published Golinski speed-reducer best, and run against a spec from the shell with `anvilate study` ([design-space exploration](docs/design-space-exploration.md#search-the-best-design-found-under-a-budget)).
- **Design FMEA:** one row per failure mode the catalogue applies, its prevention checks and detection tests linked, occurrence and detection rated on Anvilate's published evidence bands or your own tables, severity and action priority left to you and your loaded matrix, as CSV or XLSX ([quality artifacts](docs/quality-artifacts.md#design-fmea)).
- **Characteristic accountability:** every dimension, frame and note numbered, numbers kept across revisions and retired ones never reused, critical and significant marks with your customer's symbol, a first-article table and a control-plan seed with the plant's columns left empty, CSV or XLSX ([quality artifacts](docs/quality-artifacts.md#characteristic-accountability)).
- **Risk records:** the hazard chain ISO 14971 and ISO 12100 share, each control that is a check verified by its verdict and a failing one named not verified, as CSV ([quality artifacts](docs/quality-artifacts.md#risk-records)).
- **Requirement trace:** each requirement to the checks, tests and recorded evidence that address it, with uncovered requirements and untraced checks named, as CSV or ReqIF 1.2 validated against OMG's schema ([quality artifacts](docs/quality-artifacts.md)).
- **Verification plan as a DVP&R:** one row per test item, its requirement, procedure and acceptance criterion from the checks, sample size, timing and owner left blank until you declare them, CSV or XLSX ([verification planning](docs/verification-planning.md)).
- **Handoff to your own solver:** a declared frame written as a keyword (`.inp`) or bulk-data (`.bdf`) input deck, one load case per step or subcase, in stated N-mm-s-t-MPa units, marked unsolved input, and its interface loads read back with the file's hash and each case's equilibrium residual, then screened on a fastener pattern, a weld group, a lifting lug or a rolling bearing case by case, and solver peak values set beside the hand estimate with any disagreement named ([CAE handoff](docs/cae-handoff.md)). A built solid meshes into ten-node tetrahedra with Netgen (the `mesh` extra) and is written the same two ways, loaded on its tagged faces; with CalculiX 2.24 installed, the deck runs capped in its own process group and its displacements, stresses and support reactions are read back, along with natural frequencies, steady temperature fields and the stress a temperature field causes ([solving with CalculiX](docs/cae-handoff.md#solving-a-meshed-solid-with-calculix)). A spec that names its `supports` and each load's `direction` runs the T3 tier from the `run_fea_validation` task: three meshes, and each peak judged against the spec only where it converged ([the T3 tier](docs/cae-handoff.md#from-a-spec-the-t3-tier); install and assumptions in [the FEA tier](docs/fea.md)).
- **A command line** — `anvilate check`, `view`, `build`, `combine`, `parts`, `read`, `export`, `verify`, `interfaces`, `diff`, `doctor`, `fetch`, `study`, with field-specific repairs for invalid specs. See [the CLI guide](docs/headless-cli.md).
- **Third-party discipline modules** — enabled only by path (`--module`), run confined in a separate process, and marked unverified-origin on every result, so they never pass for a check Anvilate ships. See [discipline modules](docs/discipline-modules.md#third-party-modules).
- **An MCP server** exposing the pipeline's eight operations to an agent over stdio, and five beside them (describe a part, build a combination, list a folder, measure a CAD file, search a screened spec), with durable task results, worker-failure reporting, and abandoned-task recovery. Every result names its next steps -- a validation, a built part (whose geometry is not a verdict), the FEA run, a combination, a product, a draft review package, and a refusal -- (the repair the inverse solved, the tier still to run, the declaration a check is waiting on, or the review package that is the finish line: bundle, dossier and manifest for one content digest, a draft marked as one in every file, and never a recorded review) so an agent is never left without one. Malformed requests receive protocol errors without stopping the stream. Each release publishes its pinned `uvx` install command to the official registry. See [agent integration](docs/agent-mcp-integration.md) and the [release procedure](docs/mcp-registry-release.md).
- **556 runnable examples**, each executed in CI. Start with the [highlights](docs/example-highlights.md) or browse the [full gallery](examples/README.md).

## Learn more

- [Quickstart](docs/quickstart.md) — install, screen a lifting lug, and read a cited verdict in under ten minutes.
- [Documentation index](docs/README.md) — every guide, arranged by task.
- [Design decisions](docs/design-decisions.md) — why Anvilate is fully local and MCP-only, with no model of its own, and where manufacturability checks live.
- [Adding a check](docs/contributing-analysis.md) and [CONTRIBUTING.md](CONTRIBUTING.md) — for contributors.

## Where this is going

The goal is a plain-English request that compiles into the same validated scorecard *and* a parametric solid you can open in CATIA, SolidWorks, or NX. Your own agent writes the spec and proposes edits over MCP; the geometry and validation stay deterministic, run locally, and run identically without any AI. Nothing unvalidated leaves the tool. The design reference is [`openspec/specs/`](openspec/specs/).

## Security

Anvilate reads documents from other people and is built for it: safe YAML loading, no `eval`/`exec`/`pickle`, and no network access without stated consent. See [SECURITY.md](SECURITY.md) for each property, the test that holds it, and how to report a vulnerability.

## License

MIT — see [LICENSE](LICENSE).
