# Tasks: Local FEA

Implements the T3 requirements in `validation-gauntlet`. Phase 1 needs only built parts;
phase 2 needs `add-product-structure`.

## 1. Pipeline on parts

- [x] 1.1 Solver and mesher discovery (setting, environment, path), version pins, digest
      and solver build recorded in the bundle; `doctor` entries per `add-guided-design-journey`
      (the MESHER half is settled by decision D7 on 2026-12-13: Netgen, imported from the
      `mesh` extra, pinned to exactly `netgen-mesher==6.2.2608`, its version named on every
      `SolidMesh`, and a missing extra refused with the install command. The solver half is
      built in `anvilate.fea.find_solver`, 2026-12-13: CalculiX 2.24 from conda-forge, found
      from a named path, `ANVILATE_CCX`, the active conda environment or the path; its
      version read off `ccx -v` (which exits 201 having worked) and admitted only if it is
      2.24; its SHA-256 recorded on the `Solver`. 2026-12-15: every judged T3 entry, a
      part's and a product's, now names the mesher and its version and the solver's version
      and SHA-256 (`ConvergenceStudy.provenance`), so a scorecard carrying T3 results
      carries the build behind them. The bundle, the same day: `Solver.component()` is the
      solver as a BOM entry with its SHA-256 (CycloneDX `hashes`), passed through
      `EnvironmentBOM.of_this_environment(extra=...)`; the mesher is the `mesh` extra, which
      the BOM lists whenever it is installed. The
      `doctor` entry is built, 2026-12-14: the FEA solver check is
      `find_solver` itself, passing an admitted 2.24 with its path and SHA-256, `optional`
      with the conda command when none is found, `fail` when one is configured and refused;
      the `mesh` extra is listed beside the other optional extras.)
      Two further notes from 2026-11-24. The version pins cannot be written from here:
      neither program is installed on this machine, so what `ccx -v` and `gmsh --version`
      actually print has not been READ, and a parser written from a remembered format is
      the thing this repository refuses. And `doctor`'s entry should stay as it is until
      the pipeline exists — it says no FEA backend is shipped, which is true; telling a
      user to install CalculiX before 1.3 to 1.7 are built would point them at something
      Anvilate cannot yet use
- [x] 1.2 Tag signatures recorded at build; signature matching after import, verified
      (`anvilate.mesh`: `face_signatures` records each tagged face's area, its AREA
      centroid and — where the face is flat — the way it faces, and `match_face_signatures`
      puts those against the faces that came back. Verified, never assumed: a tag matching
      nothing, a tag matching two faces, and a face two tags both claim are each refused by
      name, because a load on the wrong face is a different problem solved correctly and
      nothing downstream says so. The centroid is `CenterOf.MASS` and not the parametric
      centre — on a shaft's outside surface those differ by a radius — and a curved face
      records no normal rather than the one at its parametric centre. The imported side now
      has its producer: `mesh_solid` signs every face Netgen read, its area and centroid
      from the kernel and its flatness and outward normal from its surface mesh. The
      round trip is measured, not assumed: through BREP the plate and the shaft come back
      with every face identical, and the match still holds with the tolerances tightened a
      million times below the defaults)
