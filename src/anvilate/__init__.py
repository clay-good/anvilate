"""Anvilate: local-first analytical screening for mechanical engineers.

A part described as a typed Design Spec is screened by closed-form checks that each cite the
clause they came from, and the results roll up into one scorecard that never reports a silent
green. The natural-language front end and the wider geometry catalog are still being built;
see "Where this is going" in the README.

The implemented layers everything else builds on:

- :mod:`anvilate.units` — SI and US customary as first-class citizens.
- :mod:`anvilate.spec` — the typed, versioned, diffable Design Spec IR.
- :mod:`anvilate.standards` — cited, provenance-tagged reference data
  (materials, standard components, metric threads and clearance holes).
- :mod:`anvilate.tolerance` — ISO 2768 general tolerances and ISO 286 fits.
- :mod:`anvilate.analysis` — T1 closed-form analytical checks (beam, column,
  torsion, pressure vessel, bolted joint, von Mises).
- :mod:`anvilate.scorecard` — the check-result vocabulary: ``pass``, ``fail``,
  ``not_evaluated``, ``warning``, ``over_margin`` and ``out_of_depth``. Called tri-state
  throughout, because those are three *answers* — ``warning`` met its limit inside a caution
  band its document declared, ``over_margin`` is a qualified pass and ``out_of_depth`` is a
  check the document deferred — but they are values a caller will see, and this line used to
  enumerate only three of them.
- :mod:`anvilate.specbench` — an external structured-spec suite read case by case,
  with the cases nothing could compile named rather than counted as failures.
- :mod:`anvilate.store` — the content-addressed store an MCP tool resolves its
  subject from, with its location, reach and retention stated rather than assumed.

On top of the scorecard sit the cross-cutting layers, each of which takes checks
that already ran and does one more thing with them:

- :mod:`anvilate.agenteval` — versioned agent-driving evidence joined to compilation
  correctness before a model-plus-client combination can clear the release
  recommendation gate; completion, iterations and tool-call errors remain separate.
- :mod:`anvilate.assembly` — whether the parts can go in at all: an order that respects
  every declared insertion path, or every part in a blocking cycle named.
- :mod:`anvilate.attestation` — the evidence bundle as a content-addressed,
  envelope-wrapped claim: in-toto subjects, a versioned predicate, an environment
  BOM, and a verification that never calls an unchecked signature good.
- :mod:`anvilate.budget` — performance budgets: an allocated limit, itemized
  contributors and a declared combination rule, which can fail on a card of passing checks.
- :mod:`anvilate.bundle` — every layer's output assembled into one evidence
  document, with one roll-up that is never better than its worst section.
- :mod:`anvilate.callouts` — typed MBD callouts: finish, coating, and heat treat
  as check inputs with persistent characteristic identity, not annotations.
- :mod:`anvilate.compilation` — scoring for prose-to-spec compilation that keeps schema
  validity, field correctness, and wrong-but-valid results separate. Anvilate runs no model:
  the user's own agent writes specs over the MCP server.
- :mod:`anvilate.confirmation` — the four decisions only a person may make, and the
  channel each confirmation arrived through: a client's form, a terminal, or a file.
- :mod:`anvilate.ci` — parts as code: a finding on the line of the spec field that
  caused it, SARIF and JUnit for the dashboards, and a committed baseline of card
  digests so "what changed" is a different question from "what fails".
- :mod:`anvilate.frame` — the member forces a frame carries, solved rather than typed:
  a first-order three-dimensional direct-stiffness analysis in pure Python, with a
  mechanism named instead of solved around and the equilibrium residual reported.
- :mod:`anvilate.contracts` — the Spec IR and the scorecard published as versioned
  JSON Schema 2020-12 artifacts, generated from the models and held against them.
- :mod:`anvilate._assembly_declarations` — the private home of the parts, states and
  operations :mod:`anvilate.assembly` re-exports, so a Design Spec can declare an assembly.
- :mod:`anvilate._cli_output` — the private wire models used to generate and validate
  the versioned schema for completed machine-readable CLI results.
- :mod:`anvilate.credibility` — the recorded test read back against the prediction that
  planned it, the escaped-defect candidate an unconservative one files, and the eight
  NASA-STD-7009A credibility factors scored only from evidence actually held.
- :mod:`anvilate.dcc` — Digital Calibration Certificates read as measured inputs,
  with the instrument's identity, its stated uncertainty, and an honest signature
  status attached to every value.
- :mod:`anvilate.dependency` — what each check consumes from which other check,
  ordered so nothing runs before its input, with cycles refused by naming every member.
- :mod:`anvilate.derivation` — a check's worked calculation: formula, substituted
  values, result, and the clause it came from.
- :mod:`anvilate.evidence` — the provenance roll-up: where every standards number
  a spec references came from.
- :mod:`anvilate.failure_modes` — the ways a design fails that no check asked about,
  named beside the population they were counted from, with the catalogue's floor stated.
- :mod:`anvilate.fetch` — fetch-on-first-use for data this library may read and must
  not redistribute: consent, checksum, cached provenance, offline after.
- :mod:`anvilate.explore` — design-space sweeps and exact Pareto fronts over the
  designs that actually pass.
- :mod:`anvilate.gdt` — semantic GD&T: a feature control frame as data, with
  Y14.5's grammar enforced at construction.
- :mod:`anvilate.geometry` — audited Design Spec patterns built as valid B-Rep solids,
  with stable semantic face tags and STEP output.
- :mod:`anvilate.thirdparty` — discipline modules from outside the repository, enabled
  only by path, run confined, and marked unverified-origin on every result.
- :mod:`anvilate._sandbox_child` — the private confined child process one third-party
  module call runs in.
- :mod:`anvilate.sheet` — the one-page part sheet, one static HTML file, written by
  ``anvilate view`` and by the MCP export tool alike.
- :mod:`anvilate._outputs` — the private writer for the one output folder the MCP server
  is started with; no tool names a path.
- :mod:`anvilate.projection` — hidden-line views of any built solid, with shaded faces,
  dimension callouts and an overview sheet, as the SVG vocabulary the rasterizer reads.
- :mod:`anvilate.patterns` — the registry of drawable patterns: one table that building,
  the drawable catalog and the "supported" list in a refusal all read.
- :mod:`anvilate._patterns_core` — the private registrations for the first four patterns.
- :mod:`anvilate._patterns_parts` — the private builders and registrations for the everyday
  parts in :mod:`anvilate.packs.parts`.
- :mod:`anvilate._patterns_screened` — the private builders for elements a pack already
  screens: a lug, a key, a spring, a bearing, a gear pair and rolled members.
- :mod:`anvilate.components` — purchased components as records with sourced ratings,
  each family's ratings checked against what the product asks, and unsourced ones marked.
- :mod:`anvilate.interfaces` — what an item offers a product, typed: a closed kind
  vocabulary with required parameters, and the table of which kinds may meet.
- :mod:`anvilate.changes` — two revisions of a product compared item by item: what changed,
  classified as form, fit or function with its evidence, where it is used, and the record.
- :mod:`anvilate.combination` — several catalog parts placed by the features they share,
  with fastener envelopes, checked where they meet, drawn numbered and written as a STEP
  assembly.
- :mod:`anvilate.compliance` — what a product's materials are made of and withstand: a
  composition export by CAS number, recycled plastic by mass, each material need held
  against the attribute its material declares, both cited, and each composition against
  the substance lists you load, pinned by version and hash.
- :mod:`anvilate.context` — a project folder as context: which files are whose to read,
  and measured facts from the STEP, DXF, STL and 3MF files in it, confined to the folders
  the server was started with.
- :mod:`anvilate.features` — the shared holes, slots and hole patterns every drawable part
  cuts the same way, each tagged, measurable and refused when it does not fit.
- :mod:`anvilate.raster` — the viewport SVG rasterized to PNG with the standard library,
  because a model reads PNG and not SVG.
- :mod:`anvilate.ingest` — requirement documents read into a draft spec, where an
  extracted value stays a draft until a named person confirms it.
- :mod:`anvilate.interop` — the typed doorway for member forces and section
  properties computed by some other tool.
- :mod:`anvilate.fmea` — design FMEA rows from the failure-mode catalogue, the card and
  the verification plan, rated on Anvilate's published scales or the user's tables.
- :mod:`anvilate.characteristics` — every characteristic of a part numbered, the numbers
  kept across revisions, special marks carried to the accountability table and the
  control-plan seed.
- :mod:`anvilate.industry` — industry profiles: cited screening rules declared once,
  required checks that always reach the card, layered company profiles and their
  relaxations, never a compliance claim.
- :mod:`anvilate.capabilities` — the optional extras, and the one command that installs
  each on this platform, shared by `doctor` and every tool that needs one.
- :mod:`anvilate.journey` — the next step a workflow result calls for, derived from the
  card alone by a fixed precedence, every tool it names held to the published catalog.
- :mod:`anvilate.drivetrain` — a drive train's speeds, torques and gear loads derived from
  one declared input, the gear graph held consistent.
- :mod:`anvilate.search` — a seeded search for the best design found under a budget,
  feasibility the scorecard's, its neighborhood checked, never called optimal.
- :mod:`anvilate.risk` — risk records in the hazard structure ISO 14971 and ISO 12100
  share, each control that is a check verified by that check's verdict.
- :mod:`anvilate.trace` — each requirement traced to the checks, tests and evidence that
  address it, the uncovered and the untraced named.
- :mod:`anvilate.cae` — a declared frame written as an input deck for the analyst's own
  solver, keyword (``.inp``) or bulk data (``.bdf``), marked unsolved input.
- :mod:`anvilate.loads` — typed load combinations and the governing one, named.
- :mod:`anvilate.limit_states` — limit states by identity: which module check evaluates
  what, and the one implementation every screen evaluating it composes.
- :mod:`anvilate.dfm` — geometric DFM rules measured on the built solid: internal corner
  radius and hole depth for milling, bend radius and hole distances for sheet metal, draft
  for molding, overhang for additive, against a process profile whose every threshold
  says where it came from.
- :mod:`anvilate.fracture_control` — a part's candidacy for a NASA-STD-5019A
  non-fracture-critical route, condition by condition, shown as a classification only once
  the Responsible Fracture Control Board's acceptance is recorded.
- :mod:`anvilate.margin` — the margin ledger: every conservatism applied to a
  result, attributed, multiplied out, and its duplicates named.
- :mod:`anvilate.margin_of_safety` — margins of safety as a regulated program reviews
  them: limit and ultimate loads kept apart, a cited factor set, an allowable basis per
  load path, and one governing row per check across every load case.
- :mod:`anvilate.mcp` — the pipeline as MCP tool contracts, and the rule that
  decides which operations are tasks rather than synchronous calls.
- :mod:`anvilate._mcp_tasks` — the private durable task store and fixed worker
  process behind the MCP Tasks extension; it exports no supported public API.
- :mod:`anvilate.cli` — the headless command line: one command that is
  backed, three refused by name with what each is waiting on.
- :mod:`anvilate._models` — the base class that makes a model's invariants
  survive ``model_copy``, which runs no validators. Every kind of validator
  counts as an invariant here, not just an after-validator: a ``field_validator``
  is one, and so is a rule that arrives in a field's *annotation* — ``Named``
  and ``Provenance`` refuse a blank that way, and ``FrozenMap`` is what makes a
  frozen model's mapping actually immutable. A census that read only decorators
  missed forty-two models, including one where a copy handed back a plain
  ``dict`` in place of a ``MappingProxyType`` and it could then be mutated in
  place.
- :mod:`anvilate.mesh` — the mesher boundary: what a tagged face IS, recorded as
  its area, its area centroid and the way it faces, so a load declared on ``top``
  lands on ``top`` after a STEP write and a mesher's read have had the name. The
  match is verified and never assumed — a tag matching nothing, a tag matching two
  faces, and a face two tags both claim are each refused by name.
- :mod:`anvilate.fea` — the CalculiX solver found and its version pinned, a deck run in
  its own process group under CPU, memory and time caps that leave no process behind, and
  its ``.frd`` and ``.dat`` files read back by the manual's columns.
- :mod:`anvilate.contour` — a solved nodal field drawn over the outside of its mesh in
  nine bands, the peak ringed from a view that sees it or labeled hidden, as SVG and PNG.
- :mod:`anvilate.modules` — what each discipline module declares about itself —
  version, standards, material properties, tiers, screens — held against the pack it names.
- :mod:`anvilate.needs` — every declaration a build needed and did not get, in one
  report ordered by how many screens each would unblock — leverage, never severity.
- :mod:`anvilate.optical_tolerances` — optical element tolerances declared once and
  rendered as ISO 10110 indications, a scratch-dig kept in its own named convention.
- :mod:`anvilate.product` — a product as a tree of definitions placed as instances: item
  identity with provisional part numbers marked as such, stable instance paths, a parts
  list, and the containment, numbering and mirroring refusals, before any geometry.
- :mod:`anvilate.product_screening` — checks only a whole product has: mass properties per
  node with their basis, growth by maturity, tip-over, clearance between items, mobility.
- :mod:`anvilate.profile` — a cited, versioned bundle of declarations bound in one
  action, refused outside its own applicability and attributed wherever a value appears.
- :mod:`anvilate.release` — the release package: a gate naming every blocker, the indented
  BOM, the buy list, part and assembly STEP, parameter tables, and a hashed manifest.
- :mod:`anvilate.refusal` — raised refusals with structured action, subject, and source
  remedies beside their human-readable message.
- :mod:`anvilate.keepouts` — each declared keepout built on the part's own geometry, and the
  part's intrusion into its core or its clearance margin measured at nominal geometry.
- :mod:`anvilate.environment_profiles` — five cited operating environments, benchtop to
  airborne, that supply where an instrument lives and never what it is.
- :mod:`anvilate.review` — the dossier a licensed engineer needs before sealing.
- :mod:`anvilate.screening` — a Design Spec screened on the checks the document
  itself supports, with the tier no spec can run named rather than dropped.
- :mod:`anvilate.topology` — a body's six freedoms counted against its declared
  constraints: free, exact or over-constrained, and an indeterminate load path carried
  onto every result that rests on it.
- :mod:`anvilate.uncertainty` — input scatter propagated to a shortfall
  probability and a sensitivity ranking.
- :mod:`anvilate.service_life` — the inspection or replacement each life-limited check
  implies, from a life the check computed and an interval rule the document declared,
  with its spares and the items nothing gave a life.
- :mod:`anvilate.verification` — the physical test each analytical check implies,
  and the rule that a plan is never evidence.
"""

from __future__ import annotations

__version__ = "0.0.1"
