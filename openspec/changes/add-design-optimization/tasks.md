# Tasks: Design optimization

Phase 1 needs nothing new beyond pymoo. Phase 2 needs `add-local-fea`. Phase 3 is
independent and optional.

## 1. Search over closed-form checks

- [x] 1.1 Study schema: `search` strategy beside `sweep`; continuous, integer and choice
      variables; budgets in evaluations, solver runs and wall-clock
      (`SearchStudy`: the three variable kinds, an evaluation budget, and `sweep` beside
      `evolutionary` and `local` -- the full-factorial grid of the declared steps, which
      sets `exhaustive` when it covers it, so one study document asks for either. A sweep
      over a continuous variable with no declared step is refused. THE WALL-CLOCK BUDGET
      SHIPS: `SearchStudy.seconds`, bounded at a day, declarable in a study document so the
      CLI and `run_study` reach it too, read between batches and never inside one -- an
      evaluation already running belongs to the caller's function. The neighborhood check
      runs afterwards whatever the clock says, on the same rule the evaluation budget
      already follows, because a best design nobody checked would be labelled "not locally
      confirmed", which is a claim about the design and not about the budget. `timed_out`
      sits beside `exhausted` in the result and in study-summary 1.2.0, and the label says
      which budget cut the search short -- but only where that means the search had more to
      do, since an evolutionary search spending its whole budget is that search working as
      asked. `run_search` takes its `clock`, because a time budget asserted against the
      real clock is a test of the machine and cannot say where the search stopped. The
      solver-run budget ships, 2026-12-15: an evaluator reports `StudyEvaluation.solver_runs`
      (a tiered one sums the tiers that ran), `SearchStudy.solver_runs` bounds the search
      between batches like the clock, each point records its solves, and
      `out_of_solver_runs` reaches the result, the label and study-summary 1.4.0)
- [ ] 1.2 Choice variables bound to bundled tables (preferred modules, stock thickness,
      bearing series, motor frames); refusal of unsourced values
      (`table_choice` over the bearing, NEMA frame and **gear module** tables, rows cited;
      unsourced values refused. The modules are ISO 54:1996 Table 1, both series, read
      2026-12-08 from the publisher's preview; `standards.next_preferred_module` rounds a
      sizing calculation up to one. No stock-thickness table is bundled yet: the free
      sources found give a maker's stock list, not a standard's)
- [x] 1.3 Seeded evolutionary search (pymoo, optional extra) and local refinement (SciPy
      COBYQA); deterministic commit order under parallel evaluation
      (`anvilate.search`: differential evolution and a compass refinement in pure Python,
      so no new dependency; one worker and four record the same points)
- [x] 1.4 Inverse-seeded starting points (`starts`, evaluated first; the caller passes
      the base and the repaired design)
- [x] 1.5 Neighborhood check and the "not locally confirmed" label
- [x] 1.6 Result as a spec diff; provenance on apply (`search_diff`, `apply_search_diff`;
      Design Spec 1.24.0 `study_derived`)
- [x] 1.7 Golinski speed-reducer regression from the published definition; a second
      mixed-variable benchmark
      (both from Cagnina et al., Informatica 32, 2008: the speed reducer within 0.05% of
      its published best, and the pressure vessel with stocked plate thicknesses as a
      sourced choice, within 0.01%)

## 2. Search with FEA in the loop

- [x] 2.1 Tiered evaluation, cheapest first; per-point record of tiers run
      (`explore.tiered_evaluator` composes several evaluators into the one callable a sweep
      or a search already takes, running them in the caller's order and stopping at the
      first whose scorecard does not pass. The tiers that ran reach `StudyEvaluation.tiers`
      and from there `DesignPoint.tiers` and `SearchPoint.tiers`, so the saving is visible.
      A `NOT_EVALUATED` tier stops the chain as a `FAIL` does; every tier returns the
      objectives, since a point refuted first still has to be placed, and a later tier may
      refine an earlier estimate)
