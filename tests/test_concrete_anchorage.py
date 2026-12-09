"""The concrete screens of ETAG 001 Annex C, in tension and shear, on arithmetic that closes.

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

**The shear half.** γ_Mc in shear is 1.5 flat, since §3.2.2.1 gives γ₂ = 1.0 for shear
whatever the installation class — the one number in this module that does *not* follow the
tension side, and the one a copy-paste would get wrong by up to 40%.

Pry-out is read off the tension cone: k · N_Rk,c, so the 36.0 kN cone above gives 36.0 kN
of pry-out below 60 mm of embedment and 72.0 kN above it.

Edge failure has no exact arithmetic to land on — (5.7b) and (5.7c) put irrational powers
on d_nom and h_ef — so the initial value is pinned to an independent evaluation of (5.7a)
carried to 30 significant digits by logarithms, for an M16 anchor with l_f = h_ef =
100 mm in C20/25 cracked concrete:

    c1 = 150 mm: α = 0.08164965809…, β = 0.06391543437…, V⁰_Rk,c = 26,284.678414561762 N
    c1 = 100 mm: α = 0.1 exactly,    β = 0.06931448432…, V⁰_Rk,c = 15,433.338888147778 N

Every ψ factor is then checked on its own against a layout whose arithmetic *is* exact.
With c1 = 100 mm the cone reaches 1.5·c1 = 150 mm each way and 3·c1 = 300 mm across, so a
parallel edge at 75 mm takes the area to 225/300 = 0.75 and ψ_s,V to 0.7 + 0.3·0.5 = 0.85;
a 75 mm member takes the depth to half and ψ_h,V to √2, whose product is √0.5 exactly; and
an eccentricity of 150 mm halves ψ_ec,V.
"""

from __future__ import annotations

import pytest

from anvilate.analysis.concrete_anchorage import (
    AnchorLoading,
    ConcreteAnchorResistance,
    ConcreteCondition,
    DeclaredAnchorResistance,
    EdgeReinforcement,
    InstallationSafety,
    concrete_anchor_interaction_scorecard,
    concrete_anchor_scorecard,
    concrete_cone_tension_resistance,
    concrete_edge_shear_resistance,
    critical_spacing,
    pry_out_shear_resistance,
    pull_out_tension_resistance,
)
from anvilate.refusal import RefusalError
from anvilate.scorecard import CheckStatus
from anvilate.units import Quantity

_C20_25 = Quantity(magnitude=25.0, unit="MPa")


def _mm(value: float) -> Quantity:
    return Quantity(magnitude=value, unit="mm")


def _cone(**overrides) -> ConcreteAnchorResistance:
    arguments = {"effective_embedment": _mm(100.0), "cube_strength": _C20_25}
    arguments.update(overrides)
    return concrete_cone_tension_resistance(**arguments)


def _factors(resistance: ConcreteAnchorResistance) -> dict[str, float]:
    return dict(resistance.factors)


_INITIAL_AT_150 = 26_284.678414561762
_INITIAL_AT_100 = 15_433.338888147778


