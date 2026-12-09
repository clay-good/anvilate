"""A docstring that publishes a return range is a contract the function has to keep.

"Returns the dimensionless efficiency (0 to 1)" is read by an agent deciding whether a value
needs scaling, and by a person deciding whether it looks right. Fifty-one public analysis
functions state that range. Nothing held them to it, and two claims this week turned out to
be false: a thermodynamic efficiency that returned -0.0 at equilibrium, and a rotor figure
of merit that returned 2.0 for a rotor hovering on half the power momentum theory allows.

Every function here is called where it can be called -- `_uniformly_callable` binds each
argument to the dimension the function's own refusals ask for -- and then one argument at a
time is scaled across six decades. Every float that comes back has to be inside the range it
publishes, or the call has to refuse. A refusal is an answer; a number outside its own
published range is not.
"""

from __future__ import annotations

import re
from functools import lru_cache

import pytest

from anvilate.units import Quantity
from test_fraction_guards import _uniformly_callable

#: "(0 to 1)", "(dimensionless, 0 to 1)", "between 0 and 1".
_RANGE = re.compile(
    r"\((?:dimensionless,?\s*)?0(?:\.0)?\s*(?:to|-|–|and)\s*1(?:\.0)?\)|between 0 and 1"
    r"|\b0 to 1\b",
    re.I,
)
#: The factors one argument at a time is multiplied by.
_LADDER = (1e-6, 1e-3, 0.5, 2.0, 1e3, 1e6)


#: How close a parameter's name has to be, ahead of a range, to own it.
_ATTACHED = 24


def _claims_the_range(function: object, parameters: frozenset[str]) -> bool:
    """Whether the docstring publishes 0-to-1 for the RETURN rather than for a parameter.

    `fatigue_notch_factor` describes its own input -- "the notch sensitivity
    ``notch_sensitivity`` q (0 to 1) scales..." -- and returns K_f, which is at least 1. The
    first draft read any range anywhere in the docstring and called that function a liar.

    The second draft excluded a range with a parameter name anywhere in the preceding sixty
    characters, and that threw away the one function whose broken claim started this:
    `figure_of_merit` writes "...the ``disk_area`` A: FM = (T^{3/2}/√(2·ρ·A))/P. It lies
    between 0 and 1", where the parameter belongs to the formula and the range to the
    result. Proximity is not attribution.

    So a parameter owns a range only if its name ends within `_ATTACHED` characters of it
    with no sentence break between -- "``emissivity`` ε (0 to 1)" -- which is how this
    library writes a parameter's own domain.
    """
    doc = function.__doc__ or ""
    for match in _RANGE.finditer(doc):
        before = doc[: match.start()]
        owned = False
        for mention in re.finditer(r"``([a-z_][a-z0-9_]*)``", before):
            if mention.group(1) not in parameters:
                continue
            between = before[mention.end() :]
            if len(between) <= _ATTACHED and "." not in between:
                owned = True
        if not owned:
            return True
    return False


@lru_cache(maxsize=1)
def _publishing() -> tuple[tuple[str, object, dict], ...]:
    found = []
    for label, function, arguments in _uniformly_callable():
        if _claims_the_range(function, frozenset(arguments)):
            found.append((label, function, arguments))
    return tuple(found)


def _trials(arguments: dict) -> list[dict]:
    trials = [dict(arguments)]
    for name, value in arguments.items():
        for factor in _LADDER:
            if isinstance(value, Quantity):
                trials.append(
                    {
                        **arguments,
                        name: Quantity(
                            magnitude=value.magnitude * factor, unit=str(value.pint.units)
                        ),
                    }
                )
            elif isinstance(value, bool) or not isinstance(value, (int, float)):
                continue
            elif isinstance(value, int):
                trials.append({**arguments, name: max(1, int(value * factor))})
            else:
                trials.append({**arguments, name: value * factor})
    return trials


def test_the_population_is_the_share_of_the_surface_it_claims():
    """A sweep over nothing passes. These two numbers are the sweep's own subject matter."""
    population = _uniformly_callable()
    assert len(population) > 1500, f"the binder reaches {len(population)} functions"
    publishing = _publishing()
    assert len(publishing) >= 38, f"only {len(publishing)} functions found claiming 0 to 1"
    labels = {label for label, _f, _a in publishing}
    assert "rotor_momentum.figure_of_merit" in labels
    assert "fuel_cell.voltage_efficiency" in labels
    # A claim that belongs to a parameter is not read as the return's -- and eleven are
    # written that way, each naming a 0-to-1 input (a power factor, an efficiency, an
    # emissivity, a capacity ratio).
    assert "fatigue.fatigue_notch_factor" not in labels
    assert "thermal.radiation_heat_transfer" not in labels
    assert "electrical.three_phase_power" not in labels


def test_nothing_returns_a_value_outside_the_range_it_publishes():
    outside = []
    answered = 0
    reached = set()
    for label, function, arguments in _publishing():
        for trial in _trials(arguments):
            try:
                got = function(**trial)
            except Exception:  # noqa: BLE001 - a refusal is an answer; it is not a claim broken
                continue
            if not isinstance(got, float) or isinstance(got, bool):
                continue
            answered += 1
            reached.add(label)
            if 0.0 <= got <= 1.0 and not (got == 0.0 and str(got)[0] == "-"):
                continue
            moved = {
                name: str(value)
                for name, value in trial.items()
                if str(value) != str(arguments.get(name))
            }
            outside.append(f"{label} -> {got!r} with {moved or 'its bound call'}")
            break
    # Counted, because a sweep that called nothing would report nothing and read as a clean
    # bill of health. This is the one assertion that says the calls happened.
    assert len(reached) >= 30, f"only {len(reached)} of these functions answered any trial"
    assert answered >= 300, f"the sweep got {answered} numbers back; it has stopped calling"
    assert not outside, (
        "these functions publish a 0-to-1 return and left it; refuse the input or correct "
        f"the docstring: {outside}"
    )


def test_the_sweep_would_notice_a_broken_claim():
    """The gate above passes if the sweep never calls anything, so this breaks one on purpose."""

    def pretending(*, ratio: float) -> float:
        """A ratio that claims a range and leaves it. Returns the fraction (0 to 1)."""
        return ratio * 4.0

    assert _claims_the_range(pretending, frozenset({"ratio"}))
    assert pretending(ratio=0.5) == 2.0

    # And a claim written about a parameter is told apart from one about the return.
    def documented(*, fraction: float) -> float:
        """Takes ``fraction`` (0 to 1) and returns a count."""
        return fraction * 10.0

    assert not _claims_the_range(documented, frozenset({"fraction"}))
    # The negative zero the fuel cell returned is outside the range as this reads it.
    assert str(-0.0)[0] == "-" and -0.0 == 0.0
    with pytest.raises(AssertionError):
        assert not (str(-0.0)[0] == "-")
