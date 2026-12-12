"""The scorecard vocabulary: one typed result per validation check.

Every check in the pipeline — a T1 analytical safety factor, a DFM tolerance
screen, a stack-up gap — reports a :class:`ScorecardEntry`: a name, a tri-state
:class:`CheckStatus`, and a human-readable detail line. The tri-state is the
"No silent green" rule made concrete: a check that *could not run* reports
``NOT_EVALUATED``, never ``PASS``. A caller filters ``failed`` for the blocking
issues and ``not_evaluated`` for the gaps.

This module holds the primitive; the checks that produce entries and the roll-up
that collects them into a full scorecard land as those layers are built out (see
openspec/specs/validation-gauntlet/).
"""

from __future__ import annotations

from enum import StrEnum
from functools import cache
from math import isfinite, isnan
from typing import Annotated

from pydantic import ConfigDict, Field, computed_field, model_validator

from ._models import ItemCollection, Named, Provenance, StatableModel
from .credibility import Correlation, DomainLabel
from .derivation import Derivation, DerivationAbsence, Underived
from .refusal import RefusalError, Remedy
from .uncertainty import MarginUncertainty, _fragility_threshold
from .units import (
    Quantity,
    UnitSystem,
    decimals_distinguishing,
    system_unit,
    unit_label,
)

_REQUIREMENT_SOURCE = "the design code clause or project basis that sets the factor"
_CALCULATION_SOURCE = "the check's own calculation and its derivation record"
_CATALOGUE_SOURCE = "the failure-mode catalogue's ids for the modes the check covers"
_NEED_SOURCE = "the design-spec declaration the check needs, with its unit and dimension"
_INVERSE_SOURCE = "the design inverse's solved value for the failing check's parameter"


class _ScorecardInputError(RefusalError, ValueError):
    """A scorecard input that cannot be used without correction."""


def _scorecard_refusal(message: str, *, subject: str, source: str) -> _ScorecardInputError:
    return _ScorecardInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


__all__ = [
    "CheckStatus",
    "LifeKind",
    "LifeQuantity",
    "LimitSense",
    "Comparison",
    "Direction",
    "RepairHint",
    "GoverningChange",
    "ValueSource",
    "Need",
    "AppliedFactor",
    "UnverifiedOrigin",
    "ScorecardEntry",
    "Scorecard",
]


class CheckStatus(StrEnum):
    """A check's outcome.

    ``NOT_EVALUATED`` is never silently treated as a pass — a check that could
    not run is reported as such. ``OVER_MARGIN`` is a passing check whose margin
    ran past a declared upper band: acceptable, never blocking, but flagged so an
    over-engineered candidate is as visible as a failing one.

    ``OUT_OF_DEPTH`` is a check the document *deliberately deferred*: the spec declared a
    screening depth this check sits below. It is not blocking — the engineer asked for a
    concept screen and got one — and it is not ``NOT_EVALUATED`` either, because "I chose
    not to screen that yet" and "I could not screen that" are different facts about a
    design that a reader acts on differently. Every surface states both counts.

    ``WARNING`` is a check that met its hard limit and entered a caution band its document
    declared: material inside a keepout's clearance margin that does not reach the protected
    core. It is not a pass, so a card holding one does not pass, and it is not a failure,
    so it neither blocks as one nor reads as one.
    """

    PASS = "pass"
    FAIL = "fail"
    WARNING = "warning"
    OVER_MARGIN = "over_margin"
    OUT_OF_DEPTH = "out_of_depth"
    NOT_EVALUATED = "not_evaluated"


#: Each status's precedence, for ordering: failed > could-not-run > over-margin > passed.
#: Mirrors — completely — the precedence :attr:`Scorecard.status` rolls up with, so a
#: ranking built on it can never name a check whose status is milder than the card's.
#:
#: A TOTAL MAP over the enumeration, for the reason `anvilate.cli.EXIT_CODES` gives about
#: itself: an if-chain ending in a bare `return 0` answers a status nobody has thought
#: about with the passing rung, silently. This was that chain, and it had three branches
#: for four statuses — ``OVER_MARGIN`` fell through to the passing rung, which was the one
#: rung that mattered, because an over-margin check has a LOW utilization by definition.
#: It lost the tie-break to every ordinary passing check, every time, so a card reading
#: ``OVER_MARGIN`` named a ``pass`` check as governing and said nothing about the
#: over-engineered one that set its status. A fifth status is now a KeyError here, at the
#: one place that has to decide.
_STATUS_RANK: dict[CheckStatus, int] = {
    CheckStatus.PASS: 0,
    # A deferral outranks a clean pass and nothing else: the reader deliberately postponed
    # it, so it is news about the card's completeness rather than about the design, and a
    # deferred check must never be named the governing one over an over-engineered or an
    # unevaluated one.
    CheckStatus.OUT_OF_DEPTH: 1,
    CheckStatus.OVER_MARGIN: 2,
    # A warning outranks every kind of pass and nothing that did not run: the design met its
    # limit and is inside a band the document asked to be told about.
    CheckStatus.WARNING: 3,
    CheckStatus.NOT_EVALUATED: 4,
    CheckStatus.FAIL: 5,
}


def _status_rank(status: CheckStatus) -> int:
    return _STATUS_RANK[status]


class Direction(StrEnum):
    """Which way a parameter has to move to improve a check's margin."""

    INCREASE = "increase"
    DECREASE = "decrease"


# How far past the exact solve a hinted corrective value is placed, as a fraction of
# itself. Small enough to be physically meaningless at any scale this library works at (a
# part in 10^12 of a 17 mm plate is 17 picometres) and large enough to clear the float
# noise that was landing exact solves on the failing side of `>=`. It is a module
# constant rather than a class attribute because pydantic claims underscored class names.
_MARGIN_NUDGE = 1e-12

#: Significant figures a corrective value is written to. `solve`'s own 28.65188969577009 mm
#: is not a number anybody cuts metal to.
_HINT_FIGURES = 4


def written_value(value: float, direction: Direction, *, figures: int = _HINT_FIGURES) -> float:
    """``value`` at ``figures`` significant figures, on the side its direction needs.

    Rounding to the nearest figure moves the value to the failing side half the time. The
    shaft's solved 28.65188969577009 mm written `28.65 mm` is BELOW the solve, so an agent
    or a detailer who set the diameter to exactly what the line said got the same FAIL
    back, from a line whose own reason called itself the repair. :attr:`corrective_value`
    guards the boundary to a part in 10^12 and the rendering gave it all away: applying the
    printed value rather than the stored float left **118 of 315** of the corpus's repairs
    still failing.

    So the nearest figure is kept when it is already on the safe side -- which it is for a
    value that was round to begin with -- and otherwise the value moves one step in the last
    figure, up for an INCREASE and down for a DECREASE whatever its sign: a lever that must
    be *at least* this much cannot be written as less.

    Rounding happens in the unit the figure is PRINTED in, not the one it was solved in.
    300.0000000003 mm is 11.81102 in; its nearest four figures, 11.81 in, is 299.974 mm, a
    part in 10^4 short rather than the part in 10^12 the stored value allows for.
    """
    import math

    if value == 0 or not math.isfinite(value) or value == int(value):
        return value  # an integral value is a count; writing it as 1.235e+04 is worse
    nearest = float(f"{value:.{figures}g}")
    up = direction is Direction.INCREASE
    # No allowance is made for the nudge `solved` adds, even though it is a part in 10^12:
    # a hint solved at a round 16 mm is stored as 16.000000000016 and is written `16.01 mm`.
    # Giving the nudge back was tried, to keep the rounder figure, and three of the corpus's
    # repairs failed with it -- a ventilation airflow solved at exactly 247.5 L/s is 0.2475
    # m3/s, whose own nearest four figures ARE the exact solve, which is the float boundary
    # the nudge exists to clear. An over-specified figure is a conservative error; a figure
    # that lands on the boundary is the bug this function is here to prevent.
    if nearest >= value if up else nearest <= value:
        return nearest
    step = 10.0 ** (math.floor(math.log10(abs(value))) - (figures - 1))
    return nearest + step if up else nearest - step


