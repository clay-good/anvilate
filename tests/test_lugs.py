"""The lug screen, anchored to the worked example in AFFDL-TR-69-42 §9.6.

That example is a 2024-T351 female lug — D = 1.00 in, t = 0.50 in, w = 2.50 in,
e = 1.25 in, F_tux = 64 ksi, F_tyx = 40 ksi, e_u = 0.12 — and it prints both allowables:
28,600 lb in shear-bearing from K = 1.46 at e/D = 1.25, and 57,898 lb in net tension for
the *pair* of female lugs from K_n = 0.74 at D/w = 0.40. The exact arithmetic behind the
first is 1.304 × 1.46 × 0.75 × 40,000 × 1.00 × 0.50 = 28,557.6 lb, which the manual
rounds; the second is 2 × 1.304 × 0.74 × 40,000 × 1.50 × 0.50 = 57,897.6 lb, which it
does not round, so the two together pin the a/D reduction, the 1.304 yield cap and both
bearing areas.

The interaction rule comes from NASA TM X-73305 §B2.3.0, which prints it where
AFFDL-TR-69-42 only plots it, and it is checked both ways: the factor of safety scales a
load to the point where the interaction is exactly 1.
"""

from __future__ import annotations

import math

import pytest
from pydantic import ValidationError

from anvilate.analysis.lugs import (
    LugAllowable,
    LugChartValue,
    lug_axial_allowable,
    lug_bushing_allowable,
    lug_oblique_allowable,
    lug_oblique_scorecard,
    lug_scorecard,
    lug_shape_parameter,
    lug_transverse_allowable,
)
from anvilate.refusal import RefusalError
from anvilate.scorecard import CheckStatus
from anvilate.units import Quantity

_LBF = 4.4482216152605
_MANUAL = "AFFDL-TR-69-42 §9.6"

_BEARING = LugChartValue(
    value=1.46, read_at=1.25, covers=(0.5, 4.0), figure="Figure 9-2", source=_MANUAL
)
_NET_TENSION = LugChartValue(
    value=0.74, read_at=0.40, covers=(0.0, 1.0), figure="Figure 9-4", source=_MANUAL
)
_TRANSVERSE = LugChartValue(
    value=0.68, read_at=0.90, covers=(0.0, 1.4), figure="Figure 9-8", source=_MANUAL
)


def _inch(value: float) -> Quantity:
    return Quantity(magnitude=value, unit="inch")


def _psi(value: float) -> Quantity:
    return Quantity(magnitude=value, unit="psi")


def _female_lug(
    *,
    thickness: float = 0.50,
    elongation: float = 0.12,
    bearing: LugChartValue = _BEARING,
    net_tension: LugChartValue = _NET_TENSION,
) -> LugAllowable:
    return lug_axial_allowable(
        diameter=_inch(1.00), thickness=_inch(thickness), width=_inch(2.50),
        edge_distance=_inch(1.25), cross_grain_ultimate=_psi(64_000.0),
        cross_grain_yield=_psi(40_000.0), ultimate_tensile=_psi(64_000.0),
        tensile_yield=_psi(40_000.0), ultimate_elongation=elongation,
        bearing=bearing, net_tension=net_tension,
    )  # fmt: skip


def _transverse_lug(*, elongation: float = 0.12, shape: float = 0.90) -> LugAllowable:
    return lug_transverse_allowable(
        diameter=_inch(1.00), thickness=_inch(0.50), cross_grain_ultimate=_psi(64_000.0),
        cross_grain_yield=_psi(40_000.0), ultimate_elongation=elongation,
        shape_parameter=shape,
        transverse=LugChartValue(
            value=_TRANSVERSE.value, read_at=shape, covers=_TRANSVERSE.covers,
            figure=_TRANSVERSE.figure, source=_TRANSVERSE.source,
        ),
    )  # fmt: skip


