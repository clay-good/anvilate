# Design-space exploration

**A sweep, not an optimiser.** Every point is evaluated by the same closed-form,
citation-carrying checks as a single screen; the front is the exact non-dominated set of
those points. Nothing here is heuristic, nothing is surrogate-modelled, and the word
"optimal" appears nowhere in its output — a front is the best of what was evaluated, and
when the budget cut the sweep short it says so.

Anvilate answers "does this design pass?". This answers "what is the lightest one that
does?"

```python
from anvilate.explore import Objective, Parameter, Study, StudyEvaluation, run_study

study = Study(
    name="cantilever bracket",
    parameters=(
        Parameter(name="height", low=20.0, high=60.0, unit="mm", steps=9),
        Parameter(name="thickness", low=4.0, high=12.0, unit="mm", steps=9),
    ),
    objectives=(Objective(name="mass"), Objective(name="height")),
)
result = run_study(study, evaluate)   # evaluate: params -> StudyEvaluation
print(result.summary())
# cantilever bracket: 81 of 81 points evaluated (100%, complete), 26 feasible, 5 on the front
```

## The three ways a sweep lies

A 400 mm steel bracket carrying 1.2 kN, screened for bending yield at SF 1.5 and a 2.0 mm
tip deflection. Eighty-one designs, evaluated in milliseconds.

**0. A point that passes on paper may not pass.** `DesignPoint.fragile` marks a feasible
point whose own declared input scatter fails it materially often, and `StudyResult.fragile`
collects them. A front sits at the edge of feasibility, which is where fragility lives, so
these are disproportionately the designs a sweep hands back — and the summary says how many
there are rather than leaving "lightest passing design" to mean "lightest design that
passes on paper".

**1. The lightest design is not the lightest design.** The lightest thing in the box is
0.251 kg and it fails bending. The lightest one that *works* is 0.942 kg — **3.75×
heavier**. Feasibility is decided by the scorecard, and a point that did not pass is
never on the front. `best("mass")` returns the lightest *passing* design, or `None` when
nothing passed, which is a different answer from the lightest evaluated one.

`NOT_EVALUATED` is not feasible either. A design whose governing check could not run has
not been shown to work, and a front is the best thing that works — not the best thing
nobody disproved.

**2. A front over the survivors looks like the whole space.** Fifty-five of the
eighty-one points are infeasible. They are kept and labelled, each naming the check that
stopped it, because the shape of the infeasible region is usually the more useful half of
a sweep — it is what tells you which way to move.

**3. A truncated sweep still reports a front.** Cap the budget at 20 points and the
result is `provisional`, reports 25% coverage, and finds **zero feasible designs** —
because a grid walks its first parameter slowest, so those 20 points are the two
shallowest height rows plus a slice of the third, and every one of them fails.

| 20-point budget | Feasible found | `best("mass")` |
| --- | --- | --- |
| Grid | 0 | `None` |
| Halton | 7 | 1.097 kg |

That table is the entire argument for a low-discrepancy sequence: below the full grid,
*where* the points go decides whether the feasible region is found at all.

See [`examples/lightest_passing_bracket.py`](../examples/lightest_passing_bracket.py).

## Halton, not Sobol

`SamplingStrategy.HALTON` is the radical inverse of the point index in one prime base per
dimension — base 2 gives 1/2, 1/4, 3/4, 1/8, 5/8 and base 3 gives 1/3, 2/3, 1/9. It is
elementary enough to check by hand, and the test suite does exactly that.

Sobol is the better sequence and it is not here, because it needs published direction
numbers per dimension and reproducing those from memory is the kind of guess this
library's citation contract exists to prevent. Halton also degrades above about eight
dimensions, where the high prime bases correlate and the points stripe rather than fill;
past eight it raises and names the grid instead.

**A Halton sweep is always provisional**, however many points it takes. It samples the box
continuously and visits neither bound on any axis, so evaluating a grid's worth of points
is not evaluating the grid — and for a Halton study `coverage` is a *budget* ratio rather
than a coverage claim. Only an untruncated grid sweep reports `complete`.

Neither sampler uses random state. Both are pure functions of the study declaration, so a
study re-run returns the identical set in the identical order and the whole sweep fits in
an evidence bundle.