class RepairHint(StatableModel):
    """How to move a failing check back into bounds.

    A failed check computes this deterministically — never an LLM guess. It names
    the governing spec ``parameter`` by its stable name and the ``direction`` that
    improves the margin. When a paired design inverse exists, ``corrective_value``
    (in ``unit``) is the value of that parameter which satisfies the check at the
    required margin — turning repair from a search into a single solve. Without an
    inverse the value is ``None``: a direction is still honest, an invented number
    is not. ``provenance`` records where the hint came from (the inverse function,
    or a monotonicity declaration).
    """

    model_config = ConfigDict(frozen=True)

    parameter: str
    direction: Direction
    corrective_value: float | None = None
    unit: str | None = None
    provenance: Provenance | None = None

    @classmethod
    def solved(
        cls,
        parameter: str,
        *,
        direction: Direction,
        value: float,
        unit: str | None = None,
        provenance: str | None = None,
        whole: bool = False,
    ) -> RepairHint:
        """A hint whose corrective value a design inverse supplied.

        The value is placed one part in 10^12 PAST the exact solve, in the direction that
        improves the margin. It has to be: a check passes on ``computed >= required``, and
        a screen re-run at an exactly-solved value recomputes its safety factor down a
        different arithmetic path than the solve came up. Land on the boundary and which
        side you finish on is float noise.

        It was not noise in one direction. The base-plate bending hint solves
        t·sqrt(required/SF); the square root left the repaired plate at a safety factor of
        1.9999999999999996 against a required 2.0, so the plate this library named as the
        fix came back FAIL. The test on it asserted the safety factor was 2.0 to nine
        figures and never asked for the verdict. A linear solve (the lug, the retaining
        wall) happened to land exactly and hid the problem.

        The nudge is applied on the absolute value, so it moves a negative corrective value
        the right way too, and it leaves an exact zero alone.

        ``whole`` turns it off for a COUNT. A luminaire count is not a continuous quantity:
        its inverse rounds up to the least whole number that meets the margin, which already
        clears the boundary, and 19.000000000019 luminaires is not an answer. The value must
        actually be integral, or the caller has rounded nothing and is claiming they did.
        """
        if whole:
            if value != int(value):
                raise _scorecard_refusal(
                    f"a whole corrective value must be integral; got {value}",
                    subject="value",
                    source=_INVERSE_SOURCE,
                )
            return cls(
                parameter=parameter,
                direction=direction,
                corrective_value=float(int(value)),
                unit=unit,
                provenance=provenance,
            )
        step = abs(value) * _MARGIN_NUDGE
        nudged = value + step if direction is Direction.INCREASE else value - step
        return cls(
            parameter=parameter,
            direction=direction,
            corrective_value=nudged,
            unit=unit,
            provenance=provenance,
        )

    @computed_field  # type: ignore[prop-decorator]
    @property
    def applied_value(self) -> float | None:
        """The value a caller WRITES, as every rendering of this hint writes it.

        `corrective_value` is the solve plus the margin nudge -- 36.000000000036 -- which is
        the number this hint is correct about and not a number that belongs in a document. A
        consumer reading the payload has two ways to go wrong with it: write it as it stands,
        or round it itself, which is rounding to the nearest four significant figures and is
        below the solve half the time. Both are avoidable by saying what to write.

        It is a computed field rather than a property because the MCP surface IS the reader
        here: a conclusion a caller can only reach by calling Python does not reach an agent
        reading JSON.
        """
        if self.corrective_value is None:
            return None
        return written_value(self.corrective_value, self.direction)

    @classmethod
    def directional(
        cls,
        parameter: str,
        *,
        direction: Direction,
        provenance: str | None = None,
    ) -> RepairHint:
        """A hint that names the parameter and direction but not a value.

        For a check that is monotonic in a parameter but has no paired inverse to
        solve for the corrective value.
        """
        return cls(parameter=parameter, direction=direction, provenance=provenance)

    def rendered(self, *, system: UnitSystem | None = None) -> str:
        """This hint as a line, with its value in ``system``'s units.

        A hint is written in the unit its inverse solved in, which is the library's own and
        not the reader's. The US calculation report for a lifting lug printed every length
        in inches and then told the detailer to take the thickness "to 16 mm" -- the one
        actionable line on the page, in the one unit system the rest of it does not use,
        and a number a reader acting on it would cut in the units beside it.

        The figure stays at four significant figures rather than falling to conventional
        precision, for the reason :meth:`__str__` keeps it there: a hint is a target to
        round up from, not a measurement.
        """
        if self.corrective_value is None or not self.unit or system is None:
            return str(self)
        quantity = Quantity(magnitude=self.corrective_value, unit=self.unit)
        unit = system_unit(quantity, system)
        # Rounded in the unit it is printed in, which is not the unit it was solved in: see
        # `written_value`. A figure converted first and rounded to the nearest four
        # afterwards is a different value from the stored one, and half of them are short.
        figure = written_value(quantity.to(unit).magnitude, self.direction)
        return (
            f"{self.direction.value} {self.parameter} to "
            f"{figure:.{_HINT_FIGURES}g} {unit_label(unit)}"
        )

    def __str__(self) -> str:
        if self.corrective_value is None:
            return f"{self.direction.value} {self.parameter}"
        # The unit goes through the library's own label formatter. Every hint that shipped
        # before this carried a single-symbol unit ("mm", "kN"), which reads the same
        # either way; the first compound one printed "increase gross_shear_area to
        # 4000 mm**2" — machine syntax, in the document a reviewer signs. The VALUE stays
        # at four significant figures rather than conventional precision, because a hint is
        # a target to round up from and not a measurement.
        unit = f" {unit_label(self.unit)}" if self.unit else ""
        figure = self.applied_value
        return f"{self.direction.value} {self.parameter} to {figure:.{_HINT_FIGURES}g}{unit}"


def _format_utilization(value: float | None) -> str:
    """A utilization for display, or the no-safety-factor case said out loud."""
    return "util —" if value is None else f"util {value:.2f}"