def test_the_worked_female_lug_matches_both_allowables_the_manual_prints():
    allowable = _female_lug()
    bearing, tension = allowable.modes
    assert bearing.load / _LBF == pytest.approx(1.304 * 1.46 * 0.75 * 40_000 * 0.5, rel=1e-9)
    assert bearing.load / _LBF == pytest.approx(28_557.6, abs=0.1)
    # The manual's own rounding of that number.
    assert bearing.load / _LBF == pytest.approx(28_600.0, abs=50.0)
    # §9.6 prints the net section for the pair of lugs.
    assert 2 * tension.load / _LBF == pytest.approx(57_898.0, abs=1.0)
    # Shear-bearing governs, as the manual's two numbers do.
    assert allowable.governing == "shear-bearing"
    assert allowable.load == bearing.load
    assert allowable.not_evaluated == ""


def test_a_long_lug_drops_the_a_over_d_reduction_and_gets_stronger():
    """Equation (9-1a) applies below e/D = 1.5 and (9-1b) at or above it."""
    long_lug = lug_axial_allowable(
        diameter=_inch(1.00), thickness=_inch(0.50), width=_inch(2.50),
        edge_distance=_inch(1.50), cross_grain_ultimate=_psi(64_000.0),
        cross_grain_yield=_psi(40_000.0), ultimate_tensile=_psi(64_000.0),
        tensile_yield=_psi(40_000.0), ultimate_elongation=0.12,
        bearing=LugChartValue(
            value=1.46, read_at=1.50, covers=(0.5, 4.0), figure="Figure 9-2", source=_MANUAL
        ),
        net_tension=_NET_TENSION,
    )  # fmt: skip
    short = _female_lug().modes[0].load
    # e/D = 1.5 exactly: the same K now acts on the full bearing area, 1/0.75 more load.
    assert long_lug.modes[0].load == pytest.approx(short / 0.75, rel=1e-12)


def test_a_material_below_the_yield_cap_keeps_its_ultimate_allowable():
    """Equation (9-3a), the branch the manual's own lug does not take."""
    ductile = lug_axial_allowable(
        diameter=_inch(1.00), thickness=_inch(0.50), width=_inch(2.50),
        edge_distance=_inch(1.25), cross_grain_ultimate=_psi(50_000.0),
        cross_grain_yield=_psi(40_000.0), ultimate_tensile=_psi(50_000.0),
        tensile_yield=_psi(40_000.0), ultimate_elongation=0.12,
        bearing=_BEARING, net_tension=_NET_TENSION,
    )  # fmt: skip
    # 50,000 < 1.304 × 40,000, so the ultimate stress is used as it stands.
    assert ductile.modes[0].load / _LBF == pytest.approx(1.46 * 0.75 * 50_000 * 0.5, rel=1e-9)


def test_a_coefficient_read_at_another_lugs_ratio_is_refused():
    with pytest.raises(RefusalError, match="read the coefficient off Figure") as error:
        _female_lug(
            bearing=LugChartValue(
                value=1.46,
                read_at=2.0,
                covers=(0.5, 4.0),
                figure="Figure 9-2",
                source=_MANUAL,
            )  # fmt: skip
        )
    assert "read at e/D = 2" in str(error.value)
    assert "this lug's e/D is 1.25" in str(error.value)


def test_a_coefficient_cannot_be_read_off_the_end_of_its_own_curve():
    with pytest.raises(ValidationError, match="a value cannot be read off") as error:
        LugChartValue(
            value=1.46, read_at=4.5, covers=(0.5, 4.0), figure="Figure 9-2", source=_MANUAL
        )
    assert "outside the span [0.5, 4]" in str(error.value)


