# Anvilate documentation

Eighty-eight pages, arranged by what you are trying to do. The [README](../README.md) is the
front door; this is the map.

## Start here

You have a part and you want a verdict.

| | |
| --- | --- |
| [Quickstart](quickstart.md) | Install, screen a lifting lug, read the verdict. Ten minutes, no network, no CAD. |
| [Products](products.md) | A product as a tree of definitions placed as instances: part numbers, provisional numbers, paths and a parts list. |
| [Changes](changes.md) | Two revisions of a product compared item by item: what changed, form, fit or function, where it is used, and the change record. |
| [Interfaces](interfaces.md) | What each item offers a product, typed: the vocabulary, which kinds meet, and how a connection is checked. |
| [Release package](release-package.md) | A product handed over: the release gate, the indented BOM, the buy list, part and assembly STEP, parameter tables, and the hashed manifest. |
| [Product screening](product-screening.md) | Checks only a whole product has: mass properties per node, growth by maturity, tip-over, clearance between items, and mobility. |
| [Material compliance](material-compliance.md) | What a product's materials are made of and withstand: composition by CAS number, recycled content by mass, each material need against a cited attribute, and compositions against the substance lists you hold. |
| [Purchased components](components.md) | A bought part as a record with sourced ratings, placed by its holes and checked against what the product asks of it. |
| [Combinations](combinations.md) | Several parts placed by the features they share: the four mates, what is checked where parts meet, and five worked examples with pictures. |
| [Parts you can ask for](parts-catalog.md) | Every part Anvilate draws, with a picture of each and the fields it takes. Generated from the pattern registry. |
| [Example highlights](example-highlights.md) | Worked examples where the governing check is not the obvious one, each with the figures it prints. |
| [`anvilate` on the command line](headless-cli.md) | Screen a spec, export its bundle, verify an attestation, diff two revisions. The exit codes are the interface, and **2 is not a pass**. |
| [Parts as code in CI](parts-as-code.md) | A finding on the line of the spec field that caused it: SARIF and JUnit for the dashboards, a committed baseline so "what changed" is a different question from "what fails", and the pre-commit hook. |
| [Screening a Design Spec](spec-screening.md) | What a spec document alone can be screened on, and the tier that has to name a gap rather than run. |
| [Calculation reports](calculation-reports.md) | The submittal a reviewer reads: formula, substitution, result, clause. |
| [Values and units](units-and-quantities.md) | What a `Quantity` is, and the arithmetic it refuses so a value is never computed in one unit and read in another. |
| [What a citation means](citations.md) | What a clause reference does and does not claim, and where every bundled number came from. |
| [Bundled datasets](datasets.md) | The open reference tables shipped in this repository: their header, versioning, use without Anvilate, and how to contribute. |
| [Audit of the agent surface](agent-surface-audit.md) | Every tool and command as an agent meets it, the limits the two target clients set, the journeys a user asks for, and what was found and fixed. |
| [Design decisions](design-decisions.md) | Why Anvilate is fully local and MCP-only: your agent is the model, nothing is hosted, no API keys. Where manufacturability checks live. |

## Screening by discipline

Each pack takes a declared element and returns a cited scorecard.

