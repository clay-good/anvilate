"""The concrete cone and pull-out screens of ETAG 001 Annex C, on arithmetic that closes.

Annex C prints no worked example, so these tests pin the equations against hand arithmetic
chosen to be exact. A 100 mm embedment in C20/25 cracked concrete gives

    N⁰_Rk,c = 7.2 · √25 · 100^1.5 = 7.2 · 5 · 1000 = 36,000 N

with s_cr,N = 300 mm, c_cr,N = 150 mm, A⁰_c,N = 90,000 mm² and ψ_re,N = 0.5 + 100/200 = 1
exactly, so every factor of Equation (5.2) can be read off the answer one at a time:

- far from any edge, N_Rk,c = 36.0 kN;
- one edge at 100 mm: A_c,N = 250 · 300 = 75,000 mm² (ratio 5/6), ψ_s,N = 0.7 + 0.3·(2/3)
  = 0.9, so N_Rk,c = 36 · 5/6 · 0.9 = 27.0 kN;
- two anchors 150 mm apart, no edges: A_c,N = 450 · 300 (ratio 3/2), N_Rk,c = 54.0 kN for
  the pair — less than the 72 kN two separate cones would give, which is the whole point
  of the area ratio.

γ_Mc = 1.5 · 1.2 = 1.8 at normal installation safety, so the design values are those
divided by 1.8.
"""

from __future__ import annotations

import pytest

from anvilate.analysis.concrete_anchorage import (
    ConcreteCondition,
    ConcreteTensionResistance,
    DeclaredAnchorResistance,
    InstallationSafety,
    TensionLoading,
    concrete_anchor_tension_scorecard,
    concrete_cone_tension_resistance,
    critical_spacing,
    pull_out_tension_resistance,
)
from anvilate.refusal import RefusalError
from anvilate.scorecard import CheckStatus
from anvilate.units import Quantity

_C20_25 = Quantity(magnitude=25.0, unit="MPa")


def _mm(value: float) -> Quantity:
    return Quantity(magnitude=value, unit="mm")


def _cone(**overrides) -> ConcreteTensionResistance:
    arguments = {"effective_embedment": _mm(100.0), "cube_strength": _C20_25}
    arguments.update(overrides)
    return concrete_cone_tension_resistance(**arguments)


def _factors(resistance: ConcreteTensionResistance) -> dict[str, float]:
    return dict(resistance.factors)


def test_a_single_anchor_far_from_every_edge_is_the_initial_value_itself():
    cone = _cone()
    assert cone.characteristic == pytest.approx(36_000.0, rel=1e-12)
    assert cone.partial_factor == pytest.approx(1.5 * 1.2, rel=1e-12)
    assert cone.design == pytest.approx(36_000.0 / 1.8, rel=1e-12)
    # Every factor of Equation (5.2) is 1 here, which is what makes the rest readable.
    assert _factors(cone)["A_c,N/A⁰_c,N"] == pytest.approx(1.0, rel=1e-12)
    assert _factors(cone)["ψ_s,N"] == pytest.approx(1.0, rel=1e-12)
    assert _factors(cone)["ψ_re,N"] == pytest.approx(1.0, rel=1e-12)
    assert _factors(cone)["ψ_ec,N"] == pytest.approx(1.0, rel=1e-12)
    assert cone.anchors_in_tension == 1


def test_non_cracked_concrete_raises_the_initial_value_by_the_ratio_of_the_two_k1():
    cracked = _cone()
    non_cracked = _cone(condition=ConcreteCondition.NON_CRACKED)
    assert non_cracked.characteristic == pytest.approx(10.1 / 7.2 * cracked.characteristic)
    assert non_cracked.characteristic == pytest.approx(10.1 * 5 * 1000.0, rel=1e-12)


def test_the_initial_value_scales_with_the_root_of_strength_and_embedment_to_the_three_halves():
    stronger = _cone(cube_strength=Quantity(magnitude=50.0, unit="MPa"))
    assert stronger.characteristic == pytest.approx(36_000.0 * (50 / 25) ** 0.5, rel=1e-12)
    deeper = _cone(effective_embedment=_mm(200.0))
    # h_ef^1.5 doubles-and-then-some, and at 200 mm the shell-spalling factor is capped at 1.
    assert _factors(deeper)["ψ_re,N"] == pytest.approx(1.0, rel=1e-12)
    assert deeper.characteristic == pytest.approx(36_000.0 * 2**1.5, rel=1e-12)


def test_an_edge_cuts_the_cone_twice_once_by_area_and_once_by_the_edge_factor():
    cone = _cone(edges_x=(_mm(100.0), None))
    assert _factors(cone)["A_c,N/A⁰_c,N"] == pytest.approx(250.0 * 300.0 / 90_000.0, rel=1e-12)
    assert _factors(cone)["ψ_s,N"] == pytest.approx(0.7 + 0.3 * 100.0 / 150.0, rel=1e-12)
    assert cone.characteristic == pytest.approx(27_000.0, rel=1e-12)