- [x] 1.3 Netgen meshing: second-order tets, size fields from tagged features, physical groups
      (rewritten from "Gmsh meshing" by decision D7, 2026-12-13: Gmsh is GPL-2.0+ and
      Netgen LGPL-2.1, the class the `ifc` extra already takes in-process.
      `anvilate.mesh.mesh_solid` hands the built solid to Netgen as BREP, finds every tag
      again by its signature, names the face it matched (the physical group) and gives it
      the size `sizes_mm` asks for, then meshes into ten-node tetrahedra. The layout is the
      mesh's own and is read off the node positions by its tests: every element
      right-handed, every midside node the midpoint of the corners `TET10_EDGES` pairs it
      with, every tag's triangles of the face's area and facing out of the solid. A curved
      face's midside nodes sit on the face: the shaft's outside nodes share one radius, and
      the quadratic elements' integrated volume is within 0.1% of the solid's. One solid
      meshes the same way twice, node for node. Not done here: the mesher runs in-process,
      so the sandbox's caps in 1.5 bound the solver and not the mesh)
- [x] 1.4 Deck writer (shared with `add-cae-handoff`): materials with sources, supports and
      loads by tag, one step per load case, unit system stated
      (`anvilate.cae.solid_deck`, 2026-12-13. The element order was read off the CalculiX
      2.23 manual's Figure 63 and is the mesh's own. Face loads are the nodal forces they
      are equivalent to, integrated over the six-node faces with a rule held exact to degree
      four, and they reproduce the manual's Figure 160 on a flat face. Each case's forces
      sum to its declared load, a curved face's pressure pushes radially by its area, and
      meshio reads every deck back. Not yet solved by CalculiX: none is installed here)
- [x] 1.5 Sandboxed ccx subprocess with CPU, memory and time caps; cancellation leaves no
      process
      (`anvilate.fea.run_deck`, 2026-12-13: its own process group in a new or empty folder,
      a scrubbed environment, RLIMIT_CPU and RLIMIT_FSIZE, RLIMIT_AS where enforced (Linux;
      macOS ignores it), a wall clock and a `threading.Event`; a timeout, a cancel and an
      exception each kill the group. Tested with a stand-in that starts a grandchild: it is
      gone after both a timeout and a cancel, and killing only the solver fails that test.
      Success is judged, not reported: ccx 2.24 solves an unsupported part to "Job
      finished" with exit 0, so a run needs exit 0, that line, no `*ERROR` and a result
      file. Not done: the box caps consumption and is not a boundary against a native
      program, so network and file access are not blocked)
- [x] 1.6 `.frd`/`.dat` readers in-repo, gated on the pinned version
      (`anvilate.fea.read_results`, 2026-12-13: read by the fixed columns of the CalculiX
      GraphiX 2.24 manual's chapter 11, ASCII only with binary refused by name, a file whose
      header names another version refused before a value is read, steps paired with the
      deck's cases by position with a count mismatch refused. A real 2.24 result pair is
      committed under `tests/calculix/` and regenerated byte-for-byte where a solver is
      installed. Against closed form: a pulled plate's end moves within 1.3% of FL/EA and
      the supports carry the applied 10 kN to 1e-6. Found doing it: CalculiX's reaction
      total omits load on the support's own nodes, exactly the deck's share on them)
- [x] 1.7 Convergence study (three meshes, GCI) feeding the existing gate; singularity
      reporting with read-off alternatives
      (Partly built 2026-12-13. `anvilate.fea.grid_convergence` is the GCI procedure of Celik
      et al., J. Fluids Eng. 130(7) 2008, read from the ASME copy: it reproduces every cell
      of the paper's Table 1 but one, where the printed 0.9% disagrees with the table's own
      extrapolated value, which gives 0.846%. The gate is validation-gauntlet's: both
      refinements under 5% is converged; a peak growing at both, by more at the finer, is
      diverging, the shape of a singularity; anything else is not converged.
      `convergence_study` meshes, solves and judges three sizes, and on the clamped plate the
      displacement converges while the peak stress diverges at the clamp, reported at its
      place. The verdict now feeds the scorecard (2026-12-13): `t3_entries` judges a peak
      only where it converged, and a diverging or unconverged one is a not-evaluated entry
      saying so, at its place. Read-offs, 2026-12-14: `fea.stress_at_distance` and
      `fea.linearized_stress` interpolate the solved nodal stress through the element's own
      quadratic shape functions; a quadratic field comes back to rounding, a section's
      membrane and bending parts match their closed form, and a solved cantilever read
      through its depth is all bending at M c / I. The diverging entry names both.)

## 2. Physics

- [x] 2.1 Linear static and modal checks against spec limits
      (Partly, 2026-12-13: the analyses exist and are checked against closed form, the
      checks against spec limits do not. Static: `solid_deck` plus `read_results`. Modal:
      `anvilate.cae.modal_deck` writes one `*FREQUENCY` step with the material's
      `*DENSITY` (CalculiX 2.24 manual 7.63 and 7.36), and `anvilate.fea.read_modes` reads
      the `.dat` eigenvalue table and each mode shape, refusing a frequency the two files
      disagree on. A 400 x 20 x 20 mm steel cantilever rings within 0.5% of Euler-Bernoulli
      at 101.9 Hz. Static checks against spec limits, 2026-12-13: Design Spec 1.25.0 adds
      `supports` (tags held fixed) and a load case's `direction`, with the owner's yes, and
      `anvilate.fea.t3_entries` builds the part, solves each case on three meshes and judges
      the converged peak displacement against `acceptance.max_displacement` and the peak von
      Mises stress against the material's yield over `constraints.min_safety_factor`. The
      `run_fea_validation` MCP task now returns those entries in place of its stub. Modal
      checks against spec limits, 2026-12-15, with the owner's yes: Design Spec 1.26.0 adds
      `acceptance.min_frequency`, cycles per time, a unit naming an angle refused (pint reads
      3000 rpm as 314 Hz). `t3_entries` solves the first mode held by the supports on the
      same three meshes and judges the lower of the finest and the extrapolated value: the
      base plate as a 300 mm cantilever rings at 231.9 Hz against 226.5 Hz from beam theory
      (Poisson stiffening across its 240 mm width), passing 150 Hz and failing 300 Hz. A
      screen without the T3 tier names the floor unjudged. Bundle 1.40.0, CLI output 1.86.0
      and tool catalog 1.4.0 move with the spec)
- [x] 2.2 Steady-state heat transfer: temperatures, fluxes, generation, film convection
      (2026-12-13: `anvilate.cae.thermal_deck` writes one `*HEAT TRANSFER, STEADY STATE`
      step (CalculiX 2.24 manual 7.73) with the material's `*CONDUCTIVITY`; a
      `FixedTemperature` on degree of freedom 11, a `HeatFlux` as `*DFLUX` S-faces, a `Film`
      as `*FILM` F-faces and a `HeatGeneration` as `BF` on every element, each with its
      source. A field with no fixed temperature and no film has no steady state and is
      refused. `anvilate.fea.read_temperatures` reads the `NDTEMP` block, with the peak and
      the range on any tag. Against closed form: a bar heated at its tip and inside lands
      within 1e-3 K at every node (the profile is quadratic; what is left is the .frd's six
      figures); a tube wall convecting outside lands within 0.1 K (logarithmic). The face
      numbers are checked by CalculiX itself: a face flux and its consistent nodal heats
      give one field, on a face that is not 1 or 4, which the closed-form cases never
      touch. Judging the field against declared limits joins 2.1's open item)
- [x] 2.3 Thermal stress by sequential `*TEMPERATURE` read on the same mesh
      (2026-12-13: `solid_deck(..., temperature_c=, stress_free_c=)` loads every case with
      the field `read_temperatures` read on the same mesh: the material's `*EXPANSION`
      (manual 7.57), `*INITIAL CONDITIONS, TYPE=TEMPERATURE` at the stress-free temperature,
      and each node's value under `*TEMPERATURE` (7.131) in every step. The values are
      written into the deck rather than read with `FILE=, BSTEP=`, so a run needs no second
      job's files in its folder; the keyword and its meaning are the same. A case may carry
      the temperature alone. Refused: no expansion coefficient, a field not one finite value
      per node, and bulk data, whose TEMP cards are not verified. Against closed form: a
      bar heated 100 K grows alpha dT L within 1% and is unstressed away from its clamp;
      held at both ends its middle carries -E alpha dT within 2%; a solved linear field
      plus a pull moves the tip alpha mean(dT) L + FL/EA within 1%. The spec does not yet
      declare a thermal state, so T3 from a spec does not run this)
- [x] 2.4 T1-versus-T3 comparison entries with a stated agreement band
      (2026-12-15: `fea.tier_comparison(t1_entry, t3_mpa, where=, band=)` puts a T1 entry's
      derived stress beside the T3 stress read at the same place, with their ratio; inside
      the band it passes, beyond it is a warning naming both. The band has no default.
      Pairing a check with the place it screens is the caller's: the spec names no location
      for a T1 check, so `run_fea_validation` does not pair them on its own)

## 3. Products

- [x] 3.1 Sub-tree assembly mesh; connections as `*TIE` (or conformal `fragment` where
      declared)
      (Partly, 2026-12-14: `mesh.join_meshes` lays meshed parts into one mesh, each tag
      named for its part, and `solid_deck(ties=)` writes each connection as two element-face
      `*SURFACE` cards and a `*TIE`, read from the CalculiX 2.24 manual 7.128 and 7.132.
      Two bars meshed apart at 10 and 14 mm and tied stretch within 0.65% of FL/EA. Each
      part may carry its own material (an `*ELSET` and `*SOLID SECTION` per part): steel
      tied to a 70 GPa bar stretches as the two springs in series. `fea.product_mesh` meshes
      a product's items where it placed them, ties each face connection and takes each
      material from its spec; two mounting plates bolted face to face solve with the faces
      moving together and the support carrying the load. A tag may now name several faces
      (a top a counterbore steps down, twelve rounded corners), each matched on its own.
      A sub-product's own connections are tied under its path, and each member of a placed
      pattern is tied to the face it sits on. Axis connections, 2026-12-15, with the owner's
      yes to the features: a stepped shaft carries a `shaft_step` feature per step and names
      its cylinder `step_k`; a shaft collar carries its bore as a through-hole feature and
      names the face `bore` (geometry summary 1.6.0). An axis connection ties the two named
      round faces, the shorter held to the longer. The facets of a curved master miss the
      solver's default tolerance (113 bore nodes unconnected on a 10 mm radius), so its tie
      states a POSITION TOLERANCE of twice the facets' largest sag, measured from the mesh's
      own mid-side nodes; a flat tie is unchanged. A collar pushed 1 kN along the shaft
      moves 0.925 um against 0.941 from F L / (E A) over the stretched steps. A feature
      with no face, such as a plate's hole, is refused by name. The conformal `fragment`
      alternative is not built: the tie covers every connection the catalog can declare)
- [x] 3.2 Unconnected-slave-node file read; a tie that did not connect fails the run
      (2026-12-14: CalculiX 2.24 finishes a tie whose slave nodes found no master face and
      lists them in `job_WarnNodeMissTiedContact.nam`, read off a run with a 5 mm gap; the
      manual names another file, WarnNodeMissMasterIntersect.nam. `run_deck` reads that
      file, maps the nodes to the tie through the slave set the deck writes, refuses the
      run naming each tie and its count, and stores nothing in the cache)
- [x] 3.3 Idealization statement per connection; joint hand screens kept
      (2026-12-14: `ProductMesh.idealized` states, per connection, that it was bonded
      over the whole face and that its own hand screens on the product card stay the check.
      2026-12-15: `fea.product_t3_entries` is the product FEA entry. It judges each item's
      converged peak stress by path, and its `T3 FEA connections` entry carries the
      statement and is never a pass)
- [x] 3.4 Worked case: the gear reducer housing with covers, loaded by the bearing
      reactions from `add-drive-trains`, with oil-side heat
      Housing, 2026-12-15: an `enclosure` now takes `wall_holes` (schema 1.2.0), each
      bore's face named after its hole. The spur reducer's statics reactions go reversed
      onto four 47 mm bores, and `convergence_study(soak_c=, stress_free_c=)` soaks the
      housing at an 80 degC sump (alpha 12e-6/K, SCI "Steel material properties"; no clause
      cited there). Bearings alone converge to 0.92 um; soaked, 0.210 mm, and the clamped
      foot's corner stress does not converge, which the study names. A sliding foot
      (`convergence_study(rollers=)`, 2026-12-15) takes the soak stress away: 0.326 mm at
      the far corner against alpha dT r = 0.3265. Covered, 2026-12-15: the top cover tied
      to the rim (`product_t3_entries(soak_c=, rollers=)`, a face tie now holding the
      smaller face to the larger, the enclosure's floor named apart from its rim) passes
      at 0.73 MPa; the housing's bore-edge peak is named, not judged. As a field, 2026-12-15
      (`convergence_study(held=)`, a heat run per mesh): floor at 80 degC, foot at a 20 degC
      bedplate, 0.194 mm converged, the foot-corner peak named. LIMIT: heat lost to the air
      needs a cited film coefficient; held temperatures alone do not use the conductivity's
      value (Dlubal's rendering of EN 1993-1-2, 54 - 3.3e-2 theta, cited to no clause).

## 4. Verification and surface

- [x] 4.1 NAFEMS LE1, LE10 and T4 with re-derived targets; closed-form cases; the gate on
      version changes
      (Partly, 2026-12-13: two closed-form cases run on CalculiX 2.24 in `tests/test_fea.py`.
      A thick tube under bore pressure lands on Lame's hoop stress, outside hoop stress and
      bore growth within 0.1%, read 300 mm from its held end; a plate pulled from a clamp
      lands within 1.3% of FL/EA with its reaction exact. The version gate is
      `SOLVER_VERSIONS`. NAFEMS T4, 2026-12-14: the target (18.3 degC at E) and the whole
      definition read from the Abaqus Benchmarks Guide 2016 section 4.3.4's text and
      figure, which cites NAFEMS TNSB Rev. 3 (1990); a 10 mm slab, quadratic tetrahedra,
      E read off the BC face by a quadratic fit, lands at 18.26 (0.25%) at 25 mm and
      approaches the target from 50 mm. NAFEMS LE1, 2026-12-14: read from the same guide's
      section 4.2.1 (text, figure and condition images); `solid_deck(rollers=)` adds the
      symmetry supports it needs, and `mesh_solid` now allows Netgen the measured drift of
      a spline face's integrated mass properties (the ring's extruded ellipses moved by up
      to 1.2e-3 mm and 7.7e-7 in area through BREP). sigma_yy at D averages 92.71 MPa
      against 92.7, and each roller's reaction balances the pull's resultant. NAFEMS LE10,
      2026-12-14: read from section 4.2.10; a roller now holds two axes (`"xy"`) and a pair
      of tags holds the edge they share, which the line EE' needs. sigma_yy at D is -5.51
      at 300 mm, -5.48 at 200 mm (1.8%) and -5.41 at 150 mm against -5.38, and the edge
      carries the whole pressure on the top. Closed form, 2026-12-14: a clamped cantilever
      against the T1 `cantilever_end_load` (tip 0.2% short, mid-span stress within 0.01%)
      and a quarter plate with a 40 mm hole on rollers against the T1
      `elliptical_hole_stress_concentration` (30.25 MPa against 30 at W/d = 20, and further
      off at W/d = 10, as a finite width should be). The CalculiX test-suite decks,
      2026-12-15, with the owner's yes to the download: `ccx_2.24.test.tar.bz2` (dhondt.de,
      13,614,733 bytes, SHA-256 788bfafb...6631531d), GPL and not redistributed;
      `tests/test_calculix_suite.py` runs when `ANVILATE_CCX_SUITE` names the unpacked test
      folder. Nine decks for the keywords this library writes (C3D10 static, a tie, a
      frequency step with density, steady heat transfer, a temperature field in a static
      step), each file pinned by SHA-256 so another release's suite is refused, run through
      `run_deck` and held to the suite's own rule (0.1% of the block's largest value) by an
      independent column reader, which a test shows catches a 0.125% change. The library's
      `.frd` reader reads the author's reference files to the same numbers as this run. The
      suite's other ten-node decks refine their own mesh, which this library never asks for;
      two of them land 0.8% and 2.3% off on the conda-forge build, warning of unprojected
      nodes, and are left out for that reason)
- [x] 4.2 Contour picture with the labeled peak; deck, mesh and results in the output folder
      (2026-12-14: `anvilate.contour.contour_picture` draws a nodal field over the
      mesh's outside triangles (the tetrahedra's unshared faces, wound outward) in nine
      bands with a legend of their edges, rings the peak node and prints its value and
      place, as the projection module's SVG vocabulary so the PNG is the same drawing. The
      view is the first of eight isometric eyes from which the peak lies on a face turned
      toward it with nothing nearer in front; a peak none can see is ringed and labeled
      hidden. `convergence_study`/`t3_entries(pictures=True)` write each case's von Mises
      picture beside the run folders, and the stress entry names it. The
      `run_fea_validation` task returns each picture as an MCP image block and under
      `pictures` (tool catalog 1.3.0); with an output folder it writes the picture, the
      finest mesh's deck and its `.frd`/`.dat` there, lists them under `files`, and the
      entry names the written file rather than the task's removed temporary folder)
- [x] 4.3 Task execution with progress; content-digest result cache
      (2026-12-14: `run_deck(cache=)` keys a run on the SHA-256 of the deck digest (which
      names the mesh, material, supports and every case), the solver's SHA-256 and version,
      and the thread count. A hit copies the stored files back, each checked against the
      digest it was stored under, starts no process, and returns a run marked `cached`; a
      damaged entry is a miss and the fresh solve replaces it, stored whole through a staging
      folder and one rename. `convergence_study` and `t3_entries` pass `cache=` through, and
      an entry whose solves the cache answered says "read from the result cache". The
      `run_fea_validation` task caches under the data home's `fea` folder. Progress: seven
      steps (mesh and solve per size, then the judgment) reach the task record as
      `dev.anvilate/progress` with a step count, through `_execute_task(progress=)`. Tested
      with a stand-in that counts its starts (hit, four kinds of miss, a damaged entry
      healed) and on CalculiX, where re-judging the plate against a tighter limit reads all
      three solves back with a stand-in solver that would fail if started)
- [x] 4.4 A docs page: what the FEA tier does, its assumptions, how to install the solver
      (2026-12-13: `docs/fea.md`, indexed in `docs/README.md`)
- [x] 4.5 Owner decision on solver provisioning (see `design.md`), recorded in
      `docs/design-decisions.md` if it adds a decision
      (2026-12-15: D8. The user installs CalculiX 2.24, conda-forge's build checked here;
      it is found by path, `ANVILATE_CCX`, the conda environment or `PATH`, admitted by
      version and recorded by digest. Nothing GPL is bundled or a dependency)
