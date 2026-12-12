"""A lens kept in focus across temperature: depth of focus, thermal focal shift, defocus."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from anvilate.analysis.optomechanics import (
    athermal_defocus,
    athermal_focus_scorecard,
    depth_of_focus,
    thermal_focal_shift,
)
from anvilate.scorecard import CheckStatus
from anvilate.units import Quantity

q = Quantity.parse

# A 100 mm crown-glass singlet: every property is the caller's, which is the point.
_LENS = {
    "focal_length": q("100 mm"),
    "refractive_index": 1.5168,
    "dn_dt": q("1.6e-6 1/K"),
    "glass_cte": q("7.1e-6 1/K"),
}
_DELTA = q("40 K")


def _um(value: Quantity) -> float:
    return value.to("µm").magnitude


def test_the_depth_of_focus_is_two_lambda_n_squared_either_side() -> None:
    assert _um(depth_of_focus(wavelength=q("550 nm"), f_number=4.0)) == pytest.approx(17.6)
    # Doubling N quadruples it: why a slow lens forgives what a fast one does not.
    slow = depth_of_focus(wavelength=q("550 nm"), f_number=8.0)
    assert _um(slow) == pytest.approx(4 * 17.6)


def test_the_thermal_focal_shift_is_the_glass_thermal_constant_times_f_and_delta_t() -> None:
    # 100 mm × (7.1 − 1.6/0.5168) × 10⁻⁶ /K × 40 K, worked by hand.
    expected = 100e3 * (7.1e-6 - 1.6e-6 / 0.5168) * 40
    assert _um(thermal_focal_shift(**_LENS, temperature_change=_DELTA)) == pytest.approx(expected)
    cooled = thermal_focal_shift(**_LENS, temperature_change=q("-40 K"))
    assert _um(cooled) == pytest.approx(-expected)


def test_a_glass_whose_expansion_cancels_its_index_change_does_not_shift() -> None:
    balanced = {**_LENS, "glass_cte": q(f"{1.6e-6 / 0.5168} 1/K")}
    shift = thermal_focal_shift(**balanced, temperature_change=_DELTA)
    assert _um(shift) == pytest.approx(0.0, abs=1e-9)


def test_a_housing_that_grows_with_the_focus_leaves_no_defocus() -> None:
    shift = thermal_focal_shift(**_LENS, temperature_change=_DELTA)
    # The athermal condition α_h·L = Δf/ΔT, solved for the housing's expansion.
    alpha = shift.to("m").magnitude / (0.1 * 40)
    defocus = athermal_defocus(
        focal_shift=shift,
        housing_cte=q(f"{alpha} 1/K"),
        housing_length=q("100 mm"),
        temperature_change=_DELTA,
    )
    assert _um(defocus) == pytest.approx(0.0, abs=1e-9)


def _screen(housing_cte: str) -> object:
    return athermal_focus_scorecard(
        "lens focus",
        **_LENS,
        f_number=4.0,
        wavelength=q("550 nm"),
        housing_cte=q(housing_cte),
        housing_length=q("100 mm"),
        temperature_change=_DELTA,
    )


def test_an_aluminium_housing_throws_the_image_out_of_focus_and_invar_does_not() -> None:
    aluminium = _screen("23.1e-6 1/K")
    assert aluminium.status is CheckStatus.FAIL
    # 16.02 µm of focal shift against 92.4 µm of housing growth: 76.4 µm out, on ±17.6.
    assert aluminium.detail == "defocus 76.4 µm vs depth of focus 17.6 µm"
    assert aluminium.derivation is not None
    assert aluminium.derivation.result.value.to("µm").magnitude == pytest.approx(-76.384, abs=1e-3)
    invar = _screen("1.2e-6 1/K")
    assert invar.status is CheckStatus.PASS
    assert invar.comparison is not None and invar.comparison.passes()


@pytest.mark.parametrize(
    ("call", "match"),
    [
        (lambda: depth_of_focus(wavelength=q("0 nm"), f_number=4.0), "wavelength must be positive"),
        (lambda: depth_of_focus(wavelength=q("550 nm"), f_number=float("nan")), "f_number"),
        (lambda: depth_of_focus(wavelength=q("550 nm"), f_number=0.0), "f_number must be"),
        (
            lambda: thermal_focal_shift(
                **{**_LENS, "refractive_index": 1.0}, temperature_change=_DELTA
            ),
            "must exceed 1",
        ),
        (
            lambda: thermal_focal_shift(
                **{**_LENS, "dn_dt": q("1.6e-6 1/s")}, temperature_change=_DELTA
            ),
            "dn_dt must be",
        ),
        (
            lambda: athermal_defocus(
                focal_shift=q("16 µm"),
                housing_cte=q("23e-6 1/K"),
                housing_length=q("-1 mm"),
                temperature_change=_DELTA,
            ),
            "housing_length must be positive",
        ),
    ],
)
def test_a_lens_or_housing_outside_the_formula_is_refused(call, match: str) -> None:  # type: ignore[no-untyped-def]
    with pytest.raises(ValueError, match=match):
        call()


def test_miles_equation_is_the_square_root_of_half_pi_fn_q_asd() -> None:
    from math import pi, sqrt

    from anvilate.analysis.optomechanics import miles_random_vibration_grms

    grms = miles_random_vibration_grms(
        natural_frequency=q("200 Hz"), quality_factor=10.0, input_asd=q("0.04 1/Hz")
    )
    assert grms == pytest.approx(sqrt(pi / 2 * 200 * 10 * 0.04))
    # The answer goes as √Q, which is why Q is never defaulted.
    doubled = miles_random_vibration_grms(
        natural_frequency=q("200 Hz"), quality_factor=40.0, input_asd=q("0.04 1/Hz")
    )
    assert doubled == pytest.approx(2 * grms)
    with pytest.raises(ValueError, match="quality_factor must exceed 0.5"):
        miles_random_vibration_grms(
            natural_frequency=q("200 Hz"), quality_factor=0.5, input_asd=q("0.04 1/Hz")
        )


def test_a_retainer_must_press_as_hard_as_the_acceleration_lifts() -> None:
    from anvilate.analysis.optomechanics import retention_preload

    assert retention_preload(mass=q("50 g"), acceleration=20.0).to("N").magnitude == pytest.approx(
        0.05 * 20 * 9.80665
    )
    with pytest.raises(ValueError, match="acceleration must be positive"):
        retention_preload(mass=q("50 g"), acceleration=-1.0)


def test_stress_birefringence_is_k_sigma_t() -> None:
    from anvilate.analysis.optomechanics import stress_birefringence_retardance

    # K = 2.77e-6 mm²/N, 1 MPa over 10 mm of glass: 27.7 nm, by hand.
    opd = stress_birefringence_retardance(
        stress_optic_coefficient=q("2.77e-6 mm**2/N"), stress=q("1 MPa"), path_length=q("10 mm")
    )
    assert opd.to("nm").magnitude == pytest.approx(27.7)


def test_the_marechal_strehl_at_a_fourteenth_of_a_wave_is_about_point_eight() -> None:
    from math import exp, pi

    from anvilate.analysis.optomechanics import marechal_strehl_ratio

    strehl = marechal_strehl_ratio(
        rms_wavefront_error=Quantity(magnitude=550 / 14, unit="nm"), wavelength=q("550 nm")
    )
    assert strehl == pytest.approx(exp(-((2 * pi / 14) ** 2)))
    assert 0.80 < strehl < 0.82
    assert marechal_strehl_ratio(rms_wavefront_error=q("0 nm"), wavelength=q("550 nm")) == 1.0


def test_a_wavefront_budget_is_the_root_sum_square_against_a_declared_strehl() -> None:
    from anvilate.analysis.optomechanics import wavefront_budget_scorecard

    budget = {"figure": q("20 nm"), "mount": q("15 nm"), "alignment": q("25 nm")}
    entry = wavefront_budget_scorecard(
        "wavefront", contributors=budget, wavelength=q("550 nm"), strehl_threshold=0.8
    )
    # √(20² + 15² + 25²) = 35.4 nm against λ/(2π)·√(−ln 0.8) = 41.3 nm.
    assert entry.status is CheckStatus.PASS
    assert entry.detail == "RSS wavefront error 35.4 nm vs RMS error at Strehl 0.8 41.3 nm"
    # One contributor more and the same budget fails: the total is not the largest term.
    grown = {**budget, "thermal": q("25 nm")}
    failed = wavefront_budget_scorecard(
        "wavefront", contributors=grown, wavelength=q("550 nm"), strehl_threshold=0.8
    )
    assert failed.status is CheckStatus.FAIL
    with pytest.raises(ValueError, match="at least one contributor"):
        wavefront_budget_scorecard(
            "wavefront", contributors={}, wavelength=q("550 nm"), strehl_threshold=0.8
        )
    with pytest.raises(ValueError, match="strictly between 0 and 1"):
        wavefront_budget_scorecard(
            "wavefront", contributors=budget, wavelength=q("550 nm"), strehl_threshold=1.0
        )


def test_every_figure_the_scope_page_quotes_is_one_the_library_computes() -> None:
    """docs/optomechanics.md argues from numbers; each is recomputed here, not restated."""
    from pathlib import Path

    from anvilate.analysis.optomechanics import (
        marechal_strehl_ratio,
        stress_birefringence_retardance,
    )

    page = (Path(__file__).resolve().parents[1] / "docs" / "optomechanics.md").read_text(
        encoding="utf-8"
    )
    dof = _um(depth_of_focus(wavelength=q("550 nm"), f_number=4.0))
    aluminium = _screen("23.1e-6 1/K").comparison
    titanium = _screen("8.6e-6 1/K").comparison
    assert aluminium is not None and titanium is not None
    retardance = stress_birefringence_retardance(
        stress_optic_coefficient=q("2.77e-6 mm**2/N"), stress=q("1 MPa"), path_length=q("10 mm")
    )
    strehl = marechal_strehl_ratio(
        rms_wavefront_error=Quantity(magnitude=550 / 14, unit="nm"), wavelength=q("550 nm")
    )
    quoted = {
        f"±{dof:.1f} µm": "the f/4 depth of focus",
        f"{aluminium.measured.magnitude:.1f} µm out": "the aluminium defocus",
        f"misses by {titanium.measured.magnitude - titanium.limit.magnitude:.1f} µm": "titanium",
        f"is {retardance.to('nm').magnitude:.1f} nm": "the N-BK7 retardance",
        f"S ≈ {strehl:.1f}": "the Strehl at a fourteenth of a wave",
    }
    missing = {text: what for text, what in quoted.items() if text not in page}
    assert not missing, f"the page no longer states what the library computes: {missing}"


def test_a_sealed_housing_fogs_when_its_coldest_surface_is_below_the_dew_point() -> None:
    from anvilate.analysis.optomechanics import internal_condensation_scorecard

    # Air sealed at 25 °C and 50% relative humidity condenses below 13.9 °C (the Magnus form).
    humid = internal_condensation_scorecard(
        "fogging",
        coldest_surface_temperature=q("253.15 K"),
        fill_temperature=q("298.15 K"),
        fill_relative_humidity=0.5,
    )
    assert humid.status is CheckStatus.FAIL
    assert humid.comparison is not None
    assert humid.comparison.limit.magnitude == pytest.approx(13.86, abs=0.01)
    assert "the optic fogs, 33.9 K short" in humid.detail
    # A dry-nitrogen purge specified to −40 °C holds at the same cold soak.
    purged = internal_condensation_scorecard(
        "fogging", coldest_surface_temperature=q("253.15 K"), internal_dew_point=q("233.15 K")
    )
    assert purged.status is CheckStatus.PASS
    assert "20.0 K clear" in purged.detail


def test_an_unstated_fill_is_not_a_dry_purge() -> None:
    from anvilate.analysis.optomechanics import internal_condensation_scorecard

    entry = internal_condensation_scorecard("fogging", coldest_surface_temperature=q("253.15 K"))
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "an unstated purge is not a dry one" in entry.detail
    # Half a fill condition is still none.
    half = internal_condensation_scorecard(
        "fogging", coldest_surface_temperature=q("253.15 K"), fill_temperature=q("298.15 K")
    )
    assert half.status is CheckStatus.NOT_EVALUATED
    with pytest.raises(ValueError, match="fraction in"):
        internal_condensation_scorecard(
            "fogging",
            coldest_surface_temperature=q("253.15 K"),
            fill_temperature=q("298.15 K"),
            fill_relative_humidity=50.0,
        )


def test_a_mount_decenter_becomes_a_line_of_sight_shift() -> None:
    from anvilate.analysis.optomechanics import decenter_line_of_sight, mount_decenter

    # 50 g at 10 g on 5 N/µm: 0.05 · 10 · 9.80665 / 5e6 m, by hand.
    decenter = mount_decenter(mass=q("50 g"), acceleration=10.0, radial_stiffness=q("5e6 N/m"))
    assert decenter.to("µm").magnitude == pytest.approx(0.05 * 10 * 9.80665 / 5e6 * 1e6)
    shift = decenter_line_of_sight(decenter=decenter, focal_length=q("100 mm"))
    assert shift.to("µrad").magnitude == pytest.approx(decenter.to("m").magnitude / 0.1 * 1e6)
    # A longer lens forgives the same decenter.
    longer = decenter_line_of_sight(decenter=decenter, focal_length=q("400 mm"))
    assert longer.to("µrad").magnitude == pytest.approx(shift.to("µrad").magnitude / 4)


def test_a_mirror_doubles_its_tilt_and_refuses_a_strain_for_an_angle() -> None:
    from math import pi

    from anvilate.analysis.optomechanics import mirror_tilt_line_of_sight

    ten_arcsec = mirror_tilt_line_of_sight(tilt=Quantity(magnitude=10, unit="arcsec"))
    assert ten_arcsec.to("µrad").magnitude == pytest.approx(2 * 10 / 3600 * pi / 180 * 1e6)
    fifty = mirror_tilt_line_of_sight(tilt=Quantity(magnitude=50, unit="µrad"))
    assert fifty.to("µrad").magnitude == pytest.approx(100.0)
    for not_an_angle in ("mm/m", "mm", "dimensionless"):
        with pytest.raises(ValueError, match="must be an angle"):
            mirror_tilt_line_of_sight(tilt=Quantity(magnitude=1, unit=not_an_angle))


def _condition(kind: str, **fields: object):  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import ThermalCondition, ThermalConditionKind

    return ThermalCondition(kind=ThermalConditionKind(kind), temperature_change=q("40 K"), **fields)


def test_a_soak_screen_refuses_a_gradient_naming_the_kind_it_needs() -> None:
    entry = _screen("1.2e-6 1/K")
    refused = _condition("gradient").qualify(entry)
    assert refused.status is CheckStatus.NOT_EVALUATED
    assert "requires a uniform soak" in refused.detail
    assert _condition("soak").qualify(entry) == entry


def test_a_short_dwell_makes_an_equilibrium_verdict_say_it_is_optimistic() -> None:
    from math import exp

    entry = _screen("1.2e-6 1/K")
    short = _condition("transient", dwell=q("30 min"), time_constant=q("20 min"))
    assert short.equilibrium_fraction == pytest.approx(1 - exp(-1.5))
    qualified = short.qualify(entry)
    assert qualified.status is entry.status
    assert "optimistic: the declared dwell of 30 min" in qualified.detail
    assert "time constant of 20 min" in qualified.detail
    long = _condition("transient", dwell=q("2 h"), time_constant=q("20 min"))
    assert long.qualify(entry) == entry


def test_a_thermal_condition_states_its_kind_and_a_transient_its_durations() -> None:
    from anvilate.analysis.optomechanics import ThermalCondition

    with pytest.raises(ValidationError, match="For further information visit https"):
        ThermalCondition(temperature_change=q("40 K"))  # type: ignore[call-arg]
    with pytest.raises(ValidationError, match="needs its dwell"):
        _condition("transient", dwell=q("30 min"))
    with pytest.raises(ValidationError, match="dwell must be positive"):
        _condition("transient", dwell=q("0 min"), time_constant=q("20 min"))


def test_a_gap_clear_at_rest_closes_under_a_declared_shock() -> None:
    from math import pi

    from anvilate.analysis.dynamics import half_sine_shock_amplification
    from anvilate.analysis.optomechanics import dynamic_clearance_scorecard

    shock = {
        "natural_frequency": q("300 Hz"),
        "peak_acceleration": 30.0,
        "pulse_duration": q("11 ms"),
    }
    closed = dynamic_clearance_scorecard("cell gap", gap=q("50 µm"), **shock)
    amplification = half_sine_shock_amplification(
        pulse_duration=q("11 ms"), natural_frequency=q("300 Hz")
    )
    expected = amplification * 30 * 9.80665 / (2 * pi * 300) ** 2 * 1e6
    assert closed.status is CheckStatus.FAIL
    assert closed.comparison is not None
    assert closed.comparison.measured.magnitude == pytest.approx(expected)
    assert closed.detail == f"shock displacement {expected:.1f} µm vs declared gap 50.0 µm"
    # Widen the gap past the displacement and the same shock passes.
    opened = dynamic_clearance_scorecard("cell gap", gap=q("150 µm"), **shock)
    assert opened.status is CheckStatus.PASS
    undeclared = dynamic_clearance_scorecard("cell gap", gap=None, **shock)
    assert undeclared.status is CheckStatus.NOT_EVALUATED
    assert "an undeclared gap is not a generous one" in undeclared.detail


def test_an_athermal_bond_grows_the_bore_as_fast_as_the_glass_and_the_bond() -> None:
    from anvilate.analysis.optomechanics import athermal_bond_thickness

    thickness = (
        athermal_bond_thickness(
            glass_diameter=q("50 mm"),
            glass_cte=q("7.1e-6 1/K"),
            cell_cte=q("23.6e-6 1/K"),
            elastomer_cte=q("250e-6 1/K"),
        )
        .to("mm")
        .magnitude
    )
    assert thickness == pytest.approx(25 * (23.6 - 7.1) / (250 - 23.6))
    assert 1.7 < thickness < 1.9
    # The defining balance, checked directly rather than by restating the formula.
    radius = 25.0
    assert 23.6e-6 * (radius + thickness) == pytest.approx(7.1e-6 * radius + 250e-6 * thickness)
    with pytest.raises(ValueError, match="no positive thickness"):
        athermal_bond_thickness(
            glass_diameter=q("50 mm"),
            glass_cte=q("7.1e-6 1/K"),
            cell_cte=q("5e-6 1/K"),
            elastomer_cte=q("250e-6 1/K"),
        )


def _gland(depth: str, **overrides: object):  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import seal_gland_extremes_scorecard

    declared: dict[str, object] = {
        "cross_section_diameter": q("2.62 mm"),
        "inner_diameter": q("50 mm"),
        "gland_depth": q(depth),
        "groove_width": q("3.6 mm"),
        "groove_diameter": q("51 mm"),
        "elastomer_cte": q("1.6e-4 1/K"),
        "gland_cte": q("23.6e-6 1/K"),
        "assembly_temperature": q("293.15 K"),
        "cold": q("233.15 K"),
        "hot": q("343.15 K"),
    }
    declared.update(overrides)
    return seal_gland_extremes_scorecard("housing seal", **declared)  # type: ignore[arg-type]


def test_a_gland_in_band_at_assembly_can_lose_its_squeeze_cold() -> None:
    from anvilate.analysis.o_ring import o_ring_squeeze_fraction

    # 15.3 % squeeze at assembly: in band, by the existing function.
    at_assembly = o_ring_squeeze_fraction(
        cross_section_diameter=q("2.62 mm"), gland_depth=q("2.22 mm")
    )
    assert 0.15 < at_assembly < 0.16
    marginal = _gland("2.22 mm")
    assert marginal.status is CheckStatus.FAIL
    assert "out of band at cold" in marginal.detail
    assert "hot:" not in marginal.detail.split("(")[0]
    nominal = _gland("2.0 mm")
    assert nominal.status is CheckStatus.PASS
    assert "cold squeeze 23.0%" in nominal.detail and "hot squeeze 24.2%" in nominal.detail


def test_a_squeeze_that_vanishes_is_reported_as_a_leak_not_raised() -> None:
    leak = _gland("2.6 mm")
    assert leak.status is CheckStatus.FAIL
    assert "no squeeze" in leak.detail and "a leak" in leak.detail


def test_a_glass_record_states_only_what_its_source_does() -> None:
    from anvilate.analysis.optomechanics import N_BK7

    assert (N_BK7.refractive_index, N_BK7.abbe_number) == (1.5168, 64.17)
    assert N_BK7.dn_dt is None and N_BK7.elastic_modulus is None
    assert "refractiveindex.info" in N_BK7.source and "243 K to 343 K" in str(N_BK7)


def test_an_expansion_is_refused_outside_the_range_its_catalogue_states() -> None:
    from anvilate.analysis.optomechanics import N_BK7, OutsideValidRange
    from anvilate.refusal import RefusalError

    assert N_BK7.cte_over(q("253.15 K"), q("293.15 K")).to("1/K").magnitude == 7.1e-6
    assert N_BK7.cte_over(q("400 K"), q("300 K")).to("1/K").magnitude == 8.3e-6
    with pytest.raises(OutsideValidRange, match="233.15 K to 293.15 K is inside none") as refused:
        N_BK7.cte_over(q("233.15 K"), q("293.15 K"))
    assert isinstance(refused.value, RefusalError)
    assert isinstance(refused.value, ValueError), "the public exception hierarchy changed"
    remedy = refused.value.remedies[0]
    assert remedy.action == "supply"
    assert remedy.subject == "N-BK7 expansion coefficient covering 233.15 K to 293.15 K"
    assert "SCHOTT Zemax catalog" in remedy.source
    lens = {
        "dn_dt": q("1.6e-6 1/K"),
        "focal_length": q("100 mm"),
        "f_number": 4.0,
        "wavelength": q("550 nm"),
        "housing_cte": q("1.2e-6 1/K"),
        "housing_length": q("100 mm"),
    }
    inside = N_BK7.athermal_focus("focus", **lens, low=q("253.15 K"), high=q("293.15 K"))
    assert inside.status is CheckStatus.PASS
    assert inside.detail == _screen("1.2e-6 1/K").detail
    outside = N_BK7.athermal_focus("focus", **lens, low=q("233.15 K"), high=q("293.15 K"))
    assert outside.status is CheckStatus.NOT_EVALUATED
    assert "stated for 243 K to 343 K" in outside.detail


def test_a_ranged_property_needs_a_range_and_a_source() -> None:
    from anvilate.analysis.optomechanics import RangedProperty

    with pytest.raises(ValidationError, match="runs low to high"):
        RangedProperty(value=q("1e-6 1/K"), low=q("300 K"), high=q("200 K"), source="s")
    with pytest.raises(ValidationError, match="must state where it came from"):
        RangedProperty(value=q("1e-6 1/K"), low=q("200 K"), high=q("300 K"), source=" ")


def _µrad(value: float) -> Quantity:
    return Quantity(magnitude=value, unit="µrad")


def test_common_mode_motion_is_named_and_left_out_of_the_boresight() -> None:
    from anvilate.analysis.optomechanics import boresight_scorecard
    from anvilate.budget import CombinationRule

    direct = {"housing tilt": _µrad(80), "fold mirror": _µrad(30)}
    injected = {"housing tilt": _µrad(80), "combiner mount": _µrad(40)}
    rss = boresight_scorecard(
        "overlay",
        first_path=direct,
        second_path=injected,
        allowance=_µrad(60),
        rule=CombinationRule.RSS,
    )
    # √(30² + 40²): the 80 µrad housing tilt moves both paths and is not overlay error.
    assert rss.status is CheckStatus.PASS
    assert rss.comparison is not None and rss.comparison.measured.magnitude == pytest.approx(50)
    assert "common-mode, excluded: housing tilt" in rss.detail
    assert "combiner mount (second path only)" in rss.detail
    worst = boresight_scorecard(
        "overlay",
        first_path=direct,
        second_path=injected,
        allowance=_µrad(60),
        rule=CombinationRule.WORST_CASE,
    )
    assert worst.status is CheckStatus.FAIL
    assert "by worst case 70.0 µrad" in worst.detail
    # A shared contributor that moves the paths unequally enters as its difference.
    skewed = {**injected, "housing tilt": _µrad(95)}
    unequal = boresight_scorecard(
        "overlay",
        first_path=direct,
        second_path=skewed,
        allowance=_µrad(60),
        rule=CombinationRule.WORST_CASE,
    )
    assert unequal.comparison is not None
    assert unequal.comparison.measured.magnitude == pytest.approx(15 + 30 + 40)


def test_one_path_is_not_a_boresight() -> None:
    from anvilate.analysis.optomechanics import boresight_scorecard
    from anvilate.budget import CombinationRule

    entry = boresight_scorecard(
        "overlay",
        first_path={"housing tilt": _µrad(80)},
        second_path=None,
        allowance=_µrad(60),
        rule=CombinationRule.RSS,
    )
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "the second path is not declared" in entry.detail
    with pytest.raises(ValueError, match="must be an angle"):
        boresight_scorecard(
            "overlay",
            first_path={"tilt": q("80 mm")},
            second_path={"tilt": _µrad(1)},
            allowance=_µrad(60),
            rule=CombinationRule.RSS,
        )


def test_an_internal_source_raises_the_temperature_the_focus_screen_sees() -> None:
    """Task 10.2: the rise is consumed along a chain, not assumed to be ambient."""
    from anvilate.analysis.optomechanics import enclosure_rise_scorecard
    from anvilate.dependency import (
        ChainResult,
        CheckNode,
        Consumes,
        DependencyGraph,
        Output,
        run_chain,
    )

    sources = {"display": q("3 W"), "driver": q("1.5 W")}
    graph = DependencyGraph(
        nodes=(
            CheckNode(
                id="lens focus",
                consumes=(
                    Consumes(
                        upstream="internal rise",
                        output="rise",
                        parameter="temperature_change",
                        dimension="[temperature]",
                    ),
                ),
            ),
            CheckNode(
                id="internal rise", produces=(Output(name="rise", dimension="[temperature]"),)
            ),
        )
    )

    def run_check(check: str, inputs):  # type: ignore[no-untyped-def]
        if check == "internal rise":
            entry = enclosure_rise_scorecard(
                check, dissipations=sources, allowed_rise=q("20 K"), thermal_resistance=q("2.5 K/W")
            )
            assert entry.comparison is not None
            return ChainResult(
                check=check, entry=entry, outputs={"rise": entry.comparison.measured}
            )
        entry = athermal_focus_scorecard(
            check,
            **_LENS,
            f_number=4.0,
            wavelength=q("550 nm"),
            housing_cte=q("23.1e-6 1/K"),
            housing_length=q("100 mm"),
            temperature_change=inputs["temperature_change"],
        )
        return ChainResult(check=check, entry=entry)

    run = run_chain(graph, run_check)
    focus = {entry.name: entry for entry in run.card().entries}["lens focus"]
    # 4.5 W through 2.5 K/W is 11.25 K, and the focus screen was handed exactly that.
    assert "internal rise.rise = 11.25 K" in focus.detail
    direct = _screen("23.1e-6 1/K").comparison
    assert focus.comparison is not None and direct is not None
    assert focus.comparison.measured.magnitude == pytest.approx(
        direct.measured.magnitude * 11.25 / 40
    )


def test_a_sealed_volume_does_not_shed_heat_by_assumption() -> None:
    from anvilate.analysis.optomechanics import enclosure_rise_scorecard

    entry = enclosure_rise_scorecard(
        "rise", dissipations={"display": q("3 W")}, allowed_rise=q("10 K")
    )
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "display 3 W dissipates inside the enclosure and no heat path" in entry.detail
    with pytest.raises(ValueError, match="at least one dissipating source"):
        enclosure_rise_scorecard("rise", dissipations={}, allowed_rise=q("10 K"))


def _shock(shape: str, duration: str = "11 ms"):  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import ShockEnvironment, ShockPulse

    return ShockEnvironment(
        peak_acceleration=30.0,
        pulse_duration=q(duration),
        shape=ShockPulse(shape),
        axis="optical axis",
    )


@pytest.mark.parametrize("frequency", ["30 Hz", "72.7 Hz", "300 Hz", "2000 Hz"])
def test_a_lightly_damped_half_sine_reproduces_the_closed_form_amplification(
    frequency: str,
) -> None:
    """The numerical response anchored to the exact undamped Duhamel solution."""
    from anvilate.analysis.dynamics import half_sine_shock_amplification

    numerical = _shock("half_sine").amplification(
        natural_frequency=q(frequency), quality_factor=1e6
    )
    exact = half_sine_shock_amplification(pulse_duration=q("11 ms"), natural_frequency=q(frequency))
    assert numerical == pytest.approx(exact, rel=1e-4)


def test_a_long_square_pulse_is_a_step_and_doubles() -> None:
    step = _shock("square", "100 ms").amplification(
        natural_frequency=q("200 Hz"), quality_factor=1e6
    )
    assert step == pytest.approx(2.0, rel=1e-4)


def test_a_slow_mount_is_integrated_in_bounded_work(monkeypatch) -> None:
    """The free periods after the pulse ran at the pulse's step, so the work grew as 1/f_n:
    35 s at 0.01 Hz for an 11 ms pulse, and 72 million steps at 1e-3 Hz. Counted, not
    timed, so a loaded machine cannot make it flaky."""
    from anvilate.analysis.optomechanics import ShockEnvironment

    calls = 0
    pulse = ShockEnvironment._pulse

    def counted(self, t, duration):  # type: ignore[no-untyped-def]
        nonlocal calls
        calls += 1
        if calls > 1_000_000:
            raise AssertionError("the integration is not bounded")
        return pulse(self, t, duration)

    monkeypatch.setattr(ShockEnvironment, "_pulse", counted)
    _shock("half_sine").amplification(natural_frequency=q("0.001 Hz"), quality_factor=50.0)
    assert calls < 10_000


def test_a_short_pulse_on_a_slow_mount_is_an_impulse_whatever_its_shape() -> None:
    """Far below the pulse's own frequency only the pulse's area A counts, so the
    amplification over ω·A is one number for every shape. The terminal-peak sawtooth was
    0.083% off it: the step that started on the pulse's end read the sawtooth's full peak
    across the free vibration's first step."""
    from math import pi

    from anvilate.analysis.optomechanics import ShockPulse

    duration, omega = 0.5e-3, 2 * pi * 0.5
    area = {ShockPulse.HALF_SINE: 2 / pi, ShockPulse.SQUARE: 1.0,
            ShockPulse.TERMINAL_PEAK_SAWTOOTH: 0.5}  # fmt: skip
    ratios = [
        _shock(shape.value, "0.5 ms").amplification(
            natural_frequency=q("0.5 Hz"), quality_factor=50.0
        )
        / (omega * area[shape] * duration)
        for shape in ShockPulse
    ]
    assert max(ratios) - min(ratios) < 1e-5, ratios


