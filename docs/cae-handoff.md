# CAE handoff

**Your solver gets the model you declared, not one retyped by hand.** A frame declared
for [frame analysis](frame-analysis.md) is written as an input deck in either of the two
open text formats most finite-element solvers read: a keyword deck (`.inp`) or a
bulk-data deck (`.bdf`). The deck holds the nodes, members, sections, materials,
supports and loads. Each frame you pass is one load case.

```python
from anvilate.cae import frame_deck

deck = frame_deck([wind, gravity], format="bdf")   # two frames, one model, two load cases
deck.write("portal.bdf")                            # and portal.bdf.units.json beside it
print(deck)  # bdf deck: 4 nodes, 3 elements, 2 load case(s) (wind, gravity); N-mm-s-t-MPa; ...
```

## What is in the deck

| | Keyword deck (`.inp`) | Bulk-data deck (`.bdf`) |
| --- | --- | --- |
| Element | `B33`, one per member | `CBAR`, one per member |
| Section | `*BEAM GENERAL SECTION, SECTION=GENERAL`: A, I11 = Iy, I22 = Iz, J | `PBAR`: A, I1 = Iz, I2 = Iy, J |
| Orientation | the member's local y as the section's first axis | the member's local y as the orientation vector |
| Material | E and G on the section, density as `DENSITY=` | `MAT1` with E and G, density as `RHO` |
| Released end | `*RELEASE`, rotations only | pin flags on the bar's end, all six |
| Support | `*BOUNDARY`, one line per held freedom | `SPC1` with the held components |
| Node load | `*CLOAD` | `FORCE` and `MOMENT` |
| Member load | `*DLOAD` `PX`/`PY`/`PZ`, global, per length | `PLOAD1` `FX`/`FY`/`FZ` over the whole length |
| Self weight | `GRAV` on the members with a density | `GRAV`, added to the case by a `LOAD` entry |
| Load case | one `*STEP` each, loads replaced with `OP=NEW` | one `SUBCASE` each, labeled with the frame's name |

**The mesh is the frame.** Each member is one Euler-Bernoulli element between its own
nodes: the element [frame analysis](frame-analysis.md) solves. Your solver should give
the answer Anvilate gave, and where it does not, that is a finding about one of the two.

**Every load names its declaration** in a comment beside it (`node_loads[0].fx at node
B`, `member_loads on beam (0)`), and every node, element, section and material names the
declared one it came from, with its source.

## A meshed solid, loaded on its tags