def test_a_ratio_past_the_curve_is_not_evaluated_naming_the_ratio_and_the_range():
    # The engineer read the curve at the far end of it, and this lug is past that end.
    narrow = LugChartValue(
        value=1.46, read_at=1.2, covers=(1.0, 1.2), figure="Figure 9-2", source=_MANUAL
    )
    allowable = _female_lug(bearing=narrow)
    assert allowable.load is None
    assert "e/D = 1.25 is outside the span [1, 1.2]" in allowable.not_evaluated
    entry = lug_scorecard("lug", demand_load=Quantity(magnitude=1.0, unit="kN"),
                          allowable=allowable)  # fmt: skip
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "e/D = 1.25" in entry.detail


def test_a_thin_lug_is_not_evaluated_because_figure_9_2_stops_at_d_over_t_of_5():
    allowable = _female_lug(thickness=0.15)
    assert allowable.load is None
    assert "D/t = 6.667 is above the 5" in allowable.not_evaluated
    assert "Figure 9-3" in allowable.not_evaluated


def test_a_material_below_five_percent_elongation_is_not_evaluated():
    for allowable in (_female_lug(elongation=0.03), _transverse_lug(elongation=0.03)):
        assert allowable.load is None
        assert "Figure 9-17" in allowable.not_evaluated


def test_an_elongation_given_as_a_percentage_is_refused_not_screened():
    """5% elongation is 0.05, and a 5 passed here would read as 500%."""
    with pytest.raises(RefusalError, match="ultimate_elongation is") as error:
        _female_lug(elongation=5.0)
    assert "it is a fraction, not a percentage" in str(error.value)


def test_the_shape_parameter_weights_the_most_critical_section_three_times():
    inch2 = Quantity(magnitude=1.0, unit="inch**2")
    half = Quantity(magnitude=0.5, unit="inch**2")
    # Four equal sections average to themselves, whatever the weights.
    assert lug_shape_parameter(areas=(inch2,) * 4, bearing_area=inch2) == pytest.approx(1.0)
    # Halving A₁ alone costs more than halving A₄ alone, because A₁ is weighted 3/6.
    weak_first = lug_shape_parameter(areas=(half, inch2, inch2, inch2), bearing_area=inch2)
    weak_last = lug_shape_parameter(areas=(inch2, inch2, inch2, half), bearing_area=inch2)
    assert weak_first == pytest.approx(6 / 9)
    assert weak_last == pytest.approx(6 / 7)
    assert weak_first < weak_last


def test_a_single_area_in_place_of_the_four_is_refused():
    inch2 = Quantity(magnitude=1.0, unit="inch**2")
    with pytest.raises(RefusalError, match="A single one is not a"):
        lug_shape_parameter(areas=inch2, bearing_area=inch2)  # type: ignore[arg-type]


def test_the_transverse_allowable_is_k_tru_times_the_bearing_area():
    transverse = _transverse_lug()
    assert transverse.load / _LBF == pytest.approx(1.304 * 0.68 * 40_000 * 0.5, rel=1e-9)
    assert transverse.governing == "transverse bearing"


def test_the_bushing_allowable_is_the_1_304_multiple_of_its_compressive_yield():
    """Equations (9-8) and (9-9), on the pin diameter and not the hole."""
    bushing = lug_bushing_allowable(
        pin_diameter=_inch(0.75), thickness=_inch(0.50), compressive_yield=_psi(60_000.0)
    )
    assert bushing.load / _LBF == pytest.approx(1.304 * 60_000 * 0.75 * 0.5, rel=1e-9)


def test_the_oblique_factor_of_safety_scales_the_load_to_an_interaction_of_one():
    axial, transverse = _female_lug(), _transverse_lug()
    load = Quantity(magnitude=20_000.0, unit="lbf")
    oblique = lug_oblique_allowable(
        applied_load=load, angle=Quantity(magnitude=30.0, unit="degree"),
        axial=axial, transverse=transverse,
    )  # fmt: skip
    assert oblique.axial_ratio == pytest.approx(
        20_000 * math.cos(math.radians(30)) * _LBF / axial.load, rel=1e-12
    )
    assert oblique.interaction == pytest.approx(
        oblique.axial_ratio**1.6 + oblique.transverse_ratio**1.6, rel=1e-12
    )
    # The factor of safety is the multiple of the load that reaches the curve.
    scaled = lug_oblique_allowable(
        applied_load=Quantity(magnitude=20_000.0 * oblique.factor_of_safety, unit="lbf"),
        angle=Quantity(magnitude=30.0, unit="degree"),
        axial=axial,
        transverse=transverse,
    )
    assert scaled.interaction == pytest.approx(1.0, rel=1e-9)
    assert scaled.factor_of_safety == pytest.approx(1.0, rel=1e-9)