def test_damping_trims_the_peak_and_the_equivalent_static_load_is_a_times_the_peak() -> None:
    shock = _shock("half_sine")
    undamped = shock.amplification(natural_frequency=q("72.7 Hz"), quality_factor=1e6)
    damped = shock.amplification(natural_frequency=q("72.7 Hz"), quality_factor=10.0)
    assert damped < undamped
    assert shock.equivalent_static_acceleration(
        natural_frequency=q("72.7 Hz"), quality_factor=10.0
    ) == pytest.approx(30.0 * damped)
    assert str(shock) == "30 g half sine over 11 ms along optical axis"
    with pytest.raises(ValueError, match="quality_factor must exceed 0.5"):
        shock.amplification(natural_frequency=q("72.7 Hz"), quality_factor=0.5)


def test_a_shock_states_its_shape_and_duration() -> None:
    from anvilate.analysis.optomechanics import ShockEnvironment

    with pytest.raises(ValidationError, match="For further information visit https"):
        ShockEnvironment(peak_acceleration=30.0, pulse_duration=q("11 ms"), axis="z")  # type: ignore[call-arg]
    with pytest.raises(ValidationError, match="at least once"):
        ShockEnvironment(
            peak_acceleration=30.0, pulse_duration=q("11 ms"), shape="square", axis="z", cycles=0
        )
    sawtooth = _shock("terminal_peak_sawtooth").amplification(
        natural_frequency=q("300 Hz"), quality_factor=1e6
    )
    assert 0.9 < sawtooth < 1.5


