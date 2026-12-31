"""Search: the best design found under a stated budget, never "the optimum".

A sweep (:mod:`anvilate.explore`) evaluates a grid or a low-discrepancy sample and draws the
exact front over what it saw. A search spends the same kind of budget where it matters: a
seeded evolutionary search over mixed variables, or a derivative-free local refinement from
a declared start. It keeps every rule a sweep keeps:

- **Feasibility is the scorecard's.** The caller's evaluator returns the objective and a
  card; a card that does not pass is infeasible, and a check that did not run counts as not
  passing. Nothing here estimates a value.
- **The same study, seed and code give the same points in the same order**, on one worker
  or several: every candidate of a generation is drawn before any is evaluated, and results
  are committed in draw order.
- **Every evaluated point is recorded**, feasible or not, with what stopped it.

The result is the best feasible design found, and it is checked: each variable is moved a
declared step either way (a choice to its adjacent table entries) and every neighbor is
evaluated for real. A feasible neighbor that is better is named, and the result is then
labeled *not locally confirmed*. The word "optimal" appears nowhere in what this returns.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from enum import StrEnum
from itertools import islice, product
from math import isfinite
from time import monotonic
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ._models import FrozenMap, Named, Provenance, StatableModel
from .explore import ObjectiveSense, StudyEvaluation
from .refusal import RefusalError, Remedy
from .scorecard import CheckStatus, Scorecard

__all__ = [
    "VariableKind",
    "SearchStrategy",
    "SearchVariable",
    "SearchStudy",
    "SearchPoint",
    "SearchProgress",
    "SearchResult",
    "BEST_FOUND",
    "run_search",
    "violation",
    "SearchDiff",
    "TABLES",
    "table_choice",
    "study_from_document",
    "StudyChangeRow",
    "StudySummary",
    "summarize",
    "spec_evaluator",
    "search_diff",
    "apply_search_diff",
]

_SOURCE = "the search study: its variables, objective, strategy, seed and budget"

#: What a search result is called, wherever it is rendered.
BEST_FOUND = "the best design found under the stated budget"

# Differential evolution's two constants, fixed so a study's seed alone decides its points.
_WEIGHT, _CROSSOVER = 0.5, 0.9


class _Stream:
    """SplitMix64 (Steele, Lea and Flood, 2014): a seeded stream of 64-bit integers.

    Written out rather than taken from :mod:`random`, whose ``sample`` and ``randrange``
    algorithms have changed between Python releases: the same study and seed must give the
    same points on every interpreter this package supports, not only on the one it ran on.
    """

    _MASK = (1 << 64) - 1

    def __init__(self, seed: int) -> None:
        self._state = seed & self._MASK

    def _next(self) -> int:
        self._state = (self._state + 0x9E3779B97F4A7C15) & self._MASK
        z = self._state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & self._MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & self._MASK
        return z ^ (z >> 31)

    def unit(self) -> float:
        """A float in [0, 1), from the top 53 bits."""
        return (self._next() >> 11) / float(1 << 53)

    def below(self, n: int) -> int:
        """An integer in [0, n), by rejection so every value is equally likely."""
        limit = (1 << 64) - ((1 << 64) % n)
        while True:
            drawn = self._next()
            if drawn < limit:
                return drawn % n

    def distinct(self, pool: Sequence[int], k: int) -> list[int]:
        """``k`` distinct members of ``pool``, by a partial Fisher-Yates shuffle."""
        items = list(pool)
        for i in range(k):
            j = i + self.below(len(items) - i)
            items[i], items[j] = items[j], items[i]
        return items[:k]


class _SearchInputError(RefusalError, ValueError):
    """A search input that cannot be used without correction."""


def _refuse(message: str, *, subject: str) -> _SearchInputError:
    return _SearchInputError(
        message, remedies=(Remedy(action="replace", subject=subject, source=_SOURCE),)
    )


class VariableKind(StrEnum):
    """What values a variable takes."""

    CONTINUOUS = "continuous"
    INTEGER = "integer"
    CHOICE = "choice"


class SearchStrategy(StrEnum):
    """How the search moves: a population, a refinement from a start, or the whole grid.

    :attr:`SWEEP` is the full-factorial product of each variable's declared steps, in
    declared order, evaluated until the grid is covered or the budget runs out. It is the
    honest strategy for a small box: nothing is drawn, nothing is random, and when the grid
    fits the budget the result is not "the best found by a search" but the best of every
    design the study declared. :mod:`anvilate.explore` sweeps a *space* this way for a
    multi-objective front; this sweeps the study's own variables, so one document can ask
    for either without being rewritten.
    """

    EVOLUTIONARY = "evolutionary"
    LOCAL = "local"
    SWEEP = "sweep"


class SearchVariable(StatableModel):
    """One variable: continuous or integer between bounds, or a choice from a sourced list.

    A choice takes only the values its list holds, and the list must say where it comes
    from (``source``), so an invented stock size cannot enter a design. ``step`` is how far
    the neighborhood check moves a continuous variable either way; it defaults to 1% of the
    range. An integer moves by one, a choice to its adjacent entries.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: Named
    kind: VariableKind = VariableKind.CONTINUOUS
    low: float | None = None
    high: float | None = None
    choices: tuple[float, ...] = ()
    source: Provenance | None = None
    step: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    # For a choice read from a bundled table: the table rows each choice comes from, in
    # the same order as ``choices``, so a result can cite the row it chose.
    rows: tuple[Named, ...] = ()

    @model_validator(mode="after")
    def _well_formed(self) -> SearchVariable:
        if self.kind is VariableKind.CHOICE:
            if len(self.choices) < 2 or any(not isfinite(c) for c in self.choices):
                raise _refuse(f"{self.name}: a choice needs at least two finite values",
                              subject="choices")  # fmt: skip
            if list(self.choices) != sorted(set(self.choices)):
                raise _refuse(f"{self.name}: list the choices once each, in increasing order, "
                              "so adjacent entries are neighbors", subject="choices")  # fmt: skip
            if self.source is None:
                raise _refuse(
                    f"{self.name}: the choices {list(self.choices)} name no source; cite the "
                    "table or catalogue each value comes from, or a design can be built on a "
                    "size nobody stocks", subject="source",
                )  # fmt: skip
            if self.rows and len(self.rows) != len(self.choices):
                raise _refuse(f"{self.name}: rows name the table row of each choice, one per "
                              "choice", subject="rows")  # fmt: skip
            return self
        if self.choices or self.rows:
            raise _refuse(f"{self.name}: choices belong to a choice variable",
                          subject="choices")  # fmt: skip
        if (
            self.low is None
            or self.high is None
            or not (isfinite(self.low) and isfinite(self.high))
        ):
            raise _refuse(f"{self.name}: give finite low and high bounds", subject="low, high")
        if self.low >= self.high:
            raise _refuse(f"{self.name}: low ({self.low}) must be below high ({self.high})",
                          subject="low, high")  # fmt: skip
        if self.kind is VariableKind.INTEGER and not (
            self.low.is_integer() and self.high.is_integer()
        ):
            raise _refuse(f"{self.name}: an integer variable's bounds are whole numbers",
                          subject="low, high")  # fmt: skip
        return self

    # The search works in one coordinate per variable: the value itself, or a choice's index.
    def _span(self) -> tuple[float, float]:
        if self.kind is VariableKind.CHOICE:
            return 0.0, float(len(self.choices) - 1)
        return float(self.low or 0.0), float(self.high or 0.0)

    def _snap(self, coordinate: float) -> float:
        low, high = self._span()
        clipped = min(max(coordinate, low), high)
        return float(round(clipped)) if self.kind is not VariableKind.CONTINUOUS else clipped

    def _value(self, coordinate: float) -> float:
        return self.choices[int(coordinate)] if self.kind is VariableKind.CHOICE else coordinate

    def _coordinate(self, value: float) -> float:
        if self.kind is VariableKind.CHOICE:
            if value not in self.choices:
                raise _refuse(f"{self.name}: {value} is not one of its choices "
                              f"{list(self.choices)}", subject="starts")  # fmt: skip
            return float(self.choices.index(value))
        return self._snap(value)

    def _grid(self) -> tuple[float, ...]:
        """Every coordinate a sweep visits, ascending: a choice's entries, or low to high.

        A continuous variable needs a declared ``step``; :class:`SearchStudy` refuses a sweep
        that leaves one out, because the 1% default the neighborhood check falls back to is
        a step for *moving*, not a grid anybody asked for.
        """
        low, high = self._span()
        if self.kind is VariableKind.CHOICE:
            return tuple(float(i) for i in range(len(self.choices)))
        step = 1.0 if self.kind is VariableKind.INTEGER else float(self.step or 0.0)
        if step <= 0:
            raise _refuse(f"{self.name}: a sweep needs a declared step", subject="step")
        # The last point is `high` itself when the step divides the range, and the last whole
        # step below it when it does not: a sweep never leaves the declared box.
        count = int((high - low) / step + 1e-9) + 1
        return tuple(self._snap(low + i * step) for i in range(count))

    def _neighbors(self, coordinate: float) -> tuple[float, ...]:
        low, high = self._span()
        if self.kind is VariableKind.CONTINUOUS:
            step = self.step if self.step is not None else (high - low) / 100
        else:
            step = 1.0
        return tuple(dict.fromkeys(
            c for c in (self._snap(coordinate - step), self._snap(coordinate + step))
            if c != coordinate
        ))  # fmt: skip


