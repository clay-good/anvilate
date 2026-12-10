"""Every declared beam deflection formula evaluates to the deflection it ships with.

`BeamBendingResult.deflection_formula` is a string. The structural pack renders it into a
calculation report, into the evidence bundle and into `anvilate check --show-work`, cited
as AISC 360-16 §L3 — and nothing checked that the expression is the one the function
evaluated. A transposed coefficient (185 for 184, L³ for L⁴) would have shipped a worked
calculation that disagrees with its own answer, in a document somebody signs, and every
test in the suite would still have passed: the deflection is computed from the code, not
from the string.

So this reads the formula back. Each case below is called with real quantities, the
declared symbols are substituted into the symbolic form, the result is evaluated as
arithmetic, and it has to come out at the `max_deflection` the same call returned. It is
the one assertion that can catch a formula which is merely plausible.

The evaluator is deliberately small and refuses what it does not understand — an
unsubstituted symbol, a character it cannot map — because a lenient one would pass a
formula it silently failed to read.
"""

from __future__ import annotations

import pytest

from anvilate.analysis import beam
from anvilate.units import Quantity
from formula_arithmetic import _arithmetic, _si

# Every load case in `anvilate.analysis.beam` that returns a BeamBendingResult, with
# arguments that put it well inside its own domain. Deliberately asymmetric numbers: a
# 2 m offset on a 4 m span makes half the formulas below agree with a wrong one.
_SECTION = {
    "second_moment": Quantity.parse("2.4e7 mm^4"),
    "extreme_fibre": Quantity.parse("75 mm"),
    "elastic_modulus": Quantity.parse("200 GPa"),
}
_SPAN = {"length": Quantity.parse("4 m")}
_FORCE = {"force": Quantity.parse("12 kN")}
_UDL = {"distributed_load": Quantity.parse("5 kN/m")}
_TRIANGLE = {"peak_distributed_load": Quantity.parse("5 kN/m")}
_COUPLE = {"moment": Quantity.parse("8 kN*m")}
_OFFSET = {"load_position": Quantity.parse("1.5 m")}
_PATCH = {"loaded_length": Quantity.parse("1.5 m")}

_CASES = [
    (beam.cantilever_end_load, {**_FORCE, **_SPAN, **_SECTION}),
    (beam.cantilever_offset_load, {**_FORCE, **_OFFSET, **_SPAN, **_SECTION}),
    (beam.cantilever_uniform_load, {**_UDL, **_SPAN, **_SECTION}),
    (beam.cantilever_partial_uniform_load, {**_UDL, **_PATCH, **_SPAN, **_SECTION}),
    (beam.cantilever_center_patch_load, {**_UDL, **_PATCH, **_SPAN, **_SECTION}),
    (beam.cantilever_triangular_load, {**_TRIANGLE, **_SPAN, **_SECTION}),
    (beam.cantilever_triangular_load_peak_at_tip, {**_TRIANGLE, **_SPAN, **_SECTION}),
    (beam.cantilever_end_moment, {**_COUPLE, **_SPAN, **_SECTION}),
    (beam.cantilever_offset_moment, {**_COUPLE, **_OFFSET, **_SPAN, **_SECTION}),
    (beam.simply_supported_center_load, {**_FORCE, **_SPAN, **_SECTION}),
    (beam.simply_supported_offset_load, {**_FORCE, **_OFFSET, **_SPAN, **_SECTION}),
    (
        beam.simply_supported_symmetric_point_loads,
        {**_FORCE, "load_offset": Quantity.parse("1.5 m"), **_SPAN, **_SECTION},
    ),
    (beam.simply_supported_uniform_load, {**_UDL, **_SPAN, **_SECTION}),
    (beam.simply_supported_partial_uniform_load, {**_UDL, **_PATCH, **_SPAN, **_SECTION}),
    (beam.simply_supported_center_patch_load, {**_UDL, **_PATCH, **_SPAN, **_SECTION}),
    (beam.simply_supported_triangular_load, {**_TRIANGLE, **_SPAN, **_SECTION}),
    (beam.simply_supported_end_moment, {**_COUPLE, **_SPAN, **_SECTION}),
    (beam.simply_supported_offset_moment, {**_COUPLE, **_OFFSET, **_SPAN, **_SECTION}),
    (beam.fixed_pinned_center_load, {**_FORCE, **_SPAN, **_SECTION}),
    (beam.fixed_pinned_offset_load, {**_FORCE, **_OFFSET, **_SPAN, **_SECTION}),
    (beam.fixed_pinned_uniform_load, {**_UDL, **_SPAN, **_SECTION}),
    (beam.fixed_pinned_partial_uniform_load, {**_UDL, **_PATCH, **_SPAN, **_SECTION}),
    (beam.fixed_pinned_center_patch_load, {**_UDL, **_PATCH, **_SPAN, **_SECTION}),
    (beam.fixed_pinned_triangular_load, {**_TRIANGLE, **_SPAN, **_SECTION}),
    (beam.fixed_pinned_triangular_load_peak_at_prop, {**_TRIANGLE, **_SPAN, **_SECTION}),
    (beam.fixed_pinned_end_moment, {**_COUPLE, **_SPAN, **_SECTION}),
    (
        beam.overhang_tip_load,
        {
            **_FORCE,
            "back_span": Quantity.parse("4 m"),
            "overhang": Quantity.parse("1.5 m"),
            **_SECTION,
        },
    ),
    (
        beam.overhang_uniform_load,
        {
            **_UDL,
            "back_span": Quantity.parse("4 m"),
            "overhang": Quantity.parse("1.5 m"),
            **_SECTION,
        },
    ),
    (beam.fixed_fixed_center_load, {**_FORCE, **_SPAN, **_SECTION}),
    (beam.fixed_fixed_offset_load, {**_FORCE, **_OFFSET, **_SPAN, **_SECTION}),
    (beam.fixed_fixed_uniform_load, {**_UDL, **_SPAN, **_SECTION}),
    (beam.fixed_fixed_partial_uniform_load, {**_UDL, **_PATCH, **_SPAN, **_SECTION}),
    (beam.fixed_fixed_center_patch_load, {**_UDL, **_PATCH, **_SPAN, **_SECTION}),
    (beam.fixed_fixed_triangular_load, {**_TRIANGLE, **_SPAN, **_SECTION}),
]