class GoverningChange(StatableModel):
    """A shift in which check governs, reported across a revalidation.

    When a revision moves the tightest check from one to another — a thicker
    flange handing governance from bending to bolt bearing — the reviewer needs
    to know the reference point moved, not just that the numbers changed.
    """

    model_config = ConfigDict(frozen=True)

    previous: str
    current: str
    # `None` where the governing check carries no safety factor. `governing()` is
    # deliberately widened to let a blocking check without one govern — every deflection
    # and serviceability check is built that way — so these must admit the same absence
    # its own `ScorecardEntry.utilization` does. Declared `float`, they raised a pydantic
    # ValidationError on exactly the revision a shift report exists to describe.
    previous_utilization: float | None = None
    current_utilization: float | None = None

    def __str__(self) -> str:
        previous = _format_utilization(self.previous_utilization)
        current = _format_utilization(self.current_utilization)
        return (
            f"governing check changed: '{self.previous}' "
            f"({previous}) → '{self.current}' ({current})"
        )


_LIFE_SOURCE = "the check that computed the life, and the method it states"

#: What each kind of life is measured in, spelled as pint spells it. A TOTAL map: a fifth
#: kind cannot be added without saying what dimension it has, which is the one thing a
#: consumer needs. A count of cycles is `"dimensionless"` and not `""` — pint renders the
#: empty dimensionality with that word, and the convenient spelling refused every life in
#: cycles until a test wrote one.
_LIFE_DIMENSIONS: dict[str, str] = {
    "hours": "[time]",
    "cycles": "dimensionless",
    "distance": "[length]",
    "time_at_temperature": "[time]",
}


class LifeKind(StrEnum):
    """What a life is counted in. Four kinds, because four is what the screens produce."""

    HOURS = "hours"
    CYCLES = "cycles"
    DISTANCE = "distance"
    TIME_AT_TEMPERATURE = "time_at_temperature"

    @property
    def dimension(self) -> str:
        """The pint dimensionality a life of this kind must have, as pint spells it."""
        return _LIFE_DIMENSIONS[self.value]


class LifeQuantity(StatableModel):
    """A life a check computed, typed so a plan can read it without parsing prose.

    ``basis`` is the method that produced it — "ISO 281 basic rating life L10", "Archard
    wear allowance" — and is required, because two lives in hours from different methods
    are not the same number and a schedule that mixed them would say so nowhere.

    ``reliability`` is the fraction of a population the life applies to, where the method
    states one: 0.90 for an L10 rating life. ``None`` where the method states none, which
    is not the same as 1.0 and is never filled in here.
    """

    model_config = ConfigDict(frozen=True)

    kind: LifeKind
    value: Quantity
    basis: Provenance
    reliability: float | None = Field(default=None, exclude_if=lambda value: value is None)
    temperature: Quantity | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def _well_formed(self) -> LifeQuantity:
        if not isfinite(self.value.magnitude) or self.value.magnitude <= 0.0:
            raise _scorecard_refusal(
                f"a life is a positive finite quantity; got {self.value}. A life of zero "
                f"or less schedules a task before the product is built, and an infinite "
                f"one schedules none at all without saying so",
                subject="value",
                source=_LIFE_SOURCE,
            )
        expected = self.kind.dimension
        actual = str(self.value.pint.dimensionality)
        if actual != expected:
            raise _scorecard_refusal(
                f"a life in {self.kind.value} is a {expected} quantity; "
                f"got {self.value.dimensionality}. A schedule built from it would compare "
                f"an interval with a quantity of another kind",
                subject="value",
                source=_LIFE_SOURCE,
            )
        if self.reliability is not None and not 0.0 < self.reliability < 1.0:
            raise _scorecard_refusal(
                f"a reliability is a fraction of a population strictly between 0 and 1; got "
                f"{self.reliability}. A method that states none leaves this unset, which is "
                f"not the same as stating 1",
                subject="reliability",
                source=_LIFE_SOURCE,
            )
        at_temperature = self.kind is LifeKind.TIME_AT_TEMPERATURE
        if at_temperature and self.temperature is None:
            raise _scorecard_refusal(
                "a life at temperature needs the temperature it is at; 1,000 hours means "
                "nothing without the condition it was measured under",
                subject="temperature",
                source=_LIFE_SOURCE,
            )
        if not at_temperature and self.temperature is not None:
            raise _scorecard_refusal(
                f"a life in {self.kind.value} carries a temperature, which no consumer "
                f"reads; state the kind as time_at_temperature or drop the temperature",
                subject="temperature",
                source=_LIFE_SOURCE,
            )
        if (
            self.temperature is not None
            and str(self.temperature.pint.dimensionality) != "[temperature]"
        ):
            raise _scorecard_refusal(
                f"the condition of a life at temperature is a temperature; got "
                f"{self.temperature.dimensionality}",
                subject="temperature",
                source=_LIFE_SOURCE,
            )
        return self

    def __str__(self) -> str:
        at = f" at {self.temperature}" if self.temperature is not None else ""
        reliability = (
            f" at {self.reliability:.0%} reliability" if self.reliability is not None else ""
        )
        return f"{self.value}{at}{reliability} ({self.basis})"


class LimitSense(StrEnum):
    """Which side of its limit a measured value has to be on to pass."""

    AT_MOST = "at_most"
    AT_LEAST = "at_least"


class Comparison(StatableModel):
    """What a check measured, what it was judged against, and which way passes.

    A check that compares two quantities used to state the comparison as a *sentence*,
    written at screening time. A screen does not know what unit system its result will be
    read in, so a US-customary report printed a deflection verdict in millimetres directly
    beneath a worked derivation in inches — same check, same page, two systems.

    The numbers travel instead, and the sentence is rendered by whoever is showing it. That
    is the shape :meth:`ScorecardEntry.from_safety_factor` has always had: it writes its
    line from the two factors rather than taking one from its caller, which is why the
    safety-factor half of the library never had this defect.

    ``minimum_decimals`` is the precision floor the sentence starts from; it widens from
    there until the two figures are distinguishable, because a FAIL reading "15.000 mm vs
    limit 15.000 mm" states the opposite of its own verdict.
    """

    model_config = ConfigDict(frozen=True)

    measured: Quantity
    limit: Quantity
    sense: LimitSense
    measured_label: str
    limit_label: str
    minimum_decimals: int = 3

    @model_validator(mode="after")
    def _the_two_are_comparable(self) -> Comparison:
        if self.measured.pint.dimensionality != self.limit.pint.dimensionality:
            raise _scorecard_refusal(
                f"a comparison needs two quantities of the same dimension; got "
                f"{self.measured.dimensionality} against {self.limit.dimensionality}. A "
                f"length judged against a frequency is not a comparison, and a rendered "
                f"sentence would give it the appearance of one",
                subject="measured and limit",
                source=_CALCULATION_SOURCE,
            )
        return self

    def passes(self) -> bool:
        """Whether the measured value is on the passing side of its limit."""
        limit = self.limit.to(self.measured.unit).magnitude
        if self.sense is LimitSense.AT_MOST:
            return abs(self.measured.magnitude) <= limit
        return self.measured.magnitude >= limit

    def sentence(self, *, system: UnitSystem | None = None) -> str:
        """The comparison as a line, in ``system``'s units or the quantities' own.

        Both sides are converted to ONE unit before the figures are written, so the two
        numbers a reviewer is asked to compare are in the same units — which is the whole
        of what the line is for.

        **The sign is dropped exactly where :meth:`passes` drops it, and nowhere else.** An
        AT_MOST limit is on a magnitude — a deflection of −5 mm is 5 mm of deflection — so
        that sense reads the absolute value in both places. An AT_LEAST limit is not: a
        clearance of −0.041 mm is a 0.041 mm interference, and printing it as `clearance
        left 0.041 mm vs minimum 0.000 mm` states the opposite of the FAIL it is rendered
        beside. The verdict and its sentence now take the sign from one rule.
        """
        # Through `system_unit`, not by splitting `render`'s answer on its last space:
        # that is right for "0.630 in" and returns "2" for "6.20 in ** 2", so the first
        # comparison carried in an area, a section modulus or a moment would have raised
        # `could not read the unit '2'` out of the renderer of a document.
        unit = str(self.measured.unit) if system is None else system_unit(self.measured, system)
        magnitude = self.measured.to(unit).magnitude
        measured = abs(magnitude) if self.sense is LimitSense.AT_MOST else magnitude
        limit = self.limit.to(unit).magnitude
        places = decimals_distinguishing(measured, limit, minimum=self.minimum_decimals)
        return (
            f"{self.measured_label} {measured:.{places}f} {unit} vs "
            f"{self.limit_label} {limit:.{places}f} {unit}"
        )


