"""EN 1993-1-8 §4.5.3 fillet welds, against Gresnigt's Table 1 (Eurosteel 2014)."""

from __future__ import annotations

from math import sqrt

import pytest

from anvilate.analysis.en1993_welds import (
    FilletWeldMethod,
    WeldedSteelGrade,
    fillet_weld_design_shear_strength,
    fillet_weld_throat_components,
    fillet_weld_utilisations,
    weld_correlation_factor,
)
from anvilate.refusal import RefusalError
from anvilate.units import Quantity

Q = Quantity.parse
_M2 = 1.25

#: Table 1 up to S460: grade, f_y, f_u, β_w, f_w.u.end, f_w.u.side, and the full-strength
#: throat as a share of t. S355 has three rows, one f_u for each product standard.
_TABLE_1 = [
    (WeldedSteelGrade.S235, 235, 360, 0.80, 255, 208, 0.46),
    (WeldedSteelGrade.S355, 355, 510, 0.90, 321, 262, 0.55),
    (WeldedSteelGrade.S355, 355, 490, 0.90, 308, 251, 0.58),
    (WeldedSteelGrade.S355, 355, 470, 0.90, 295, 241, 0.60),
    (WeldedSteelGrade.S420, 420, 520, 1.00, 294, 240, None),  # see the S420 test below
    (WeldedSteelGrade.S460, 460, 540, 1.00, 305, 249, 0.75),
]


def _mpa(value: float) -> Quantity:
    return Quantity(magnitude=value, unit="MPa")


def _utilisations(method, sigma, tau_across, tau_along, *, f_u=360.0, beta=0.8):
    return fillet_weld_utilisations(
        method=method,
        normal_perpendicular=_mpa(sigma),
        shear_perpendicular=_mpa(tau_across),
        shear_parallel=_mpa(tau_along),
        ultimate_strength=_mpa(f_u),
        correlation_factor=beta,
        partial_factor_m2=_M2,
    )


def _weld_strength(method, f_u, beta, *, transverse, parallel) -> float:
    """The force per unit throat area at which the governing utilisation is 1, in MPa.

    The load is 1 N on a 1 mm x 1 mm throat. Every check is linear in the load, so the
    strength is the reciprocal of the largest utilisation.
    """
    sigma, across, along = fillet_weld_throat_components(
        transverse_force=Quantity(magnitude=transverse, unit="N"),
        parallel_force=Quantity(magnitude=parallel, unit="N"),
        length=Q("1 mm"),
        throat=Q("1 mm"),
    )
    used = _utilisations(
        method, sigma.magnitude, across.magnitude, along.magnitude, f_u=f_u, beta=beta
    )
    return 1.0 / max(used.values())


@pytest.mark.parametrize(
    ("grade", "f_y", "f_u", "beta", "end", "side", "throat"),
    _TABLE_1,
    ids=[f"{row[0].value}-fu{row[2]}" for row in _TABLE_1],
)
def test_table_1_replays_to_its_printed_precision(grade, f_y, f_u, beta, end, side, throat):
    """β_w, both strengths and the full-strength throat, for each grade up to S460."""
    assert weld_correlation_factor(grade=grade) == beta
    directional = FilletWeldMethod.DIRECTIONAL
    end_strength = _weld_strength(directional, f_u, beta, transverse=1.0, parallel=0.0)
    side_strength = _weld_strength(directional, f_u, beta, transverse=0.0, parallel=1.0)
    assert abs(end_strength - end) <= 0.5
    assert abs(side_strength - side) <= 0.5
    if throat is not None:
        assert abs(f_y / (2 * end_strength) - throat) <= 0.005


def test_the_papers_s420_throat_does_not_follow_from_its_own_column():
    """Table 1 prints 0,75·t for S420; its own f_y and f_w.u.end give 0,714·t."""
    end = _weld_strength(FilletWeldMethod.DIRECTIONAL, 520.0, 1.0, transverse=1.0, parallel=0.0)
    assert 420 / (2 * end) == pytest.approx(0.7139, abs=5e-5)
    assert 420 / (2 * 294) == pytest.approx(0.714, abs=5e-4)  # from the printed strength too


def test_every_grade_carries_table_4_1s_factor():
    published = {"S235": 0.80, "S275": 0.85, "S355": 0.90, "S420": 1.00, "S460": 1.00}
    assert {g.value: weld_correlation_factor(grade=g) for g in WeldedSteelGrade} == published