class SearchStudy(StatableModel):
    """A declared search: the variables, the one objective, the strategy, seed and budget.

    ``evaluations`` is the budget for the search itself; the neighborhood check runs after
    it and its evaluations are counted separately, so the check is never what the budget
    cut short. ``population`` is the evolutionary search's size; ``start`` is where a local
    refinement begins, and is required for it. A sweep uses neither: it visits the declared
    grid, and ``evaluations`` is only where it stops.

    ``seconds`` is a wall-clock budget, for a study whose evaluator is slow enough that a
    count of evaluations is not what the caller is rationing. It bounds the SEARCH, on the
    same rule as ``evaluations``: it is read between batches, never inside one -- an
    evaluation already running belongs to the caller's own function and this library does
    not interrupt it -- and the neighborhood check runs afterwards whatever the clock says,
    because a best design nobody checked would be reported as "not locally confirmed",
    which is a claim about the design rather than about the budget.

    A study that declares no ``seconds`` is unchanged in every respect, including its
    record: ``SearchResult.timed_out`` is then False for reasons that have nothing to do
    with any clock, so two runs of the same study still digest identically.

    ``solver_runs`` budgets the solves the evaluator reports
    (:attr:`~anvilate.explore.StudyEvaluation.solver_runs`), for a study with FEA in the
    loop, where a solve is the cost and a design answered by a cheap tier costs nothing.
    It bounds the search on the same rule: read between batches, so a batch already
    started finishes and can pass the budget by its own size, and the neighborhood check
    runs afterwards and is not counted.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: Named
    variables: tuple[SearchVariable, ...] = Field(min_length=1, max_length=64)
    objective: Named
    sense: ObjectiveSense = ObjectiveSense.MINIMIZE
    strategy: SearchStrategy = SearchStrategy.EVOLUTIONARY
    seed: int = Field(default=0, ge=0)
    evaluations: int = Field(ge=4, le=1_000_000)
    population: int = Field(default=20, ge=4, le=1000)
    start: FrozenMap[str, float] | None = None
    # Bounded at a day: a budget longer than that is a scheduler's job, not a field's.
    seconds: float | None = Field(default=None, gt=0.0, le=86_400.0)
    # Left out of the record when undeclared, so a study that never names it digests as it
    # did before the field existed.
    solver_runs: int | None = Field(default=None, ge=1, le=1_000_000,
                                    exclude_if=lambda value: value is None)  # fmt: skip

    @model_validator(mode="after")
    def _coherent(self) -> SearchStudy:
        names = [v.name for v in self.variables]
        twice = sorted({n for n in names if names.count(n) > 1})
        if twice:
            raise _refuse(f"variables {twice} are declared twice", subject="variables")
        if self.strategy is SearchStrategy.SWEEP:
            loose = [v.name for v in self.variables
                     if v.kind is VariableKind.CONTINUOUS and v.step is None]  # fmt: skip
            if loose:
                raise _refuse(
                    f"a sweep visits declared points, and {loose} give no step; declare a "
                    "step for each, or search the box evolutionarily", subject="step",
                )  # fmt: skip
        if self.strategy is SearchStrategy.LOCAL:
            if self.start is None:
                raise _refuse("a local refinement starts from a declared design; give start",
                              subject="start")  # fmt: skip
            if any(v.kind is not VariableKind.CONTINUOUS for v in self.variables):
                raise _refuse("a local refinement moves continuous variables only; search "
                              "integer and choice variables evolutionarily",
                              subject="strategy")  # fmt: skip
        if self.start is not None and set(self.start) != set(names):
            raise _refuse(f"start gives {sorted(self.start)}; it must give every variable "
                          f"{sorted(names)}", subject="start")  # fmt: skip
        return self


class SearchPoint(StatableModel):
    """One evaluated design, in the order it was committed to the record."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    index: int = Field(ge=0)
    origin: str = Field(pattern=r"^(start|initial|offspring|refinement|grid|neighbor)$")
    values: FrozenMap[str, float]
    objective: float
    status: CheckStatus
    feasible: bool
    violation: float = Field(ge=0)
    governing_check: str | None = None
    #: The evaluation tiers that ran for this point, when the evaluator was built by
    #: `explore.tiered_evaluator`. A short tuple on an infeasible point is the saving it
    #: bought: the expensive tiers never ran for that design.
    tiers: tuple[str, ...] = ()
    #: The external solves this point's evaluation ran; left out of the record when none.
    solver_runs: int = Field(default=0, ge=0, exclude_if=lambda value: value == 0)