class ValueSource(StrEnum):
    """Where an acceptable value for a declaration may come from."""

    STANDARD = "standard"
    DATABASE = "database"
    MEASUREMENT = "measurement"
    USER = "user_statement"


class Need(StatableModel):
    """One declaration a build required and did not receive.

    ``declaration`` is the field a document would state, written the way a document writes it
    (``constraints.min_safety_factor``). ``dimension`` is the physical dimension it takes, or
    ``None`` for a declaration that is not a quantity — an element tag, a combination rule.
    ``units`` are spellings the unit layer accepts, so the report can say what to write.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    declaration: Named
    takes: Provenance  # what the value is, in one phrase a reader can act on
    dimension: str | None = None
    units: tuple[str, ...] = ()
    sources: tuple[ValueSource, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _a_need(self) -> Need:
        if len(set(self.sources)) != len(self.sources):
            raise _scorecard_refusal(
                f"the need for '{self.declaration}' names a source twice: "
                f"{[s.value for s in self.sources]}",
                subject="sources",
                source=_NEED_SOURCE,
            )
        if self.dimension is None and self.units:
            raise _scorecard_refusal(
                f"the need for '{self.declaration}' names units {list(self.units)} and no "
                "dimension; a value with units is a quantity, and its dimension is what a "
                "screen checks",
                subject="dimension and units",
                source=_NEED_SOURCE,
            )
        return self

    def __str__(self) -> str:
        where = ", ".join(source.value.replace("_", " ") for source in self.sources)
        units = f" in {' or '.join(self.units)}" if self.units else ""
        return f"{self.declaration}: {self.takes}{units} (from {where})"


class AppliedFactor(StatableModel):
    """A factor a check applied inside its capacity, where its verdict cannot show it.

    A check judged at a required safety factor of 1.0 has put its whole margin inside the
    capacity: a pile's allowable load is its ultimate capacity over a factor of safety, and a
    BTH-1 allowable is a strength over the design factor N_d. The verdict then reads "1.0
    required", and the conservatism the reader is relying on is nowhere on the card. The
    check records it here, so the margin ledger can itemize it like any other.

    ``authority`` is the clause that obliges the factor. ``None`` means an election or a
    default nobody cited, and the ledger files it as such rather than as a code's.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    label: Named
    value: float
    origin: Named
    authority: Provenance | None = None

    @model_validator(mode="after")
    def _a_factor(self) -> AppliedFactor:
        if isnan(self.value) or self.value in (float("inf"), float("-inf")) or self.value < 1.0:
            raise _scorecard_refusal(
                f"applied factor '{self.label}' is {self.value}; a factor applied inside a "
                "capacity is a finite conservatism of at least 1",
                subject="value",
                source=_REQUIREMENT_SOURCE,
            )
        return self

    def __str__(self) -> str:
        source = self.authority if self.authority is not None else "uncited"
        return f"{self.label} {self.value:g} ({source}; from {self.origin})"