## The agent may propose the study; it may not supply a number

A model is well placed to say *which* parameters are worth sweeping, over what bounds,
against what objectives — that is a framing judgement, and a wrong one costs compute
rather than correctness. Every objective value comes from the caller's deterministic
evaluator. A non-finite one is refused rather than sorted, because NaN compares False
against everything: it would neither dominate nor be dominated, and would sit on the
front for a reason that is not a reason.

## Tiered evaluation: don't mesh a design a wall thickness already ruled out

A study spends almost all of its time in the evaluator, and most candidates are refuted by
something cheap. `anvilate.explore.tiered_evaluator` turns several evaluators into one that
runs them **cheapest first and stops at the first whose scorecard does not pass**:

```python
from anvilate.explore import tiered_evaluator

evaluate = tiered_evaluator([
    ("geometry", screen_geometry),   # cheap: walls, clearances, mass budget
    ("closed form", screen_checks),  # the T1 analytical library
    ("mesh", run_fea),               # expensive, and most points never reach it
])
```

Every point's record says which tiers ran — `StudyEvaluation.tiers`, carried onto
`DesignPoint.tiers` and `SearchPoint.tiers` — so the saving is visible rather than claimed:
a point whose tuple is one name long is one the expensive tiers never saw.

Three things it is careful about. **The order is your claim, not a measurement**: nothing
here knows what an evaluator costs, so a list in the wrong order is still correct, just not
quick. **Every tier returns the objectives**, because a point refuted at the first tier still
has to be placed, and a later tier may refine an estimate an earlier one made. And a tier
that comes back `NOT_EVALUATED` stops the chain exactly as a `FAIL` does — a design whose
cheap check could not run has not earned an expensive one.

## The evaluation cache: a design is measured once

A search revisits designs — a pattern step comes back onto a point it left, a local
refinement shrinks around one it has already measured, a start design is often evaluated
again as the first offspring. `anvilate.explore.EvaluationCache` wraps the evaluator and
answers those from its own record:

```python
from anvilate.explore import EvaluationCache

cached = EvaluationCache(evaluate)
result = run_search(study, cached)
cached.hits, cached.misses      # what it saved, and over how many designs
```

The key is the design's **content**: the sorted `(name, value)` pairs, each float at full
precision. Full precision is deliberate — 3.0 and 3.0000000000000004 are different designs
and must not share an answer, because a refinement that has walked a ten-thousandth of a
millimetre has walked somewhere, and a rounded key would return the verdict from where it
started, exactly where a search is most sensitive.

Pass `store=` a mapping and the record lives there instead, which is how a cache outlives a
run or is shared with a solver's own result store. A hit still produces a point, so nothing
about the budget or the record changes — only how long it takes.

One thing it cannot check for you: it caches what the evaluator **returned**, not whether
that was right. An evaluator that is not a pure function of its design — one reading a file
that changes, or a clock — must not be wrapped.

## Search: the best design found under a budget

When the box is too big to sweep, `anvilate.search.run_search` spends the budget where it
matters, on the same evaluator a sweep uses (the objective, and a scorecard that decides
feasibility):

```python
from anvilate.search import SearchStudy, SearchVariable, VariableKind, run_search

study = SearchStudy(name="speed reducer", objective="weight", seed=7, evaluations=4000,
                    variables=(SearchVariable(name="x3", kind=VariableKind.INTEGER,
                                              low=17, high=28), ...))
result = run_search(study, evaluate, starts=[base_design, repaired_design])
print(result)   # the best design found under the stated budget (4000 evaluations), ...

# A slow evaluator rations time rather than evaluations. `clock` is a parameter so a test
# can drive it: a time budget asserted against the real clock measures the machine.
timed = run_search(study.model_copy(update={"seconds": 120.0}), evaluate)
print(timed.timed_out, timed.label)
```