A part built and meshed by [`mesh_solid`](design-decisions.md#d7-the-mesher-is-netgen-lgpl-in-process-gmsh-is-not-a-dependency)
(the `mesh` extra) is written by `solid_deck` as a CalculiX keyword deck or, with
`format="bdf"`, as bulk data: ten-node tetrahedra, held on the faces of the tags you name,
loaded on the faces of others.

```python
from anvilate.cae import FaceLoad, SolidCase, SolidMaterial, solid_deck
from anvilate.mesh import mesh_solid

mesh = mesh_solid(plate, max_size_mm=60, sizes_mm={"top": 10})
steel = SolidMaterial(name="ASTM A36", source="AISC 360-22 A3.1",
                      youngs_modulus=Quantity.parse("200 GPa"), poissons_ratio=0.3)
press = SolidCase(name="press", loads=(FaceLoad(tag="top", pressure=Quantity.parse("1 MPa")),))
solid_deck(mesh, material=steel, fixed=("bottom",), cases=(press,)).write("plate.inp")
```

| | Keyword deck (`.inp`) | Bulk-data deck (`.bdf`) |
| --- | --- | --- |
| Element | `C3D10`, the CalculiX 2.23 manual's Figure 63 order | `CTETRA`, the MSC Nastran 2022.1 QRG's Figure 9-69 order |
| Material | `*MATERIAL` with `*ELASTIC` E and ν | `MAT1` with E and ν, G left to be computed from them |
| Support | an `*NSET` per fixed tag, held by `*BOUNDARY` in all three translations | `SPC1` with components 123 on the tag's nodes |
| Roller | an `*NSET` per roller tag or edge, held by `*BOUNDARY` along its one or two axes | `SPC1` with those components |
| Tie | two element-face `*SURFACE` cards and a `*TIE` per pair | refused: bulk data's glued contact is not verified |
| Face load | nodal `*CLOAD`s | nodal `FORCE`s |
| Load case | one `*STEP` each, `OP=NEW`; each support's reaction total to the `.dat` | one `SUBCASE` each, labeled with the case |

Both orders put the midside nodes on edges 1-2, 2-3, 3-1, 1-4, 2-4, 3-4, which is the
mesh's own layout, so no column is moved to write either. A face load is a pressure
pushing into the face, or a total force spread over its area.

**A plane of symmetry is a roller.** `rollers={"west": "x"}` holds the nodes of `west`
along x only, free in y and z, which is how a quarter model stands in for the whole part.
`"xy"` holds two axes at once. A pair of tags, `rollers={("upper", "lower"): "z"}`, holds
the nodes the two faces share: the edge between them, as the node set `upper_lower`.
Rollers may hold the part on their own (`fixed=()`), so long as together they stop it
moving: three, one per axis, on three faces do.

**Parts meshed apart are tied where they meet.** `mesh.join_meshes({"lower": a, "upper": b})`
lays two meshes into one, each tag named for its part (`lower_top`), no node shared.
`solid_deck(..., ties=[("lower_top", "upper_bottom")])` then holds every node of the slave
face to the master face it lies on, as CalculiX 2.24's `*TIE` (manual 7.132). A slave node
farther than the solver's tolerance from the master is left free, and CalculiX still
finishes; `run_deck` refuses that run, naming the tie and how many nodes it missed, and
stores nothing in the cache. A slave face cannot also be held, so hold the master side.
Each part may carry its own material: `material={"lower": steel, "upper": aluminium}` makes
each part an `*ELSET` with its own `*SOLID SECTION` (in bulk data, its own `PSOLID`).

**A product meshes itself.** `fea.product_mesh(product, max_size_mm=8)` meshes each item
where the product placed it, ties each face connection (a bolt pattern, a mounting face)
from the placed item's face to the face it sits on, and takes each part's material from its
own spec. Its `idealized` lines say, connection by connection, that the joint was bonded and
that its own hand screens stay the check; `tag("stack/upper", "top")` gives a face's name in
the mesh. A sub-product's parts and its own connections come along under its path
(`tower/stack/upper`), and each member of a pattern a connection places is tied to the face it
sits on (`tile1_bottom`, `tile2_bottom`). An item placed more than once is meshed once and each copy moved, so
every copy carries the same mesh. A placeholder and an item placed onto a pattern are
refused by name.

A connection on an axis (a shaft in a bore, a pin in a hole) is tied over the round face
each side's feature stands on. A stepped shaft names each step's cylinder after its feature
(`step_1`, `step_2`, ...) and a shaft collar names its bore `bore`, as a cover plate does.
The shorter of the two faces is held to the longer, whichever side was placed: a collar's
bore to the step it sits on. A curved master is faceted, so its tie carries a
`POSITION TOLERANCE` of twice its facets' largest sag; on a 10 mm radius at 5 mm elements
that is about 1.2 mm. A flat tie is written as before. A collar pushed 1 kN along a shaft
moves as far as the shaft stretches between the collar and its held shoulder, within 2% of
F L / (E A). A hole that names no face of its own, a mounting plate's for one, is refused
by name rather than meshed untied. A tie needs the slave face to lie wholly on the master: a counterbore that opens
wider than the hole above it leaves nodes over nothing, and the run is refused.

**A hand check beside the mesh.** `fea.tier_comparison(entry, t3_mpa, where=..., band=0.15)`
takes a T1 entry whose derivation ends in a stress (a padeye's net tension, a shaft's combined
stress) and the T3 stress read at the place it screens (`stress_at_distance` or
`linearized_stress`, not the peak). It reports both and their ratio, passes inside the band you
state and warns beyond it: a 120 MPa root stress beside 205 MPa from the mesh is a ratio of
1.71, a warning that one of the two idealized the part wrongly. There is no default band.

**A product is judged item by item.** `fea.product_t3_entries(product, fixed=[(path, tag)],
cases={name: [(path, tag, (Fx, Fy, Fz))]}, folder=..., sizes_mm=(coarse, mid, fine))` meshes
and solves the whole product three times and gives one entry per case and item, `T3 FEA von
Mises stress, <case>, <path>`. Each item's peak is judged against its own material's yield,
with `min_safety_factor` required, and only where it converged under `gate` (5% unless
stated). A peak that did not converge, or that grows with every mesh, is not evaluated. One
more entry, `T3 FEA connections`, lists every connection as bonded and is never a pass: a
joint separating, slipping or turning is left to its own hand screens on the product card.
On the collar and shaft pushed 1 kN, the collar's peak changes 21% at the last mesh, so at
5% nothing is judged; at a 25% gate both items pass on yield. Without a solver, each case is
an entry saying so.

`soak_c=` and `stress_free_c=` soak the whole product at one temperature, each material
expanding by the coefficient the product's `screening.thermal` declares for it, and a
material it declares none for is refused by name. `rollers=` maps an `(item path, tag)`, or
a pair of them for an edge, to the axes it is held along. A face connection ties the smaller
of its two faces to the larger: a box's rim to the lid across it, since lid nodes over the
open box would find nothing to hold to.

**A face load is written as nodal forces**, integrated over the tagged faces through their
midside nodes, so a curved face is loaded on its curve and no face numbering is needed. On
a flat face a uniform pressure gives the corners nothing and each midside node a third of
the triangle's load, as the manual's Figure 160 shows. The forces of a case add up to the
load declared: a megapascal on the 300 × 240 mm plate top is 72,000 N down, on any mesh.

Refused by name: a tag the mesh does not have, a tag both fixed and loaded, no fixed tag,
a tag CalculiX cannot name as a set, and two tags that differ only in case, which
CalculiX reads in upper case as one set.

## Units are stated, never implied

Every deck is in newtons, millimetres, seconds, tonnes and megapascals: moments in N·mm,
density in t/mm³, distributed loads in N/mm, gravity 9806.65 mm/s². The system is in the
deck's header and in the sidecar, `<deck>.units.json`, which also holds the counts, the
load cases and the deck's SHA-256. A value a sixteen-column field cannot hold in that
system is refused by name, as is one that is not finite.

## A deck is input, not evidence

The header of every deck says **UNSOLVED INPUT**, and so does its sidecar.
`deck.record("portal.bdf")` is the line an [evidence bundle](evidence-bundle.md) lists it
under, as unsolved input and outside the roll-up. Writing a deck changes no check on any
card. A result counts only when it is read back, below,
with the file's hash and what produced it.

## Reading interface loads back

Your solver's answer comes back as the forces on one free body, case by case: the forces
at each interface you cut it at, and any load applied to it. Write them as a CSV with
`case, interface, point, x, y, z, fx, fy, fz, mx, my, mz`, one row per point, which every
solver's grid-point force output can become.

```python
from anvilate.cae import read_interface_forces

imported = read_interface_forces("gpforce.csv", solver="your solver", version="2026.1",
                                 units="N-mm", coordinate_system="basic")
imported.at("base")    # each case's resultant at the base, about its points' centroid
imported.unbalanced    # the cases whose free body does not sum to zero
```

| Read back | How |
| --- | --- |
| Each interface, each case | the summed force, and the moment about the centroid of that interface's points, in N and N·mm |
| Each case's balance | the summed force and moment over the whole free body, held to `tolerance` (0.001 by default) times the largest force and the largest moment any one row brings |
| Where it came from | the file's SHA-256, the solver and version as you declared them, the unit system, the coordinate system |

**A file without its unit system is refused**, naming the file and the systems it may
declare: N-mm, N-m, kN-mm, kN-m, lbf-in, lbf-ft, kip-in and kip-ft. The coordinate system
is recorded and not acted on: nothing here rotates a force.

**An unbalanced case is reported, never corrected.** The bracket in the tests carries
1 kN at its tip, 100 mm out, on four bolts at ±20 mm: the bolts at +20 pull 1,500 N each
and those at −20 push 1,000 N, and the case balances. Raise the tip to 1.1 kN without
changing the bolts and the case is named with its residual: 100 N, and 8,000 N·mm about
the points' centroid 80 mm away.

**A CalculiX run is read as it is**, with no CSV in between. Print each interface's node
set in the step, `*NODE PRINT, NSET=base` and `RF` on the next line, and hand over the
`.dat` that printed them and the `.frd` that holds the nodes' coordinates:

```python
from anvilate.cae import read_calculix_interface_forces

imported = read_calculix_interface_forces("job.dat", "job.frd", units="N-mm",
                                          coordinate_system="basic")
```

CalculiX prints at each node the external force on the body there: the reaction where it is
held, the load where it is loaded. So the sets you print are the free body's interfaces,
and it balances when they cover every node a force acts on. A cantilever held at its root
and pushed 100 N at its tip, 100 mm out, reads −100 N and −10,000 N·mm at the root and
+100 N at the tip, balanced. Print only the root, and the case is reported unbalanced by
the tip's 100 N. Each step is a case (`step 1`), or a case per time if a step prints at
several. The solver is CalculiX and its version is the one the `.frd` names. A version
other than 2.24 is refused, and so is a node printed under two sets or missing from the
`.frd`, and a `.dat` with only `TOTALS=ONLY` prints, which carry no nodes to put a force at.
CalculiX records no units, so you still state them.

## A fastener pattern on the imported loads

`fastener_group_on_import` takes each case's load at one interface and shares it over a
bolt pattern by the [fastener group](structural-hand-methods.md) method: NASA TM X-73305
§B1.1.1 for the shares, NASA-STD-5020B §4.4.4 for each fastener's interaction.

```python
from anvilate.cae import fastener_group_on_import

result = fastener_group_on_import(pattern, imported, "base",
                                  coordinate_system="basic", away="+z")
result.governing_case, result.governing_index, result.not_evaluated
```

| Rule | Why |
| --- | --- |
| The pattern must be in the import's coordinate system | nothing here rotates a load; a different system is refused, naming both |
| The pattern carries the opposite of the force on the free body | an imported load is what the pattern does to the part |
| `away` is the direction the part leaves the pattern; tension is the pull along it | a push bears on the plates and carries no bolt tension |
| A case that carries a moment about an in-plane axis is not evaluated | the group method shares shear, twist and tension, not prying; dropping that moment would pass a joint it does not check |
| A case whose free body did not balance is not evaluated | its loads are not a load case yet |

Each case keeps its shear, twist, tension and out-of-plane moment, and the result names
where every load came from. The test pattern is four bolts at ±20 mm under a 1 kN side
load 100 mm out: 250 N direct and 883.9 N from the twist put the worst bolt at 1,075.3 N.

## A weld group on the imported loads

`weld_group_on_import` does the same for a fillet-weld group, by the elastic method
(`eccentric_weld_group_peak_stress`), against an allowable you declare with its source.
The weld carries the opposite of the force on the free body; its in-plane force and its
twist about the weld line's own centroid become the method's load and eccentricity, with
the weld lines turned so the load lies along +y, the direction the method is stated for.

A case that pulls the weld out of its plane, bends it about an in-plane axis, twists it
with no shear to set a direction, or whose free body did not balance is reported not
evaluated, with the reason. Two 100 mm welds at ±50 mm under 1 kN at 100 mm put
14.58 N/mm on a corner: 4.124 MPa on a 5 mm leg's throat.

## A lifting lug on the imported loads

`lug_on_import` screens a `LiftingLug` (ASME BTH-1 net tension and pin bearing) on each
case's pull. The free body is the part that carries the lug, so the force at the lug's
interface is the pin's force on it; `axis` is the lug's outward direction, and the lug is
screened on the pull along it, rebuilt from its declaration for each case so its own
rules run on the load. An oblique pull, which the lug's own oblique interaction answers
and this axial screen does not, and a push are each reported not evaluated. A 60 kN pull
on an 80 mm, 20 mm thick A36 lug with a 30 mm hole puts 100 MPa on the pin, a safety
factor of 2.5.

## A rolling bearing on the imported loads

`bearing_on_import` splits each case's force at a bearing on its shaft `axis`: the
component along it is the axial load and the rest the radial, both as magnitudes, and the
bearing is screened by the [machinery](machinery-screening.md) rating-life and static
checks, rebuilt for each case. A single rolling bearing carries no moment, so a case with
one at the bearing is reported not evaluated. 4.2 kN across the shaft and 1.1 kN along it
on the machinery page's bearing is P = 3.947 kN, the card that page works.

## A peak value as a cited input

A peak stress, strain or displacement your solver found in a region comes back as an
input to a check, never as a replacement for one. Write it as a CSV with `case, region,
quantity, value`, in the unit system you declare.

```python
from anvilate.cae import compare_region_peak, read_region_peaks

peaks = read_region_peaks("peaks.csv", solver="your solver", version="2026.1",
                          units="N-mm", coordinate_system="basic")
compare_region_peak(peaks, region="web root", quantity="stress", case="limit",
                    estimate=bending_stress, estimate_source="Mc/I", tolerance=0.15,
                    limit=allowable, limit_source="yield over 1.25")
```

| Read | What it gives |
| --- | --- |
| The imported peak | its own verdict against `limit`, when you give one with its source |
| The hand estimate for the same region | beside it, never overwritten: the ratio, and whether they agree within your `tolerance` |
| No `case` | the case with the largest magnitude |

The spec's scenario is the test: 140 MPa against a 100 MPa hand estimate is 40% above it,
and at a 15% tolerance both are reported and the disagreement is named. Which one is
wrong is a finding for you to settle; the comparison does not pick.

## What is refused

| Refused | Because |
| --- | --- |
| Load cases whose nodes, members or supports differ | one deck holds one model; the cases differ only in their loads |
| A load case with no load | a step of nothing reads as a case that was checked |
| Two load cases with one name | each case is named after its frame |
| A released translation, in a keyword deck | its releases are rotations only; the bulk-data deck's pin flags take all six |
| A deck written to a file of the other format | `portal.inp` that holds bulk data is a deck nobody can open |
| A result file with no unit system, or one not listed | a number without its units is the error this whole handoff exists to stop |
| A result row whose value is not a finite number, or that names no case or interface | it is refused at its line, not skipped |

## How it is checked

Every deck in the tests is read back by a reader written elsewhere: **pyNastran**
(BSD-3-Clause) for bulk data and **meshio** (MIT) for the keyword format; the package
imports neither. meshio is in the dev extra. pyNastran 1.4 pins NumPy below 2, which the
geometry extra cannot share, so its read-back runs in CI's scheduled optional-adapters
job, which fails if either reader is missing. The read-back has to find:

- the node count and the coordinates in millimetres;
- the section on the right bending axis;
- each member's orientation vector, including a member rolled a quarter turn;
- the pin flags on the released end only;
- each subcase's label and applied force;
- the distributed load's card;
- a total mass equal to the frame's steel, in tonnes.

meshio 5.3 files `B33` as a three-node element. It is the two-node cubic beam, so the
test corrects that one entry rather than bending the deck to it.

## Not yet

Shell meshes, a solid's material from the declared
grade rather than stated, reading another solver's native result files (the CSV above is
the doorway for those; CalculiX 2.24's own `.frd` and `.dat` are read by `anvilate.fea`, see
below), and a fitting screen on imported cases (fastener patterns, weld groups, lifting lugs and
rolling bearings take them today).

