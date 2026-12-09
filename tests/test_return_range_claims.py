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
#: A ceiling of 1 stated in symbols or words instead of as a range: "eta_c <= 1", "cannot
#: exceed 1", "always <= 1". The 0-to-1 idiom above is not the only way this library writes a
#: bound down, and a claim the gate cannot read is a claim nothing enforces.
#:
#: Three kinds of text look like this and are not a ceiling on the return:
#:
#: - a slenderness limit, "h/t_w <= 1.10*sqrt(k*E/F_y)" -- hence no "/" or word character
#:   before the symbol, and no digit or point after the 1, which "1.10" would supply;
#: - a demand-over-capacity acceptance criterion, "f_b/F_b <= 1" in `masonry_combined_stress_ratio`
#:   and "at most 1" in `fillet_weld_utilisations`, where a value ABOVE 1 is the overstressed
#:   member the function exists to report and refusing it would hide a failure;
#: - a parameter's own domain, which `_claims_the_range` already tells apart.
_CEILING = re.compile(
    r"(?:(?<![/\w])[A-Za-z\u03b7][\w_]{0,12}\s*(?:\u2264|<=)\s*1(?:\.0)?(?![.\d]))"
    r"|cannot exceed 1(?:\.0)?(?![.\d])|never exceeds? 1(?:\.0)?(?![.\d])"
    r"|always\s*(?:\u2264|<=)\s*1(?:\.0)?(?![.\d])",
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


def _returns_a_number(function: object) -> bool:
    """A bound of 1 is a claim about the RETURN, so a function returning a Quantity has none.

    `sprung_bend_radius` writes "K_s <= 1" about its springback factor and returns a radius
    in millimetres. It sat in the population and was skipped on every call, which made the
    population's own count a slightly larger claim than the sweep could keep.
    """
    # These modules carry `from __future__ import annotations`, so the annotation is the
    # STRING "float" and not the type. Comparing against the type found nothing at all,
    # which in a detector reads exactly like a clean population.
    return getattr(function, "__annotations__", {}).get("return") in (float, "float")


def _claims_a_ceiling(function: object, parameters: frozenset[str]) -> bool:
    """Whether the docstring caps the return at 1 without stating a range."""
    match = _CEILING.search(function.__doc__ or "")
    return (
        bool(match) and _returns_a_number(function) and not _claims_the_range(function, parameters)
    )


@lru_cache(maxsize=1)
def _publishing() -> tuple[tuple[str, object, dict, float | None], ...]:
    """Each function with a published upper bound of 1, and its published lower bound.

    A range claim fixes both ends. A ceiling claim fixes only the top: a second-law
    efficiency written "cannot exceed 1" says nothing about how low it goes, and this does
    not invent a floor the docstring has not promised.
    """
    found = []
    for label, function, arguments in _uniformly_callable():
        if _claims_the_range(function, frozenset(arguments)):
            found.append((label, function, arguments, 0.0))
        elif _claims_a_ceiling(function, frozenset(arguments)):
            found.append((label, function, arguments, None))
    return tuple(found)


def _outside_its_bound(got: float, low: float | None) -> bool:
    """Whether a returned number breaks the bound its docstring published.

    This is a separate function because the SWEEP cannot hold its own threshold honest. The
    library is currently truthful, so nothing it returns presses on the ceiling, and raising
    the ceiling from 1 to a billion left every test passing -- a mutation that survived. The
    number lives here, where `test_the_bound_is_checked_at_its_own_edges` touches both sides
    of it with values no analysis function has to supply.
    """
    if got > 1.0:
        return True
    if low is not None and got < low:
        return True
    # -0.0 is not below zero and is not the answer either: it is what `thermodynamic_efficiency`
    # returned at equilibrium under a sentence saying the case could not arise.
    return low == 0.0 and got == 0.0 and str(got)[0] == "-"


def test_the_bound_is_checked_at_its_own_edges():
    """The threshold, touched from both sides. A mutation of it has to fail something."""
    assert not _outside_its_bound(0.0, 0.0)
    assert not _outside_its_bound(1.0, 0.0)
    assert not _outside_its_bound(0.5, 0.0)
    assert _outside_its_bound(1.0 + 1e-12, 0.0)
    assert _outside_its_bound(2.0, 0.0)
    assert _outside_its_bound(-1e-12, 0.0)
    assert _outside_its_bound(-0.0, 0.0)
    # A ceiling claim fixes only the top, so a negative value is not a broken promise.
    assert not _outside_its_bound(-5.0, None)
    assert not _outside_its_bound(-0.0, None)
    assert _outside_its_bound(1.5, None)
    # The two real figures this sweep has caught.
    assert _outside_its_bound(2.0, 0.0), "the rotor figure of merit"
    assert _outside_its_bound(-0.0, 0.0), "the fuel-cell efficiency at equilibrium"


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
    assert len(publishing) >= 42, f"only {len(publishing)} functions publish a bound of 1"
    labels = {label for label, _f, _a, _lo in publishing}
    assert "rotor_momentum.figure_of_merit" in labels
    assert "fuel_cell.voltage_efficiency" in labels
    # A ceiling written in symbols or words counts, and only the top end of it does.
    ceilings = {label for label, _f, _a, low in publishing if low is None}
    assert "power_cycles.heat_engine_second_law_efficiency" in ceilings
    assert "refrigeration.second_law_efficiency" in ceilings
    assert "isentropic_efficiency.compressor_isentropic_efficiency" in ceilings
    assert "column.aisc_effective_length_factor_braced" in ceilings
    # A demand-over-capacity ratio is not capped: above 1 is the overstressed member.
    assert "masonry.masonry_combined_stress_ratio" not in labels
    # Nor does a ceiling written about a parameter of a function that returns a LENGTH.
    assert "sheetmetal.sprung_bend_radius" not in labels
    assert "en1993_welds.fillet_weld_utilisations" not in labels
    # Nor is a slenderness limit of 1.10 a ceiling of 1.
    assert "beam.aisc_web_shear_strength" not in labels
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
    for label, function, arguments, low in _publishing():
        for trial in _trials(arguments):
            try:
                got = function(**trial)
            except Exception:  # noqa: BLE001 - a refusal is an answer; it is not a claim broken
                continue
            if not isinstance(got, float) or isinstance(got, bool):
                continue
            answered += 1
            reached.add(label)
            if not _outside_its_bound(got, low):
                continue
            moved = {
                name: str(value)
                for name, value in trial.items()
                if str(value) != str(arguments.get(name))
            }
            published = "0 to 1" if low == 0.0 else "at most 1"
            outside.append(f"{label} -> {got!r} ({published}) with {moved or 'its bound call'}")
            break
    # Counted, because a sweep that called nothing would report nothing and read as a clean
    # bill of health. This is the one assertion that says the calls happened.
    assert len(reached) >= 30, f"only {len(reached)} of these functions answered any trial"
    assert answered >= 300, f"the sweep got {answered} numbers back; it has stopped calling"
    assert not outside, (
        "these functions publish a bound on their return and left it; refuse the input or "
        f"correct the docstring: {outside}"
    )


def test_the_ceiling_reader_tells_the_four_lookalikes_apart():
    """By text, because each of these was a false hit of a draft of `_CEILING`.

    Three kinds of sentence look like a cap on the return and are not one, and the fourth
    is the real thing. An empty finding here would read the same as a correct one, so each
    is pinned with the words it came from.
    """
    # A slenderness limit. "1.10" is not "1", and h/t_w is not a return.
    assert not _CEILING.search("applies where h/t_w <= 1.10*sqrt(k*E/F_y)")
    assert not _CEILING.search("for h/t <= 1.10 the web yields in shear")
    # A demand-over-capacity acceptance criterion: above 1 is the member that fails.
    assert not _CEILING.search("the section is adequate when f_b/F_b <= 1")
    # The real thing, in each spelling the library uses.
    assert _CEILING.search("so eta_c <= 1 for a real compressor")
    assert _CEILING.search("the second-law efficiency cannot exceed 1")
    assert _CEILING.search("K for a braced frame is always <= 1")
    assert _CEILING.search("\u03b7_t \u2264 1 by the definition of the ideal")

    # And a ceiling claimed by a function that returns a length is not a claim on a number.
    def radius(*, springback_factor: float) -> Quantity:
        """Sprung radius from ``springback_factor`` K_s, where K_s <= 1."""
        return Quantity(magnitude=springback_factor, unit="mm")

    assert not _returns_a_number(radius)
    assert not _claims_a_ceiling(radius, frozenset({"springback_factor"}))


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