def _prescription(**fields: object):  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import Prescription, SurfaceDeformation

    declared: dict[str, object] = {
        "tool": "Zemax OpticStudio",
        "tool_version": "2024 R1",
        "effective_focal_length": q("100 mm"),
        "f_number": 4.0,
        "wavelength": q("550 nm"),
        "deformations": (
            SurfaceDeformation(surface="fold mirror", rms=q("8 nm"), reflective=True),
            SurfaceDeformation(
                surface="L1 S1", rms=q("20 nm"), reflective=False, refractive_index=1.5168
            ),
        ),
    }
    declared.update(fields)
    return Prescription(**declared)  # type: ignore[arg-type]


def test_a_surface_deformation_becomes_wavefront_error_by_how_light_meets_it() -> None:
    from anvilate.analysis.optomechanics import SurfaceDeformation

    mirror = SurfaceDeformation(surface="M", rms=q("8 nm"), reflective=True)
    lens = SurfaceDeformation(surface="S", rms=q("20 nm"), reflective=False, refractive_index=1.5)
    assert mirror.wavefront_rms().to("nm").magnitude == pytest.approx(16.0)
    assert lens.wavefront_rms().to("nm").magnitude == pytest.approx(10.0)
    with pytest.raises(ValidationError, match="needs the index across it"):
        SurfaceDeformation(surface="S", rms=q("20 nm"), reflective=False)