def test_a_stronger_steel_can_give_a_weaker_weld():
    """The paper calls this "not logical"; it follows from β_w dividing."""
    s355, s420 = (
        fillet_weld_design_shear_strength(
            ultimate_strength=_mpa(f_u),
            correlation_factor=weld_correlation_factor(grade=grade),
            partial_factor_m2=_M2,
        ).magnitude
        for grade, f_u in ((WeldedSteelGrade.S355, 510.0), (WeldedSteelGrade.S420, 520.0))
    )
    assert s355 == pytest.approx(261.73, abs=0.005)
    assert s420 == pytest.approx(240.18, abs=0.005)


# --- The two methods --------------------------------------------------------------------


def test_the_methods_agree_along_the_weld_and_differ_by_1_22_across_it():
    """§2.3 of the paper: the same throat for side welds, a factor of √3/√2 for end welds."""
    for _, _, f_u, beta, *_ in _TABLE_1:
        along = [
            _weld_strength(m, f_u, beta, transverse=0.0, parallel=1.0) for m in FilletWeldMethod
        ]
        assert along[0] == pytest.approx(along[1], rel=1e-12)
        directional, simplified = (
            _weld_strength(m, f_u, beta, transverse=1.0, parallel=0.0)
            for m in (FilletWeldMethod.DIRECTIONAL, FilletWeldMethod.SIMPLIFIED)
        )
        assert directional / simplified == pytest.approx(sqrt(1.5), rel=1e-12)


def test_the_simplified_method_is_the_force_over_f_vwd_times_a():
    """The throat-stress form is the clause's own F_w,Ed ≤ f_vw,d·a, worked by hand.

    30 kN across and 40 kN along make a 50 kN resultant on a 5 mm x 100 mm throat, which is
    100 MPa against S235's f_vw,d of 207,85 MPa.
    """
    sigma, across, along = fillet_weld_throat_components(
        transverse_force=Q("30 kN"),
        parallel_force=Q("40 kN"),
        length=Q("10 cm"),
        throat=Q("5 mm"),
    )
    used = fillet_weld_utilisations(
        method=FilletWeldMethod.SIMPLIFIED,
        normal_perpendicular=sigma,
        shear_perpendicular=across,
        shear_parallel=along,
        ultimate_strength=Q("360 MPa"),
        correlation_factor=0.8,
        partial_factor_m2=_M2,
    )
    assert used == {"resultant": pytest.approx(100.0 / 207.846, rel=1e-5)}


def test_the_combined_check_weights_each_shear_by_three_and_the_normal_stress_by_one():
    """Each component alone, against the S235 limit of 360 MPa, then all three together."""
    directional = FilletWeldMethod.DIRECTIONAL
    assert _utilisations(directional, 100, 0, 0)["combined"] == pytest.approx(0.277778, abs=1e-6)
    assert _utilisations(directional, 0, 100, 0)["combined"] == pytest.approx(0.481125, abs=1e-6)
    assert _utilisations(directional, 0, 0, 100)["combined"] == pytest.approx(0.481125, abs=1e-6)
    # √(100² + 3·(50² + 70²)) = √32200 = 179,444
    all_three = _utilisations(directional, 100, 50, 70)["combined"]
    assert all_three == pytest.approx(0.498455, abs=1e-6)


# --- The 0,9 ----------------------------------------------------------------------------


def test_the_normal_stress_limit_carries_the_0_9():
    """σ⊥ = f_u/γ_M2 = 288 MPa would exactly pass the JRC report's form; with 0,9 it fails."""
    used = _utilisations(FilletWeldMethod.DIRECTIONAL, 288.0, 0.0, 0.0)
    assert used["normal"] == pytest.approx(1 / 0.9, rel=1e-12)
    # The first inequality passes it, so only the second catches this weld.
    assert used["combined"] == pytest.approx(0.8, rel=1e-12)


@pytest.mark.parametrize("grade", list(WeldedSteelGrade))
def test_the_second_inequality_governs_only_when_the_throat_shear_is_small(grade):
    """The crossover is τ/(f_u/γ_M2) = √((1/β_w² − 0,81)/3) at the σ⊥ limit."""
    beta = weld_correlation_factor(grade=grade)
    unit = 400.0 / _M2
    crossover = sqrt((1 / beta**2 - 0.81) / 3)
    for share, normal_governs in ((0.98, True), (1.02, False)):
        used = _utilisations(
            FilletWeldMethod.DIRECTIONAL,
            0.9 * unit,
            share * crossover * unit,
            0,
            f_u=400,
            beta=beta,
        )
        assert (used["normal"] > used["combined"]) is normal_governs
    # It never governs an equal-leg fillet loaded square to its axis, where σ⊥ = τ⊥.
    square = _utilisations(FilletWeldMethod.DIRECTIONAL, 100, 100, 0, f_u=400, beta=beta)
    assert square["combined"] > square["normal"]