def _edge(**overrides) -> ConcreteAnchorResistance:
    arguments = {
        "edge_distance": _mm(150.0),
        "nominal_diameter": _mm(16.0),
        "load_bearing_length": _mm(100.0),
        "effective_embedment": _mm(100.0),
        "cube_strength": _C20_25,
    }
    arguments.update(overrides)
    return concrete_edge_shear_resistance(**arguments)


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
    assert cone.anchors_loaded == 1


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
    assert pair.anchors_loaded == 2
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
    for loading in (AnchorLoading.SEISMIC, AnchorLoading.IMPACT, AnchorLoading.FATIGUE):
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
    entry = concrete_anchor_scorecard(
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
    entry = concrete_anchor_scorecard(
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
    entry = concrete_anchor_scorecard(
        "seismic skid",
        demand=Quantity(magnitude=1.0, unit="kN"),
        resistances=(
            _cone(loading=AnchorLoading.SEISMIC),
            pull_out_tension_resistance(
                declared=DeclaredAnchorResistance(value=20_000.0, anchor="M12", eta="ETA-0")
            ),
        ),
    )
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "seismic" in entry.detail
    assert entry.safety_factor is None


def test_a_resistance_cannot_be_both_a_number_and_not_evaluated():
    with pytest.raises(ValueError, match="N also says it was not"):
        ConcreteAnchorResistance(
            mode="concrete cone",
            characteristic=1000.0,
            design=500.0,
            partial_factor=2.0,
            not_evaluated="outside the scope",
        )
    with pytest.raises(ValueError, match="a resistance with no value must"):
        ConcreteAnchorResistance(mode="concrete cone")
    # A characteristic value with no partial factor is a design value nobody can read.
    with pytest.raises(ValueError, match="N carries the partial factor it"):
        ConcreteAnchorResistance(mode="concrete cone", characteristic=1000.0)


def test_a_demand_is_screened_in_force_not_in_a_number():
    with pytest.raises(RefusalError, match="demand must be a") as refused:
        concrete_anchor_scorecard("unitless", demand=10_000.0, resistances=(_cone(),))
    assert "[force]" in str(refused.value)


def test_a_single_resistance_passed_where_a_tuple_is_expected_is_refused():
    with pytest.raises(RefusalError, match="resistances must be a non-empty tuple") as refused:
        concrete_anchor_scorecard(
            "one", demand=Quantity(magnitude=1.0, unit="kN"), resistances=_cone()
        )
    assert "non-empty tuple" in str(refused.value)
    with pytest.raises(RefusalError, match="resistances must be a non-empty tuple"):
        concrete_anchor_scorecard("none", demand=Quantity(magnitude=1.0, unit="kN"), resistances=())


def test_a_spacing_given_as_one_quantity_rather_than_a_tuple_is_refused():
    with pytest.raises(RefusalError, match="spacings_x must be a tuple of") as refused:
        _cone(spacings_x=_mm(150.0))
    assert "one per gap between anchor rows" in str(refused.value)


def test_an_edge_pair_that_is_not_two_distances_is_refused():
    with pytest.raises(RefusalError, match="edges_x must be the two edge distances") as refused:
        _cone(edges_x=(_mm(100.0),))
    assert "two edge distances" in str(refused.value)


def test_a_loading_or_condition_outside_its_enum_is_refused_not_guessed():
    with pytest.raises(RefusalError, match="loading must be one of") as refused:
        _cone(loading="seismic")
    assert "loading must be one of" in str(refused.value)
    with pytest.raises(RefusalError, match="condition must be one of"):
        _cone(condition="cracked")
    with pytest.raises(RefusalError, match="installation must be one of"):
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
        with pytest.raises(RefusalError, match="and is then silently dropped by"):
            _cone(spacings_x=(Quantity(magnitude=value, unit="mm"),))
        with pytest.raises(RefusalError, match="and is then silently dropped by"):
            _cone(edges_x=(Quantity(magnitude=value, unit="mm"), None))
        with pytest.raises(ValueError, match="Input should be a finite number"):
            DeclaredAnchorResistance(value=value, anchor="M12", eta="ETA-0")
        with pytest.raises(ValueError, match="and is then silently dropped by"):
            concrete_anchor_scorecard(
                "non-finite requirement",
                demand=Quantity(magnitude=1.0, unit="kN"),
                resistances=(_cone(),),
                required=value,
            )
        # And the shear half. Two of these three functions are out of the binder's
        # population in tests/test_fraction_guards.py -- pry-out takes the tension cone
        # itself and the interaction takes a tuple per direction -- so this is where the
        # non-finite claim for them is actually held.
        for argument in (
            "edge_distance",
            "nominal_diameter",
            "load_bearing_length",
            "effective_embedment",
            "member_thickness",
            "eccentricity",
        ):
            with pytest.raises(RefusalError):
                _edge(**{argument: Quantity(magnitude=value, unit="mm")})
        with pytest.raises(RefusalError, match="cube_strength must be a finite quantity"):
            _edge(cube_strength=Quantity(magnitude=value, unit="MPa"))
        with pytest.raises(RefusalError, match="load_angle must be a finite quantity"):
            _edge(load_angle=Quantity(magnitude=value, unit="deg"))
        with pytest.raises(RefusalError, match="and is then silently dropped by"):
            _edge(spacings=(Quantity(magnitude=value, unit="mm"),))
        with pytest.raises(RefusalError, match="and is then silently dropped by"):
            _edge(edges_parallel=(Quantity(magnitude=value, unit="mm"), None))
        with pytest.raises(RefusalError, match="effective_embedment must be a finite quantity"):
            pry_out_shear_resistance(
                cone=_cone(),
                effective_embedment=Quantity(magnitude=value, unit="mm"),
            )
        with pytest.raises(RefusalError, match="factor_k must be a finite quantity"):
            pry_out_shear_resistance(cone=_cone(), effective_embedment=_mm(100.0), factor_k=value)
        for demand in ("tension_demand", "shear_demand"):
            arguments = {
                "tension": (_cone(),),
                "shear": _shear_pair(),
                "tension_demand": Quantity(magnitude=1.0, unit="kN"),
                "shear_demand": Quantity(magnitude=1.0, unit="kN"),
            }
            arguments[demand] = Quantity(magnitude=value, unit="kN")
            with pytest.raises(RefusalError):
                concrete_anchor_interaction_scorecard("non-finite demand", **arguments)
        with pytest.raises(ValueError, match="and is then silently dropped by"):
            concrete_anchor_interaction_scorecard(
                "non-finite requirement",
                tension=(_cone(),),
                shear=_shear_pair(),
                tension_demand=Quantity(magnitude=1.0, unit="kN"),
                shear_demand=Quantity(magnitude=1.0, unit="kN"),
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
    cone = _cone(loading=AnchorLoading.SEISMIC)
    rendered = str(cone)
    assert rendered.startswith("concrete cone: not evaluated — ")
    assert "N design" not in rendered
    assert cone.summary == "concrete cone: not evaluated"


# --------------------------------------------------------------------------- pry-out, §5.2.3.3


def test_pry_out_is_the_tension_cone_once_below_60_mm_and_twice_above_it():
    shallow = _cone(effective_embedment=_mm(50.0))
    deep = _cone(effective_embedment=_mm(100.0))
    below = pry_out_shear_resistance(cone=shallow, effective_embedment=_mm(50.0))
    above = pry_out_shear_resistance(cone=deep, effective_embedment=_mm(100.0))
    assert _factors(below)["k"] == pytest.approx(1.0, rel=1e-12)
    assert _factors(above)["k"] == pytest.approx(2.0, rel=1e-12)
    assert below.characteristic == pytest.approx(shallow.characteristic, rel=1e-12)
    assert above.characteristic == pytest.approx(2.0 * deep.characteristic, rel=1e-12)
    assert above.direction == "shear"
    assert above.symbol == "V"


def test_the_shear_partial_factor_is_1_5_whatever_the_installation_safety_class():
    # The trap this test exists for: γ₂ is 1.0, 1.2 or 1.4 in tension and 1.0 flat in
    # shear (§3.2.2.1), so a shear check that reused the tension γ_Mc would divide a
    # low-safety system's resistance by 2.1 instead of 1.5 -- 29% of the answer, silently.
    designs = set()
    for installation in InstallationSafety:
        cone = _cone(installation=installation)
        pry = pry_out_shear_resistance(cone=cone, effective_embedment=_mm(100.0))
        assert pry.partial_factor == pytest.approx(1.5, rel=1e-12)
        designs.add(round(pry.design, 9))
        assert cone.partial_factor == pytest.approx(1.5 * installation.gamma_2, rel=1e-12)
        edge = _edge()
        assert edge.partial_factor == pytest.approx(1.5, rel=1e-12)
    assert len(designs) == 1
    assert designs == {round(72_000.0 / 1.5, 9)}


def test_an_embedment_of_exactly_60_mm_has_no_k_and_says_so():
    cone = _cone(effective_embedment=_mm(60.0))
    pry = pry_out_shear_resistance(cone=cone, effective_embedment=_mm(60.0))
    assert pry.characteristic is None
    assert "exactly 60 mm" in pry.not_evaluated
    assert "5.6c" in pry.not_evaluated and "5.6d" in pry.not_evaluated
    assert "§5.2.3.3" in pry.citation


def test_a_declared_eta_k_answers_where_annex_c_leaves_a_gap():
    cone = _cone(effective_embedment=_mm(60.0))
    pry = pry_out_shear_resistance(cone=cone, effective_embedment=_mm(60.0), factor_k=1.4)
    assert pry.characteristic == pytest.approx(1.4 * cone.characteristic, rel=1e-12)
    assert _factors(pry)["k"] == pytest.approx(1.4, rel=1e-12)


def test_a_declared_k_overrides_the_current_experience_value_either_side_of_60_mm():
    for embedment in (50.0, 100.0):
        cone = _cone(effective_embedment=_mm(embedment))
        pry = pry_out_shear_resistance(cone=cone, effective_embedment=_mm(embedment), factor_k=3.0)
        assert _factors(pry)["k"] == pytest.approx(3.0, rel=1e-12)


def test_pry_out_off_an_unevaluated_cone_carries_the_reason_the_cone_gave():
    cone = _cone(loading=AnchorLoading.SEISMIC)
    pry = pry_out_shear_resistance(cone=cone, effective_embedment=_mm(100.0))
    assert pry.characteristic is None
    assert cone.not_evaluated in pry.not_evaluated
    assert "Equation (5.6)" in pry.not_evaluated


def test_pry_out_takes_a_tension_cone_and_refuses_anything_else():
    cone = _cone()
    shear = _edge()
    with pytest.raises(RefusalError, match="tension cone"):
        pry_out_shear_resistance(cone=shear, effective_embedment=_mm(100.0))
    for bad in (None, 36_000.0, "cone"):
        with pytest.raises(RefusalError, match="cone must be the tension cone"):
            pry_out_shear_resistance(cone=bad, effective_embedment=_mm(100.0))
    for bad_k in (0.0, -1.0, float("nan"), float("inf")):
        with pytest.raises((RefusalError, ValueError)):
            pry_out_shear_resistance(cone=cone, effective_embedment=_mm(100.0), factor_k=bad_k)


# ----------------------------------------------------------------------- edge, §5.2.3.4


def test_the_edge_initial_value_and_its_two_exponents_match_equation_5_7a():
    edge = _edge()
    assert _factors(edge)["V⁰_Rk,c [N]"] == pytest.approx(_INITIAL_AT_150, rel=1e-12)
    assert _factors(edge)["α"] == pytest.approx(0.1 * (100.0 / 150.0) ** 0.5, rel=1e-12)
    assert _factors(edge)["β"] == pytest.approx(0.1 * (16.0 / 150.0) ** 0.2, rel=1e-12)
    assert edge.characteristic == pytest.approx(_INITIAL_AT_150, rel=1e-12)
    assert edge.design == pytest.approx(_INITIAL_AT_150 / 1.5, rel=1e-12)
    assert edge.direction == "shear"


def test_a_closer_edge_costs_more_than_proportionally_because_c1_is_raised_to_1_5():
    near = _edge(edge_distance=_mm(100.0))
    far = _edge(edge_distance=_mm(150.0))
    assert near.characteristic == pytest.approx(_INITIAL_AT_100, rel=1e-12)
    assert _factors(near)["α"] == pytest.approx(0.1, rel=1e-12)
    # Two thirds of the edge distance leaves well under two thirds of the resistance.
    assert near.characteristic / far.characteristic == pytest.approx(0.587161, abs=5e-6)


def test_a_parallel_edge_cuts_the_area_and_psi_s_v_together():
    edge = _edge(edge_distance=_mm(100.0), edges_parallel=(_mm(75.0), None))
    factors = _factors(edge)
    assert factors["A_c,V/A⁰_c,V"] == pytest.approx(225.0 / 300.0, rel=1e-12)
    assert factors["ψ_s,V"] == pytest.approx(0.85, rel=1e-12)
    assert edge.characteristic == pytest.approx(_INITIAL_AT_100 * 0.75 * 0.85, rel=1e-12)


def test_the_smaller_of_two_parallel_edges_is_the_c2_of_equation_5_7e():
    both = _edge(edge_distance=_mm(100.0), edges_parallel=(_mm(75.0), _mm(120.0)))
    assert _factors(both)["ψ_s,V"] == pytest.approx(0.85, rel=1e-12)
    assert _factors(both)["A_c,V/A⁰_c,V"] == pytest.approx(195.0 / 300.0, rel=1e-12)


def test_a_thin_member_loses_the_square_root_of_what_the_area_ratio_takes_off_it():
    # ψ_h,V exists precisely because the area ratio over-charges a thin member: the two
    # together are (h/1.5c1)^0.5, not h/1.5c1.
    edge = _edge(edge_distance=_mm(100.0), member_thickness=_mm(75.0))
    factors = _factors(edge)
    assert factors["A_c,V/A⁰_c,V"] == pytest.approx(0.5, rel=1e-12)
    assert factors["ψ_h,V"] == pytest.approx(2.0**0.5, rel=1e-12)
    assert factors["A_c,V/A⁰_c,V"] * factors["ψ_h,V"] == pytest.approx(0.5**0.5, rel=1e-12)


def test_a_member_thicker_than_the_cone_is_deep_changes_nothing():
    thick = _edge(edge_distance=_mm(100.0), member_thickness=_mm(400.0))
    assert _factors(thick)["A_c,V/A⁰_c,V"] == pytest.approx(1.0, rel=1e-12)
    assert _factors(thick)["ψ_h,V"] == pytest.approx(1.0, rel=1e-12)
    assert thick.characteristic == pytest.approx(_INITIAL_AT_100, rel=1e-12)


def test_a_load_turned_along_the_edge_earns_psi_alpha_v_up_to_2_5_at_90_degrees():
    straight = _edge(load_angle=Quantity(magnitude=0.0, unit="deg"))
    along = _edge(load_angle=Quantity(magnitude=90.0, unit="deg"))
    half = _edge(load_angle=Quantity(magnitude=45.0, unit="deg"))
    assert _factors(straight)["ψ_α,V"] == pytest.approx(1.0, rel=1e-12)
    assert _factors(along)["ψ_α,V"] == pytest.approx(2.5, rel=1e-12)
    expected = (1.0 / (0.5 + 0.5 / 2.5**2)) ** 0.5
    assert _factors(half)["ψ_α,V"] == pytest.approx(expected, rel=1e-12)
    assert 1.0 < _factors(half)["ψ_α,V"] < 2.5


def test_an_angle_past_90_degrees_resolves_the_demand_and_is_not_evaluated():
    edge = _edge(load_angle=Quantity(magnitude=135.0, unit="deg"))
    assert edge.characteristic is None
    assert "135" in edge.not_evaluated
    assert "§5.2.3.4(e)" in edge.not_evaluated
    assert "parallel to the edge" in edge.not_evaluated
    # 90° is the last angle (5.7g) is given for, and the cap is exactly there: a screen
    # that let 95° through would read ψ_α,V back off the far side of the cosine and
    # report a resistance rising again as the load turned away from the edge.
    assert _edge(load_angle=Quantity(magnitude=90.0, unit="deg")).characteristic is not None
    for past in (90.1, 95.0, 120.0, 180.0):
        beyond = _edge(load_angle=Quantity(magnitude=past, unit="deg"))
        assert beyond.characteristic is None, past
        assert "caps the angle" in beyond.not_evaluated


def test_an_eccentric_shear_on_a_group_halves_the_resistance_at_one_and_a_half_c1():
    edge = _edge(edge_distance=_mm(100.0), eccentricity=_mm(150.0))
    assert _factors(edge)["ψ_ec,V"] == pytest.approx(0.5, rel=1e-12)
    assert edge.characteristic == pytest.approx(_INITIAL_AT_100 * 0.5, rel=1e-12)


def test_edge_reinforcement_earns_its_bonus_in_cracked_concrete_and_nothing_elsewhere():
    expected = {
        EdgeReinforcement.NONE: 1.0,
        EdgeReinforcement.STRAIGHT_BARS: 1.2,
        EdgeReinforcement.BARS_AND_STIRRUPS: 1.4,
    }
    for reinforcement, factor in expected.items():
        cracked = _edge(reinforcement=reinforcement)
        assert _factors(cracked)["ψ_re,V"] == pytest.approx(factor, rel=1e-12)
        assert cracked.characteristic == pytest.approx(_INITIAL_AT_150 * factor, rel=1e-12)
        non_cracked = _edge(reinforcement=reinforcement, condition=ConcreteCondition.NON_CRACKED)
        assert _factors(non_cracked)["ψ_re,V"] == pytest.approx(1.0, rel=1e-12)
        assert reinforcement.psi_re_v(ConcreteCondition.NON_CRACKED) == 1.0


def test_non_cracked_concrete_raises_the_shear_initial_value_by_2_4_over_1_7():
    cracked = _edge()
    non_cracked = _edge(condition=ConcreteCondition.NON_CRACKED)
    assert non_cracked.characteristic / cracked.characteristic == pytest.approx(
        2.4 / 1.7, rel=1e-12
    )
    assert ConcreteCondition.CRACKED.shear_coefficient == pytest.approx(1.7, rel=1e-12)
    assert ConcreteCondition.NON_CRACKED.shear_coefficient == pytest.approx(2.4, rel=1e-12)
    # Not the tension coefficients, which this module also carries.
    assert ConcreteCondition.CRACKED.initial_coefficient == pytest.approx(7.2, rel=1e-12)


def test_two_anchors_parallel_to_the_edge_widen_one_cone_rather_than_making_two():
    pair = _edge(edge_distance=_mm(100.0), spacings=(_mm(200.0),))
    assert pair.anchors_loaded == 2
    assert _factors(pair)["A_c,V/A⁰_c,V"] == pytest.approx(500.0 / 300.0, rel=1e-12)
    # Two separate cones would be 2.0, not 5/3: the overlap is the group effect.
    assert pair.characteristic < 2.0 * _INITIAL_AT_100


def test_anchors_further_apart_than_three_c1_are_not_one_cone():
    apart = _edge(edge_distance=_mm(100.0), spacings=(_mm(301.0),))
    assert apart.characteristic is None
    assert "301" in apart.not_evaluated
    assert "3·c1 = 300 mm" in apart.not_evaluated


def test_the_shear_screen_stops_where_annex_c_stops():
    for loading in (AnchorLoading.SEISMIC, AnchorLoading.IMPACT, AnchorLoading.FATIGUE):
        edge = _edge(loading=loading)
        assert edge.characteristic is None
        assert loading.value in edge.not_evaluated
        assert "§1.3" in edge.not_evaluated
    for strength in (20.0, 24.9, 60.1, 80.0):
        edge = _edge(cube_strength=Quantity(magnitude=strength, unit="MPa"))
        assert edge.characteristic is None
        assert "§1.2" in edge.not_evaluated
    for strength in (25.0, 60.0):
        assert _edge(cube_strength=Quantity(magnitude=strength, unit="MPa")).characteristic


def test_the_edge_screen_refuses_what_it_cannot_use():
    for name in ("edge_distance", "nominal_diameter", "load_bearing_length"):
        for bad in (_mm(0.0), _mm(-10.0), 150.0, None):
            with pytest.raises((RefusalError, ValueError)):
                _edge(**{name: bad})
    with pytest.raises(RefusalError, match="not signed"):
        _edge(load_angle=Quantity(magnitude=-10.0, unit="deg"))
    with pytest.raises(RefusalError, match="load_angle must be an angle quantity in"):
        _edge(load_angle=_mm(30.0))
    with pytest.raises(RefusalError, match="reinforcement must be one of"):
        _edge(reinforcement="stirrups")
    with pytest.raises(RefusalError, match="one per gap between anchor rows"):
        _edge(spacings=_mm(100.0))
    with pytest.raises(RefusalError, match="member_thickness must be positive"):
        _edge(member_thickness=_mm(-200.0))


def test_the_edge_screen_refuses_a_non_finite_dimension():
    for value in (float("nan"), float("inf"), float("-inf")):
        with pytest.raises(
            (RefusalError, ValueError), match="edge_distance must be a finite quantity"
        ):
            _edge(edge_distance=Quantity(magnitude=value, unit="mm"))


def test_an_unevaluated_shear_resistance_renders_its_reason_and_no_number():
    edge = _edge(loading=AnchorLoading.IMPACT)
    rendered = str(edge)
    assert rendered.startswith("concrete edge: not evaluated — ")
    assert " N," not in rendered
    assert edge.summary == "concrete edge: not evaluated"


# ------------------------------------------------------- one direction at a time, and both


def _shear_pair() -> tuple[ConcreteAnchorResistance, ConcreteAnchorResistance]:
    cone = _cone()
    return (
        pry_out_shear_resistance(cone=cone, effective_embedment=_mm(100.0)),
        _edge(edge_distance=_mm(100.0)),
    )


def test_a_shear_card_is_read_against_the_governing_shear_failure_in_v_not_n():
    pry, edge = _shear_pair()
    entry = concrete_anchor_scorecard(
        "skid anchors in shear", demand=Quantity(magnitude=5.0, unit="kN"), resistances=(pry, edge)
    )
    assert entry.status is CheckStatus.PASS
    assert "concrete edge governs" in entry.detail
    assert "shear demand" in entry.detail
    assert entry.derivation is not None
    assert entry.derivation.symbolic == "FS = V_Rd / V_Sd"
    assert {value.symbol for value in entry.derivation.inputs} == {"V_Rd", "V_Sd"}
    assert entry.safety_factor == pytest.approx((_INITIAL_AT_100 / 1.5) / 5_000.0, rel=1e-12)


def test_a_tension_card_still_reads_in_n():
    entry = concrete_anchor_scorecard(
        "skid anchors in tension",
        demand=Quantity(magnitude=5.0, unit="kN"),
        resistances=(_cone(),),
    )
    assert entry.derivation is not None
    assert entry.derivation.symbolic == "FS = N_Rd / N_Sd"
    assert "tension demand" in entry.detail


def test_a_card_handed_both_directions_at_once_refuses_and_names_them():
    pry, _ = _shear_pair()
    with pytest.raises(RefusalError, match="mixes load directions") as raised:
        concrete_anchor_scorecard(
            "mixed", demand=Quantity(magnitude=5.0, unit="kN"), resistances=(_cone(), pry)
        )
    message = str(raised.value)
    assert "concrete cone (tension)" in message
    assert "concrete pry-out (shear)" in message
    assert "concrete_anchor_interaction_scorecard" in message


def test_a_direction_with_no_load_on_it_is_not_evaluated_rather_than_divided_by_zero():
    entry = concrete_anchor_scorecard(
        "shear", demand=Quantity(magnitude=0.0, unit="kN"), resistances=_shear_pair()
    )
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "shear demand is zero" in entry.detail
    assert entry.needs


def test_a_demand_that_pushes_the_anchor_into_the_concrete_is_refused():
    with pytest.raises(RefusalError, match="compression"):
        concrete_anchor_scorecard(
            "tension", demand=Quantity(magnitude=-5.0, unit="kN"), resistances=(_cone(),)
        )


def test_the_interaction_factor_is_the_multiple_of_both_demands_that_closes_5_9():
    cone = _cone()
    pry, edge = _shear_pair()
    entry = concrete_anchor_interaction_scorecard(
        "skid anchors, oblique",
        tension=(cone,),
        shear=(pry, edge),
        tension_demand=Quantity(magnitude=5.0, unit="kN"),
        shear_demand=Quantity(magnitude=4.0, unit="kN"),
    )
    factor = entry.safety_factor
    assert factor is not None
    beta_n = 5_000.0 / (cone.design or 0.0)
    beta_v = 4_000.0 / (edge.design or 0.0)
    closed = (beta_n * factor) ** 1.5 + (beta_v * factor) ** 1.5
    assert closed == pytest.approx(1.0, rel=1e-12)
    assert f"β_N {beta_n:.3f}" in entry.detail
    assert f"β_V {beta_v:.3f}" in entry.detail
    assert "(5.8c) sum" in entry.detail
    assert f"{beta_n + beta_v:.3f} of 1.2" in entry.detail
    assert "§5.2.4" in entry.reference


def test_the_interaction_takes_the_governing_resistance_in_each_direction():
    cone = _cone()
    pry, edge = _shear_pair()
    # Pry-out is the larger of the two shear resistances, so the edge must be the one β_V
    # is read against -- the "largest value of β_V for the different failure modes".
    assert (pry.design or 0.0) > (edge.design or 0.0)
    entry = concrete_anchor_interaction_scorecard(
        "oblique",
        tension=(cone,),
        shear=(pry, edge),
        tension_demand=Quantity(magnitude=5.0, unit="kN"),
        shear_demand=Quantity(magnitude=4.0, unit="kN"),
    )
    assert edge.summary in entry.detail
    assert pry.summary not in entry.detail


def test_with_one_direction_unloaded_the_interaction_is_that_direction_own_factor():
    cone = _cone()
    pry, edge = _shear_pair()
    alone = concrete_anchor_scorecard(
        "shear only", demand=Quantity(magnitude=4.0, unit="kN"), resistances=(pry, edge)
    )
    combined = concrete_anchor_interaction_scorecard(
        "oblique",
        tension=(cone,),
        shear=(pry, edge),
        tension_demand=Quantity(magnitude=0.0, unit="kN"),
        shear_demand=Quantity(magnitude=4.0, unit="kN"),
    )
    assert combined.safety_factor == pytest.approx(alone.safety_factor, rel=1e-12)


def test_the_interaction_fails_where_one_direction_alone_is_over_its_resistance():
    cone = _cone()
    pry, edge = _shear_pair()
    entry = concrete_anchor_interaction_scorecard(
        "oblique",
        tension=(cone,),
        shear=(pry, edge),
        tension_demand=Quantity(magnitude=25.0, unit="kN"),
        shear_demand=Quantity(magnitude=1.0, unit="kN"),
    )
    assert entry.status is CheckStatus.FAIL
    assert (entry.safety_factor or 0.0) < 1.0


def test_an_anchorage_that_passes_both_directions_can_still_fail_the_two_together():
    cone = _cone()
    pry, edge = _shear_pair()
    tension_demand = Quantity(magnitude=14.0, unit="kN")
    shear_demand = Quantity(magnitude=6.0, unit="kN")
    assert (
        concrete_anchor_scorecard("tension", demand=tension_demand, resistances=(cone,)).status
        is CheckStatus.PASS
    )
    assert (
        concrete_anchor_scorecard("shear", demand=shear_demand, resistances=(pry, edge)).status
        is CheckStatus.PASS
    )
    combined = concrete_anchor_interaction_scorecard(
        "oblique",
        tension=(cone,),
        shear=(pry, edge),
        tension_demand=tension_demand,
        shear_demand=shear_demand,
    )
    assert combined.status is CheckStatus.FAIL


def test_an_unevaluated_failure_in_either_direction_stops_the_interaction():
    cone = _cone()
    pry, edge = _shear_pair()
    seismic_cone = _cone(loading=AnchorLoading.SEISMIC)
    seismic_edge = _edge(loading=AnchorLoading.SEISMIC)
    for tension, shear in (((seismic_cone,), (pry, edge)), ((cone,), (pry, seismic_edge))):
        entry = concrete_anchor_interaction_scorecard(
            "oblique",
            tension=tension,
            shear=shear,
            tension_demand=Quantity(magnitude=5.0, unit="kN"),
            shear_demand=Quantity(magnitude=4.0, unit="kN"),
        )
        assert entry.status is CheckStatus.NOT_EVALUATED
        assert "seismic" in entry.detail
        assert entry.needs


def test_an_anchorage_with_no_load_in_either_direction_has_no_interaction_to_resolve():
    cone = _cone()
    entry = concrete_anchor_interaction_scorecard(
        "oblique",
        tension=(cone,),
        shear=_shear_pair(),
        tension_demand=Quantity(magnitude=0.0, unit="kN"),
        shear_demand=Quantity(magnitude=0.0, unit="kN"),
    )
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "both the tension and the shear demand are zero" in entry.detail


def test_the_interaction_refuses_the_two_directions_swapped():
    cone = _cone()
    pry, edge = _shear_pair()
    with pytest.raises(RefusalError, match="holds shear resistances"):
        concrete_anchor_interaction_scorecard(
            "oblique",
            tension=(pry,),
            shear=(pry, edge),
            tension_demand=Quantity(magnitude=5.0, unit="kN"),
            shear_demand=Quantity(magnitude=4.0, unit="kN"),
        )
    with pytest.raises(RefusalError, match="holds tension resistances"):
        concrete_anchor_interaction_scorecard(
            "oblique",
            tension=(cone,),
            shear=(cone,),
            tension_demand=Quantity(magnitude=5.0, unit="kN"),
            shear_demand=Quantity(magnitude=4.0, unit="kN"),
        )


def test_the_interaction_refuses_an_empty_or_wrongly_typed_direction():
    cone = _cone()
    for bad in ((), None, 5.0, (36_000.0,)):
        with pytest.raises(RefusalError):
            concrete_anchor_interaction_scorecard(
                "oblique",
                tension=(cone,),
                shear=bad,
                tension_demand=Quantity(magnitude=5.0, unit="kN"),
                shear_demand=Quantity(magnitude=4.0, unit="kN"),
            )


# ----------------------------------------------- what the catalogue calls these failures


def test_every_resistance_this_module_builds_names_a_catalogued_failure_mode():
    """Both directions, because a one-way check here is half a claim.

    The map from a resistance's `mode` to a catalogue id sits beside four functions that
    each set `mode` as a literal. A mode string with no entry would raise at the scorecard
    -- which is the right place for it to raise -- but only on the call that happened to
    screen that failure, so the map is held against the functions themselves: every mode
    they produce is in it, and every entry in it is produced.
    """
    from anvilate.analysis.concrete_anchorage import _CATALOGUED_MODES
    from anvilate.failure_modes import DEFAULT_CATALOG

    cone = _cone()
    built = {
        cone.mode,
        pull_out_tension_resistance(
            declared=DeclaredAnchorResistance(value=20_000.0, anchor="M12", eta="ETA-0")
        ).mode,
        pry_out_shear_resistance(cone=cone, effective_embedment=_mm(100.0)).mode,
        _edge().mode,
    }
    assert built == set(_CATALOGUED_MODES), (
        "the modes this module's resistance functions produce and the modes it maps to the "
        f"catalogue have drifted apart: built {sorted(built)}, mapped {sorted(_CATALOGUED_MODES)}"
    )
    catalogued = {mode.id for mode in DEFAULT_CATALOG.modes}
    unknown = sorted(set(_CATALOGUED_MODES.values()) - catalogued)
    assert not unknown, f"these are not catalogue ids: {unknown}"
    # And an unevaluated resistance keeps its mode, so the map is reached on that path too.
    assert _cone(loading=AnchorLoading.SEISMIC).mode in _CATALOGUED_MODES


def test_a_card_declares_the_modes_of_every_failure_it_screened_not_just_the_governing_one():
    pry, edge = _shear_pair()
    entry = concrete_anchor_scorecard(
        "shear", demand=Quantity(magnitude=1.0, unit="kN"), resistances=(pry, edge)
    )
    assert entry.addresses == (
        "a cone of concrete prised out behind an anchor in shear",
        "concrete breaking out through the free edge an anchor is pushed at",
    )
    # The governing failure is the edge one; the card still speaks for the other, because a
    # reader asking "who looked at pry-out?" is asking which check ran, not which won.
    assert "concrete edge governs" in entry.detail


def test_a_not_evaluated_card_still_names_what_it_would_have_screened():
    """The coverage report drops NOT_EVALUATED entries itself, so this is not a false claim.

    `failure_modes.coverage` filters the card to the entries that ran before it matches
    `addresses`, so a mode is credited to a check only when the check produced a verdict.
    Carrying the declaration on the unevaluated entry too means the two branches of this
    screen do not disagree about what the screen is for.
    """
    entry = concrete_anchor_scorecard(
        "seismic",
        demand=Quantity(magnitude=1.0, unit="kN"),
        resistances=(_cone(loading=AnchorLoading.SEISMIC), _cone()),
    )
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert entry.addresses == ("a cone of concrete breaking out around an anchor in tension",)


def test_the_interaction_declares_both_directions_governing_failures():
    cone = _cone()
    pry, edge = _shear_pair()
    entry = concrete_anchor_interaction_scorecard(
        "oblique",
        tension=(cone,),
        shear=(pry, edge),
        tension_demand=Quantity(magnitude=5.0, unit="kN"),
        shear_demand=Quantity(magnitude=4.0, unit="kN"),
    )
    assert entry.addresses == (
        "a cone of concrete breaking out around an anchor in tension",
        "concrete breaking out through the free edge an anchor is pushed at",
    )


def test_a_declared_base_plate_is_now_told_about_the_four_anchorage_failures():
    """The applicability earns its keep only if a document can reach it.

    These four modes are keyed on `base_plate`, and a base plate is a column base on a
    concrete footing -- an anchorage by definition. Before this the library screened such
    a plate's concrete bearing and said nothing at all about its anchors.
    """
    from anvilate.failure_modes import DEFAULT_CATALOG

    applicable = {mode.id for mode in DEFAULT_CATALOG.applicable({"element": "base_plate"})}
    for mode in (
        "a cone of concrete breaking out around an anchor in tension",
        "an anchor pulling out of the hole it is set in",
        "a cone of concrete prised out behind an anchor in shear",
        "concrete breaking out through the free edge an anchor is pushed at",
    ):
        assert mode in applicable, mode
    # And not to an element that is not anchored into anything.
    assert (
        not applicable
        & {mode.id for mode in DEFAULT_CATALOG.applicable({"element": "rolling_bearing"})}
        & {"an anchor pulling out of the hole it is set in"}
    )