def test_a_prescription_feeds_the_screens_and_is_named_in_their_verdicts() -> None:
    prescription = _prescription()
    focus = prescription.athermal_focus(
        "focus",
        refractive_index=1.5168,
        dn_dt=q("1.6e-6 1/K"),
        glass_cte=q("7.1e-6 1/K"),
        housing_cte=q("1.2e-6 1/K"),
        housing_length=q("100 mm"),
        temperature_change=q("40 K"),
    )
    assert focus.detail == (
        "defocus 11.2 µm vs depth of focus 17.6 µm — from Zemax OpticStudio 2024 R1"
    )
    wavefront = prescription.wavefront_budget(
        "wavefront", strehl_threshold=0.8, others={"alignment": q("20 nm")}
    )
    assert wavefront.comparison is not None
    # 2·8, 0.5168·20 and 20 nm, in quadrature.
    expected = (16.0**2 + (0.5168 * 20) ** 2 + 20.0**2) ** 0.5
    assert wavefront.comparison.measured.magnitude == pytest.approx(expected)


def test_an_input_the_export_does_not_carry_is_never_estimated() -> None:
    bare = _prescription(effective_focal_length=None, wavelength=None, deformations=())
    focus = bare.athermal_focus(
        "focus",
        refractive_index=1.5168,
        dn_dt=q("1.6e-6 1/K"),
        glass_cte=q("7.1e-6 1/K"),
        housing_cte=q("1.2e-6 1/K"),
        housing_length=q("100 mm"),
        temperature_change=q("40 K"),
    )
    assert focus.status is CheckStatus.NOT_EVALUATED
    assert "does not carry effective focal length, wavelength" in focus.detail
    wavefront = bare.wavefront_budget("wavefront", strehl_threshold=0.8)
    assert wavefront.status is CheckStatus.NOT_EVALUATED
    assert "surface deformations" in wavefront.detail


def _preload(**changes: str):  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import preload_temperature_scorecard

    return preload_temperature_scorecard(
        "lens preload",
        preload=q("100 N"),
        axial_stiffness=q("5e7 N/m"),
        edge_thickness=q("5 mm"),
        glass_cte=q("7.1e-6 1/K"),
        cell_cte=q("23.6e-6 1/K"),
        max_preload=q("300 N"),
        cold_change=q(changes.get("cold", "-40 K")),
        hot_change=q(changes.get("hot", "30 K")),
    )


def test_an_aluminium_cell_loses_its_preload_hot_and_gains_it_cold() -> None:
    # k·(α_M − α_G)·t_E = 5e7 · 16.5e-6 · 0.005 = 4.125 N/K, by hand.
    loose = _preload()
    assert loose.status is CheckStatus.FAIL
    assert "hot: preload -23.8 N — the element comes loose" in loose.detail
    assert "cold 265.0 N" in loose.detail
    held = _preload(hot="20 K")
    assert held.status is CheckStatus.PASS
    assert "hot 17.5 N" in held.detail
    crushed = _preload(cold="-60 K", hot="10 K")
    assert crushed.status is CheckStatus.FAIL
    assert "cold: preload 347.5 N above the 300.0 N the seat may carry" in crushed.detail


def _contact(mount_radius: str, allowable: str = "7 MPa"):  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import glass_contact_stress_scorecard

    return glass_contact_stress_scorecard(
        "retainer contact",
        preload=q("100 N"),
        contact_diameter=q("40 mm"),
        glass_radius=q("50 mm"),
        mount_radius=q(mount_radius),
        glass_modulus=q("82 GPa"),
        glass_poisson=0.206,
        mount_modulus=q("69 GPa"),
        mount_poisson=0.33,
        allowable_tensile_stress=q(allowable),
    )


def test_a_sharp_retainer_edge_overstresses_the_glass_and_a_toroid_does_not() -> None:
    from math import pi, sqrt

    sharp = _contact("0.5 mm")
    # p = 100/(π·0.04); 1/R = 1/0.05 + 1/0.0005; E* from both materials; σ_T = (1 − 2ν)/3·p₀.
    line_load = 100 / (pi * 0.04)
    radius = 1 / (1 / 0.05 + 1 / 0.0005)
    modulus = 1 / ((1 - 0.206**2) / 82e9 + (1 - 0.33**2) / 69e9)
    tensile = (1 - 2 * 0.206) / 3 * sqrt(line_load * modulus / (pi * radius))
    assert sharp.comparison is not None
    assert sharp.comparison.measured.to("Pa").magnitude == pytest.approx(tensile)
    assert sharp.status is CheckStatus.FAIL
    assert "Weibull statistics" in sharp.detail and "not a strength" in sharp.detail
    toroid = _contact("50 mm")
    assert toroid.comparison is not None
    assert toroid.comparison.measured.magnitude < sharp.comparison.measured.magnitude / 5
    assert toroid.status is CheckStatus.PASS


def test_a_concave_seat_flatter_than_the_glass_is_refused() -> None:
    with pytest.raises(ValueError, match="flatter than the glass"):
        _contact("-40 mm")