| Rule | What it means |
| --- | --- |
| Variables | continuous between bounds, integer between whole-number bounds, or a choice from a list that names its source; an unsourced list ("7.3 mm") is refused |
| Bundled tables | `table_choice("bore", table="bearings", field="bore")` binds a choice to a bundled table (`bearings`: ISO 15 bore, outer diameter, width; `nema_frames`: faceplate, bolt spacing, pilot; `gear_modules`: ISO 54:1996 Table 1, both series, where the row the standard says to avoid says so in its own citation), cited to the table's dataset record; the result names the rows that hold the chosen value (`bore = 25: 6805, 6005, 6205, 6305`) |
| Strategy | `evolutionary` (seeded differential evolution over the whole box, feasibility first), `local` (a compass refinement of continuous variables from a declared `start`), or `sweep` (the full-factorial product of each variable's declared steps, in declared order). A sweep over a continuous variable with no `step` is refused: the 1% default the neighborhood check moves by is a step for moving, not a grid anybody asked for |
| A covered grid | a sweep that reaches the end of its grid within the budget sets `exhaustive`, and says so in the label: *and the whole declared grid was evaluated*. It is a claim about the study, not the design space -- the grid is as fine as the steps the document declared. A sweep the budget cut short claims nothing: it is a search that happened to enumerate |
| Two budgets | `evaluations` is how many designs the search may evaluate; `seconds` is an optional wall-clock budget, for a study whose evaluator is slow enough that a count is not what the caller is rationing. Both bound the SEARCH: each is read between batches, never inside one -- an evaluation already running belongs to your own function and this library does not interrupt it -- and the neighborhood check runs afterwards whatever the clock says, because a best design nobody checked would be reported *not locally confirmed*, a claim about the design rather than about the budget |
| Which budget stopped it | `timed_out` and `exhausted`, and the label says it in words where it means the search had more to do: *stopped by its wall-clock budget*, *stopped by its evaluation budget before the end of the grid*, *stopped by its evaluation budget while still refining*. An evolutionary search spending its whole budget is that search working as asked, so it says nothing. A study with no `seconds` never reads the clock at all, and records identically to one run before the field existed |
| A budget in solves | `solver_runs`, for a study with FEA in the loop, where a solve is the cost. Your evaluator says how many it ran (`StudyEvaluation.solver_runs`; `tiered_evaluator` adds up the tiers that ran, so a design a cheap tier refuted costs none). It is read between batches like the clock, so a batch already started can pass it by its own size, and the neighborhood check is not counted. `out_of_solver_runs` says it stopped the search, and the label says *stopped by its solver-run budget*. Each point records its own `solver_runs`, left out when zero |
| Determinism | every candidate of a generation is drawn before any is evaluated, and results are committed in draw order, so one worker and four record the same points; another seed records other ones |
| Feasibility | the scorecard's: a check that failed or did not run makes a point infeasible, and infeasible points are ranked by how far their safety factors fall short |
| Starts | `starts` are evaluated first: the base design, and the design its inverse repairs propose |
| Result | `BEST_FOUND`, never "optimal": every neighbor (a declared step either way, an integer by one, a choice to its adjacent entries) is evaluated for real, and a feasible better one is named and the result labeled *not locally confirmed* |

A result is a proposed edit, never an applied one. `search_diff(result, base_values)` names
each variable (by its path in the Design Spec, such as `element_params.thickness`) with its
base and found value; `apply_search_diff(document, diff)` returns the edited document,
keeping each quantity's unit, and appends to its `study_derived` the study, the seed, the
digest of the search record and the paths it changed, so a value a study chose never reads
as one the engineer stated.

From the shell, a study document names the spec it varies, and `anvilate study` runs it
through the same checks `anvilate check` runs:

```yaml
anvilate_study: 1
spec: padeye.spec.yaml          # relative to this file
name: lighter lug
objective: element_params.thickness
seed: 7
evaluations: 40
variables:
  - {name: element_params.thickness, low: 8, high: 30}
  - {name: element_params.hole_diameter, table: bearings, field: outer_diameter}
```

`strategy: sweep` asks the same document for the grid instead of a search, with a `step` on
every continuous variable. Note the two words: a `Parameter`'s `steps`, above, is how many
values a sweep of a design *space* takes across the range, and a search variable's `step` is
the size of one. A study document that writes `steps` is refused, and told which is which
rather than which is misspelled (`{name: element_params.thickness, low: 8, high: 30, step: 2}`).
Twelve points over two variables is a sweep worth running; the same document at four
variables is not, and the budget says so rather than the reader guessing.

```text
anvilate study lighter-lug.study.yaml --output studies/
```

A long study says where it is while it runs, one line per batch to stderr — `[2000/4000]
lighter lug: best 12.6`, the count padded to the budget's width so the text beside it keeps
its column — and Ctrl-C ends it at the next batch boundary rather than
throwing the run away: the best design reached is reported, `interrupted` is true on the
JSON document and the summary, the label says *stopped because the caller asked it to*, and
the exit code is 130. A second Ctrl-C interrupts as it always did. `run_search` takes the
same two hooks as plain parameters, for a caller that is not the shell: `progress=` is
called after every batch with a `SearchProgress` (evaluations against the budget, points
evaluated, best objective so far), and `stop=` is read between batches, where the
wall-clock budget is read and for the same reason — an evaluation already running belongs
to the caller's own function. A search stopped this way runs its seeds and first batch
whatever `stop` says, because "no feasible design found" is a claim about the design space
and must not be printed for a caller that changed its mind, and it still checks the
neighbors of the best it found, because *not locally confirmed* is a claim about the design
and not about why the search stopped.

It prints the result and the edit it proposes (`element_params.thickness: 20 -> 12.1`), and
writes every point evaluated to `studies/` when asked. The spec is not changed. Over MCP,
`run_study` takes a `run_validation` subject and the same study (without `spec`, which is
the subject's), spends at most 2,000 evaluations per call, and returns a bounded summary
([study-summary 1.3.0](api/schemas/study-summary.schema.json)) with the record written to
the output folder. A candidate
the spec's own validators refuse is infeasible, naming the refusal. Exit 0 when a feasible
design was found, 1 when none was, 3 for a study or spec it cannot read.

The search is held against a published benchmark: the Golinski speed reducer, as Cagnina,
Esquivel and Coello Coello (Informatica 32, 2008) state it, with the pinion's teeth an
integer. With seed 7 and 4,000 evaluations it lands within 0.05% of the published best
weight, 2,996.348165, and every point it reports as feasible satisfies all eleven
constraints. A second, from the same paper, holds the choice variables: the pressure vessel,
whose shell and head thicknesses are stocked plate (multiples of 0.0625 in), lands on the
published best cost, 6,059.714335, to within 0.01%, every candidate taking a stocked
thickness.

## A worked study: the lightest reducer that passes is heavier than the drawing

[`examples/reducer_mass_study.py`](../examples/reducer_mass_study.py) runs the two tiers and
the search over one real gearbox: a 16 kW, 1,500 rpm single-stage spur reducer, 20 teeth
into 60, whose drawing says module 3 mm, a 28 mm pinion shaft and a 40 mm face. The study
minimises the rotating steel — two solid gear blanks and the pinion shaft — over those three
numbers, with the mesh screen as the cheap tier and the shaft statics as the expensive one.

At a required factor of 1.50 the drawing fails, on surface pitting at 1.29, while tooth
bending, the contact ratio, the undercut limit and all three shaft entries pass. The
lightest design the search confirms is **heavier**: 12.87 kg against the drawing's 10.06 kg,
at module 2.67 mm, a 24.73 mm shaft and a 68.10 mm face, with pitting exactly on its limit
at 1.50 and the shaft's twist next at 1.52.

Two things the study says that a single screened design does not. The margin is bought with
face width rather than module, because blank mass grows with the square of the module and
only the first power of the face — and the face stops short of its 80 mm bay because the
twist takes over there. And "make it lighter" had no answer: the lighter design on the
drawing is not a design, it is one that fails pitting by 14%. A search that came back with
something lighter than a failing design would be reporting a screen it had got through, not
a design.

Then the housing each design needs, where a solver is installed: bores 40 module apart, each
the ISO 15 62-series bearing its shaft takes, under that design's own bearing reactions, meshed
three times and solved. The converged peak deflection is 0.944 µm for the drawing and 0.966 µm
for the answer, against the 10 µm the study allows a seat. The housing does not bind, so it is
checked on the answer rather than solved at each of the search's 1,600 points.

Out of scope: topology optimisation, FEA in the loop, surrogate models, and Bayesian
optimisation. When an evaluation costs microseconds, an exhaustive seeded sweep with
exact sorting is faster than the machinery for avoiding one, and a seeded search is the
step beyond it.