# Cases whose declared formula depends on which branch ran. The table above reaches one
# branch of each; these reach the other, because a formula chosen by an `if` is two
# formulas and checking one of them checks half the code.
_CASES += [
    # a > (√2 − 1)·L puts the propped cantilever's peak past the load rather than short of it.
    (
        beam.fixed_pinned_offset_load,
        {**_FORCE, "load_position": Quantity.parse("2.5 m"), **_SPAN, **_SECTION},
    ),
    # A short overhang on a long back span lifts more than it drops, so the governing
    # movement — and the formula — is the uplift rather than the tip.
    (
        beam.overhang_tip_load,
        {
            **_FORCE,
            "back_span": Quantity.parse("4 m"),
            "overhang": Quantity.parse("0.5 m"),
            **_SECTION,
        },
    ),
    (
        beam.overhang_uniform_load,
        {
            **_UDL,
            "back_span": Quantity.parse("4 m"),
            "overhang": Quantity.parse("0.5 m"),
            **_SECTION,
        },
    ),
]


def test_both_branches_of_a_branching_case_are_actually_reached():
    """The extra rows above are only worth their space if they take the other branch.

    A geometry that happened to land on the same side would leave the second formula
    unexercised while the file looked as though it covered it.
    """
    seen: dict[str, set[str]] = {}
    for function, arguments in _CASES:
        result = function(**arguments)
        seen.setdefault(function.__name__, set()).add(result.deflection_formula)
    branching = ["fixed_pinned_offset_load", "overhang_tip_load", "overhang_uniform_load"]
    for name in branching:
        assert len(seen[name]) == 2, f"{name} declared one formula for both rows: {seen[name]}"


def test_the_case_table_covers_every_load_case_in_the_module():
    """Without this the file proves whatever the table happens to list.

    A new load case added to `beam` with a wrong formula string is exactly the failure this
    file exists to catch, and it would be caught by nothing if the table were allowed to
    fall behind the module.
    """
    import inspect

    returns_a_result = {
        name
        for name, function in vars(beam).items()
        if inspect.isfunction(function)
        and not name.startswith("_")
        and inspect.signature(function).return_annotation == "BeamBendingResult"
    }
    listed = {function.__name__ for function, _ in _CASES}
    assert returns_a_result - listed == set(), (
        "these load cases return a BeamBendingResult and are not in the table: "
        f"{sorted(returns_a_result - listed)}"
    )
    # Not one row per case: a branching case is listed twice on purpose, once per branch.
    assert len(_CASES) == len(listed) + 3, "the branch rows changed without this count"