def test_a_tilted_plate_shifts_the_image_and_focus_by_snells_law() -> None:
    from math import cos, radians, sin, sqrt

    from anvilate.analysis.optomechanics import tilted_plate_focus_shift, tilted_plate_image_shift

    theta = radians(5)
    offset = 10.0 * (1 - cos(theta) / sqrt(1.5**2 - sin(theta) ** 2))  # mm, along the normal
    plate = {"thickness": q("10 mm"), "refractive_index": 1.5}
    lateral = tilted_plate_image_shift(**plate, tilt=q("5 deg"))
    assert lateral.to("mm").magnitude == pytest.approx(offset * sin(theta))
    assert lateral.to("µm").magnitude == pytest.approx(291.8, abs=0.05)
    focus = tilted_plate_focus_shift(**plate, tilt=q("5 deg"))
    assert focus.to("mm").magnitude == pytest.approx(offset * cos(theta) - 10.0 * 0.5 / 1.5)
    # Square on, the plate moves nothing sideways and focus by no more than it already does.
    assert tilted_plate_image_shift(**plate, tilt=q("0 deg")).magnitude == 0.0
    assert tilted_plate_focus_shift(**plate, tilt=q("0 deg")).magnitude == pytest.approx(0.0)
    # A plate of air is no plate at all, and the shift follows the sign of the tilt.
    assert tilted_plate_image_shift(
        thickness=q("10 mm"), refractive_index=1.0, tilt=q("5 deg")
    ).magnitude == pytest.approx(0.0)
    assert tilted_plate_image_shift(**plate, tilt=q("-5 deg")).magnitude == pytest.approx(
        -lateral.magnitude
    )


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"refractive_index": 0.9}, "at least 1"),
        ({"thickness": q("0 mm")}, "thickness must be positive"),
        ({"tilt": q("90 deg")}, "less than 90°"),
        ({"tilt": Quantity(magnitude=5, unit="mm/m")}, "must be an angle"),
    ],
)
def test_a_tilted_plate_refuses_what_is_not_a_plate_or_an_angle(
    change: dict[str, object], message: str
) -> None:
    from anvilate.analysis.optomechanics import tilted_plate_image_shift

    arguments: dict[str, object] = {
        "thickness": q("10 mm"),
        "refractive_index": 1.5,
        "tilt": q("5 deg"),
    } | change
    with pytest.raises(ValueError, match=message):
        tilted_plate_image_shift(**arguments)  # type: ignore[arg-type]


def _breathing(cycles: int, mitigation: object = None):  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import seal_breathing_scorecard

    return seal_breathing_scorecard(
        "housing seal",
        fill_pressure=q("101.325 kPa"),
        fill_temperature=q("20 degC"),
        cold=q("-40 degC"),
        hot=q("71 degC"),
        cycles=cycles,
        mitigation=mitigation,  # type: ignore[arg-type]
    )


def test_a_cycling_seal_with_nothing_declared_breathes_and_fails() -> None:
    bare = _breathing(500)
    # ΔP = P_f·(T_h − T_c)/T_f at constant volume.
    swing = 101.325 * (344.15 - 233.15) / 293.15
    assert bare.derivation is not None
    assert bare.derivation.result.value.magnitude == pytest.approx(swing)
    assert f"{swing:.2f} kPa per cycle" in bare.detail
    assert bare.status is CheckStatus.FAIL
    assert "breathes" in bare.detail and "fog" in bare.detail
    assert "condensation in a breathing sealed volume" in bare.addresses


def test_each_mitigation_says_what_it_does_and_what_is_left_to_test() -> None:
    from anvilate.analysis.optomechanics import BreathingMitigation

    vented = _breathing(500, BreathingMitigation.EQUALIZATION_PATH)
    assert vented.status is CheckStatus.PASS
    assert "carries no differential" in vented.detail
    for resisting in (BreathingMitigation.DESICCANT, BreathingMitigation.PURGE):
        entry = _breathing(500, resisting)
        assert entry.status is CheckStatus.PASS
        assert "verification-only" in entry.detail and "humidity-cycling test" in entry.detail
        assert resisting.value in entry.detail
    # One excursion accumulates nothing, whatever is declared.
    assert _breathing(1).status is CheckStatus.PASS


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"hot": q("-50 degC")}, "hot must exceed cold"),
        ({"cycles": 0}, "cycles must be a whole number"),
        ({"cycles": True}, "cycles must be a whole number"),
        ({"fill_pressure": q("0 kPa")}, "fill_pressure must be positive"),
        ({"cold": q("1 m")}, r"cold must be a \[temperature\]"),
    ],
)
def test_seal_breathing_refuses_an_impossible_cycle(
    change: dict[str, object], message: str
) -> None:
    from anvilate.analysis.optomechanics import seal_breathing_scorecard

    arguments: dict[str, object] = {
        "fill_pressure": q("101.325 kPa"),
        "fill_temperature": q("20 degC"),
        "cold": q("-40 degC"),
        "hot": q("71 degC"),
        "cycles": 10,
    } | change
    with pytest.raises(ValueError, match=message):
        seal_breathing_scorecard("seal", **arguments)  # type: ignore[arg-type]


def _window(**declared: object):  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import pressure_window_scorecard

    return pressure_window_scorecard(
        "window",
        diameter=q("50 mm"),
        thickness=q("5 mm"),
        elastic_modulus=q("82 GPa"),
        poisson_ratio=0.206,
        allowable_tensile_stress=q("7 MPa"),
        **declared,  # type: ignore[arg-type]
    )


def test_a_window_is_screened_both_ways_and_the_larger_differential_governs() -> None:
    entry = _window(outward=q("38 kPa"), inward=q("100 kPa"))
    # σ = 3·(3 + ν)·ΔP·R²/(8·t²), the rim-mounted plate's centre.
    stress = 3 * 3.206 * 100e3 * 0.025**2 / (8 * 0.005**2) / 1e6
    assert entry.comparison is not None
    assert entry.comparison.measured.magnitude == pytest.approx(stress)
    assert entry.status is CheckStatus.PASS
    assert "the inward differential governs" in entry.detail
    assert "on the outer face" in entry.detail and "on the inner face" in entry.detail
    assert "window fracture under a pressure differential" in entry.addresses
    flipped = _window(outward=q("100 kPa"), inward=q("38 kPa"))
    assert "the outward differential governs" in flipped.detail
    assert _window(inward=q("300 kPa")).status is CheckStatus.FAIL


def test_a_window_with_no_differential_declared_is_not_evaluated() -> None:
    entry = _window()
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "sea-level fill is not assumed" in entry.detail
    with pytest.raises(ValueError, match="cannot be negative"):
        _window(inward=q("-1 kPa"))


def test_the_window_wavefront_error_is_sparks_and_cottis() -> None:
    from anvilate.analysis.optomechanics import window_pressure_opd

    def opd(differential: str, thickness: str) -> float:
        return (
            window_pressure_opd(
                differential=q(differential),
                diameter=q("50 mm"),
                thickness=q(thickness),
                elastic_modulus=q("82 GPa"),
                refractive_index=1.5168,
            )
            .to("nm")
            .magnitude
        )

    expected = 0.00889 * 0.5168 * 100e3**2 * 0.05**6 / (82e9**2 * 0.005**5) * 1e9
    assert opd("100 kPa", "5 mm") == pytest.approx(expected)
    # Second order in the differential, and the fifth power of thickness.
    assert opd("200 kPa", "5 mm") == pytest.approx(4 * expected)
    assert opd("100 kPa", "2.5 mm") == pytest.approx(32 * expected)
    with pytest.raises(ValueError, match="refractive_index must exceed 1"):
        window_pressure_opd(
            differential=q("1 kPa"),
            diameter=q("50 mm"),
            thickness=q("5 mm"),
            elastic_modulus=q("82 GPa"),
            refractive_index=1.0,
        )


_BOWED = {
    "diameter": q("50 mm"),
    "thickness": q("5 mm"),
    "elastic_modulus": q("82 GPa"),
    "poisson_ratio": 0.206,
    "refractive_index": 1.5168,
}


def test_a_bowed_window_moves_focus_as_a_concentric_meniscus() -> None:
    from anvilate.analysis.optomechanics import window_pressure_focus_shift

    def shift(differential: str, distance: str = "100 mm", **changes: object) -> float:
        window = {**_BOWED, **changes}
        return _um(
            window_pressure_focus_shift(
                differential=q(differential),
                image_distance=q(distance),
                **window,  # type: ignore[arg-type]
            )
        )

    # Written independently of the stress: κ = q·R²·(3 + ν)/(16·D·(1 + ν)) at the centre of
    # the Timoshenko plate, D = E·t³/(12·(1 − ν²)), and φ = −(n − 1)·t·κ²/n.
    p, r, e, t, nu, n = 100e3, 0.025, 82e9, 0.005, 0.206, 1.5168
    rigidity = e * t**3 / (12 * (1 - nu**2))
    curvature = p * r**2 * (3 + nu) / (16 * rigidity * (1 + nu))
    expected = (n - 1) * t * curvature**2 / n * 0.1**2 * 1e6
    assert shift("100 kPa") == pytest.approx(expected, rel=1e-9)
    assert expected == pytest.approx(0.0023087, rel=1e-4)
    # Away from the window in both directions, second order in the differential, and the
    # square of the distance to the image.
    assert shift("-100 kPa") == pytest.approx(expected, rel=1e-9)
    assert shift("200 kPa") == pytest.approx(4 * expected, rel=1e-9)
    assert shift("100 kPa", "200 mm") == pytest.approx(4 * expected, rel=1e-9)
    # A thin, wide window is where it matters: R⁴/t⁵ makes it about 1,560 times larger.
    thin = shift("100 kPa", diameter=q("100 mm"), thickness=q("2 mm"))
    assert thin == pytest.approx(expected * 2**4 * 2.5**5, rel=1e-9)
    with pytest.raises(ValueError, match="more than half its thickness"):
        shift("1 MPa", diameter=q("100 mm"), thickness=q("2 mm"))
    with pytest.raises(ValueError, match="image_distance must be positive"):
        shift("100 kPa", "0 mm")
    with pytest.raises(ValueError, match="refractive_index must exceed 1"):
        shift("100 kPa", refractive_index=1.0)