| | |
| --- | --- |
| [Hot-rolled steel](hot-rolled-steel.md) · [Cold-formed steel](cold-formed-steel.md) · [Aluminum](aluminum-screening.md) | AISC 360, AISI S100, ADM 2020. |
| [Reinforced concrete](reinforced-concrete.md) · [Masonry](masonry-screening.md) · [Timber](timber-screening.md) | ACI 318, TMS 402, NDS. |
| [Geotechnical](geotechnical-screening.md) · [Hydraulics](hydraulics-screening.md) | Foundations, walls, seepage; pipes, channels, pumps. |
| [Pressure equipment](pressure-equipment.md) · [Process piping](process-piping.md) | ASME VIII Div 1, ASME B31.3. |
| [Lifting devices](lifting-devices.md) · [Industrial covers](industrial-covers.md) | ASME BTH-1; flat covers and guard panels. |
| [Machinery](machinery-screening.md) | Drive trains: shafts, gear meshes, keys, bearings, springs. |
| [Building services](building-services-screening.md) | Noise dose, lighting, ventilation, feeders. |
| [Walking-working surfaces](walking-working-surfaces.md) | Guardrails to 29 CFR 1910 Subpart D, each number read off the regulation with its paragraph, and the regime declared rather than assumed. |
| [Opto-mechanics](optomechanics.md) | A lens kept in focus across temperature: depth of focus, the glass thermal constant, and the housing that decides it. |
| [Thermal](thermal-screening.md) · [Weld fatigue](weld-fatigue-screening.md) · [Fitness-for-service](fitness-for-service-screening.md) · [Embodied carbon](embodied-carbon-screening.md) | Resistance networks, EN 1993-1-9 detail categories, FAD assessment, EN 15978. |

## Deciding what the answer is worth

| | |
| --- | --- |
| [Uncertainty-aware margins](uncertainty-margins.md) | Input scatter to a shortfall probability, and what the number does not mean. |
| [Discipline modules](discipline-modules.md) | What each pack declares about itself, held against the pack it names. |
| [Voice](voice.md) | How the tool speaks: no congratulation, no jokes, no exclamations, no anthropomorphism, held by a gate over every user-facing string. |
| [Assembly order](assembly-order.md) | Whether the parts can go in, and in what order — or every part in a blocking cycle, named. |
| [Constraint topology](constraint-topology.md) | A mount's six freedoms counted against its declared constraints — free, exact or over-constrained — and why a stress on an over-constrained path is never rendered unqualified. |
| [Failure-mode coverage](failure-mode-coverage.md) | The ways a design fails that no check asked about, named beside their population. |
| [Check dependencies](check-dependencies.md) | What each check reads from which other check, ordered, with cycles refused whole. |
| [What the build needs next](declaration-needs.md) | Every missing declaration in one list, ordered by how many screens it unblocks. |
| [Performance budgets](performance-budgets.md) | An allocated limit, itemized contributors and a declared rule — a card of passing checks that still fails. |
| [Margin ledger](margin-ledger.md) | Every applied conservatism attributed and multiplied out, and the double counts named. |
| [Margins of safety](margin-of-safety.md) | The aerospace margin table: limit and ultimate kept apart, a cited factor set, the governing case of hundreds, as CSV, XLSX and a report section. |
| [Equipment anchorage](equipment-anchorage.md) | The seismic design force on a piece of equipment by the edition that governs it, ASCE/SEI 7-16 and 7-22 side by side, with every tabulated coefficient declared with the table it was read from and none bundled. |
| [Eurocode 3 steel](eurocode-steel.md) | EN 1993-1-1 from a cross-section to a member (classification, §6.2 resistance, §6.3 buckling and interaction), and EN 1993-1-8's bolts by category and fillet welds by declared method, with every partial factor and every buckling curve the engineer's and none of the standard's tables bundled. |
| [Structural hand methods](structural-hand-methods.md) | Laminates, random vibration, preloaded joints, fastener groups, sandwich panels, crippling, plasticity and thin-cylinder buckling, each read from a public-domain NASA document and pinned to it. |
| [Drive trains](drive-trains.md) | One declared input, and every shaft's speed, torque and power derived through the meshes, with the graph held consistent and a typed torque that contradicts it refused. |
| [Frame analysis](frame-analysis.md) | The member forces a frame carries, solved in the core: five closed forms and an independent solver that agrees, a mechanism named rather than solved around, and what the external doorway is still for. |
| [The FEA tier](fea.md) | T3 on your machine: install the mesher and CalculiX, what the model assumes, and why a peak is reported only once three meshes agree. |
| [CAE handoff](cae-handoff.md) | A frame written as an input deck for your own solver, keyword or bulk data, in stated units, one load case per step, marked unsolved input; and the solver's interface loads read back, hashed, with each case's free body held to balance. |
| [Durability screening](durability-screening.md) | Rainflow cycles from a load history, modes held clear of excitation, and what a drop does to what is inside. |
| [DFM rules](dfm-rules.md) | The built solid read the way a shop quoting it would: inside corners, hole depth, bends, draft and overhang, against a profile you can load. |
| [Load combinations](load-combinations.md) | The governing combination named, including the uplift case a gravity-only check misses. |
| [Design-space exploration](design-space-exploration.md) | An exact Pareto front, because every check is closed-form. |
| [Typed repair feedback](repair-feedback.md) | The parameter and the value that fixes a failing check. |
| [Industry profiles](industry-profiles.md) | How your industry screens, declared once: cited factors, checks required for a class of item that reach the card even untriggered, a company layer whose relaxations are named, and never a compliance claim. |
| [Quality artifacts](quality-artifacts.md) | The records a part is judged on, from its own evidence: the DVP&R, the design FMEA on published rating scales, characteristics numbered across revisions with their special marks and a control-plan seed, risk records whose controls take their checks' verdicts, and each requirement traced to its checks, tests and evidence, with the uncovered and the untraced named. |
| [Verification planning](verification-planning.md) | The physical test each check implies — and why a plan is never evidence; exported as a DVP&R, CSV or XLSX. |
| [Model credibility](model-credibility.md) | The recorded test read back against the prediction, the escaped-defect candidate an unconservative one files, and the eight NASA-STD-7009A factors scored only from evidence held. |
| [Service-life planning](service-life-planning.md) | The inspection or replacement each life-limited check implies, from a declared rule and never a default; the spares it needs, and the items nothing gave a life. |
| [Responsible-charge review](responsible-charge-review.md) | What a licensed engineer needs before sealing. |

