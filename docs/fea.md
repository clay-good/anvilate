# The FEA tier (T3)

**A finite-element answer that says when it is not one.** Anvilate meshes the part it
built, solves it on CalculiX on your machine, solves it again on two finer meshes, and
reports a peak only once those three answers agree. A peak that keeps growing as the mesh
refines is named as a singularity at its place, never reported as a stress. Everything runs
locally; nothing is sent anywhere.

## Install

| What | Command | Licence |
| --- | --- | --- |
| The mesher (Netgen) | `pip install "anvilate[mesh]"` | LGPL-2.1, loaded in-process |
| The solver (CalculiX 2.24) | `conda install -c conda-forge calculix=2.24` | GPL-2.0-or-later, run as a separate program |

Only CalculiX 2.24 is admitted: its result files were read against that version's manual.
Anvilate looks for `ccx` in this order: a path you pass, the `ANVILATE_CCX` environment
variable, the active conda environment, then your `PATH`. Without either piece, T3 entries
say which is missing and how to install it. `anvilate doctor` checks both: it finds the
solver the same way and reports its version and SHA-256, and lists the mesher among the
optional extras.

## Run it

Declare where the part is held and which way each load pushes, ask for the T3 tier, and run
the `run_fea_validation` tool (or `anvilate.fea.t3_entries` from Python). The spec fields and
the entries they produce are in [CAE handoff: the T3 tier](cae-handoff.md#from-a-spec-the-t3-tier).

A run takes seven steps: a mesh and a solve at each of three sizes, then the convergence
judgment. A spec that declares `acceptance.min_frequency` adds three modal solves on the
same three sizes, judged against it (they are not counted in the progress steps). A client that declares the Tasks extension sees each step on the task as it starts
(`dev.anvilate/progress` gives the step count).

**Where it fails, as a picture.** From Python, `t3_entries(..., pictures=True)` (or
`convergence_study(..., pictures=True)`) draws each case's von Mises stress on the finest
mesh in nine bands, with the peak node ringed and its value and position printed, and
writes it as `NN-<case>-von-mises.svg` and `.png` beside the `mesh-1` to `mesh-3` run
folders. The stress entry names the file. The view is the first of eight isometric
directions that sees the peak; a peak no view can see (inside a bore, say) is still ringed,
and the picture says it is hidden. Each face is coloured by the mean of its corners, so the
picture shows where the field runs; the number to read is the printed peak.
`anvilate.contour.contour_picture` draws any nodal field (a displacement, a temperature) the
same way. The `run_fea_validation` task returns each picture to the agent as an image and,
when the server has an output folder, writes the picture, the finest mesh's deck (which
holds the mesh) and its `.frd` and `.dat` results there as `<part>-t3...`.

**A repeated run is free.** Each solve is kept in a result cache under your data home
(`$ANVILATE_DATA_HOME/fea`, by default `~/.cache/anvilate/datasets/fea`). Its key is the
content digest of the deck (mesh, material, supports and every load case), the solver
executable's SHA-256 and version, and the thread count. Solving the same part and loads
again starts no solver process, and the entry says "read from the result cache". Change the
geometry, a load or the solver build and the cache misses. A stored file that no longer
matches its digest also misses, and the fresh solve replaces it. Only the acceptance limits
changing (a tighter `max_displacement`, say) is still a hit, because the limits are judged
after the solve. From Python, pass `cache=` to `t3_entries`, `convergence_study` or
`run_deck`; with no `cache` nothing is stored.

## What it assumes

| Modelled as | What that means for your answer |
| --- | --- |
| Linear elastic, small displacement | Stress above yield, or a deflection large enough to change the shape, is outside the model; a run that moves more than the part's own size (a part the supports do not hold, which the solver still finishes) is refused, never read |
| The material's catalogue E, ν and yield | The record's cited values; no temperature dependence |
| Ten-node tetrahedra from Netgen | Mesh sizes default to the part's largest extent over 6, 9 and 13.5 |
| A support holds every node of its face in all three directions | Stiffer than a real bolt or pin, and it causes a stress singularity where it meets a free edge |
| A load is its force spread evenly over its face | No bearing pressure distribution, no contact; a quasi-static case is scaled by its factor |
| Converged means both refinements change the peak by under 5% | Or your `acceptance.fea_convergence_tol`; the value judged is the larger of the finest and the extrapolated one |