def test_an_edge_beyond_the_critical_distance_costs_the_anchorage_nothing():
    assert _cone(edges_x=(_mm(150.0), None)).characteristic == pytest.approx(36_000.0)
    # ...and one further out is the same answer, not a bigger one: the cone stops at c_cr,N.
    assert _cone(edges_x=(_mm(400.0), None)).characteristic == pytest.approx(36_000.0)


def test_the_smallest_of_several_edge_distances_is_the_one_in_the_edge_factor():
    corner = _cone(edges_x=(_mm(120.0), None), edges_y=(_mm(90.0), None))
    # §5.2.2.4(c) names the smallest, which is the y edge here and not the x one.
    assert _factors(corner)["ψ_s,N"] == pytest.approx(0.7 + 0.3 * 90.0 / 150.0, rel=1e-12)


def test_two_anchors_sharing_a_cone_are_weaker_than_two_separate_ones():
    pair = _cone(spacings_x=(_mm(150.0),))
    assert pair.anchors_in_tension == 2
    assert _factors(pair)["A_c,N/A⁰_c,N"] == pytest.approx(450.0 * 300.0 / 90_000.0, rel=1e-12)
    assert pair.characteristic == pytest.approx(54_000.0, rel=1e-12)
    # The failure this screen exists to catch: 1.5 cones, not 2.
    assert pair.characteristic < 2 * _cone().characteristic


def test_a_spacing_past_the_critical_one_is_not_evaluated_as_a_group():
    wide = _cone(spacings_x=(_mm(301.0),))
    assert wide.characteristic is None
    assert wide.design is None
    assert "301 mm" in wide.not_evaluated and "s_cr,N = 300 mm" in wide.not_evaluated
    assert "screen each anchor on its own" in wide.not_evaluated
    # A spacing exactly at s_cr,N is still one anchorage, and its area ratio is 2.
    at_the_limit = _cone(spacings_x=(_mm(300.0),))
    assert _factors(at_the_limit)["A_c,N/A⁰_c,N"] == pytest.approx(2.0, rel=1e-12)


def test_the_shell_spalling_factor_applies_to_a_shallow_anchor_and_caps_at_one():
    shallow = _cone(effective_embedment=_mm(50.0))
    assert _factors(shallow)["ψ_re,N"] == pytest.approx(0.75, rel=1e-12)
    assert shallow.characteristic == pytest.approx(7.2 * 5 * 50.0**1.5 * 0.75, rel=1e-12)
    # Above 100 mm the factor would exceed 1, and Equation (5.2d) does not let it.
    assert _factors(_cone(effective_embedment=_mm(300.0)))["ψ_re,N"] == 1.0


def test_widely_spaced_reinforcement_waives_the_shell_spalling_factor():
    shallow = _cone(effective_embedment=_mm(50.0))
    waived = _cone(effective_embedment=_mm(50.0), reinforcement_spacing=_mm(200.0))
    assert _factors(waived)["ψ_re,N"] == 1.0
    assert waived.characteristic == pytest.approx(shallow.characteristic / 0.75, rel=1e-12)
    # A small bar needs only 100 mm of spacing; a large one at 120 mm earns nothing.
    small = _cone(
        effective_embedment=_mm(50.0),
        reinforcement_spacing=_mm(120.0),
        reinforcement_diameter=_mm(8.0),
    )
    large = _cone(
        effective_embedment=_mm(50.0),
        reinforcement_spacing=_mm(120.0),
        reinforcement_diameter=_mm(16.0),
    )
    assert _factors(small)["ψ_re,N"] == 1.0
    assert _factors(large)["ψ_re,N"] == pytest.approx(0.75, rel=1e-12)


def test_an_eccentric_tension_resultant_reduces_the_group_by_equation_5_2e():
    pair = _cone(spacings_x=(_mm(150.0),))
    eccentric = _cone(spacings_x=(_mm(150.0),), eccentricity=_mm(75.0))
    assert _factors(eccentric)["ψ_ec,N"] == pytest.approx(1.0 / (1.0 + 2 * 75.0 / 300.0))
    assert eccentric.characteristic == pytest.approx(pair.characteristic / 1.5, rel=1e-12)


def test_the_installation_safety_class_is_the_whole_difference_in_the_partial_factor():
    factors = {
        InstallationSafety.HIGH: 1.5,
        InstallationSafety.NORMAL: 1.8,
        InstallationSafety.LOW: 1.5 * 1.4,
    }
    for installation, expected in factors.items():
        cone = _cone(installation=installation)
        assert cone.partial_factor == pytest.approx(expected, rel=1e-12)
        assert cone.design == pytest.approx(36_000.0 / expected, rel=1e-12)