- [x] 2.2 Content-digest evaluation cache, shared with `add-local-fea`'s result store
      (`explore.EvaluationCache` wraps an evaluator and is itself callable, so it goes
      straight where one is expected. The key is the sorted `(name, value)` pairs with each
      float at full precision — 3,0 and 3,0000000000000004 are different designs and must
      not share an answer. `store=` takes the caller's own mapping, which is the seam the
      FEA result store plugs into when it exists; `hits`/`misses` say what it saved)
- [ ] 2.3 One MCP tool and one CLI command; task with progress and cancellation
      (`anvilate study` and the `run_study` MCP tool over a screened subject, study-summary
      1.3.0. Progress and cancellation are built where a caller can use them today:
      `run_search` takes `progress=`, reported from the one funnel every strategy's batch
      passes through, and `stop=`, read between batches beside the wall-clock budget;
      `anvilate study` prints a line per batch and turns the first Ctrl-C into a request to
      stop, reporting the best design reached with `interrupted` true and exit 130 rather
      than throwing the run away. What is left is the MCP half: `run_study` is synchronous
      at up to 2,000 evaluations per call, and serving it over the Tasks transport would
      change what a Tasks-capable client receives for a call it makes today, which is a
      published-contract decision and not an implementation one. The seam it needs is now
      in place, so that decision is all it waits on besides FEA-length studies)
- [x] 2.4 Worked study: the gear reducer, mass under drive-train checks and housing FEA
      (the drive-train half ships as `examples/reducer_mass_study.py`: a 16 kW single-stage
      spur reducer whose rotating mass is minimised over module, pinion-shaft diameter and
      face width, through `tiered_evaluator` — the mesh screen first, the shaft statics
      second — and `run_search`. The answer is the one worth having: the drawing fails
      surface pitting at 1.29 against a wanted 1.50, and the lightest design the search
      confirms is heavier than it, 12.87 kg against 10.06 kg. The housing FEA half,
      2026-12-15: each design gets the housing its own gears need -- bores 40 module apart,
      each the ISO 15 62-series bearing its shaft takes -- under its own bearing reactions,
      meshed three times and solved; the converged peak deflection is 0.944 um for the
      drawing and 0.966 um for the answer, against the study's 10 um seat limit. The
      housing does not bind, so it is checked on the answer rather than solved at each of
      the search's points; it runs where a solver is installed and says so where not)

## 3. Topology seeds (optional)

- [x] 3.1 Evaluate dl4to4ocp (MIT) and DL4TO (Apache-2.0) as an optional extra on
      build123d solids; record the license review
      (evaluated 2026-12-09, recorded in `docs/research/2026-12-09-topology-seed-libraries.md`
      and in design.md's table. NO EXTRA IS ADDED, and the licence review is not what
      decided it: all three candidates are permissive and compatible, and each fails on its
      install metadata instead. DL4TO is not a release -- version 0.0.1, no tags, git-only,
      unpinned torch, and a requirements.txt that is a conda environment export. dl4to4ocp
      declares `requires-python = ">=3.14,<3.15"`, one minor version against this library's
      >=3.11 and a CI that runs 3.11 and 3.14, and it vendors DL4TO rather than depending
      on it. PyTopo3D is the one real release -- on PyPI, MIT, py3-none-any, no PyTorch --
      and it requires pypardiso, which requires mkl, which publishes NO arm64 wheel in any
      version and no macOS wheel since 2023.2.2, so the graph has no solution on this
      project's own development platform. Read from the PyPI metadata of pytopo3d,
      pypardiso and mkl on 2026-12-09; an install was not attempted. What would change the
      answer is listed in the note, and the first item is one line in PyTopo3D's own
      pyproject.toml.)
- [ ] 3.2 Seed output: density field, picture, labeled mesh; export refusal as a part
      (waits on 3.1 finding a library that installs. Not blocked on design: design.md
      already settles that turning a density field into a B-rep is an open research
      problem, so a seed is never a part, and that holds whatever produces the field)
- [ ] 3.3 A docs page: what a seed is, and why it is not a part
      (waits on 3.2. The research note written for 3.1 is the evaluation, not this page)