## Solving a meshed solid with CalculiX

`anvilate.fea` runs the keyword deck above on a CalculiX the user installed and reads the
answer back. CalculiX is GPL-2.0+ and not on PyPI, so it is never installed for you:
`conda install -c conda-forge calculix=2.24`, then let Anvilate find it.

| Step | Call | What it guarantees |
| --- | --- | --- |
| Find | `find_solver(path=None)` | Looks at `path`, then `ANVILATE_CCX`, then the active conda environment, then `ccx` on the path. Runs `ccx -v` and admits only 2.24, the version whose files were read here. Records the executable's SHA-256. |
| Run | `run_deck(deck, solver=, folder=, time_s=600, memory_mb=8192, threads=1, cancel=None)` | A new or empty folder, the solver's own process group, a scrubbed environment, CPU and file-size caps (and memory where the OS enforces it: Linux, not macOS), a wall-clock limit, and a `threading.Event` to cancel. Whatever stops it kills the whole group, so nothing is left running. |
| Read | `read_results(run)` | Per case: displacement (mm), the six stress components and von Mises (MPa), and each fixed set's reaction total (N), read by the fixed columns of the CalculiX GraphiX 2.24 manual, chapter 11. |

The solver's own word is not taken for success. Seen on 2.24: `ccx -v` exits 201 having
worked, and a part with no support solves to "Job finished" with exit 0 and displacements
of 10^10 mm. A run counts only with exit 0, "Job finished", no `*ERROR` line and a result
file.