def test_a_pure_axial_oblique_load_reduces_to_the_axial_screen():
    axial, transverse = _female_lug(), _transverse_lug()
    oblique = lug_oblique_allowable(
        applied_load=Quantity(magnitude=20_000.0, unit="lbf"),
        angle=Quantity(magnitude=0.0, unit="degree"), axial=axial, transverse=transverse,
    )  # fmt: skip
    assert oblique.transverse_ratio == pytest.approx(0.0)
    assert oblique.factor_of_safety == pytest.approx(axial.load / (20_000 * _LBF), rel=1e-9)


def test_a_load_past_ninety_degrees_is_refused_as_outside_the_method():
    with pytest.raises(RefusalError, match="applies only where the load is") as error:
        lug_oblique_allowable(
            applied_load=Quantity(magnitude=1.0, unit="kN"),
            angle=Quantity(magnitude=120.0, unit="degree"),
            axial=_female_lug(), transverse=_transverse_lug(),
        )  # fmt: skip
    assert "90" in str(error.value)


def test_an_unevaluated_direction_makes_the_interaction_unevaluated():
    oblique = lug_oblique_allowable(
        applied_load=Quantity(magnitude=1.0, unit="kN"),
        angle=Quantity(magnitude=30.0, unit="degree"),
        axial=_female_lug(thickness=0.15), transverse=_transverse_lug(),
    )  # fmt: skip
    assert oblique.factor_of_safety is None
    assert oblique.axial_ratio is None
    assert "D/t" in oblique.not_evaluated
    entry = lug_oblique_scorecard("lug at 30 degrees", oblique=oblique)
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert entry.needs


def test_an_allowable_cannot_be_both_a_number_and_not_evaluated():
    with pytest.raises(ValidationError, match="N also says it was not"):
        LugAllowable(load=1.0, governing="shear-bearing", not_evaluated="also not evaluated")
    with pytest.raises(ValidationError, match="an allowable with no load must"):
        LugAllowable()
    with pytest.raises(ValidationError, match="a reader cannot act on a"):
        LugAllowable(load=1.0)


def test_the_scorecard_carries_the_arithmetic_of_its_own_safety_factor():
    axial = _female_lug()
    entry = lug_scorecard(
        "lug, axial pull", demand_load=Quantity(magnitude=20_000.0, unit="lbf"),
        allowable=axial,
    )  # fmt: skip
    assert entry.status is CheckStatus.PASS
    assert entry.derivation is not None
    assert entry.derivation.symbolic == "FS = P_u / P"
    assert entry.derivation.result.value == pytest.approx(axial.load / (20_000 * _LBF))
    assert "shear-bearing governs" in entry.detail
    # Both modes are named, so the reader sees how close the second one was.
    assert "net-section tension" in entry.detail


def test_a_lug_narrower_than_its_own_hole_is_refused():
    with pytest.raises(RefusalError, match="mm is not above the hole") as error:
        lug_axial_allowable(
            diameter=_inch(1.00), thickness=_inch(0.50), width=_inch(1.00),
            edge_distance=_inch(1.25), cross_grain_ultimate=_psi(64_000.0),
            cross_grain_yield=_psi(40_000.0), ultimate_tensile=_psi(64_000.0),
            tensile_yield=_psi(40_000.0), ultimate_elongation=0.12,
            bearing=_BEARING, net_tension=_NET_TENSION,
        )  # fmt: skip
    assert "no net section to tear" in str(error.value)