def test_signs_do_not_change_a_utilisation():
    for method in FilletWeldMethod:
        expected = _utilisations(method, 100, 50, 70)
        for signs in ((-1, 1, 1), (1, -1, 1), (1, 1, -1), (-1, -1, -1)):
            flipped = [s * v for s, v in zip(signs, (100, 50, 70), strict=True)]
            assert _utilisations(method, *flipped) == pytest.approx(expected, rel=1e-12)


def test_gamma_m2_divides_every_resistance():
    common = {
        "normal_perpendicular": Q("100 MPa"),
        "shear_perpendicular": Q("50 MPa"),
        "shear_parallel": Q("70 MPa"),
        "ultimate_strength": Q("360 MPa"),
        "correlation_factor": 0.8,
    }
    for method in FilletWeldMethod:
        low = fillet_weld_utilisations(method=method, partial_factor_m2=1.0, **common)
        high = fillet_weld_utilisations(method=method, partial_factor_m2=1.35, **common)
        for check in low:
            assert high[check] == pytest.approx(1.35 * low[check], rel=1e-12)


# --- Refusals ---------------------------------------------------------------------------


_GOOD_CHECK = {
    "method": FilletWeldMethod.DIRECTIONAL,
    "normal_perpendicular": Q("100 MPa"),
    "shear_perpendicular": Q("50 MPa"),
    "shear_parallel": Q("70 MPa"),
    "ultimate_strength": Q("360 MPa"),
    "correlation_factor": 0.8,
    "partial_factor_m2": _M2,
}
_GOOD_FORCES = {
    "transverse_force": Q("30 kN"),
    "parallel_force": Q("40 kN"),
    "length": Q("100 mm"),
    "throat": Q("5 mm"),
}


def test_an_undeclared_method_refuses_naming_both():
    for method in (None, "directional"):
        with pytest.raises(RefusalError, match="method must be a FilletWeldMethod") as refusal:
            fillet_weld_utilisations(**{**_GOOD_CHECK, "method": method})
        assert "directional method of 4.5.3.2" in str(refusal.value)
        assert "simplified method of 4.5.3.3" in str(refusal.value)
        assert refusal.value.remedies[0].subject == "method"


@pytest.mark.parametrize(
    ("name", "value"),
    [
        *((s, Q("5 mm")) for s in ("normal_perpendicular", "shear_perpendicular")),
        ("shear_parallel", 70.0),
        ("normal_perpendicular", _mpa(float("nan"))),
        ("shear_perpendicular", _mpa(float("inf"))),
        ("shear_parallel", _mpa(float("nan"))),
        ("ultimate_strength", Q("0 MPa")),
        ("ultimate_strength", _mpa(float("nan"))),
        ("correlation_factor", 0.79),
        ("correlation_factor", 1.01),
        ("correlation_factor", float("nan")),
        ("correlation_factor", True),
        ("partial_factor_m2", 0.99),
        ("partial_factor_m2", float("nan")),
        ("partial_factor_m2", "1.25"),
    ],
)
def test_an_unusable_check_input_refuses_by_name(name, value):
    with pytest.raises(RefusalError, match=name) as refusal:
        fillet_weld_utilisations(**{**_GOOD_CHECK, name: value})
    assert refusal.value.remedies[0].subject == name


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("transverse_force", Q("30 mm")),
        ("parallel_force", Quantity(magnitude=float("nan"), unit="kN")),
        ("length", Q("0 mm")),
        ("throat", Q("-5 mm")),
        ("throat", Q("5 kN")),
    ],
)
def test_an_unusable_force_or_dimension_refuses_by_name(name, value):
    with pytest.raises(RefusalError, match=name) as refusal:
        fillet_weld_throat_components(**{**_GOOD_FORCES, name: value})
    assert refusal.value.remedies[0].subject == name


def test_a_weld_carrying_nothing_refuses():
    with pytest.raises(RefusalError, match="both zero"):
        fillet_weld_throat_components(
            **{**_GOOD_FORCES, "transverse_force": Q("0 N"), "parallel_force": Q("0 N")}
        )


def test_a_grade_outside_table_4_1_refuses_and_lists_the_grades():
    with pytest.raises(RefusalError, match="S235, S275, S355, S420, S460"):
        weld_correlation_factor(grade="S690")


def test_the_ends_of_table_4_1s_range_are_accepted():
    for beta in (0.8, 1.0):
        strength = fillet_weld_design_shear_strength(
            ultimate_strength=Q("360 MPa"), correlation_factor=beta, partial_factor_m2=1.0
        )
        assert strength.magnitude == pytest.approx(360 / (sqrt(3) * beta), rel=1e-12)