One thing to know when checking equilibrium: CalculiX's reaction total for a fixed set
leaves out load applied on that set's own nodes, because it goes straight into the support.
A pressure on `top` next to a fixed `west` therefore reports slightly less than the
pressure times the area; the difference is exactly the deck's force on the shared edge.

### Natural frequencies

Give the material a `density` and `modal_deck(mesh, material=, fixed=, modes=)` writes one
CalculiX `*FREQUENCY` step for the lowest `modes` (1 to 100). Run it with `run_deck` and
`read_modes(run)` returns the frequencies in hertz, lowest first, and each mode shape on the
mesh's nodes. A 400 x 20 x 20 mm steel bar clamped at one end rings at 102 Hz against
Euler-Bernoulli's 101.9 Hz.

### Steady heat transfer

Give the material a `conductivity` and `thermal_deck(mesh, material=, temperatures=,
fluxes=, films=, generation=)` writes one CalculiX steady heat-transfer step. Each input
names its tag and its source:

| Input | What it does | CalculiX |
| --- | --- | --- |
| `FixedTemperature(tag, temperature)` | holds the tag's nodes at a temperature | `*BOUNDARY`, dof 11 |
| `HeatFlux(tag, flux)` | heat entering through the tag, per area | `*DFLUX`, S faces |
| `Film(tag, sink, coefficient)` | convection, q = h (T - sink) | `*FILM`, F faces |
| `HeatGeneration(rate)` | heat made in every element, per volume | `*DFLUX`, BF |