class SearchProgress(BaseModel):
    """How far a search has got, handed to the caller's `progress` after every batch.

    `evaluations` counts against the study's budget; `points` counts every design
    evaluated, which is larger, because the neighborhood check is work that is not
    budgeted. `counted` is False for exactly those batches, so a caller printing a
    "[n/budget]" line knows which ones its own denominator does not cover.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    evaluations: int = Field(ge=0)
    budget: int = Field(ge=1)
    points: int = Field(ge=0)
    best: float | None = None
    counted: bool = True


class SearchResult(BaseModel):
    """Every point the search evaluated, the best feasible one, and its neighborhood.

    A plain model, like the sweep's ``StudyResult``: a search records every point it
    evaluated, thousands of them, which is more than a tool result may carry; a surface
    returning one summarizes it.

    ``best`` is ``None`` when no feasible design was found. ``history`` is the best
    feasible objective after each search evaluation (``None`` until one is found).
    ``confirmed`` is False when a neighbor of the best is feasible and better, which
    ``better_neighbor`` names. ``exhausted`` says the evaluation budget ended the search and
    ``timed_out`` says the wall-clock budget did; both are rendered in ``label``, because a
    search that stopped early found the best of what it reached and not the best there is.
    ``exhaustive`` says a sweep covered the whole declared grid, which is a claim about the
    *study*, not about the design space: the grid is as fine as the steps the document
    declared, and the best of it is the best of what was declared, nothing more.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    study: SearchStudy
    points: tuple[SearchPoint, ...]
    best: int | None = None
    history: tuple[float | None, ...] = ()
    neighbors: tuple[int, ...] = ()
    confirmed: bool = False
    better_neighbor: int | None = None
    exhausted: bool = True
    timed_out: bool = False
    #: The study's solver-run budget ended the search; left out of the record when False.
    out_of_solver_runs: bool = Field(default=False, exclude_if=lambda value: not value)
    exhaustive: bool = False
    #: The caller asked for the search to stop -- a Ctrl-C at the shell, a cancelled task.
    #: A third reason beside the two budgets, and it has to be a field of its own: a search
    #: a person interrupted found the best of what it reached, and a reader that cannot
    #: tell that from a budget running out will quote it as though the space was searched.
    interrupted: bool = False

    @property
    def label(self) -> str:
        """What the result is, in the only words it is allowed: never "optimal".

        A budget that cut the search short is part of what the result IS, so it is said
        here rather than left for a reader to find in a field. A wall-clock budget always
        cuts it short, so it is always said. The evaluation budget is said only where it
        means the search had more to do: a sweep that did not reach the end of its declared
        grid, or a local refinement still taking steps bigger than its floor. An
        evolutionary search spending its whole budget is that search working as asked, and
        saying so on every result would be noise in the one line a reader does read.
        """
        stopped = ""
        if self.interrupted:
            stopped = ", stopped because the caller asked it to"
        elif self.out_of_solver_runs:
            stopped = ", stopped by its solver-run budget"
        elif self.timed_out:
            stopped = ", stopped by its wall-clock budget"
        elif self.exhausted and self.study.strategy is SearchStrategy.SWEEP and not self.exhaustive:
            stopped = ", stopped by its evaluation budget before the end of the grid"
        elif self.exhausted and self.study.strategy is SearchStrategy.LOCAL:
            stopped = ", stopped by its evaluation budget while still refining"
        if self.best is None:
            return f"no feasible design found in {len(self.history)} evaluations{stopped}"
        state = "locally confirmed" if self.confirmed else "not locally confirmed"
        whole = ", and the whole declared grid was evaluated" if self.exhaustive else ""
        return f"{BEST_FOUND} ({len(self.history)} evaluations){stopped}, {state}{whole}"

    def cited(self, index: int) -> tuple[str, ...]:
        """For each table-bound choice in point ``index``, the value and the row it is."""
        point = self.points[index]
        return tuple(
            f"{v.name} = {point.values[v.name]:g}: {v.rows[v.choices.index(point.values[v.name])]} "
            f"[{v.source}]"
            for v in self.study.variables if v.rows
        )  # fmt: skip

    def __str__(self) -> str:
        lines = [f"{self.study.name}: {self.label}"]
        if self.best is not None:
            point = self.points[self.best]
            values = ", ".join(f"{k}={v:g}" for k, v in point.values.items())
            lines.append(f"  {self.study.objective} = {point.objective:g} at {values}; "
                         f"governing: {point.governing_check}")  # fmt: skip
            lines.extend(f"  {line}" for line in self.cited(self.best))
        if self.better_neighbor is not None:
            better = self.points[self.better_neighbor]
            values = ", ".join(f"{k}={v:g}" for k, v in better.values.items())
            lines.append(f"  a feasible neighbor is better: {self.study.objective} = "
                         f"{better.objective:g} at {values}")  # fmt: skip
        return "\n".join(lines)