## Declaring the part

| | |
| --- | --- |
| [Requirements ingestion](requirements-ingestion.md) | An RFQ sheet to a *draft* spec, with a confirmation checklist. |
| [Semantic GD&T](semantic-gdt.md) · [Typed MBD callouts](typed-callouts.md) | Feature control frames and finish/plating/heat-treat as check inputs. |
| [Analysis interop](analysis-interop.md) | Externally computed forces and section properties, with every convention declared. |
| [Standards effectivity](standards-effectivity.md) | Which edition a citation means. |

## Getting the answer out

| | |
| --- | --- |
| [The evidence bundle](evidence-bundle.md) | One roll-up, never better than its worst section. |
| [Attested evidence](evidence-attestation.md) | The bundle sealed so somebody else can re-check it. |
| [The export gate](export-gating.md) | Nothing leaves past a failing card without a watermark saying so. |
| [Quality interchange](quality-interchange.md) | QIF Results out, calibration certificates in. |
| [Export targets](export-targets.md) | Where the export layer is pointed, and what was actually verified. |

## Driving it from an agent

| | |
| --- | --- |
| [Driving Anvilate from a coding agent](agent-mcp-integration.md) | The loop that works, and the half that is not callable yet. |
| [The MCP tool surface](mcp-tool-contracts.md) | Eight operations, two dispatch modes, and the four a stateless server cannot serve. |
| [Publishing the MCP server](mcp-registry-release.md) | Version, publish, authenticate, and retry the official registry release. |
| [The agent skill](agent-skill.md) | What correct use looks like, bound to the library by CI. |
| [The published contracts](published-contracts.md) | Spec IR and scorecard as JSON Schema 2020-12. |
| [Person confirmation](person-confirmation.md) | The decisions only the engineer may make, how the agent's client asks them, and what each channel can and cannot prove. |
| [Agent-driving evals](agent-driving-evals.md) | Whether a given MCP agent can drive this, measured. |
| [A valid spec can still be the wrong spec](valid-is-not-correct.md) | Why schema validity is not correctness. |

## Contributing

[Adding a check to the analysis library](contributing-analysis.md) — the seven contract
rules, which of them a gate actually enforces, and the sweeps that find what the gates miss.

[The responsiveness budget](../tools/responsiveness/README.md) — how long each command and
MCP tool may take on the reference runner, measured for every release, and what blocks one.