At least one fixed temperature or film is needed: without one the heat has nowhere to go.
`read_temperatures(run)` returns every node's temperature in degrees Celsius, the peak, and
`.at(mesh, tag)` for the range on a tag. A tube wall with its bore at 100 °C convecting to
20 °C air lands within 0.1 K of the closed form.

### Thermal stress

Give the material an `expansion` coefficient, and `solid_deck(mesh, ...,
temperature_c=field.temperature_c, stress_free_c=20.0)` loads every case with the
temperature field a heat-transfer run read on the same mesh. The thermal strain is
`expansion * (T - stress_free_c)`, and the stresses read back include it. A case may carry
no face load, and is then loaded by the temperature alone. A steel bar heated 100 K and
held at both ends carries -E α ΔT = -240 MPa in its middle, within 2%.

### Is the answer converged?

`convergence_study(built, sizes_mm=(coarse, medium, fine), material=, fixed=, cases=,
solver=, folder=)` meshes, solves and reads the part three times and puts each case's peak
displacement and peak von Mises stress through `grid_convergence`, the GCI procedure of
Celik et al. (J. Fluids Eng. 130(7), 2008), which reproduces that paper's Table 1.

| Status | When | Means |
| --- | --- | --- |
| converged | both refinements change the peak by less than 5% | a result |
| diverging | the peak grows at both refinements, by at least 5% and more at the finer | a singularity at the reported place: a sharp corner, point load or point support has no finite stress, so read away from it |
| not converged | anything else, including a value that swings | refine further; not a result |