class UnverifiedOrigin(StatableModel):
    """Where a third-party module's result came from, carried on every entry it contributes.

    A module from outside this repository is loaded only when a user names it and runs
    confined, and what it says is the module's word, not a check this library ships or
    tests. So the entry names the module, its version, where it was loaded from and the
    SHA-256 of the source that ran: enough for a reader to find and judge the code. An export
    gate never counts such an entry as validated.
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    module: Named
    version: Named
    source: Named
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]

    def __str__(self) -> str:
        return (
            f"unverified origin: third-party module {self.module} {self.version} "
            f"({self.source}, sha256 {self.sha256[:12]})"
        )


class ScorecardEntry(StatableModel):
    """One check's result: a name, a tri-state status, and a detail line."""

    model_config = ConfigDict(frozen=True)

    name: Named
    # Stable machine identity for a discipline-module check. Human `name` remains free to
    # include the element instance; `check_id` stays the same when that instance is renamed.
    check_id: Named | None = Field(default=None, exclude_if=lambda value: value is None)
    status: CheckStatus
    detail: str
    reference: Provenance | None = None  # the code/standard clause behind the check, if any
    # The numbers behind the verdict, kept alongside the detail line so a report
    # can rank checks by how close they run to their limit rather than re-parsing
    # prose. Both are None for a check that did not come from a safety factor.
    safety_factor: float | None = None
    required_safety_factor: float | None = None
    # The top of the target safety-factor band, when the spec declares one. A
    # check that runs above it is OVER_MARGIN — passing, but flagged as
    # over-engineered. ``None`` leaves the check one-sided (a minimum only).
    upper_safety_factor: float | None = None
    # How to move a failing check back into bounds, when the check can say. Set
    # only on FAIL entries; ``None`` otherwise.
    repair_hint: RepairHint | None = None
    # The worked calculation behind the verdict, when the check declares one. It
    # travels with the entry so a report renders the real formula and values
    # rather than a reconstruction.
    derivation: Derivation | None = None
    # The other half of the same contract: when there is no formula to render, the
    # check says so itself instead of a side file guessing per citation. ``None``
    # means neither a derivation nor a stated reason — which is debt, and the
    # coverage ratchet is where debt is recorded.
    underived: Underived | None = None
    # An opt-in probabilistic view of the same check: the margin distribution under
    # input scatter. The deterministic status stays primary; this annotation, when
    # present, lets a nominal pass carry a fragility warning. ``None`` leaves the
    # check purely deterministic.
    uncertainty: MarginUncertainty | None = None
    # The two quantities behind a comparison verdict, so a report can state the comparison
    # in its OWN units. `detail` is written from this at build time and is what every
    # surface without a declared system still reads; the numbers are what a surface with
    # one re-renders. ``None`` on a check that compares nothing, and on a safety-factor
    # check, which already carries its two numbers as factors.
    comparison: Comparison | None = None
    # What this check needed and did not get, when it could not run. The consolidated
    # report in `anvilate.needs` is built from these: a screen states its own gap, so the
    # report is never a parse of the detail line's prose.
    needs: tuple[Need, ...] = ()
    # Factors applied inside the capacity this check judged — see `AppliedFactor`. The margin
    # ledger reads them, so a check at "1.0 required" still shows the margin it relies on.
    applied_factors: tuple[AppliedFactor, ...] = ()
    # The failure modes this check addresses, by catalogue id. The check states them, so
    # which mode a card covers is data the screen wrote down — never inferred from a check
    # name that carries a member's name in it. `anvilate.failure_modes.coverage` reads this,
    # and counts it only when the check ran.
    addresses: tuple[Named, ...] = ()
    # Set only on an entry a third-party module contributed; absent from the dump otherwise,
    # so every in-tree card serializes exactly as before.
    origin: UnverifiedOrigin | None = Field(default=None, exclude_if=lambda value: value is None)
    # A recorded test read back against this check's own prediction. Set by
    # `anvilate.credibility.annotate`, never by a screen: the comparison needs an outcome
    # nobody had when the check ran. It annotates the verdict and never changes it — an
    # unconservative correlation is a finding beside a PASS, which is the whole point.
    correlation: Correlation | None = Field(default=None, exclude_if=lambda value: value is None)
    # Where this use sits relative to the range the check has actually been compared over.
    # Information, not a verdict: an extrapolative check may well be right, and the reader
    # is entitled to know that nothing has ever been measured out there.
    domain: DomainLabel | None = Field(default=None, exclude_if=lambda value: value is None)
    # The life this check computed, typed, when its result *is* a life. Read by
    # `anvilate.service_life` to turn the number into an inspection or a replacement, so a
    # schedule is never built by parsing the detail line. Absent on every check whose
    # result is not a life, which is most of them.
    life: LifeQuantity | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def _check_derivation_declaration(self) -> ScorecardEntry:
        _refuse_contradictions(self)
        if len(set(self.addresses)) != len(self.addresses):
            raise _scorecard_refusal(
                f"check '{self.name}' names one failure mode twice in {list(self.addresses)}",
                subject="addresses",
                source=_CATALOGUE_SOURCE,
            )
        if self.needs and self.status is not CheckStatus.NOT_EVALUATED:
            raise _scorecard_refusal(
                f"check '{self.name}' is {self.status.value} and names "
                f"{[need.declaration for need in self.needs]} as declarations it needs; a "
                "check that ran had what it needed, and a needs report built from this "
                "would send a reader to supply a value that changed nothing",
                subject="status and needs",
                source=_CALCULATION_SOURCE,
            )
        return self

    def is_fragile(self, threshold: float = 0.05) -> bool:
        """Whether an attached margin distribution shows a material shortfall.

        ``True`` only when the check carries an uncertainty annotation whose
        shortfall probability exceeds ``threshold`` (default 5%) — a nominal pass
        that input scatter would fail materially often. ``False`` when no
        distribution is attached, so a check without one is never flagged.
        """
        threshold = _fragility_threshold(threshold)
        return self.uncertainty is not None and self.uncertainty.is_fragile(threshold)

    @property
    def utilization(self) -> float | None:
        """How much of the allowed margin the check uses, required/computed.

        1.0 sits exactly at the limit, above 1.0 is a failure, and the *largest*
        utilization among a set of checks is the governing one. ``None`` when the
        check did not come from a safety factor.
        """
        if self.safety_factor is None or self.required_safety_factor is None:
            return None
        # A zero factor was already infinitely utilized; a NEGATIVE one is strictly worse
        # (capacity exceeded, or a sign-flipped interaction ratio) and used to divide out to a
        # negative utilization, which ranked BELOW every passing check. governing() then named
        # a passing check as governing in a report whose overall status was FAIL.
        if self.safety_factor <= 0:
            return float("inf")
        return self.required_safety_factor / self.safety_factor

    @property
    def passed(self) -> bool:
        """True when the check ran and met its minimum requirement.

        Covers both a clean ``PASS`` and an ``OVER_MARGIN`` check — over-margin
        met the minimum, it simply ran past the target band. Never true for a
        ``FAIL`` or a check that could not be evaluated."""
        return self.status in (CheckStatus.PASS, CheckStatus.OVER_MARGIN)

    @property
    def over_margin(self) -> bool:
        """Whether the check passed but ran past its declared upper band."""
        return self.status is CheckStatus.OVER_MARGIN

    @property
    def evaluated(self) -> bool:
        """Whether the check ran at all — not ``NOT_EVALUATED`` and not ``OUT_OF_DEPTH``.

        A deferred check did not run either, and a caller asking "did this produce a
        verdict?" must not be told yes because the deferral was deliberate."""
        return self.status not in (CheckStatus.NOT_EVALUATED, CheckStatus.OUT_OF_DEPTH)

    @classmethod
    def from_safety_factor(
        cls,
        name: str,
        *,
        computed: float | None,
        required: float,
        upper: float | None = None,
        repair_hint: RepairHint | None = None,
        unavailable: str | None = None,
        needs: tuple[Need, ...] = (),
    ) -> ScorecardEntry:
        """Build an entry from a computed safety factor against a required minimum.

        ``computed`` is ``None`` when the safety factor could not be found (e.g. a
        material property was missing) — the entry is ``NOT_EVALUATED``, never a
        silent pass. Otherwise it is ``PASS`` when ``computed >= required`` and
        ``FAIL`` below.

        ``upper`` opts the check into a two-sided band: a computed factor above it
        is ``OVER_MARGIN`` — still a pass, but flagged as over-engineered with the
        excess stated. Omit it and high margins pass silently, as before.

        ``repair_hint`` travels with a ``FAIL`` entry to say which parameter to
        move and, when a design inverse supplied it, to what value. It is dropped
        on a passing entry — a hint only belongs on a check that needs one.

        ``unavailable`` says why ``computed`` is ``None`` and what would let the check
        run: "the pile's applied load is zero, so there is no demand to screen; declare
        ``applied_load``". Without it the entry reads "safety factor unavailable", which is
        true and gives the reader nothing to do; every call site in this library states
        one, held by a gate over what the suite builds.

        ``needs`` is the same statement for the needs report: the declaration that would let
        the check run. It is attached only when ``computed`` is ``None``, since a check that
        ran had what it needed, so a caller may pass it unconditionally beside
        ``unavailable``.
        """
        # A required factor of zero (or below) makes `computed < required` False for every
        # finite result, so EVERY check on a screen built with one comes back PASS -- a
        # member five times overstressed included. The design-inverse side of the library
        # already refuses this in thirteen places ("required_safety_factor must be
        # positive"); this is the same invariant on the screening side, where the silent
        # green actually lands.
        if required <= 0:
            raise _scorecard_refusal(
                f"required_safety_factor must be positive; got {required}. A "
                f"non-positive requirement passes every check, including a failing one",
                subject="required",
                source=_REQUIREMENT_SOURCE,
            )
        if upper is not None and upper <= 0:
            raise _scorecard_refusal(
                f"the upper safety-factor band must be positive; got {upper}",
                subject="upper",
                source=_REQUIREMENT_SOURCE,
            )
        if computed is None:
            # The requirement is still known even though the factor is not, and the three
            # NaN branches below already keep what they know. This one used to drop both
            # numbers, so a gap in an exported scorecard could not say what it would have
            # been judged against — the reviewer saw "not evaluated" with no threshold.
            return cls(
                name=name,
                status=CheckStatus.NOT_EVALUATED,
                detail=f"not evaluated — {unavailable or 'safety factor unavailable'}",
                required_safety_factor=required,
                upper_safety_factor=upper,
                needs=needs,
            )
        # NaN compares False against every operand, so it used to fall past both the FAIL and
        # the OVER_MARGIN branch and land on the PASS else -- a silent green for a check that
        # never produced a number. This is the single funnel every screen puts its float
        # through, so one NaN upstream turned into a clean pass anywhere in the library.
        if isnan(computed):
            return cls(
                name=name,
                status=CheckStatus.NOT_EVALUATED,
                detail="not evaluated — safety factor came out NaN",
                required_safety_factor=required,
                upper_safety_factor=upper,
            )
        # The same NaN trap on the other operands. A NaN *requirement* makes `computed <
        # required` False and `computed > upper` False, so control fell through to the PASS
        # else-branch: a check judged against an unknown minimum reported as green. An
        # unknown requirement is a check that could not run, not one that passed.
        if isnan(required):
            return cls(
                name=name,
                status=CheckStatus.NOT_EVALUATED,
                detail="not evaluated — the required safety factor came out NaN",
                safety_factor=computed,
                upper_safety_factor=upper,
            )
        if upper is not None and isnan(upper):
            return cls(
                name=name,
                status=CheckStatus.NOT_EVALUATED,
                detail="not evaluated — the upper safety-factor band came out NaN",
                safety_factor=computed,
                required_safety_factor=required,
            )
        if computed < required:
            status = CheckStatus.FAIL
            # Widened to the precision that keeps the two figures apart, which the
            # over-margin branch below has always done and this one did not. At two fixed
            # places a safety factor of 1.999 against a required 2.0 printed
            # "safety factor 2.00 vs required minimum 2.00" — a FAIL whose own numbers show
            # no shortfall, on the blocking verdict, and on the near-miss an engineer most
            # needs to read correctly.
            places = decimals_distinguishing(computed, required)
            detail = (
                f"safety factor {computed:.{places}f} vs required minimum {required:.{places}f}"
            )
        elif upper is not None and computed > upper:
            status = CheckStatus.OVER_MARGIN
            # The excess is printed at whatever precision keeps it off zero. At two places
            # this read "safety factor 2.50 exceeds target band 1.50–2.50 by 0.00 —
            # over-engineered": three contradictions in one sentence, in the central
            # rendering of the library, on the status a repair loop acts on.
            places = decimals_distinguishing(computed, upper)
            detail = (
                f"safety factor {computed:.{places}f} exceeds target band "
                f"{required:.{places}f}–{upper:.{places}f} by "
                f"{computed - upper:.{places}f} — over-engineered"
            )
        else:
            status = CheckStatus.PASS
            detail = f"safety factor {computed:.2f} vs required minimum {required:.2f}"
        return cls(
            name=name,
            status=status,
            detail=detail,
            safety_factor=computed,
            required_safety_factor=required,
            upper_safety_factor=upper,
            repair_hint=repair_hint if status is CheckStatus.FAIL else None,
        )

    def with_upper_band(self, upper: float) -> ScorecardEntry:
        """This entry re-judged against an upper safety-factor band.

        A document declares the band once, in `constraints.max_safety_factor`, and the packs
        take it one screen at a time — one of the twenty-four did when the field shipped. So
        the band is applied *here*, to the entry, which every screen produces and which
        already carries both numbers the judgement needs.

        Rebuilt through :meth:`from_safety_factor` rather than by re-deriving the rule: the
        NaN traps, the precision that keeps the two figures apart and the over-margin sentence
        are all in that one funnel, and a second copy of them here would be a second place for
        them to drift. What the funnel does not take — the clause, the derivation, the
        uncertainty annotation — is carried across, and the screen's own detail line is kept
        whenever the verdict does not change, because a band that changes nothing should not
        rewrite the words a pack chose.

        An entry that is not a safety-factor check is returned unchanged: a band means nothing
        to a material resolving or a tier that could not run.
        """
        if self.safety_factor is None or self.required_safety_factor is None:
            return self
        rebuilt = ScorecardEntry.from_safety_factor(
            self.name,
            computed=self.safety_factor,
            required=self.required_safety_factor,
            upper=upper,
            repair_hint=self.repair_hint,
        )
        return rebuilt.model_copy(
            update={
                "detail": self.detail if rebuilt.status is self.status else rebuilt.detail,
                "reference": self.reference,
                "derivation": self.derivation,
                # Rebuilt entries come out of `from_safety_factor` with neither, so a
                # stated reason for having no formula has to be carried across with the
                # derivation it stands in for. Dropped, it would turn a check that says
                # why it has no work into one that silently has none.
                "underived": self.underived,
                "uncertainty": self.uncertainty,
            }
        )

    def __str__(self) -> str:
        cite = f" [{self.reference}]" if self.reference else ""
        # A nominal pass that input scatter would fail materially often is the one thing on
        # this entry that changes what a reader should do about it, and the line dropped it:
        # a check whose margin falls short in one sample in five printed exactly like one
        # that never does. The threshold is `is_fragile`'s own, so the sentence and the
        # method cannot disagree about what fragile means.
        fragile = ""
        if self.is_fragile():
            shortfall = self.uncertainty.shortfall_probability * 100.0  # type: ignore[union-attr]
            fragile = f" — fragile: {shortfall:.1f}% of samples fall short"
        inside = self.inside_capacity()
        inside = f" — {inside}" if inside else ""
        origin = f" [{self.origin}]" if self.origin is not None else ""
        return (
            f"[{self.status.value.upper()}] {self.name}: {self.detail}{fragile}{inside}{cite}"
            f"{origin}"
        )

    def inside_capacity(self) -> str | None:
        """The factors applied inside the capacity, as one sentence, or ``None``.

        A check judged at 1.0 has its margin inside the capacity, so "safety factor 1.08 vs
        required minimum 1.00" reads as 8% of margin on a pile carrying 3 × 1.08 on its
        ultimate capacity. Every surface that prints the verdict prints this beside it.
        """
        if not self.applied_factors:
            return None
        return "inside the capacity: " + "; ".join(str(f) for f in self.applied_factors)