def test_the_governing_differential_enters_both_budgets_by_its_condition() -> None:
    from anvilate.analysis.optomechanics import (
        wavefront_budget_scorecard,
        window_pressure_budget_contributors,
        window_pressure_focus_shift,
        window_pressure_opd,
    )

    wavefront, focus = window_pressure_budget_contributors(
        "dome", image_distance=q("100 mm"), outward=q("60 kPa"), inward=q("100 kPa"), **_BOWED
    )
    label = "dome (inward 100.0 kPa)"
    assert list(wavefront) == [label] and list(focus) == [label]
    opd = window_pressure_opd(
        differential=q("100 kPa"),
        **{k: v for k, v in _BOWED.items() if k != "poisson_ratio"},  # type: ignore[arg-type]
    )
    # Half the stated error bounds its RMS whatever the aperture's shape.
    assert wavefront[label].to("pm").magnitude == pytest.approx(opd.to("pm").magnitude / 2)
    direct = window_pressure_focus_shift(
        differential=q("100 kPa"), image_distance=q("100 mm"), **_BOWED
    )
    assert _um(focus[label]) == pytest.approx(_um(direct), rel=1e-12)
    # The outward condition governs when it is the larger one.
    wavefront, _ = window_pressure_budget_contributors(
        "dome", image_distance=q("100 mm"), outward=q("120 kPa"), inward=q("100 kPa"), **_BOWED
    )
    assert list(wavefront) == ["dome (outward 120.0 kPa)"]
    entry = wavefront_budget_scorecard(
        "wavefront",
        contributors={**wavefront, "figure": q("20 nm")},
        wavelength=q("633 nm"),
        strehl_threshold=0.8,
    )
    assert entry.derivation is not None
    assert "dome (outward 120.0 kPa), RMS" in [s.description for s in entry.derivation.inputs]
    with pytest.raises(ValueError, match="declare outward"):
        window_pressure_budget_contributors("dome", image_distance=q("100 mm"), **_BOWED)
    with pytest.raises(ValueError, match="cannot be negative"):
        window_pressure_budget_contributors(
            "dome", image_distance=q("100 mm"), inward=q("-1 kPa"), **_BOWED
        )


def _harnesses(*crossings: object, allowed: str = "100 µrad"):  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import harness_load_scorecard

    return harness_load_scorecard(
        "harness",
        crossings=crossings,  # type: ignore[arg-type]
        mount_stiffness=q("1e5 N/m"),
        focal_length=q("50 mm"),
        allowed_line_of_sight=q(allowed),
    )


def test_harnesses_crossing_a_mount_pull_its_line_of_sight() -> None:
    from anvilate.analysis.optomechanics import HarnessCrossing

    ribbon = HarnessCrossing(
        harness="display ribbon",
        stiffness=q("200 N/m"),
        routing_offset=q("2 mm"),
        lever_arm=q("15 mm"),
    )
    lead = HarnessCrossing(harness="lead", stiffness=q("20 N/m"), routing_offset=q("1 mm"))
    entry = _harnesses(ribbon, lead)
    # Δ = Σk·δ/(k_m + Σk), then Δ/f.
    shift = (200 * 0.002 + 20 * 0.001) / (1e5 + 220)
    assert entry.comparison is not None
    assert entry.comparison.measured.magnitude == pytest.approx(shift / 0.05 * 1e6)
    assert entry.status is CheckStatus.PASS
    assert "display ribbon 0.400 N, 6.0 N·mm about the mount" in entry.detail
    assert _harnesses(ribbon, lead, allowed="50 µrad").status is CheckStatus.FAIL


def test_a_harness_with_nothing_declared_is_named_not_screened_as_free() -> None:
    from anvilate.analysis.optomechanics import HarnessCrossing

    entry = _harnesses(
        HarnessCrossing(harness="flex", stiffness=q("50 N/m")),
        HarnessCrossing(harness="coax", stiffness=q("5 N/m"), routing_offset=q("1 mm")),
    )
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "flex (routing offset)" in entry.detail and "coax" not in entry.detail
    with pytest.raises(ValueError, match="crossings is empty"):
        _harnesses()
    with pytest.raises(ValueError, match="cannot be negative"):
        HarnessCrossing(harness="flex", stiffness=q("-1 N/m"))


def test_retention_after_cycling_is_named_and_never_passes() -> None:
    from anvilate.analysis.optomechanics import cycling_retention_scorecard
    from anvilate.failure_modes import coverage
    from anvilate.scorecard import Scorecard

    entry = cycling_retention_scorecard(
        "boresight retention",
        requirement="boresight within 50 µrad",
        cycles=200,
        test_method="a thermal-cycling test with boresight measured before and after",
    )
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "boresight within 50 µrad after 200 cycles is verification-only" in entry.detail
    assert entry.detail.endswith("measured before and after")
    card = Scorecard(entries=(entry,))
    assert not card.passed
    # Declaring the mode on an entry that did not run does not address it.
    report = coverage(card, {"environments": ("thermal_cycling",)})
    assert not report.complete()
    with pytest.raises(ValueError, match="test_method must name something"):
        cycling_retention_scorecard("r", requirement="x", cycles=5, test_method=" ")
    with pytest.raises(ValueError, match="at least 2"):
        cycling_retention_scorecard("r", requirement="x", cycles=1, test_method="t")


def _surfaces():  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import SurfaceLimits, SurfaceTreatment

    cement = SurfaceLimits(
        surface="doublet joint",
        treatment=SurfaceTreatment.CEMENT,
        coldest=q("-40 degC"),
        hottest=q("60 degC"),
    )
    coating = SurfaceLimits(
        surface="front AR",
        treatment=SurfaceTreatment.COATING,
        coldest=q("-62 degC"),
        hottest=q("100 degC"),
        relative_humidity=0.95,
    )
    return cement, coating


def test_a_cement_rated_below_the_environment_fails_naming_both() -> None:
    from anvilate.analysis.optomechanics import surface_limits_scorecard

    cement, coating = _surfaces()
    hot = surface_limits_scorecard(
        "limits", surfaces=(cement, coating), cold=q("-40 degC"), hot=q("71 degC")
    )
    assert hot.status is CheckStatus.FAIL
    assert "2 surfaces examined" in hot.detail
    assert "doublet joint (cement) rated to 60 °C, environment reaches 71 °C" in hot.detail
    assert "front AR" not in hot.detail
    mild = surface_limits_scorecard(
        "limits", surfaces=(cement, coating), cold=q("-40 degC"), hot=q("55 degC")
    )
    assert mild.status is CheckStatus.PASS
    humid = surface_limits_scorecard(
        "limits",
        surfaces=(coating,),
        cold=q("-40 degC"),
        hot=q("55 degC"),
        relative_humidity=0.98,
    )
    assert humid.status is CheckStatus.FAIL and "95% relative humidity" in humid.detail


def test_a_surface_with_no_rating_for_the_condition_is_named() -> None:
    from anvilate.analysis.optomechanics import SurfaceLimits, surface_limits_scorecard

    cement, _ = _surfaces()
    entry = surface_limits_scorecard(
        "limits", surfaces=(cement,), cold=q("-40 degC"), hot=q("55 degC"), relative_humidity=0.9
    )
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "doublet joint (cement): no humidity rating" in entry.detail
    with pytest.raises(ValueError, match="surfaces is empty"):
        surface_limits_scorecard("limits", surfaces=(), cold=q("-40 degC"), hot=q("55 degC"))
    with pytest.raises(ValueError, match="hottest must exceed coldest"):
        SurfaceLimits(surface="x", treatment="cement", coldest=q("50 degC"), hottest=q("40 degC"))


def _materials():  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import OutgassingRecord

    epoxy = OutgassingRecord(
        material="lens bond epoxy",
        total_mass_loss=0.0045,
        condensable=0.0002,
        test_method="ASTM E595-15",
        source="vendor data sheet",
    )
    jacket = OutgassingRecord(
        material="ribbon jacket",
        total_mass_loss=0.008,
        condensable=0.0015,
        test_method="ASTM E595-15",
        source="outgassing database",
    )
    return epoxy, jacket, OutgassingRecord(material="label")


def _census(*materials: object):  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import outgassing_census_scorecard

    return outgassing_census_scorecard(
        "outgassing",
        materials=materials,  # type: ignore[arg-type]
        total_mass_loss_limit=0.01,
        condensable_limit=0.001,
    )


def test_the_condensable_fraction_governs_the_outgassing_census() -> None:
    epoxy, jacket, _ = _materials()
    clean = _census(epoxy)
    assert clean.status is CheckStatus.PASS
    assert clean.detail.startswith("1 material examined — limits CVCM 0.10% (governing)")
    assert "lens bond epoxy CVCM 0.02%, TML 0.45% (ASTM E595-15; vendor data sheet)" in (
        clean.detail
    )
    # The jacket's total mass loss is inside the limit; its condensable fraction is not.
    hazy = _census(epoxy, jacket)
    assert hazy.status is CheckStatus.FAIL
    assert "over the limit: ribbon jacket CVCM 0.15%" in hazy.detail
    assert "TML 0.80%" in hazy.detail and "ribbon jacket TML" not in hazy.detail


def test_a_material_with_no_data_is_named_not_assumed_clean() -> None:
    from anvilate.analysis.optomechanics import OutgassingRecord

    epoxy, _, label = _materials()
    entry = _census(epoxy, label)
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert entry.detail.startswith("2 materials examined")
    assert entry.detail.endswith("no outgassing data for label")
    with pytest.raises(ValueError, match="materials is empty"):
        _census()
    with pytest.raises(ValueError, match="state both or neither"):
        OutgassingRecord(material="x", total_mass_loss=0.01, test_method="t", source="s")
    with pytest.raises(ValueError, match="test_method and source"):
        OutgassingRecord(material="x", total_mass_loss=0.01, condensable=0.001)