def violation(card: Scorecard) -> float:
    """How far a card is from passing: the summed shortfall of its failing safety factors,
    plus one for each check that failed with no factor or did not run. Zero when it passes."""
    total = 0.0
    for entry in card.entries:
        if entry.status is CheckStatus.FAIL:
            computed, required = entry.safety_factor, entry.required_safety_factor
            if computed is not None and required and computed >= 0:
                total += max(0.0, 1.0 - computed / required) or 1e-12
            else:
                total += 1.0
        elif entry.status is CheckStatus.NOT_EVALUATED:
            total += 1.0
    return total


#: How many grid points a timed sweep evaluates between clock readings. A sweep's natural
#: batch is the whole remaining grid, and a wall-clock budget has to be able to stop it
#: part way; 64 is small enough to be timely and large enough that the clock is not the
#: cost.
_TIMED_CHUNK = 64

_PASSING = (
    CheckStatus.PASS,
    CheckStatus.OVER_MARGIN,
    CheckStatus.WARNING,
    CheckStatus.OUT_OF_DEPTH,
)


def run_search(
    study: SearchStudy,
    evaluate: Callable[[Mapping[str, float]], StudyEvaluation],
    *,
    starts: Sequence[Mapping[str, float]] = (),
    workers: int = 1,
    clock: Callable[[], float] = monotonic,
    progress: Callable[[SearchProgress], None] | None = None,
    stop: Callable[[], bool] | None = None,
) -> SearchResult:
    """Search ``study`` through the caller's ``evaluate`` and check the best design's neighbors.

    ``starts`` are designs to begin from, evaluated first: the base design, and the design
    its inverse repairs propose, when the caller has one. ``workers`` evaluates a batch in
    parallel; the record does not depend on it.

    ``clock`` reads the wall clock for ``study.seconds``, and is a parameter so that a test
    can drive it: a time budget asserted against the real clock is a test of the machine,
    and would say nothing about where the search stopped. It is read only when the study
    declares a budget, so a study without one never calls it at all.

    ``progress`` is called once after every batch with a :class:`SearchProgress` -- what has
    been evaluated, out of what, and the best objective so far. The neighborhood check
    reports too, with ``counted`` False: that batch is work the caller waits through, and
    leaving it silent looks like a search that hung at the end.

    ``stop`` is read between batches, in the same place and on the same rule as the clock.
    An evaluation already running belongs to the caller's own function, and a search that
    returned before its seeds would report "no feasible design found" -- a claim about the
    design space -- for what is only a caller changing its mind. A search stopped this way
    sets ``interrupted`` and says so in its label, rather than folding into ``timed_out``:
    a person's Ctrl-C and a budget that ran out are different facts about the answer.
    """
    if not isinstance(study, SearchStudy):
        raise _refuse("study must be a SearchStudy", subject="study")
    if not callable(evaluate):
        raise _refuse("evaluate is the function from a design to its StudyEvaluation",
                      subject="evaluate")  # fmt: skip
    if isinstance(workers, bool) or not isinstance(workers, int) or workers < 1:
        raise _refuse(f"workers is a whole number of at least 1; got {workers!r}",
                      subject="workers")  # fmt: skip
    if isinstance(starts, Mapping):
        raise _refuse("starts is a list of designs; wrap a single one in a list",
                      subject="starts")  # fmt: skip
    variables = study.variables
    sign = 1.0 if study.sense is ObjectiveSense.MINIMIZE else -1.0
    rng = _Stream(study.seed)
    points: list[SearchPoint] = []
    history: list[float | None] = []
    best: int | None = None
    solves = 0

    def better(a: SearchPoint, b: SearchPoint) -> bool:
        """Deb's rules: feasible beats infeasible; then the objective; else less violation."""
        if a.feasible != b.feasible:
            return a.feasible
        if a.feasible:
            return sign * a.objective < sign * b.objective
        return a.violation < b.violation

    def evaluated(batch: list[tuple[float, ...]], origin: str, *, count: bool) -> list[int]:
        nonlocal best, solves
        designs = [{v.name: v._value(c) for v, c in zip(variables, coords, strict=True)}
                   for coords in batch]  # fmt: skip
        if workers > 1:
            with ThreadPoolExecutor(max_workers=workers) as pool:
                results = list(pool.map(evaluate, designs))
        else:
            results = [evaluate(design) for design in designs]
        indices = []
        for design, result in zip(designs, results, strict=True):
            if not isinstance(result, StudyEvaluation):
                raise _refuse("evaluate must return a StudyEvaluation", subject="evaluate")
            if study.objective not in result.objectives:
                raise _refuse(f"evaluate returned no value for the objective "
                              f"{study.objective!r}; got {sorted(result.objectives)}",
                              subject="evaluate")  # fmt: skip
            value = result.objectives[study.objective]
            if not isfinite(value):
                raise _refuse(f"evaluate returned {value} for {study.objective!r} at "
                              f"{design}; an objective is a finite number",
                              subject="evaluate")  # fmt: skip
            card = result.scorecard
            governing = card.governing()
            point = SearchPoint(
                index=len(points), origin=origin, values=design, objective=value,
                status=card.status, feasible=card.status in _PASSING,
                violation=violation(card),
                governing_check=None if governing is None else governing.name,
                tiers=result.tiers, solver_runs=result.solver_runs,
            )  # fmt: skip
            points.append(point)
            indices.append(point.index)
            if count:
                solves += result.solver_runs
                if point.feasible and (best is None or better(point, points[best])):
                    best = point.index
                history.append(None if best is None else points[best].objective)
        report(count)
        return indices

    def report(counted: bool) -> None:
        if progress is not None:
            progress(
                SearchProgress(
                    evaluations=len(history),
                    budget=study.evaluations,
                    points=len(points),
                    best=None if best is None else points[best].objective,
                    counted=counted,
                )
            )

    def coords_of(design: Mapping[str, float]) -> tuple[float, ...]:
        missing = sorted({v.name for v in variables} - set(design))
        if missing:
            raise _refuse(f"a start design gives no value for {missing}", subject="starts")
        return tuple(v._coordinate(float(design[v.name])) for v in variables)

    budget = study.evaluations
    deadline = None if study.seconds is None else clock() + study.seconds
    asked_to_stop = False
    # Set where a search loop asked for another batch and the solves were spent: the budget
    # ended the search only if the search wanted to go on, which re-reading the count after
    # the loop cannot tell from a search that finished on the run that spent it.
    refused_for_runs = False

    def runs_left() -> bool:
        return study.solver_runs is None or solves < study.solver_runs

    def time_left() -> bool:
        """Between batches: is there wall-clock budget to start another one?

        A study with no budget never reads the clock. One with a budget always runs at
        least its seeds and one batch, because a search that returned nothing would report
        "no feasible design found" -- a claim about the design space -- for what is only a
        budget too small to look. The caller's `stop` is read in the same place and for
        the same reason, and at most once after it says yes: a predicate that has already
        asked for the end is not asked again.
        """
        nonlocal asked_to_stop, refused_for_runs
        if stop is not None and not asked_to_stop and stop():
            asked_to_stop = True
        if asked_to_stop:
            return False
        if not runs_left():
            refused_for_runs = True
            return False
        return deadline is None or clock() < deadline

    seeds = [coords_of(design) for design in (*((study.start,) if study.start else ()), *starts)]
    seeds = seeds[:budget]
    seeded = evaluated(seeds, "start", count=True) if seeds else []

    exhaustive = False
    if study.strategy is SearchStrategy.SWEEP:
        axes = [v._grid() for v in variables]
        grid = 1
        for axis in axes:
            grid *= len(axis)
        room = max(budget - len(history), 0)
        # A sweep's batch is the whole remaining grid, which a time budget would have no
        # way to interrupt, so it is walked in chunks and the clock read between them.
        chunks = iter(islice(product(*axes), room))
        visited: list[tuple[float, ...]] = []
        while time_left():
            chunk = list(islice(chunks, _TIMED_CHUNK))
            if not chunk:
                break
            evaluated(chunk, "grid", count=True)
            visited += chunk
        exhaustive = len(visited) >= grid
    elif study.strategy is SearchStrategy.EVOLUTIONARY:
        population = [points[i] for i in seeded][: study.population]
        fill = min(study.population - len(population), budget - len(history))
        draws = [
            tuple(
                v._snap(lo + (hi - lo) * rng.unit()) for v in variables for lo, hi in (v._span(),)
            )
            for _ in range(fill)
        ]
        population += [points[i] for i in evaluated(draws, "initial", count=True)]
        while len(history) < budget and len(population) >= 4 and time_left():
            trials = []
            for i in range(len(population)):
                if len(history) + len(trials) >= budget:
                    break
                a, b, c = rng.distinct([j for j in range(len(population)) if j != i], 3)
                forced = rng.below(len(variables))
                base = coords_of(population[i].values)
                ca, cb, cc = (coords_of(population[k].values) for k in (a, b, c))
                trial = tuple(
                    v._snap(ca[d] + _WEIGHT * (cb[d] - cc[d]))
                    if (d == forced or rng.unit() < _CROSSOVER) else base[d]
                    for d, v in enumerate(variables)
                )  # fmt: skip
                trials.append((i, trial))
            made = evaluated([t for _, t in trials], "offspring", count=True)
            for (i, _), index in zip(trials, made, strict=True):
                if not better(population[i], points[index]):
                    population[i] = points[index]
    else:
        current = points[seeded[0]]
        steps = [(v._span()[1] - v._span()[0]) / 10 for v in variables]
        floor = [(v._span()[1] - v._span()[0]) * 1e-6 for v in variables]
        while (
            len(history) < budget
            and any(s > f for s, f in zip(steps, floor, strict=True))
            and time_left()
        ):
            moved = False
            for d, v in enumerate(variables):
                for direction in (-1.0, 1.0):
                    if len(history) >= budget:
                        break
                    coords = list(coords_of(current.values))
                    coords[d] = v._snap(coords[d] + direction * steps[d])
                    (index,) = evaluated([tuple(coords)], "refinement", count=True)
                    if better(points[index], current):
                        current, moved = points[index], True
                        break
            if not moved:
                steps = [s / 2 for s in steps]

    exhausted = len(history) >= budget
    # The clock is read once more, after the search and before the neighborhood check, so
    # the flag says whether the budget ended the SEARCH -- the check is not budgeted.
    # A sweep asks once more after its last chunk, to find the grid empty; covering the
    # grid is the sweep finishing, whatever the count says.
    out_of_runs = (refused_for_runs and not exhausted and not asked_to_stop
                   and not (study.strategy is SearchStrategy.SWEEP and exhaustive))  # fmt: skip
    # The clock alone: time_left() also says no once the solves are spent, which is not
    # the clock running out.
    timed_out = (not exhausted and not asked_to_stop and not out_of_runs
                 and deadline is not None and clock() >= deadline)  # fmt: skip
    neighbors: tuple[int, ...] = ()
    confirmed, better_neighbor = False, None
    if best is not None:
        center = coords_of(points[best].values)
        batch = []
        for d, v in enumerate(variables):
            for moved in v._neighbors(center[d]):
                coords = list(center)
                coords[d] = moved
                batch.append(tuple(coords))
        neighbors = tuple(evaluated(batch, "neighbor", count=False))
        winners = [i for i in neighbors if points[i].feasible and better(points[i], points[best])]
        if winners:
            better_neighbor = min(winners, key=lambda i: sign * points[i].objective)
        confirmed = not winners
    return SearchResult(
        study=study, points=tuple(points), best=best, history=tuple(history),
        neighbors=neighbors, confirmed=confirmed, better_neighbor=better_neighbor,
        exhausted=exhausted, timed_out=timed_out, out_of_solver_runs=out_of_runs,
        exhaustive=exhaustive, interrupted=asked_to_stop,
    )  # fmt: skip