def test_an_edge_distance_measured_to_the_hole_rather_than_its_centre_is_refused():
    with pytest.raises(RefusalError, match="mm is not beyond the hole's") as error:
        lug_axial_allowable(
            diameter=_inch(1.00), thickness=_inch(0.50), width=_inch(2.50),
            edge_distance=_inch(0.40), cross_grain_ultimate=_psi(64_000.0),
            cross_grain_yield=_psi(40_000.0), ultimate_tensile=_psi(64_000.0),
            tensile_yield=_psi(40_000.0), ultimate_elongation=0.12,
            bearing=LugChartValue(
                value=1.46, read_at=0.40, covers=(0.1, 4.0), figure="Figure 9-2",
                source=_MANUAL,
            ),
            net_tension=_NET_TENSION,
        )  # fmt: skip
    assert "measured to the centre of the hole" in str(error.value)


def test_no_input_of_a_lug_screen_takes_a_non_finite_value():
    """Every input of all seven functions, one NaN or infinity at a time.

    The probe population in tests/test_fraction_guards.py reaches only
    `lug_bushing_allowable` — the other six take a chart coefficient, an allowable another
    of them produced, or the four areas around the hole, and the binder can build none of
    those. So the non-finite guard on each of them is held here instead, by name.
    """
    axial, transverse = _female_lug(), _transverse_lug()
    inch2 = Quantity(magnitude=1.0, unit="inch**2")
    good: dict[object, dict[str, object]] = {
        lug_shape_parameter: {"areas": (inch2,) * 4, "bearing_area": inch2},
        lug_axial_allowable: {
            "diameter": _inch(1.00),
            "thickness": _inch(0.50),
            "width": _inch(2.50),
            "edge_distance": _inch(1.25),
            "cross_grain_ultimate": _psi(64_000.0),
            "cross_grain_yield": _psi(40_000.0),
            "ultimate_tensile": _psi(64_000.0),
            "tensile_yield": _psi(40_000.0),
            "ultimate_elongation": 0.12,
            "bearing": _BEARING,
            "net_tension": _NET_TENSION,
        },  # fmt: skip
        lug_transverse_allowable: {
            "diameter": _inch(1.00),
            "thickness": _inch(0.50),
            "cross_grain_ultimate": _psi(64_000.0),
            "cross_grain_yield": _psi(40_000.0),
            "ultimate_elongation": 0.12,
            "shape_parameter": 0.90,
            "transverse": _TRANSVERSE,
        },  # fmt: skip
        lug_bushing_allowable: {
            "pin_diameter": _inch(0.75),
            "thickness": _inch(0.50),
            "compressive_yield": _psi(60_000.0),
        },  # fmt: skip
        lug_oblique_allowable: {
            "applied_load": Quantity(magnitude=20_000.0, unit="lbf"),
            "angle": Quantity(magnitude=30.0, unit="degree"),
            "axial": axial,
            "transverse": transverse,
        },  # fmt: skip
        lug_scorecard: {
            "name": "lug",
            "demand_load": Quantity(magnitude=1.0, unit="kN"),
            "allowable": axial,
            "required": 1.0,
        },  # fmt: skip
        lug_oblique_scorecard: {
            "name": "lug",
            "oblique": lug_oblique_allowable(
                applied_load=Quantity(magnitude=20_000.0, unit="lbf"),
                angle=Quantity(magnitude=30.0, unit="degree"),
                axial=axial,
                transverse=transverse,
            ),  # fmt: skip
            "required": 1.0,
        },
    }
    for function, arguments in good.items():
        assert function(**arguments) is not None, f"{function.__name__} needs a good call"
        for parameter, value in arguments.items():
            for poison in (float("nan"), float("inf"), float("-inf")):
                if isinstance(value, Quantity):
                    bad: object = Quantity(magnitude=poison, unit=value.unit)
                elif isinstance(value, float):
                    bad = poison
                elif isinstance(value, tuple):
                    bad = (Quantity(magnitude=poison, unit="inch**2"), *value[1:])
                else:
                    continue
                with pytest.raises((RefusalError, ValidationError)):
                    function(**{**arguments, parameter: bad})