def test_a_seismic_or_impact_anchorage_is_not_evaluated_naming_the_clause():
    for loading in (TensionLoading.SEISMIC, TensionLoading.IMPACT, TensionLoading.FATIGUE):
        cone = _cone(loading=loading)
        assert cone.characteristic is None
        assert loading.value in cone.not_evaluated
        assert "§1.3" in cone.not_evaluated


def test_concrete_outside_c20_25_to_c50_60_is_not_evaluated_naming_the_span():
    for strength in (20.0, 61.0):
        cone = _cone(cube_strength=Quantity(magnitude=strength, unit="MPa"))
        assert cone.characteristic is None
        assert "§1.2" in cone.not_evaluated
        assert "25 to 60" in cone.not_evaluated
    # Both ends of the span are inside it.
    assert _cone(cube_strength=Quantity(magnitude=60.0, unit="MPa")).characteristic is not None


def test_a_declared_critical_spacing_overrides_the_three_times_embedment_default():
    assert critical_spacing(_mm(100.0)).to("mm").magnitude == pytest.approx(300.0)
    # An ETA that gives a wider s_cr,N makes the reference area bigger and the single
    # anchor's ratio 1 either way, so the difference shows in the initial value's reach.
    declared = _cone(critical_spacing_declared=_mm(400.0), edges_x=(_mm(100.0), None))
    assert _factors(declared)["ψ_s,N"] == pytest.approx(0.7 + 0.3 * 100.0 / 200.0, rel=1e-12)
    assert _factors(declared)["A_c,N/A⁰_c,N"] == pytest.approx(
        (100.0 + 200.0) * 400.0 / 160_000.0, rel=1e-12
    )


def test_pull_out_is_the_eta_value_over_the_same_partial_factor():
    declared = DeclaredAnchorResistance(
        value=20_000.0, anchor="M12 × 100 through-bolt", eta="ETA-00/0000"
    )
    resistance = pull_out_tension_resistance(declared=declared)
    assert resistance.characteristic == pytest.approx(20_000.0)
    assert resistance.design == pytest.approx(20_000.0 / 1.8)
    assert resistance.citation == declared.source
    # Pull-out is per anchor, so a group of four is four times the one.
    group = pull_out_tension_resistance(declared=declared, anchors_in_tension=4)
    assert group.characteristic == pytest.approx(80_000.0)
    assert dict(group.factors)["N_Rk,p per anchor [N]"] == pytest.approx(20_000.0)


def test_the_scorecard_screens_the_demand_against_the_smaller_of_the_two_failures():
    cone = _cone()
    pull_out = pull_out_tension_resistance(
        declared=DeclaredAnchorResistance(value=20_000.0, anchor="M12", eta="ETA-00/0000")
    )
    entry = concrete_anchor_tension_scorecard(
        "skid anchorage",
        demand=Quantity(magnitude=10.0, unit="kN"),
        resistances=(cone, pull_out),
    )
    assert entry.status is CheckStatus.PASS
    assert entry.safety_factor == pytest.approx((20_000.0 / 1.8) / 10_000.0, rel=1e-12)
    assert "pull-out governs" in entry.detail
    assert entry.derivation is not None
    assert entry.derivation.symbolic == "FS = N_Rd / N_Sd"


def test_the_scorecard_fails_a_demand_above_the_governing_resistance():
    entry = concrete_anchor_tension_scorecard(
        "shallow anchor",
        demand=Quantity(magnitude=30.0, unit="kN"),
        resistances=(_cone(),),
        required=1.0,
    )
    assert entry.status is CheckStatus.FAIL
    assert entry.safety_factor == pytest.approx(20_000.0 / 30_000.0, rel=1e-12)
    assert "concrete cone governs" in entry.detail


def test_one_unevaluated_failure_makes_the_whole_entry_unevaluated():
    # The trap this guards: dropping the unevaluated candidate would report the cone as
    # governing while the failure nobody screened might be the smaller of the two.
    entry = concrete_anchor_tension_scorecard(
        "seismic skid",
        demand=Quantity(magnitude=1.0, unit="kN"),
        resistances=(
            _cone(loading=TensionLoading.SEISMIC),
            pull_out_tension_resistance(
                declared=DeclaredAnchorResistance(value=20_000.0, anchor="M12", eta="ETA-0")
            ),
        ),
    )
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "seismic" in entry.detail
    assert entry.safety_factor is None