class SearchDiff(StatableModel):
    """A search result as a proposed edit: each variable's base value and found value.

    Variables are named by their path in the Design Spec document (``element_params.
    thickness``). Nothing changes until :func:`apply_search_diff` is called; the diff
    carries the study, its seed and the digest of its record, so the edit can say where
    it came from.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    study: Named
    seed: int = Field(ge=0)
    record_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    changes: tuple[tuple[Named, float, float], ...] = ()

    def __str__(self) -> str:
        if not self.changes:
            return f"{self.study}: the best design found is the base design; nothing to apply"
        moved = "; ".join(f"{path}: {old:g} -> {new:g}" for path, old, new in self.changes)
        return f"{self.study} (seed {self.seed}) proposes {moved}"


def _record_digest(result: SearchResult) -> str:
    from .attestation import canonical_json, sha256_hex

    return sha256_hex(canonical_json(result.model_dump(mode="json")).encode("utf-8"))


def search_diff(result: SearchResult, base: Mapping[str, float]) -> SearchDiff:
    """The edit ``result`` proposes against ``base``, the variables' values in the base
    document. Refused when the search found no feasible design: there is nothing to apply."""
    if not isinstance(result, SearchResult):
        raise _refuse("result must be a SearchResult from run_search", subject="result")
    if result.best is None:
        raise _refuse(f"{result.study.name} found no feasible design, so it proposes no edit",
                      subject="result")  # fmt: skip
    found = result.points[result.best].values
    missing = sorted(set(found) - set(base))
    if missing:
        raise _refuse(f"base gives no value for {missing}; give each variable's value in the "
                      "base document", subject="base")  # fmt: skip
    changes = tuple((name, float(base[name]), value) for name, value in found.items()
                    if float(base[name]) != value)  # fmt: skip
    return SearchDiff(study=result.study.name, seed=result.study.seed,
                      record_sha256=_record_digest(result), changes=changes)  # fmt: skip


def _set(document: dict[str, Any], path: str, value: float) -> None:
    """Set ``path`` in ``document`` in place; a quantity keeps its unit."""
    *parents, leaf = path.split(".")
    node: Any = document
    for key in parents:
        node = node.get(key) if isinstance(node, dict) else None
    if not isinstance(node, dict) or leaf not in node:
        raise _refuse(f"the document holds no value at {path}; a study moves a value the "
                      "document states", subject="diff")  # fmt: skip
    held = node[leaf]
    node[leaf] = (
        {**held, "magnitude": value} if isinstance(held, dict) and "magnitude" in held else value
    )


def apply_search_diff(document: Mapping[str, object], diff: SearchDiff) -> dict[str, object]:
    """``document`` (a Design Spec as data) with ``diff`` applied, and the edit recorded.

    Each path is set to its found value; a quantity written as ``{magnitude, unit}`` keeps
    its unit. The document's ``study_derived`` gains one entry naming the study, its seed,
    its record digest and the paths it changed. A path the document does not hold is
    refused: a study can only move a value the document states.
    """
    import copy

    if not isinstance(diff, SearchDiff):
        raise _refuse("diff must be a SearchDiff from search_diff", subject="diff")
    if not isinstance(document, Mapping):
        raise _refuse("document is a Design Spec as data", subject="document")
    edited = copy.deepcopy(dict(document))
    for path, _old, new in diff.changes:
        _set(edited, path, new)
    if diff.changes:
        record = {"study": diff.study, "seed": diff.seed, "record_sha256": diff.record_sha256,
                  "changed": [path for path, _old, _new in diff.changes]}  # fmt: skip
        edited["study_derived"] = [*list(edited.get("study_derived") or ()), record]
    return edited


#: The bundled tables a choice variable can be bound to, and the numeric fields each has.
#: Each bundled table a choice can bind to: the key its records sit under, and the numeric
#: fields a variable may take values from. The record key was an `if table == "bearings"`
#: with an else in `table_choice`, which is a two-entry dispatch written as a condition:
#: the third table had nowhere to say its own.
TABLES: dict[str, tuple[str, ...]] = {
    "bearings": ("bore", "outer_diameter", "width"),
    "nema_frames": ("faceplate_width", "bolt_spacing", "pilot_diameter"),
    "gear_modules": ("module",),
}
_RECORDS = {"bearings": "bearings", "nema_frames": "frames", "gear_modules": "modules"}


def table_choice(name: str, *, table: str, field: str, step: float | None = None) -> SearchVariable:
    """A choice variable over every value ``field`` takes in the bundled ``table``.

    The source is the table's own dataset record (name, version and the standard it was
    read from), and each value carries the rows that hold it (``6005, 6205`` for a 25 mm
    bore), so a result cites the row it chose. Values are in the table's unit, millimetres
    for every table today. A table or field that does not exist is refused, naming the
    ones that do.

    A row the source standard says to avoid is offered with the warning attached to it
    rather than dropped: ISO 54 lists the module 6,5 and says it should be avoided, so a
    search that picks it cites a row that says so. Deleting the row would make the table
    disagree with its own source, and a study that wanted it would have no way to ask.
    """
    from importlib.resources import files

    from ._models import parse_yaml

    if not isinstance(table, str) or table not in TABLES:
        raise _refuse(f"no bundled table is named {table!r}; the tables a choice can bind to "
                      f"are {sorted(TABLES)}", subject="table")  # fmt: skip
    if field not in TABLES[table]:
        raise _refuse(f"table {table!r} has no numeric field {field!r}; it has "
                      f"{list(TABLES[table])}", subject="field")  # fmt: skip
    text = (files("anvilate.standards") / "data" / f"{table}.yaml").read_text("utf-8")
    document = parse_yaml(text)
    records = document[_RECORDS[table]]
    found: dict[float, list[str]] = {}
    for row, record in records.items():
        cell = record[field]
        value = float(cell["quantity"]["magnitude"] if isinstance(cell, dict) else cell)
        label = f"{row} (the source says to avoid it)" if record.get("avoid") else str(row)
        found.setdefault(value, []).append(label)
    dataset = document["dataset"]
    source = (f"{table}.yaml ({dataset['name']} {dataset['version']}), "
              f"{dataset['source']}: {field}")  # fmt: skip
    values = sorted(found)
    return SearchVariable(name=name, kind=VariableKind.CHOICE, choices=tuple(values),
                          source=source, step=step,
                          rows=tuple(", ".join(found[v]) for v in values))  # fmt: skip


def _at(document: Mapping[str, Any], path: str) -> Any:
    node: Any = document
    for key in path.split("."):
        if not isinstance(node, Mapping) or key not in node:
            raise _refuse(f"the spec holds no value at {path}; a study varies a value the "
                          "document states", subject="variables")  # fmt: skip
        node = node[key]
    return node


def _number(held: Any, path: str) -> float:
    value = held.get("magnitude") if isinstance(held, Mapping) else held
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise _refuse(f"{path} is not a number or a quantity, so a study cannot vary it",
                      subject="variables")  # fmt: skip
    return float(value)


#: What a study document holds at the top, and what a table-bound variable holds.
_STUDY_KEYS = ("anvilate_study", "spec", "name", "objective", "sense", "strategy", "seed",
               "evaluations", "population", "seconds", "solver_runs",
               "variables")  # fmt: skip
_TABLE_KEYS = ("name", "table", "field", "step")


def _also(extra: Sequence[str], takes: Sequence[str]) -> str:
    """What the reader probably meant, for the keys ``takes`` does not hold.

    ``steps`` earns its own sentence. :class:`anvilate.explore.Parameter` has one -- how
    many values a grid takes across the range, so 5 means five values -- and a search
    variable's ``step`` is the size of one. The two subsystems are documented on one page,
    and the words are a letter apart with opposite meanings, so a reader who writes the
    sibling's word gets told which is which rather than which is spelled wrong.
    """
    import difflib

    if "steps" in extra and "step" in takes:
        return ("; `step` is the size of one step, not how many there are -- "
                "anvilate.explore's `steps` is the count")  # fmt: skip
    near = [m for key in extra
            for m in difflib.get_close_matches(key, list(takes), n=1, cutoff=0.6)]  # fmt: skip
    return f"; did you mean {', '.join(dict.fromkeys(near))}?" if near else ""


def study_from_document(
    data: Mapping[str, Any], *, spec_document: Mapping[str, Any]
) -> tuple[SearchStudy, dict[str, float]]:
    """A study document read against the spec it varies: the study, and the base values.

    Each variable is a path in the spec (``element_params.thickness``) with ``low`` and
    ``high``, a sourced ``choices`` list, or a bundled ``table`` and ``field``. The
    objective names one of the variables, to minimize or maximize; a value the spec does
    not state cannot be varied, and is refused.
    """
    if not isinstance(data, Mapping):
        raise _refuse("a study document is one mapping", subject="study")
    # A key YAML read as a number does not sort beside the words around it.
    unknown = sorted(str(key) for key in set(data) - set(_STUDY_KEYS))
    if unknown:
        raise _refuse(f"the study document has keys {unknown} this reader does not know"
                      f"{_also(unknown, _STUDY_KEYS)}", subject="study")  # fmt: skip
    listed = data.get("variables")
    if not isinstance(listed, list | tuple | None):
        raise _refuse(f"variables is a list, one entry per variable; got {listed!r}",
                      subject="variables")  # fmt: skip
    variables = []
    for declared in listed or ():
        if not isinstance(declared, Mapping) or "name" not in declared:
            raise _refuse("each variable is a mapping with a name, the spec path it varies",
                          subject="variables")  # fmt: skip
        if "table" in declared:
            extra = sorted(str(key) for key in set(declared) - set(_TABLE_KEYS))
            if extra:
                raise _refuse(f"a table variable takes name, table, field and step; got "
                              f"{extra}{_also(extra, _TABLE_KEYS)}",
                              subject="variables")  # fmt: skip
            variables.append(table_choice(declared["name"], table=declared["table"],
                                          field=declared.get("field", ""),
                                          step=declared.get("step")))  # fmt: skip
        else:
            fields = dict(declared)
            # The table branch above says this in the library's own words and this one did
            # not, so a mistyped key was answered by pydantic's "Extra inputs are not
            # permitted" -- a message that names neither the keys a variable takes nor the
            # one the reader probably meant.
            takes = sorted(SearchVariable.model_fields)
            extra = sorted(str(key) for key in set(fields) - set(takes))
            if extra:
                raise _refuse(f"a variable takes {', '.join(takes)}; got {extra}"
                              f"{_also(extra, takes)}", subject="variables")  # fmt: skip
            if "choices" in fields:
                if not isinstance(fields["choices"], list | tuple):
                    raise _refuse(f"{fields['name']}: choices is a list of values; got "
                                  f"{fields['choices']!r}", subject="choices")  # fmt: skip
                fields.setdefault("kind", VariableKind.CHOICE)
                fields["choices"] = tuple(fields["choices"])
            variables.append(SearchVariable(**fields))
    study = SearchStudy(
        name=data.get("name", ""), variables=tuple(variables),
        objective=data.get("objective", ""),
        **{k: data[k]
           for k in ("sense", "strategy", "seed", "evaluations", "population", "seconds",
                     "solver_runs")
           if k in data},
    )  # fmt: skip
    if study.objective not in {v.name for v in study.variables}:
        raise _refuse(f"the objective {study.objective!r} names none of the variables "
                      f"{[v.name for v in study.variables]}; a study minimizes or maximizes "
                      "one of them", subject="objective")  # fmt: skip
    base = {v.name: _number(_at(spec_document, v.name), v.name) for v in study.variables}
    return study, base


def spec_evaluator(
    spec_document: Mapping[str, Any], *, objective: str
) -> Callable[[Mapping[str, float]], StudyEvaluation]:
    """The evaluator a study document runs: set each value in the spec, screen it through
    the library's own screens, and read the objective variable back. A candidate the spec
    refuses (a value its own validators reject) is infeasible, naming the refusal."""
    import copy

    from .scorecard import ScorecardEntry
    from .screening import screen_spec
    from .spec import parse_spec

    def evaluate(design: Mapping[str, float]) -> StudyEvaluation:
        document = copy.deepcopy(dict(spec_document))
        for path, value in design.items():
            _set(document, path, value)
        try:
            card = screen_spec(parse_spec(document))
        except ValueError as refused:
            detail = f"not evaluated: the spec refuses this candidate ({refused})"
            card = Scorecard(
                entries=(
                    ScorecardEntry(
                        name="spec validation", status=CheckStatus.NOT_EVALUATED, detail=detail
                    ),
                )
            )
        return StudyEvaluation(objectives={objective: design[objective]}, scorecard=card)

    return evaluate


class StudyChangeRow(StatableModel):
    """One path a study proposes to change, from its base value to the value found."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    path: Named
    base: float
    found: float