Checked against closed form on CalculiX 2.24: a thick tube under bore pressure matches
Lamé's hoop stress and bore growth within 0.1%, and a plate pulled from a clamp moves
within 1.3% of FL/EA.

On the plate clamped at one end and pulled at the other, the end displacement converges
(within 2% of FL/EA) while the peak stress rises 12% then 14% where the clamp meets a free
edge, and is reported as diverging there.

`soak_c=` and `stress_free_c=` hold every node of all three meshes at one temperature, in
degC, so a part soaked through at its working temperature is judged the same way. The
material must state its `expansion`. `rollers=` is `solid_deck`'s: a tag, or the edge two
tags share, held along the axes named, so a foot can slide where a clamp would hold it.
`held=`, a list of `FixedTemperature`, gives the part a field instead of a soak: on each
mesh a steady `thermal_deck` run (in `heat-1` to `heat-3`) holds each tag at its value, and
the stress run reads the field it found. The material must state its `conductivity` too.

**Worked case: a gear reducer housing.** The bearing reactions of a 16 kW, 1,500 rpm
single-stage spur reducer come from the drive-train statics (2,409 N at A, 1,204 N at D).
Each is reversed onto its bore in the end walls of a 10 mm steel housing, an `enclosure`
with `wall_holes`, which stands on a clamped foot:

