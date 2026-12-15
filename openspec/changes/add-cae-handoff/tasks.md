# Tasks: CAE handoff

Depends on the meshing pipeline in `validation-gauntlet` T3 and on
`add-product-structure` (tagged interfaces and connections).

## 1. Decks

- [x] 1.1 Keyword-format `.inp` writer: mesh, materials, sections, supports, loads by
      tagged face, steps per load case
      (a declared frame is written: one B33 per member, general sections, releases,
      supports, node, member and gravity loads, a step per frame. A meshed solid is
      written by `solid_deck`: C3D10 in the manual's Figure 63 order, a sourced material,
      a node set per fixed tag, face loads as integrated nodal forces, a step per case)
- [x] 1.2 Bulk-data `.bdf` writer with the same content, subcases per load case
      (the same frame deck in large-field bulk data: CBAR, PBAR, MAT1, SPC1, FORCE,
      MOMENT, PLOAD1, GRAV, a subcase per frame. A meshed solid: `solid_deck(...,
      format="bdf")`, CTETRA in the MSC Nastran 2022.1 QRG's Figure 9-69 order, read off
      the rendered page and equal to the mesh's own, PSOLID, MAT1 with G blank (its
      Remark 2), SPC1 per fixed tag and FORCE per node per subcase. pyNastran reads it back
      in CI's optional-adapters job: the element order, the held nodes, both subcases' totals)
- [x] 1.3 Unit-system header and sidecar; refusal when a value cannot be expressed
- [x] 1.4 Deck marked as unsolved input in the deck and in the bundle
      (the deck's header and sidecar; the bundle lists each deck under `decks`, outside
      the roll-up, evidence-bundle schema 1.33.0)
- [x] 1.5 Round-trip test: each deck parses in an open reader with the expected counts
      (pyNastran reads the bulk data, meshio the keyword deck; both dev-only)

## 2. Imports

- [x] 2.1 Interface force reader for open result formats (grid-point forces,
      keyword-format result files), as an optional extra
      (a CSV of grid-point forces on a free body is read. 2026-12-15, with CalculiX 2.24
      now installed to make the files: `read_calculix_interface_forces(dat, frd)` reads a
      run's `*NODE PRINT ... RF` blocks per node set, coordinates by node number from the
      `.frd`, through the CSV reader's own resultants and balance. Read off a run first:
      per-node RF is the external force at each node, reaction where held and load where
      loaded, so a cantilever's root sums to -100 N and its tip to +100 N, and the whole
      model's nodes sum to zero. Not an optional extra: it reads text with the standard
      library. The bulk-data side, a Nastran `.op2` or `.f06` grid-point force table, is
      not read, and no Nastran is installed here to write one)
- [x] 2.2 Provenance per import: file hash, declared solver and version, case identity,
      coordinate system, units
- [x] 2.3 Free-body equilibrium residual check
- [x] 2.4 Region peak-value reads as cited inputs; disagreement findings
      (from a CSV of case, region, quantity and value, like 2.1)

## 3. Screens

- [ ] 3.1 Joint and fitting screens accept imported loads
      (fastener patterns, fillet-weld groups, lifting lugs and rolling bearings do, case by
      case, with the import's provenance; no fitting screen exists to feed. The oblique lug
      pull no longer waits on add-structural-hand-methods 1.2, which shipped
      `anvilate.analysis.lugs`: re-read on 2026-12-10, it is not a wiring job and should not
      be done as one. The imported lug is an ASME BTH-1 `LiftingLug` — width, hole diameter,
      thickness, material yield — and `lug_oblique_allowable` is AFFDL-TR-69-42 §9.10.1 with
      the NASA TM X-73305 §B2.3.0 interaction rule, which needs an axial and a transverse
      `LugAllowable` built from coefficients the caller READS OFF FIGURES 9-2, 9-4 and 9-8 as
      `LugChartValue`, plus the material's strengths across the grain. A CAE import carries
      none of those. Substituting BTH-1 allowables into the AFFDL interaction would merge two
      codes over two populations inside one limit state, against the doctrine in
      `docs/discipline-modules.md` ("Two codes answering one failure": a code is a method, not
      a failure, so two are named beside each other and never merged), and would do it in a
      lifting screen. So `cae.py` reporting the oblique case
      `evaluated=False`, naming the across-axis force, is the correct answer and not a gap.
      What is open is the owner's: whether an oblique pull on a lifting lug is screened at
      all here, and under which code)
- [x] 3.2 A docs page for CAE handoff: exporting a deck, importing loads, what a deck
      does and does not prove