Each mesh runs in its own process group with a CPU-time cap, a 4 GiB file-size cap and,
where the system enforces one (Linux does, macOS does not), a memory cap. Those limit what a
run consumes; they do not stop the solver reading files or opening a network connection.

## Reading a singular peak another way

A peak that grows with every refinement is not a stress, and the entry says so at its place.
The reading the allowable's method supports instead is one call on the solved case:

| Read-off | Call | What it returns |
| --- | --- | --- |
| Stress at a declared distance | `fea.stress_at_distance(mesh, case, feature_mm=, toward=, distance_mm=)` | the six components and von Mises at that point |
| Linearized stress through a section | `fea.linearized_stress(mesh, case, start_mm=, end_mm=)` | membrane and bending parts, each component; each point read through its element's own quadratic map, so a section through a curved wall (a pipe, a vessel) is read exactly |

Both interpolate the solved nodal stress through the ten-node tetrahedron's own quadratic
shape functions, and each result carries a label that says how it was read. Linearizing
splits the stress along the line into its mean (membrane) and the linear part with the same
first moment (bending); what is left is the peak, which the read-off leaves out. Through a
cantilever's depth at mid-span it returns no membrane and the beam's M c / I as bending.

## What it does not do yet

Remote-mass loads, contact, plasticity, buckling, a connection on an axis or onto a pattern, and judging natural frequencies or temperatures against a limit the
spec states. A product whose items are all detailed parts can be meshed and tied into one
model from Python (below). The solver half also runs
natural frequencies, steady heat transfer and thermal stress from Python; see [solving a meshed solid with
CalculiX](cae-handoff.md#solving-a-meshed-solid-with-calculix).

## How it is checked

Against closed-form answers on CalculiX 2.24: Lamé's thick tube (0.1%), a pulled plate
(1.3% of FL/EA), a cantilever's tip deflection and mid-span stress against the library's own
`cantilever_end_load` (0.2% and 0.01%), a plate with a hole against its Inglis K_t of 3
(0.8% at W/d = 20, approaching 3 as the plate widens), a cantilever's first two bending frequencies (0.5% and 2%), conduction in a
bar and a tube wall (1e-3 K and 0.1 K), and thermal growth and restrained thermal stress
(1% and 2%). The grid-convergence arithmetic reproduces the published worked example it
follows (Celik et al., J. Fluids Eng. 130(7), 2008).

Three NAFEMS benchmarks (NAFEMS TNSB Rev. 3, 1990), each defined and targeted from the Abaqus
Benchmarks Guide's public reproduction, read rather than recalled:

| Benchmark | Target | Here |
| --- | --- | --- |
| LE1, elliptic membrane under outward pressure | σyy 92.7 MPa at D | 92.71 MPa (0.01%) |
| LE10, thick plate under pressure | σyy −5.38 MPa at D | −5.48 MPa at 200 mm (1.8%), −5.41 at 150 mm |
| T4, two-dimensional heat transfer with convection | 18.3 °C at E | 18.26 °C (0.25% under) |

LE1 and LE10 are quarter models held by symmetry rollers. LE10's D is a corner where the
stress turns sharply, so its nodal value moves with the mesh; the guide's own ten-node
tetrahedra give −5.44 coarse and −5.77 fine. Its plate is held vertically only on a line
around the outside at mid-thickness, which the deck writes as a roller on the edge two
tagged faces share.

**CalculiX's own test suite.** The solver's author ships each release's verification decks
with the reference output of the author's own build (`ccx_2.24.test.tar.bz2` on dhondt.de).
They are GPL-licensed, so this repository does not carry them: unpack the archive and point
`ANVILATE_CCX_SUITE` at its `CalculiX/ccx_2.24/test` folder, and
`tests/test_calculix_suite.py` runs nine of them on your solver, the ones using what this
library writes (ten-node tetrahedra, a tie, a frequency step, steady heat transfer, a
temperature field). Each must match its reference within the suite's own rule, 0.1% of the
largest value in its block, and each file is pinned by its SHA-256, so a different
release's suite is refused rather than compared against the wrong numbers.