def test_every_lug_chart_field_refuses_a_non_finite_value():
    for field in ("value", "read_at"):
        for poison in (float("nan"), float("inf")):
            with pytest.raises(ValidationError, match="Input should be a finite number"):
                LugChartValue(
                    **{
                        **{
                            "value": 1.0,
                            "read_at": 1.0,
                            "covers": (0.5, 4.0),
                            "figure": "Figure 9-2",
                            "source": _MANUAL,
                        },  # fmt: skip
                        field: poison,
                    }
                )
    with pytest.raises(ValidationError, match="and is then silently dropped by"):
        LugChartValue(
            value=1.0, read_at=1.0, covers=(float("nan"), 4.0), figure="Figure 9-2",
            source=_MANUAL,
        )  # fmt: skip


def test_a_chart_reading_renders_its_value_where_it_was_read_and_what_it_covers():
    rendered = str(_BEARING)
    # The whole point of declaring the reading is that a reader can check it against the
    # drawing, so each of the four things that makes it checkable has to be in the line.
    assert "1.46 at 1.25" in rendered
    assert "curve covers [0.5, 4]" in rendered
    assert _BEARING.figure in rendered and _BEARING.source in rendered


def test_an_allowable_renders_its_governing_mode_and_every_mode_behind_it():
    allowable = _female_lug()
    rendered = str(allowable)
    assert f"{allowable.load:.4g} N" in rendered
    assert "shear-bearing governing" in rendered
    # Both modes, each with its own load and stress: the line a reader acts on has to say
    # which failure the number came from and what the other one was.
    for mode in allowable.modes:
        assert f"{mode.name} {mode.load:.4g} N at {mode.stress:.4g} MPa" in rendered
    assert allowable.citation in rendered


def test_an_unevaluated_allowable_renders_the_reason_and_no_number():
    allowable = _female_lug(thickness=0.15)
    rendered = str(allowable)
    assert rendered.startswith("not evaluated — ")
    assert allowable.not_evaluated in rendered
    # A NOT_EVALUATED that reads like a load is the one failure this rendering must not
    # have: nothing in the line may look like an allowable.
    assert " N," not in rendered


def test_an_oblique_screen_renders_both_ratios_its_interaction_and_its_factor():
    axial, transverse = _female_lug(), _transverse_lug()
    oblique = lug_oblique_allowable(
        applied_load=Quantity(magnitude=20_000.0, unit="lbf"),
        angle=Quantity(magnitude=30.0, unit="degree"),
        axial=axial, transverse=transverse,
    )  # fmt: skip
    rendered = str(oblique)
    assert "at 30°:" in rendered
    assert f"R_a {oblique.axial_ratio:.3f}" in rendered
    assert f"R_tr {oblique.transverse_ratio:.3f}" in rendered
    assert f"interaction {oblique.interaction:.3f}" in rendered
    assert f"safety factor {oblique.factor_of_safety:.3f}" in rendered
    assert oblique.citation in rendered


def test_an_unevaluated_oblique_screen_renders_the_reason_and_no_factor():
    axial, transverse = _female_lug(thickness=0.15), _transverse_lug()
    oblique = lug_oblique_allowable(
        applied_load=Quantity(magnitude=20_000.0, unit="lbf"),
        angle=Quantity(magnitude=30.0, unit="degree"),
        axial=axial, transverse=transverse,
    )  # fmt: skip
    assert oblique.factor_of_safety is None
    rendered = str(oblique)
    assert rendered.startswith("not evaluated — ")
    assert "safety factor" not in rendered
