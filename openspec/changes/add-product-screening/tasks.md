# Tasks: Product screening

Depends on `add-product-structure`, `add-interface-contracts`, `add-purchased-components`;
reuses performance budgets, constraint topology, keepouts and the check dependency graph.

## 1. Load path

- [x] 1.1 Product loads and accelerations on items and interfaces
      (a load names one `item` or one `at` of `item.interface`, at document schema 1.20.0.
      On an item it acts at the middle of it; at an interface it acts where that interface
      is — the centre of its face, or on its axis — which is a different moment about
      whatever the item rests on and so a different share on each support. The interface is
      resolved at parse, and each body's load-path entry now names what arrived on it
      directly and where from. A vertical and a **lateral** acceleration were already built)
- [x] 1.2 Rigid-body equilibrium over determinate paths; connection forces with their
      equilibrium
- [x] 1.3 Indeterminacy named with redundant connections; downstream not evaluated;
      declared splits accepted with basis
- [x] 1.4 Part screens fed interface loads as dependent entries
      (a caster's and a linear guide's rating read their load-path entry, and a rolling
      bearing's now does too, at document schema 1.21.0: `screening.mountings` says which
      axis an item is mounted on, so the path's vertical force is known to be a RADIAL load
      on a horizontal axis — fed as the equivalent load — and on a vertical one it is a
      thrust, reported not evaluated because combining it needs X and Y factors this does
      not derive. A bearing with no mounting is not screened on a direction nobody stated;
      an envelope is a box and a box has no axis. Being fed is not a verdict: a rating life
      still wants the speed and the life, and the entry now asks for those rather than
      saying the product states no load.

      The question "which catalog parts are still not fed?" is now answered by a gate rather
      than by reading the two feeding tables: a census over `FAMILY_RATINGS` requires every
      family whose rating reads a force to be in `_PATH_RATED`, in `_AXIS_RATED`, or in a
      list of stated exemptions. It found exactly one unfed family, **gas_spring**, and that
      one is a decision rather than a gap — a gas spring's rating is its force along its own
      axis and no document says which way the spring points, so the vertical path force is
      not the number its rating rates. Reusing `screening.mountings.axis` was rejected:
      that field means the axis a bearing turns about, and one field with two meanings per
      family stops being readable. The gate reads both directions, so an exemption whose
      family is renamed, stops reading a force, or becomes fed fails too, and a third test
      adds a force-reading family to prove the census refuses it.

      That gas spring is now fed too, at document schema 1.25.0. `screening.lines_of_action`
      declares the line a two-force item acts along, as any non-zero vector — only the
      direction is read, so `[0, 0, 1]` and `[0, 0, 250]` are the same declaration and so is
      a direction and its negative. A gas spring is pin-ended at both ends by construction,
      so it is a two-force member and the force in it acts along that line, which is what its
      rating rates. Equilibrium then **divides**: the axial force is the vertical share over
      the vertical component of the unit line, because only the vertical part of the axial
      force does the carrying. Upright the two are the same number; at 60° from vertical the
      spring carries twice what it is handed. Projecting the share onto the line instead
      would have reported half and passed a demand smaller than the real one, which is the
      mistake this field exists to prevent — and it is the mistake a `Literal["x","y","z"]`
      would have left unreachable, since the case a gas spring is bought for is assisting a
      lid and a lid spring is inclined. A line lying in the horizontal plane carries no part
      of a vertical load, so that is reported not evaluated rather than divided by zero: the
      declaration and the path disagree, and which of them is wrong is not the screen's call.
      A zero vector is refused; an infinite or undefined component already was, by the
      document's own guard, so the field's validator does not claim it a second time.

      The exemption ledger is now **empty**, and the census is a ratchet with the cap written
      down: every force-reading family in the registry is fed. Emptying it took the gate's
      second half with it, so the four ways an exemption rots are now a function run against
      entries built to rot rather than a loop over nothing)

- [x] 1.5 These checks reach a user and an agent
      (`product_screening` was called from tests and nothing else: no shipped surface ran
      it, so the mass roll-up, clearances, load path, mobility, cost and every drive-train
      check were reachable from Python and nowhere else. `anvilate check` now prints them
      under the item tree and takes the worse of the two verdicts; `build_combination` over
      MCP returns them as `whole_product` beside `next` and `journey`, and one card carries
      both halves for the verdict and the journey, at cli-output 1.79.0)

## 2. Roll-ups

- [x] 2.1 Mass, center of mass, inertia per node with basis per contribution
- [x] 2.2 Mass and CG limits through the budget mechanism; tip-over angle entry
      (the mass limit is a budget over the bodies with growth by maturity; the CG height
      is a weighted mean, so it is a direct limit, not a budget)
- [x] 2.3 Cost roll-up; incomplete totals labeled

## 3. Geometry across items

- [x] 3.1 Pairwise minimum clearance with location; swept clearance over joint ranges
- [x] 3.2 Cross-item 1D tolerance chains (worst-case, RSS, seeded Monte Carlo)
- [x] 3.3 Thermal mismatch across dissimilar connections

## 4. Mechanism and economy

- [x] 4.1 Grübler–Kutzbach count with axis caveats
- [x] 4.2 Part count, unique fasteners, tool count, merge candidates (advisory)
      (all four. Part count, bought designations and merge candidates were already built;
      `screening.fasteners` at product document schema 1.24.0 adds the hardware, since no
      body in the tree can stand for a screw — it is not an instance and holds no
      interface, so nothing in the assembly says how many there are. Each line is a
      designation, how many, and the tool that drives it, and `economy` reports the
      variety and the tool count separately because they move independently: two lengths
      of one socket cap are two line items and one key, and a countersunk cap of the SAME
      thread is a second key at 3 mm rather than 4 mm. The tool is declared for exactly
      that reason — a thread size does not say which key, and reading one off it would be
      inventing a number the designation does not carry. A product that declares nothing
      reports empty and says so rather than reporting zero fasteners)
- [x] 4.3 A docs page for product screening: each check, its method and its citation
- [x] 4.4 Mass maturity (estimated, calculated, measured) and growth allowance per
      maturity; budgets on predicted mass