def test_iso_cleanroom_limits_are_the_standards_table() -> None:
    from anvilate.analysis.optomechanics import iso_cleanroom_concentration

    half = q("0.5 µm")
    # ISO 14644-1:2015 Table 1, 0.5 µm column, after its three-figure rounding.
    for iso_class, table in ((5, 3_520), (6, 35_200), (7, 352_000), (8, 3_520_000)):
        exact = iso_cleanroom_concentration(iso_class=iso_class, particle_size=half)
        assert float(f"{exact:.3g}") == table
    with pytest.raises(ValueError, match=r"iso_class must lie in \[1, 9\]"):
        iso_cleanroom_concentration(iso_class=10, particle_size=half)
    with pytest.raises(ValueError, match="particle_size must lie in"):
        iso_cleanroom_concentration(iso_class=5, particle_size=q("10 µm"))


def test_a_cleanliness_level_needs_a_room_that_can_hold_it() -> None:
    from anvilate.analysis.optomechanics import CleanlinessRequirement, cleanliness_scorecard

    level = CleanlinessRequirement(
        level="IEST-STD-CC1246E level 300",
        implies_iso_class=7,
        basis="the programme's contamination-control plan",
    )
    dirty = cleanliness_scorecard("clean", requirement=level, assembly_iso_class=8)
    assert dirty.status is CheckStatus.FAIL
    assert "needs ISO class 7 (352,000 per m³ at 0.5 µm" in dirty.detail
    assert "ISO class 8 (3,520,000 per m³ at 0.5 µm), which cannot achieve it" in dirty.detail
    assert "contamination-control plan" in dirty.detail
    assert cleanliness_scorecard("c", requirement=level, assembly_iso_class=6).status is (
        CheckStatus.PASS
    )
    uncosted = cleanliness_scorecard("c", requirement=level)
    assert uncosted.status is CheckStatus.NOT_EVALUATED
    assert "no assembly environment is declared" in uncosted.detail
    with pytest.raises(ValueError, match="this field must state why this"):
        CleanlinessRequirement(level="x", implies_iso_class=7, basis=" ")


def _screw(**overrides: object):  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import AdjustmentMechanism

    fields: dict[str, object] = {
        "mechanism": "focus screw",
        "resolution": q("2 µm"),
        "hysteresis": q("5 µm"),
        "travel": q("200 µm"),
        "screw_mean_diameter": q("3 mm"),
        "screw_lead": q("0.35 mm"),
        "friction_coefficient": 0.15,
    } | overrides
    return AdjustmentMechanism(**fields)  # type: ignore[arg-type]


def _adjust(mechanism: object, correction: str = "120 µm", vibration: bool = False):  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import adjustment_scorecard

    return adjustment_scorecard(
        "focus",
        mechanism=mechanism,  # type: ignore[arg-type]
        required_correction=q(correction),
        vibration=vibration,
    )


def test_an_adjustment_must_reach_and_hold() -> None:
    assert _adjust(_screw()).status is CheckStatus.PASS
    short = _adjust(_screw(), correction="300 µm")
    assert short.status is CheckStatus.FAIL
    assert "its travel 200 µm cannot remove 300 µm" in short.detail
    # tan λ = 0.35/(π·3) ≈ 0.037: μ = 0.03 is below it and the screw backdrives.
    slick = _adjust(_screw(friction_coefficient=0.03))
    assert slick.status is CheckStatus.FAIL and "backdrives" in slick.detail
    shaken = _adjust(_screw(), vibration=True)
    assert shaken.status is CheckStatus.FAIL and "unlocked under vibration" in shaken.detail
    locked = _adjust(_screw(locked=True), vibration=True)
    assert locked.status is CheckStatus.PASS and "held by a lock" in locked.detail
    assert "alignment-budget contributor" in locked.detail


def test_an_adjustment_with_nothing_declared_is_named() -> None:
    from anvilate.analysis.optomechanics import AdjustmentMechanism

    entry = _adjust(AdjustmentMechanism(mechanism="shim"))
    assert entry.status is CheckStatus.NOT_EVALUATED
    assert "its resolution; its travel; a lock, or its screw mean diameter" in entry.detail
    with pytest.raises(ValueError, match="same kind of unit"):
        _adjust(_screw(travel=q("2 deg")))


def test_every_adjustment_enters_the_budget() -> None:
    from anvilate.analysis.optomechanics import (
        AdjustmentMechanism,
        adjustment_budget_contributors,
    )

    tilt = AdjustmentMechanism(
        mechanism="tilt screw", resolution=q("10 µrad"), hysteresis=q("0.02 mrad")
    )
    budget = adjustment_budget_contributors((_screw(), tilt))
    assert budget["focus screw"].magnitude == pytest.approx((2**2 + 5**2) ** 0.5)
    assert budget["tilt screw"].to("µrad").magnitude == pytest.approx((10**2 + 20**2) ** 0.5)
    with pytest.raises(ValueError, match="declare both"):
        adjustment_budget_contributors((AdjustmentMechanism(mechanism="shim"),))


def test_every_claimed_workflow_is_an_example_that_fails_and_is_repaired() -> None:
    """A workflow on the page is an example whose card fails as drawn and its repair passes.

    The table is read from docs/optomechanics.md, so a workflow claimed there with no
    example fails here by name, and an example whose card passes every screen is not
    showing a verdict. Each entry that fails as drawn must pass in the repaired card, so
    the repair the page names is one the example demonstrates.
    """
    import pathlib
    import re
    import runpy

    root = pathlib.Path(__file__).resolve().parents[1]
    page = (root / "docs" / "optomechanics.md").read_text()
    section = page.split("## Workflows", 1)[1].split("\n## ", 1)[0]
    rows = re.findall(r"^\| ([^|]+?) \| \[`(examples/[\w.]+)`\]", section, re.M)
    assert len(rows) >= 3, f"the workflows table names {len(rows)} workflows"
    for workflow, example in rows:
        path = root / example
        assert path.exists(), f"{workflow}: {example} does not exist"
        namespace = runpy.run_path(str(path))
        drawn, repaired = namespace["card"](), namespace["repaired_card"]()
        failing = [entry.name for entry in drawn.entries if entry.status is CheckStatus.FAIL]
        assert failing, f"{workflow}: {example} passes every screen, so it shows no verdict"
        after = {entry.name: entry.status for entry in repaired.entries}
        for name in failing:
            assert after.get(name) is CheckStatus.PASS, (
                f"{workflow}: the repair in {example} leaves {name} at {after.get(name)}"
            )


def test_moa_is_the_arcminute_and_round_trips() -> None:
    moa = q("2 MOA")
    assert moa.to("arcmin").magnitude == pytest.approx(2)
    assert moa.to("µrad").magnitude == pytest.approx(2 * 290.888, rel=1e-5)
    assert Quantity.parse(str(moa)).to("arcmin").magnitude == pytest.approx(2)


def test_an_angle_is_refused_bare_or_in_a_unit_that_is_not_an_angle() -> None:
    """Every angle parameter in the module is read through _radians, which refuses both.

    Read from the source, with a floor, so a new angle parameter that skips the check, or
    a census that finds nothing, fails here.
    """
    import ast
    import pathlib
    import re

    from anvilate.analysis import optomechanics
    from anvilate.analysis.optomechanics import mirror_tilt_line_of_sight

    source = pathlib.Path(optomechanics.__file__).read_text()
    angle_named = re.compile(r"tilt|angle|line_of_sight|allowance")
    checked, unchecked = 0, []
    for node in ast.parse(source).body:
        if not isinstance(node, ast.FunctionDef) or node.name.startswith("_"):
            continue
        read = {
            call.args[0].id
            for call in ast.walk(node)
            if isinstance(call, ast.Call)
            and getattr(call.func, "id", None) == "_radians"
            and isinstance(call.args[0], ast.Name)
        }
        for argument in node.args.kwonlyargs + node.args.args:
            if angle_named.search(argument.arg):
                checked += 1
                if argument.arg not in read:
                    unchecked.append(f"{node.name}({argument.arg})")
    assert checked >= 5, f"the census found only {checked} angle parameters"
    assert not unchecked, f"angle parameters not read through _radians: {unchecked}"
    with pytest.raises(ValueError, match="must be an angle quantity"):
        mirror_tilt_line_of_sight(tilt=0.001)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="must be an angle"):
        mirror_tilt_line_of_sight(tilt=Quantity(magnitude=1, unit="mm/m"))


def test_an_angular_result_is_rendered_in_the_readers_declared_unit() -> None:
    from anvilate.analysis.optomechanics import boresight_scorecard
    from anvilate.budget import CombinationRule

    def boresight(allowance: str):  # type: ignore[no-untyped-def]
        return boresight_scorecard(
            "boresight",
            first_path={"combiner": q("30 arcsec")},
            second_path={"housing": q("10 µrad")},
            allowance=q(allowance),
            rule=CombinationRule.RSS,
        )

    in_arcsec = boresight("40 arcsec")
    assert "vs allowance 40.0 arcsec" in in_arcsec.detail
    assert in_arcsec.comparison is not None
    total = (145.444**2 + 10**2) ** 0.5  # µrad
    assert in_arcsec.comparison.measured.to("µrad").magnitude == pytest.approx(total, rel=1e-4)
    assert "MOA vs allowance 1.0 MOA" in boresight("1 MOA").detail
    assert "µrad" in boresight("200 µrad").detail


# The SCHOTT N-BK7 page of the refractiveindex.info database (CC0 1.0), as published,
# with its tabulated extinction data left out because the reader does not use it.
_N_BK7_PAGE = """\
# this file is part of refractiveindex.info database
# refractiveindex.info database is in the public domain
# copyright and related rights waived via CC0 1.0

REFERENCES: |
    SCHOTT Zemax catalog 2017-01-20b
DATA:
  - type: formula 2
    wavelength_range: 0.3 2.5
    coefficients: 0 1.03961212 0.00600069867 0.231792344 0.0200179144 1.01046945 103.560653
CONDITIONS:
    temperature: 293
PROPERTIES:
    nd: 1.5168
    Vd: 64.17
    glass_code: 517642.251
    density:
      - value: 2510
    thermal_expansion:
      - temperature_range: 243 343
        value: 7.1e-06
      - temperature_range: 293 573
        value: 8.3e-06
"""