def _refuse_contradictions(entry: ScorecardEntry) -> None:
    """The two things an entry may not say at once about its own work.

    The entry inherits :class:`~anvilate._models.RevalidatedModel` so this runs on a copy
    too, and it has to: copying is how this library finishes an entry — the packs build a
    verdict through :meth:`ScorecardEntry.from_safety_factor` and then copy the citation
    and the derivation onto it. A rule the copy does not see is a rule the library's own
    construction path walks straight past.
    """
    if entry.derivation is not None and entry.underived is not None:
        raise _scorecard_refusal(
            f"'{entry.name}' declares both a derivation and a reason it has none. "
            f"One of them is wrong, and a reader cannot tell which",
            subject="derivation and underived",
            source=_CALCULATION_SOURCE,
        )
    # A LOOKUP claims there is no arithmetic between its two numbers. A computed safety
    # factor disproves that claim on its face, so this is the anti-relabelling rule and it
    # is enforced on the data rather than on the honesty of the reason.
    #
    # It applies to LOOKUP only, and the wider version was wrong. It said "a safety factor
    # is a quotient", which is true of capacity/demand and false of a factor that is itself
    # solved: the BS 7910 load-line margin is the scale at which a ray crosses the Option 1
    # curve, found by bisection, and there is no quotient anywhere in it. The wide rule
    # refused that check the one declaration that describes it, while a plate bending check
    # whose factor really is σ_allow/σ is still refused — correctly, because it owes that
    # line. NUMERIC_RESULT has no mechanical test of its own; its claim is that the value
    # was solved rather than evaluated, and only the stated reason can say so.
    if (
        entry.underived is not None
        and entry.underived.kind is DerivationAbsence.LOOKUP
        and entry.safety_factor is not None
    ):
        raise _scorecard_refusal(
            f"'{entry.name}' declares itself a lookup — {entry.underived.reason} — but "
            f"carries a computed safety factor of {entry.safety_factor:.4g}. A lookup has "
            f"no arithmetic between its two numbers, and this one has a factor between "
            f"them. Debt is not retired by describing it",
            subject="underived and safety_factor",
            source=_CALCULATION_SOURCE,
        )