class StudySummary(StatableModel):
    """A search result small enough to return: the label, the best design found, the rows
    it cites, and the edit it proposes. The full record goes to a file."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    name: Named
    label: Named
    evaluations: int = Field(ge=0)
    confirmed: bool
    # A sweep's own claim, beside the label that says it in words: a structured reader
    # branches on a field, and the label is prose. Same for the two budgets: a caller that
    # raises a budget and runs again branches on these, not on the sentence.
    exhaustive: bool = False
    exhausted: bool = True
    timed_out: bool = False
    out_of_solver_runs: bool = False
    #: The caller asked for the search to stop -- a Ctrl-C at the shell, a cancelled task.
    #: A third reason beside the two budgets, and it has to be a field of its own: a search
    #: a person interrupted found the best of what it reached, and a reader that cannot
    #: tell that from a budget running out will quote it as though the space was searched.
    interrupted: bool = False
    best: FrozenMap[str, float] | None = None
    objective: float | None = None
    governing_check: str | None = None
    better_neighbor: FrozenMap[str, float] | None = None
    cited: tuple[Named, ...] = ()
    changes: tuple[StudyChangeRow, ...] = ()
    record_sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


def summarize(result: SearchResult, diff: SearchDiff | None) -> StudySummary:
    """``result`` and the edit it proposes, bounded for a tool result."""
    best = None if result.best is None else result.points[result.best]
    better = (None if result.better_neighbor is None
              else result.points[result.better_neighbor].values)  # fmt: skip
    return StudySummary(
        name=result.study.name, label=result.label, evaluations=len(result.history),
        confirmed=result.confirmed, exhaustive=result.exhaustive,
        exhausted=result.exhausted, timed_out=result.timed_out,
        out_of_solver_runs=result.out_of_solver_runs, interrupted=result.interrupted,
        best=None if best is None else best.values,
        objective=None if best is None else best.objective,
        governing_check=None if best is None else best.governing_check,
        better_neighbor=better,
        cited=() if result.best is None else result.cited(result.best),
        changes=() if diff is None else tuple(
            StudyChangeRow(path=p, base=a, found=b) for p, a, b in diff.changes),
        record_sha256=None if diff is None else diff.record_sha256,
    )  # fmt: skip