def test_a_resistance_cannot_be_both_a_number_and_not_evaluated():
    with pytest.raises(ValueError):
        ConcreteTensionResistance(
            mode="concrete cone",
            characteristic=1000.0,
            design=500.0,
            partial_factor=2.0,
            not_evaluated="outside the scope",
        )
    with pytest.raises(ValueError):
        ConcreteTensionResistance(mode="concrete cone")
    # A characteristic value with no partial factor is a design value nobody can read.
    with pytest.raises(ValueError):
        ConcreteTensionResistance(mode="concrete cone", characteristic=1000.0)


def test_a_demand_is_screened_in_force_not_in_a_number():
    with pytest.raises(RefusalError) as refused:
        concrete_anchor_tension_scorecard("unitless", demand=10_000.0, resistances=(_cone(),))
    assert "[force]" in str(refused.value)


def test_a_single_resistance_passed_where_a_tuple_is_expected_is_refused():
    with pytest.raises(RefusalError) as refused:
        concrete_anchor_tension_scorecard(
            "one", demand=Quantity(magnitude=1.0, unit="kN"), resistances=_cone()
        )
    assert "non-empty tuple" in str(refused.value)
    with pytest.raises(RefusalError):
        concrete_anchor_tension_scorecard(
            "none", demand=Quantity(magnitude=1.0, unit="kN"), resistances=()
        )


def test_a_spacing_given_as_one_quantity_rather_than_a_tuple_is_refused():
    with pytest.raises(RefusalError) as refused:
        _cone(spacings_x=_mm(150.0))
    assert "one per gap between anchor rows" in str(refused.value)


def test_an_edge_pair_that_is_not_two_distances_is_refused():
    with pytest.raises(RefusalError) as refused:
        _cone(edges_x=(_mm(100.0),))
    assert "two edge distances" in str(refused.value)


def test_a_loading_or_condition_outside_its_enum_is_refused_not_guessed():
    with pytest.raises(RefusalError) as refused:
        _cone(loading="seismic")
    assert "loading must be one of" in str(refused.value)
    with pytest.raises(RefusalError):
        _cone(condition="cracked")
    with pytest.raises(RefusalError):
        _cone(installation="normal")


def test_no_input_of_a_concrete_anchor_screen_takes_a_non_finite_value():
    bad = [float("nan"), float("inf"), float("-inf")]
    for value in bad:
        for argument in ("effective_embedment", "cube_strength"):
            unit = "MPa" if argument == "cube_strength" else "mm"
            with pytest.raises(RefusalError):
                _cone(**{argument: Quantity(magnitude=value, unit=unit)})
        for argument in ("eccentricity", "reinforcement_spacing", "critical_spacing_declared"):
            with pytest.raises(RefusalError):
                _cone(**{argument: Quantity(magnitude=value, unit="mm")})
        with pytest.raises(RefusalError):
            _cone(spacings_x=(Quantity(magnitude=value, unit="mm"),))
        with pytest.raises(RefusalError):
            _cone(edges_x=(Quantity(magnitude=value, unit="mm"), None))
        with pytest.raises(ValueError):
            DeclaredAnchorResistance(value=value, anchor="M12", eta="ETA-0")
        with pytest.raises(ValueError):
            concrete_anchor_tension_scorecard(
                "non-finite requirement",
                demand=Quantity(magnitude=1.0, unit="kN"),
                resistances=(_cone(),),
                required=value,
            )


def test_a_whole_number_of_anchors_or_nothing():
    declared = DeclaredAnchorResistance(value=20_000.0, anchor="M12", eta="ETA-0")
    for count in (0, -1, 1.5, True, "two"):
        with pytest.raises(RefusalError):
            pull_out_tension_resistance(declared=declared, anchors_in_tension=count)


def test_the_declared_resistance_renders_the_anchor_and_the_document_it_was_read_from():
    declared = DeclaredAnchorResistance(
        value=20_000.0, anchor="M12 × 100 through-bolt", eta="ETA-00/0000"
    )
    rendered = str(declared)
    assert "20000.0 N" in rendered
    assert "M12 × 100 through-bolt" in rendered
    assert "ETA-00/0000" in rendered
    assert declared.quantity.to("kN").magnitude == pytest.approx(20.0)


def test_a_resistance_renders_every_factor_that_made_it_and_its_partial_factor():
    cone = _cone(edges_x=(_mm(100.0), None))
    rendered = str(cone)
    assert "concrete cone: 15000.0 N design" in rendered
    assert "27000.0 N characteristic" in rendered
    assert "γ_M 1.80" in rendered
    for symbol, value in cone.factors:
        assert f"{symbol} {value:.3f}" in rendered
    assert cone.summary == "concrete cone 15000.0 N"


def test_an_unevaluated_resistance_renders_its_reason_and_no_resistance():
    cone = _cone(loading=TensionLoading.SEISMIC)
    rendered = str(cone)
    assert rendered.startswith("concrete cone: not evaluated — ")
    assert "N design" not in rendered
    assert cone.summary == "concrete cone: not evaluated"