@cache
def _production_modes() -> frozenset[str]:
    """The catalogued modes normally found in production, the manufacturability findings."""
    from .failure_modes import DEFAULT_CATALOG, DiscoveryStage

    return frozenset(m.id for m in DEFAULT_CATALOG.modes if m.stage is DiscoveryStage.PRODUCTION)


class Scorecard(ItemCollection, StatableModel):
    """A collection of check entries with a rolled-up overall status.

    The roll-up honours No-silent-green: the scorecard :attr:`status` is ``FAIL``
    if any check failed, else ``NOT_EVALUATED`` if any check could not run (or
    there are no checks at all), else ``OVER_MARGIN`` if any check passed above
    its band, and only ``PASS`` when every check ran and passed cleanly. So
    :attr:`passed` is never true while a check is unevaluated, and an
    over-engineered card is visible without being blocked.
    """

    model_config = ConfigDict(frozen=True)

    entries: tuple[ScorecardEntry, ...] = ()

    # A **serialised** scorecard used to carry its checks and no verdict. The attested
    # `scorecard.json`, the scorecard inside a signed predicate and `anvilate check
    # --format json` all went out as `{"entries": [...]}`, leaving every consumer to
    # rebuild the roll-up above — and the roll-up is not a maximum. An *empty* card is
    # NOT_EVALUATED, which the obvious reimplementation (worst status over the entries)
    # reports as a pass over no checks: the silent green this library exists to refuse,
    # produced by reading its own output. Declared as a computed field so it serialises,
    # and dump-only, so a card read back from its own dump is unchanged.
    @computed_field  # type: ignore[prop-decorator]
    @property
    def status(self) -> CheckStatus:
        if any(e.status is CheckStatus.FAIL for e in self.entries):
            return CheckStatus.FAIL
        if not self.entries or any(e.status is CheckStatus.NOT_EVALUATED for e in self.entries):
            return CheckStatus.NOT_EVALUATED
        if any(e.status is CheckStatus.WARNING for e in self.entries):
            return CheckStatus.WARNING
        if any(e.status is CheckStatus.OVER_MARGIN for e in self.entries):
            return CheckStatus.OVER_MARGIN
        # The last rung before a clean pass: a card whose only blemish is a deliberate
        # deferral is not blocked, and it is not complete either. Reporting PASS here is the
        # one reading of a declared depth that would turn a deferral into a green.
        if any(e.status is CheckStatus.OUT_OF_DEPTH for e in self.entries):
            return CheckStatus.OUT_OF_DEPTH
        return CheckStatus.PASS

    @property
    def passed(self) -> bool:
        """True when there is at least one check and every one met its minimum.

        Includes a card whose only blemish is over-margin checks — over-margin is
        a warning, not a blocker — and one whose only blemish is a deliberate deferral.
        Never true while a check failed or could not run.
        """
        return self.status in (
            CheckStatus.PASS,
            CheckStatus.OVER_MARGIN,
            CheckStatus.OUT_OF_DEPTH,
        )

    def failures(self) -> tuple[ScorecardEntry, ...]:
        """The checks that ran and failed — the blocking issues."""
        return tuple(e for e in self.entries if e.status is CheckStatus.FAIL)

    def warnings(self) -> tuple[ScorecardEntry, ...]:
        """The checks that met their limit inside a declared caution band."""
        return tuple(e for e in self.entries if e.status is CheckStatus.WARNING)

    def over_margin(self) -> tuple[ScorecardEntry, ...]:
        """The checks that passed but ran past their band — the over-engineered."""
        return tuple(e for e in self.entries if e.status is CheckStatus.OVER_MARGIN)

    def out_of_depth(self) -> tuple[ScorecardEntry, ...]:
        """The checks the declared screening depth deferred — postponed, not attempted."""
        return tuple(e for e in self.entries if e.status is CheckStatus.OUT_OF_DEPTH)

    def completeness(self) -> tuple[int, int]:
        """``(not evaluated, out of depth)`` — the two counts every surface states.

        Reported together and never collapsed: a screen that could not run and one the
        engineer deferred are different facts, and a single "incomplete" number would let a
        reader act on the wrong one. Both zero is the positive statement that the card is
        complete, which is why every rendering prints them even then.
        """
        return (len(self.not_evaluated()), len(self.out_of_depth()))

    def repair_hints(self) -> tuple[RepairHint, ...]:
        """The repair hints carried by failing checks — the actionable feedback.

        One hint PER CHECK. Two checks on one element can name the same parameter with
        different values, and this hands the caller both: see :meth:`governing_repairs`
        for the set to apply.
        """
        return tuple(e.repair_hint for e in self.entries if e.repair_hint is not None)

    def governing_repairs(self) -> tuple[tuple[RepairHint, ...], tuple[str, ...]]:
        """``(one repair per parameter, the parameters this card pulls both ways)``.

        :meth:`repair_hints` is per CHECK, and a caller who applies it entry by entry can
        undo its own repair. A cover plate 10 mm thick failed bending and flatness at once
        and asked for 28.6 mm and 13.2 mm of the SAME ``thickness``; whichever the caller
        wrote last, the other check was still failing. The lifting lug, the bolted splice,
        the gear mesh, the shaft, the guardrail and the ventilation zone all do it. The
        governing value is the one that satisfies both: the largest where the direction is
        to increase, the smallest where it is to decrease.

        A directional hint on a parameter governs over any solved one on it. It is the
        statement that no single value reaches the margin, which a value beside it would
        contradict.

        A parameter two checks pull in OPPOSITE directions has no governing value, and
        inventing one would be the wrong answer this library refuses to give. Its name goes
        in the second tuple and no hint for it goes in the first. A compression spring is
        the case: ``solid-height clearance`` wants a longer ``free_length`` and ``lateral
        buckling`` a shorter one, and the spring's own provenance says so in words --
        "against which the clearance check pulls the other way". Reported together and
        never collapsed, for the reason :meth:`completeness` is: the repairs a caller can
        act on and the conflict they must resolve are different facts.
        """
        grouped: dict[str, list[RepairHint]] = {}
        for entry in self.entries:
            if entry.repair_hint is not None:
                grouped.setdefault(entry.repair_hint.parameter, []).append(entry.repair_hint)
        governing: list[RepairHint] = []
        contested: list[str] = []
        for parameter, hints in grouped.items():
            if len({hint.direction for hint in hints}) > 1:
                contested.append(parameter)
                continue
            directional = [hint for hint in hints if hint.corrective_value is None]
            if directional:
                governing.append(directional[0])
                continue
            pick = max if hints[0].direction is Direction.INCREASE else min
            governing.append(pick(hints, key=lambda hint: hint.corrective_value))
        return (tuple(governing), tuple(contested))

    def governing(self) -> ScorecardEntry | None:
        """The check running closest to (or furthest past) its limit.

        Status outranks utilization, so the governing check honours the same
        precedence as the roll-up in :attr:`status` — a failing check, then one that
        could not run, then an over-engineered one, then the largest
        :attr:`ScorecardEntry.utilization` among the ordinary passes. Without that
        ordering a card can fail on a check carrying no safety factor (every
        deflection and serviceability check is built that way) and still name a
        *passing* check as governing, pointing the reviewer away from the one thing
        that blocks.

        Inside a rung it is the highest utilization, except on ``OVER_MARGIN``: the
        limit being passed there is the top of a declared band, so furthest past it
        is the *lowest* utilization and the most over-engineered check governs.

        ``None`` only when nothing blocks and no check carries a safety factor.
        """
        ranked = [e for e in self.entries if e.utilization is not None or _status_rank(e.status)]
        if not ranked:
            return None

        def worst(entry: ScorecardEntry) -> tuple[int, float]:
            # Within a rung, "closest to its limit" is the HIGHEST utilization — except on
            # the over-margin rung, where the limit being passed is the top of the band and
            # furthest past it is the LOWEST utilization. Ranks never mix under `max`, so
            # inverting inside the one rung is safe.
            utilization = entry.utilization or 0.0
            if entry.status is CheckStatus.OVER_MARGIN:
                return (_status_rank(entry.status), -utilization)
            return (_status_rank(entry.status), utilization)

        return max(ranked, key=worst)

    def governing_shift(self, previous: Scorecard) -> GoverningChange | None:
        """How the governing check moved since ``previous``, or ``None``.

        ``None`` when either card has no check carrying a safety factor, or when
        the same check still governs. Otherwise a :class:`GoverningChange` naming
        both — so a revalidation states that the reference point moved rather than
        leaving the reviewer to notice.
        """
        before = previous.governing()
        after = self.governing()
        if before is None or after is None or before.name == after.name:
            return None
        return GoverningChange(
            previous=before.name,
            current=after.name,
            previous_utilization=before.utilization,
            current_utilization=after.utilization,
        )

    def manufacturability(self) -> tuple[ScorecardEntry, ...]:
        """The findings about making the part rather than whether it holds.

        An entry that addresses a failure mode the catalogue says is normally found in
        production: a feature the shop cannot make as drawn, a fastener no tool reaches, a
        tolerance nobody can measure. They sit beside the physics checks and change none of
        their verdicts; :meth:`physics` is every other entry.
        """
        production = _production_modes()
        return tuple(e for e in self.entries if production.intersection(e.addresses))

    def physics(self) -> tuple[ScorecardEntry, ...]:
        """Every entry but the manufacturability findings: strength, stiffness and the rest."""
        production = _production_modes()
        return tuple(e for e in self.entries if not production.intersection(e.addresses))

    def not_evaluated(self) -> tuple[ScorecardEntry, ...]:
        """The checks that could not run — the gaps, never silently passed."""
        return tuple(e for e in self.entries if e.status is CheckStatus.NOT_EVALUATED)

    def fragile(self, threshold: float = 0.05) -> tuple[ScorecardEntry, ...]:
        """The checks whose attached margin distribution shows a material shortfall.

        A nominal pass can still be fragile: its deterministic verdict stays as it
        is, but this surfaces the checks where the asserted input scatter fails the
        margin more than ``threshold`` of the time — no silent green under
        uncertainty. Empty when no check carries a distribution.
        """
        # Checked here too: an empty card calls no entry, and would answer a NaN threshold
        # with "nothing is fragile".
        threshold = _fragility_threshold(threshold)
        return tuple(e for e in self.entries if e.is_fragile(threshold))

    def report(self) -> str:
        """Every entry, then the summary line — the whole card as a reader reads it.

        :meth:`__str__` is one line on purpose, and that decision left a gap the examples
        fell into: a hundred of them printed a card and a reader ran one to see
        ``scorecard FAIL (3 checks)`` — which check, and by how much, nowhere on the
        screen, while the curated index quoted exactly those numbers. Summarising and
        reporting are two different asks, and now there are two calls. Nothing here is
        computed: it is the entries' own renderings above the summary's own.
        """
        return "\n".join([*(str(entry) for entry in self.entries), str(self)])

    def __str__(self) -> str:
        """One line, carrying the two facts this library asks a reader to report.

        The rule for using a scorecard is "report :attr:`status` and :meth:`governing`, not
        an impression of how the calculation went" — and the lazy path, ``print(card)``,
        used to give the first and drop the second. A reader who sees ``scorecard FAIL
        (2 checks)`` knows something failed and not which check to fix, which is the whole
        of what the card was assembled to tell them.

        The not-evaluated count is here for the other half of the doctrine. "2 checks" over
        a card where one of them could not run is a true sentence that reads as a part
        screened twice.
        """
        counts = f"{len(self.entries)} checks"
        unrun = len(self.not_evaluated())
        if unrun:
            counts += f", {unrun} not evaluated"
        # And the same reasoning one level up: a card of passing checks, one of which fails
        # under its own asserted scatter, read as a clean card.
        fragile = sum(1 for entry in self.entries if entry.is_fragile())
        if fragile:
            counts += f", {fragile} fragile"
        governing = self.governing()
        # Named on a passing card too: there it is the tightest check, which is the one a
        # reader is about to ask about anyway.
        tail = f"; governing: {governing.name}" if governing is not None else ""
        return f"scorecard {self.status.value.upper()} ({counts}){tail}"