| Case | Peak displacement | Peak von Mises stress |
| --- | --- | --- |
| bearings alone | 0.92 µm, converged | about 3.2 MPa, diverging at bore A's inner edge, where a uniform load meets a sharp corner |
| bearings, housing soaked at an 80 °C sump (stress-free 20 °C, α = 12e-6/K) | 0.210 mm, converged | 410 → 597 → 714 MPa at the foot's corner, not converged |
| the same, on a foot that slides (held along z, and one edge each along x and y) | 0.326 mm, converged: α ΔT r to the far corner is 0.3265 | about 3.2 MPa at bore A again |
| bearings, sliding foot, oil-wetted floor held at 80 °C and the foot at a 20 °C bedplate (`held=`) | 0.194 mm, converged | 124 → 131 → 136 MPa at a corner of the foot, not converged |

The clamped housing's soak stress is the clamp's own: a foot that cannot slide has no
finite stress at its corner, and the study reports that place rather than a figure. Let
the foot slide and the soak strains nothing, as a uniform temperature on a free body
should. The case is
`test_the_reducer_housing_carries_its_bearing_reactions_and_its_oil_heat` in
`tests/test_fea.py`.

With its cover, a 10 mm plate on the rim with the rim tied to it, the same soaked, sliding
housing is judged part by part through `product_t3_entries`: the cover passes at 0.73 MPa,
the housing's peak at bore A's edge does not settle and is named rather than judged, and
the bonded rim is stated, not passed
(`test_the_covered_reducer_housing_is_judged_part_by_part_with_its_oil_heat`). The oil's
heat is a soak, the whole housing at the sump's temperature.

As a field (`test_the_reducer_housing_under_its_oil_heat_as_a_field`), the floor wetted at
80 °C and the foot at its 20 °C bedplate, the box grows less than the soak, and the peak
sits where the hot floor's edge meets the cold bedplate across one wall: a step in
temperature over 10 mm at a corner, which does not converge and is named. Steel's
conductivity is Dlubal Software's knowledge-base rendering of EN 1993-1-2:2005 + AC:2009,
54 − 3.3·10⁻² θ W/(m·K), cited to no clause; with held temperatures alone the field does
not depend on it. Heat lost to the air would: a film coefficient, cited, is the open input.

### From a spec: the T3 tier

A Design Spec (1.25.0 on) says where the part is held and which way each load pushes:

```yaml
element_type: base_plate          # the part is built from its audited pattern
supports: [{tag: west}]           # each tag held fixed in all three translations
load_cases:
  - {name: tip, kind: static, applied_to: east, force: {magnitude: 50, unit: kN},
     direction: [0, 0, -1]}       # the force, spread evenly over the east face
acceptance: {tiers: [T3_fea], max_displacement: {magnitude: 10, unit: mm}}
```

The `run_fea_validation` MCP task (or `anvilate.fea.t3_entries(spec, folder=)`) builds the
part, meshes and solves it three times, and puts two entries per case on the card:

| Entry | Judged against | When it is not evaluated |
| --- | --- | --- |
| `T3 FEA displacement, <case>` | `acceptance.max_displacement` | not converged, or no limit declared |
| `T3 FEA von Mises stress, <case>` | the material's yield over `constraints.min_safety_factor` | not converged, or diverging (a singularity, named at its place) |
| `T3 FEA first natural frequency` (Design Spec 1.26.0 on, one per spec) | `acceptance.min_frequency`, in cycles per time (`Hz`, `1/min`; `rpm` is refused, since pint would read it 2π high) | not converged; needs no load case |

The value judged is the larger of the finest mesh's and the extrapolated one; for the
frequency, the lower, since a coarse mesh is too stiff and rings high. Held on its west
face, the same base plate rings at 231.9 Hz, 2.4% above beam theory's 226.5 Hz (the 240 mm
width stiffens it through Poisson's ratio), so it passes a 150 Hz floor and fails a 300 Hz
one. The modal runs sit beside the static ones as `modal-1` to `modal-3`. A spec with
no supports, a case with no direction, a remote-mass case, a missing solver or mesher, or a
tag the built part does not have, each gets an entry saying so. That base plate's tip moves
6.9 mm (beam theory gives 7.2 mm, a little more because it ignores the clamp's stiffening),
converged, so it passes against 10 mm and fails against 5 mm. Its peak stress sits on the
clamped edge and is still moving at the third mesh, so it is reported as not converged.

Not yet: the box does not stop the solver opening a socket or reading files (it caps
consumption, it is not a boundary against a native program); recording the run in the
evidence bundle, and stress read off away from a singularity, are the next tasks of
`add-local-fea`.