def _read(text: str):  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import optical_material_from_refractiveindex

    return optical_material_from_refractiveindex(
        text, name="N-BK7", source="refractiveindex.info (CC0)"
    )


def test_a_refractiveindex_page_reads_back_as_the_bundled_record() -> None:
    from anvilate.analysis.optomechanics import N_BK7

    glass = _read(_N_BK7_PAGE)
    assert glass.refractive_index == N_BK7.refractive_index
    assert glass.abbe_number == N_BK7.abbe_number
    assert [(c.value.magnitude, c.low.magnitude, c.high.magnitude) for c in glass.cte] == [
        (c.value.magnitude, c.low.magnitude, c.high.magnitude) for c in N_BK7.cte
    ]
    assert glass.density is not None and glass.density.magnitude == 2510


def test_without_nd_and_vd_the_page_s_own_sellmeier_formula_supplies_them() -> None:
    bare = _N_BK7_PAGE.replace("    nd: 1.5168\n", "").replace("    Vd: 64.17\n", "")
    glass = _read(bare)
    # SCHOTT's catalogue values, which its own coefficients reproduce.
    assert glass.refractive_index == pytest.approx(1.5168, abs=5e-5)
    assert glass.abbe_number == pytest.approx(64.17, abs=0.01)


def test_a_page_that_contradicts_itself_or_says_nothing_is_refused() -> None:
    with pytest.raises(ValueError, match="contradicts itself"):
        _read(_N_BK7_PAGE.replace("nd: 1.5168", "nd: 1.5268"))
    with pytest.raises(ValueError, match="does not cover the F, d and C lines"):
        _read(_N_BK7_PAGE.replace("wavelength_range: 0.3 2.5", "wavelength_range: 0.6 2.5"))
    with pytest.raises(ValueError, match="neither nd nor"):
        _read("PROPERTIES:\n    Vd: 60\n")
    with pytest.raises(ValueError, match="not readable YAML"):
        _read("DATA: [unclosed")
    with pytest.raises(ValueError, match="thermal_expansion entry is malformed"):
        _read(_N_BK7_PAGE.replace("temperature_range: 243 343", "temperature_range: 243"))


def test_a_vendor_page_is_fetched_once_with_consent_and_read_offline(tmp_path) -> None:  # type: ignore[no-untyped-def]
    import hashlib

    from anvilate.fetch import ConsentRequired, DatasetRecipe, fetch_dataset

    payload = _N_BK7_PAGE.encode()
    recipe = DatasetRecipe(
        name="n-bk7-page",
        url="https://example.org/N-BK7.yml",
        sha256=hashlib.sha256(payload).hexdigest(),
        license="CC0-1.0",
        source="refractiveindex.info database",
    )
    with pytest.raises(ConsentRequired):
        fetch_dataset(recipe, retrieved="2026-09-18", cache_dir=tmp_path, opener=lambda _: payload)
    path, _ = fetch_dataset(
        recipe, retrieved="2026-09-18", consent=True, cache_dir=tmp_path, opener=lambda _: payload
    )
    assert _read(path.read_text()).refractive_index == 1.5168


def _beam(**changes: object):  # type: ignore[no-untyped-def]
    from anvilate.analysis.optomechanics import BeamEnvelope

    fields: dict[str, object] = {
        "tag": "imaging_beam",
        "reason": "the imaging beam to the detector",
        "source": "optical prescription rev C",
        "entrance_diameter": q("20 mm"),
        "half_angle": q("-5 deg"),
        "length": q("60 mm"),
    } | changes
    return BeamEnvelope(**fields)  # type: ignore[arg-type]


def test_the_beam_footprint_is_the_cone_the_design_declares() -> None:
    from math import radians, tan

    beam = _beam()
    assert beam.footprint(q("40 mm")).magnitude == pytest.approx(20 + 2 * 40 * tan(radians(-5)))
    with pytest.raises(ValueError, match="comes to a focus"):
        _beam(half_angle=q("-10 deg"))
    with pytest.raises(ValueError, match="must be an angle"):
        _beam(half_angle=q("5 mm"))


def test_an_aperture_inside_the_footprint_obscures_the_share_outside_it() -> None:
    from math import pi, radians, tan

    from anvilate.analysis.optomechanics import ApertureStation, obscuration_scorecard

    stations = (
        ApertureStation(station="front retainer", distance=q("0 mm"), clear_aperture=q("22 mm")),
        ApertureStation(
            station="baffle",
            distance=q("40 mm"),
            clear_aperture=q("12 mm"),
            decenter=q("0.5 mm"),
        ),
    )
    entry = obscuration_scorecard("obscuration", beam=_beam(), stations=stations)
    footprint = 20 + 2 * 40 * tan(radians(-5))
    # The decentred 12 mm aperture sits wholly inside the footprint: 1 − A_aperture/A_beam.
    obscured = 1 - (pi * 6**2) / (pi * (footprint / 2) ** 2)
    assert entry.status is CheckStatus.FAIL
    assert f"baffle obscures {obscured:.1%} of a {footprint:.2f} mm footprint" in entry.detail
    assert "front retainer" not in entry.detail.split(";", 1)[1]
    assert "2 stations screened" in entry.detail


def test_no_obscuration_is_measured_and_no_beam_is_not_evaluated() -> None:
    from anvilate.analysis.optomechanics import ApertureStation, obscuration_scorecard

    open_ = (
        ApertureStation(station="front retainer", distance=q("0 mm"), clear_aperture=q("22 mm")),
        ApertureStation(station="baffle", distance=q("40 mm"), clear_aperture=q("16 mm")),
    )
    clean = obscuration_scorecard("obscuration", beam=_beam(), stations=open_)
    assert clean.status is CheckStatus.PASS
    assert "2 stations screened, none obscured; smallest clearance 1.00 mm, at front retainer" in (
        clean.detail
    )
    blind = obscuration_scorecard("obscuration", beam=None, stations=open_)
    assert blind.status is CheckStatus.NOT_EVALUATED
    assert "half angle" in blind.detail
    far = (ApertureStation(station="late", distance=q("80 mm"), clear_aperture=q("16 mm")),)
    with pytest.raises(ValueError, match="beyond the beam"):
        obscuration_scorecard("obscuration", beam=_beam(), stations=far)


def test_the_beam_is_emitted_as_a_keepout_the_right_way_round() -> None:
    keepout = _beam().keepout(anchor="top", clearance_margin=q("0.5 mm"))
    assert keepout.tag == "imaging_beam" and keepout.reason == "the imaging beam to the detector"
    assert keepout.rule.base_diameter.magnitude == 20  # the entrance, at the anchor
    assert keepout.rule.top_diameter.magnitude == pytest.approx(
        _beam().footprint(q("60 mm")).magnitude
    )
    diverging = _beam(half_angle=q("5 deg")).keepout(anchor="top", clearance_margin=q("0 mm"))
    assert diverging.rule.base_diameter.magnitude == 20
    assert diverging.rule.top_diameter.magnitude > 20


def test_an_optomechanics_refusal_states_what_it_was_waiting_for() -> None:
    """Each screen that stops for a missing value hands the needs report that value by name.

    A detail sentence says "no internal gap is declared" to a reader; `needs` says it to the
    report that ranks what to declare next, with the dimension and units to write it in and
    where a value can come from. Only what is actually missing is named: an adjustment with
    its travel stated does not ask for its travel.
    """
    from anvilate.analysis.optomechanics import (
        AdjustmentMechanism,
        ApertureStation,
        boresight_scorecard,
        dynamic_clearance_scorecard,
        enclosure_rise_scorecard,
        obscuration_scorecard,
        pressure_window_scorecard,
    )
    from anvilate.budget import CombinationRule
    from anvilate.needs import needs_report
    from anvilate.scorecard import Scorecard, ValueSource

    entries = (
        dynamic_clearance_scorecard(
            "lens shock",
            natural_frequency=q("400 Hz"),
            peak_acceleration=40.0,
            pulse_duration=q("11 ms"),
        ),
        enclosure_rise_scorecard(
            "self-heating", dissipations={"detector": q("2 W")}, allowed_rise=q("5 K")
        ),
        obscuration_scorecard(
            "obscuration",
            beam=None,
            stations=(
                ApertureStation(station="baffle", distance=q("40 mm"), clear_aperture=q("16 mm")),
            ),
        ),
        boresight_scorecard(
            "boresight",
            first_path={"mount": q("10 µrad")},
            second_path=None,
            allowance=q("50 µrad"),
            rule=CombinationRule.RSS,
        ),
        pressure_window_scorecard(
            "window",
            diameter=q("30 mm"),
            thickness=q("3 mm"),
            elastic_modulus=q("82 GPa"),
            poisson_ratio=0.2,
            allowable_tensile_stress=q("7 MPa"),
        ),
        _adjust(AdjustmentMechanism(mechanism="shim", travel=q("200 µm"))),
    )
    assert all(entry.status is CheckStatus.NOT_EVALUATED for entry in entries)
    report = needs_report(Scorecard(entries=entries))
    stated = {item.need.declaration: item for item in report.items}
    assert set(stated) == {
        "gap",
        "thermal_resistance",
        "beam",
        "second_path",
        "outward",
        "inward",
        "mechanism.resolution",
        "mechanism.locked",
    }
    assert stated["gap"].need.dimension == "[length]"
    assert stated["thermal_resistance"].need.units == ("K/W",)
    # The pressure differentials are what an environment profile's ambient pressure bounds.
    assert ValueSource.STANDARD in stated["outward"].need.sources
    assert stated["outward"].unblocks == ("window",)