@pytest.mark.parametrize(
    ("function", "arguments"),
    [pytest.param(f, a, id=f.__name__) for f, a in _CASES],
)
def test_a_declared_formula_evaluates_to_the_deflection_it_ships_with(function, arguments):
    result = function(**arguments)
    if result.deflection_formula is None:
        # The plate suite's version of this skip has always demanded a reason first; this
        # one did not, so a case could lose its formula and turn its own gate off quietly.
        assert result.deflection_underived is not None, "a case with no formula must say why"
        pytest.skip("declares no closed form")
    values = {item.symbol: _si(item.value) for item in result.deflection_inputs}
    computed = _arithmetic(result.deflection_formula, values)
    expected = result.max_deflection.pint.to_base_units().magnitude
    assert computed == pytest.approx(expected, rel=1e-9), (
        f"{function.__name__} declares {result.deflection_formula!r}, which evaluates to "
        f"{computed * 1000:.6g} mm; it returned {expected * 1000:.6g} mm"
    )


def test_the_evaluator_notices_a_formula_that_is_merely_plausible():
    """The gate's own gate. An evaluator that returned the answer it was checking, or that
    swallowed what it could not parse, would pass every case above for ever.
    """
    values = {"F": 12000.0, "L": 4.0, "E": 2e11, "I": 2.4e-5}
    right = _arithmetic("δ = F·L³/(3·E·I)", values)
    assert right == pytest.approx(12000.0 * 4.0**3 / (3 * 2e11 * 2.4e-5))
    # The transposition this file exists to catch: one character in the exponent.
    assert _arithmetic("δ = F·L⁴/(3·E·I)", values) != pytest.approx(right)
    # And a coefficient off by one.
    assert _arithmetic("δ = F·L³/(4·E·I)", values) != pytest.approx(right)

    # The three-halves power, which is written as the square root of a cube.
    assert _arithmetic("δ = F·√((L² − I)³)/(3·E·I)", values) == pytest.approx(
        12000.0 * (4.0**2 - 2.4e-5) ** 1.5 / (3 * 2e11 * 2.4e-5)
    )

    with pytest.raises(AssertionError, match="names symbols nothing declared"):
        _arithmetic("δ = F·a·L³/(3·E·I)", values)
    with pytest.raises(AssertionError, match="cannot read"):
        _arithmetic("δ = F·L³/(3·E·I) ± 0", values)


def test_the_cases_that_declare_no_closed_form_are_these_six_and_no_others():
    """A skip keyed on the code under test lets that code switch off its own gate.

    `test_a_declared_formula_evaluates_to_the_deflection_it_ships_with` skips a case whose
    `deflection_formula` is None, and the completeness census above only holds that every
    load case is IN the table -- not that it still ships a formula. So a case could trade
    its closed form for an `Underived` and the suite would report one more skip and one
    less check, which no number anybody reads would move.

    Each of these six is a peak located numerically rather than written down: a partial or
    patch load whose maximum sits where a derivative vanishes, not at a named station. That
    is `DerivationAbsence.NUMERIC_RESULT`, and a case that stops declaring a formula for
    any OTHER reason fails here too, not only a seventh case.
    """
    from anvilate.derivation import DerivationAbsence

    absent = {
        function.__name__: function(**arguments).deflection_underived
        for function, arguments in _CASES
        if function(**arguments).deflection_formula is None
    }
    assert sorted(absent) == [
        "fixed_fixed_partial_uniform_load",
        "fixed_pinned_center_patch_load",
        "fixed_pinned_partial_uniform_load",
        "fixed_pinned_triangular_load_peak_at_prop",
        "simply_supported_offset_moment",
        "simply_supported_partial_uniform_load",
    ], sorted(absent)
    for name, underived in absent.items():
        assert underived is not None, name
        assert underived.kind is DerivationAbsence.NUMERIC_RESULT, (name, underived.kind)
