"""Refusals the library promises and nothing had ever proved.

A line-trace of the whole suite says **57% of the 4,299 `raise` sites in the imported
modules never execute**. Most are dimension and positivity checks whose absence a reader
would notice; the interesting subset is the 38 whose *condition carries a domain constant*
— a Poisson's ratio that cannot reach 0.5, an angle range a formula's geometry requires,
a Magnus-form validity floor, the speed of light. Those are the library's own statements
about where a formula stops applying, and until this file none of them had been executed.

Each case here trips one such guard. That is a lower bar than it sounds: a guard whose
refusal never runs is a guard whose *condition* has never been evaluated against the case
it exists for, and an inverted comparison in one reads exactly like a correct one.

What is being pinned is the boundary, not the message. Where the limit is physical — a
Poisson's ratio at 0.5 makes an incompressible material and divides by zero — the test
also checks the value just inside it is accepted, because a guard that refuses everything
passes a refusal test just as well as a correct one.
"""

from __future__ import annotations

import math

import pytest

from anvilate import analysis
from anvilate.analysis import (
    adiabatic_mixing_temperature,
    agma_contact_stress,
    asme_conical_head_mawp,
    coil_bypass_factor,
    compound_plastic_section_modulus,
    compound_section_properties,
    compton_electron_energy,
    conical_pendulum_speed,
    dew_point_temperature,
    eccentric_shear_group_peak_force,
    eccentric_weld_group_peak_stress,
    evaporative_cooler_effectiveness,
    flat_pattern_length,
    fourbar_time_ratio,
    i_section_plastic_section_modulus,
    involute_angle,
    moist_air_enthalpy,
    net_width_staggered_holes,
    off_axis_modulus,
    open_section_torsion_constant,
    projectile_max_height,
    projectile_range_from_height,
    projectile_time_of_flight,
    relativistic_doppler_frequency,
    righting_moment,
    rotating_annular_disc_bore_stress,
    saturation_vapor_pressure,
    shear_spinning_reduction,
    snap_fit_mating_force,
    thermal_shock_temperature_limit,
    through_wall_gradient_thermal_stress,
    turn_rate,
    universal_joint_speed_fluctuation,
    wire_drawing_stress,
)
from anvilate.units import Quantity

Q = Quantity.parse


# --- Poisson's ratio: 0.5 is incompressible, and every one of these divides by (1 - nu) ---


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(
            lambda nu: rotating_annular_disc_bore_stress(
                density=Q("7850 kg/m**3"),
                outer_radius=Q("200 mm"),
                inner_radius=Q("50 mm"),
                rotational_speed=Q("3000 rpm"),
                poisson=nu,
            ),
            id="rotating_annular_disc_bore_stress",
        ),
        pytest.param(
            lambda nu: thermal_shock_temperature_limit(
                fracture_strength=Q("300 MPa"),
                elastic_modulus=Q("200 GPa"),
                thermal_expansion_coefficient=Q("12e-6 1/K"),
                poisson=nu,
            ),
            id="thermal_shock_temperature_limit",
        ),
        pytest.param(
            lambda nu: through_wall_gradient_thermal_stress(
                elastic_modulus=Q("200 GPa"),
                thermal_expansion_coefficient=Q("12e-6 1/K"),
                temperature_difference=Q("50 K"),
                poisson=nu,
            ),
            id="through_wall_gradient_thermal_stress",
        ),
    ],
)
def test_a_poisson_ratio_of_one_half_is_refused(call):
    """At 0.5 the material is incompressible and the 1/(1 - nu) these carry is a division
    by zero. Just inside it is a real material and must still be screened."""
    with pytest.raises(ValueError, match="poisson must lie in"):
        call(0.5)
    with pytest.raises(ValueError, match="poisson must lie in"):
        call(-0.1)
    assert call(0.49) is not None
    assert call(0.0) is not None


def test_the_agma_contact_stress_refuses_an_incompressible_gear():
    common = {
        "tangential_load": Q("5 kN"),
        "pinion_pitch_diameter": Q("100 mm"),
        "face_width": Q("40 mm"),
        "geometry_factor": 0.11,
        "modulus_pinion": Q("200 GPa"),
        "modulus_gear": Q("200 GPa"),
    }
    with pytest.raises(ValueError, match="poisson_pinion must be in"):
        agma_contact_stress(**common, poisson_pinion=0.5)
    with pytest.raises(ValueError, match="poisson_gear must be in"):
        agma_contact_stress(**common, poisson_gear=0.5)
    assert agma_contact_stress(**common) is not None


def test_an_off_axis_modulus_refuses_a_poisson_ratio_outside_the_lamina_bounds():
    """A major Poisson's ratio of a lamina lies in (-0.5, 1.0) — wider than an isotropic
    material's, because a composite can have a negative one, and narrower than unbounded."""
    common = {
        "angle": 30.0,
        "longitudinal_modulus": Q("140 GPa"),
        "transverse_modulus": Q("10 GPa"),
        "shear_modulus": Q("5 GPa"),
    }
    with pytest.raises(ValueError, match="major_poisson is out of a physical range"):
        off_axis_modulus(**common, major_poisson=1.0)
    with pytest.raises(ValueError, match="major_poisson is out of a physical range"):
        off_axis_modulus(**common, major_poisson=-0.5)
    assert off_axis_modulus(**common, major_poisson=0.3) is not None


# --- Angles: a formula's geometry, not a preference ------------------------------------


@pytest.mark.parametrize(
    "call,bad,good",
    [
        pytest.param(
            lambda a: projectile_max_height(launch_speed=Q("20 m/s"), launch_angle=a),
            0.0,
            45.0,
            id="projectile_max_height at 0",
        ),
        pytest.param(
            lambda a: projectile_time_of_flight(launch_speed=Q("20 m/s"), launch_angle=a),
            91.0,
            45.0,
            id="projectile_time_of_flight past vertical",
        ),
        pytest.param(
            lambda a: projectile_range_from_height(
                launch_speed=Q("20 m/s"), launch_angle=a, launch_height=Q("2 m")
            ),
            90.0,
            45.0,
            id="projectile_range_from_height at vertical",
        ),
        pytest.param(
            lambda a: conical_pendulum_speed(string_length=Q("1 m"), half_angle=a),
            90.0,
            30.0,
            id="conical_pendulum_speed at 90",
        ),
        pytest.param(
            lambda a: righting_moment(
                weight=Q("100 kN"), metacentric_height=Q("1 m"), heel_angle=a
            ),
            90.0,
            10.0,
            id="righting_moment at 90",
        ),
        pytest.param(
            lambda a: turn_rate(speed=Q("100 kt"), bank_angle=a),
            90.0,
            30.0,
            id="turn_rate at 90",
        ),
        pytest.param(
            lambda a: compton_electron_energy(
                incident_wavelength=Q("1 angstrom"), scattering_angle=a
            ),
            181.0,
            90.0,
            id="compton_electron_energy past 180",
        ),
        pytest.param(
            lambda a: universal_joint_speed_fluctuation(shaft_angle=a),
            90.0,
            20.0,
            id="universal_joint_speed_fluctuation at 90",
        ),
        pytest.param(
            lambda a: shear_spinning_reduction(half_cone_angle=a),
            90.0,
            30.0,
            id="shear_spinning_reduction at 90",
        ),
        pytest.param(
            lambda a: snap_fit_mating_force(
                deflection_force=Q("10 N"), insertion_angle=a, friction_coefficient=0.3
            ),
            90.0,
            30.0,
            id="snap_fit_mating_force at 90",
        ),
        pytest.param(
            lambda a: wire_drawing_stress(
                flow_stress=Q("300 MPa"),
                initial_area=Q("100 mm**2"),
                final_area=Q("80 mm**2"),
                die_half_angle=a,
                friction_coefficient=0.05,
            ),
            90.0,
            8.0,
            id="wire_drawing_stress at 90",
        ),
        pytest.param(
            lambda a: asme_conical_head_mawp(
                thickness=Q("10 mm"),
                diameter=Q("1000 mm"),
                allowable_stress=Q("120 MPa"),
                half_apex_angle_deg=a,
            ),
            90.0,
            30.0,
            id="asme_conical_head_mawp at 90",
        ),
    ],
)
def test_an_angle_outside_the_formulas_geometry_is_refused(call, bad, good):
    with pytest.raises(ValueError):
        call(bad)
    assert call(good) is not None


# --- Other physical and structural boundaries ------------------------------------------


def test_a_source_at_the_speed_of_light_is_refused():
    with pytest.raises(ValueError, match="velocity must be below the speed"):
        relativistic_doppler_frequency(source_frequency=Q("1 GHz"), velocity=Q("299792458 m/s"))
    assert (
        relativistic_doppler_frequency(source_frequency=Q("1 GHz"), velocity=Q("1000 km/s"))
        is not None
    )


def test_the_magnus_form_is_refused_outside_the_range_it_was_fitted_over():
    """Both ends of the same correlation: a temperature at its pole, and a vapour pressure
    whose gamma runs past the numerator constant, where the inverse has no solution."""
    # -243.04 degC is the Magnus pole; 30 K is just below it. Written in kelvin because
    # a negative Celsius string does not parse, and a parse error passes a `raises`
    # assertion exactly as well as the guard would — which is how this test nearly went
    # green while measuring nothing.
    with pytest.raises(ValueError, match="below the valid range"):
        saturation_vapor_pressure(temperature=Quantity(magnitude=30.0, unit="K"))
    with pytest.raises(ValueError, match="above the valid range"):
        dew_point_temperature(vapor_pressure=Q("1e11 Pa"))
    assert saturation_vapor_pressure(temperature=Quantity(magnitude=293.15, unit="K")) is not None
    assert dew_point_temperature(vapor_pressure=Q("1.2 kPa")) is not None


def test_a_moist_air_temperature_below_absolute_zero_is_refused():
    """-10 K is what -10 degC becomes when the unit is typed as K. Enthalpy read it as
    -283 degC and returned -265 kJ/kg; the mixing box averaged it into -126 degC. Every
    absolute air temperature in psychrometrics is refused at or below 0 K, as
    saturation_vapor_pressure and moist_air_specific_volume already were."""
    cold = Quantity(magnitude=-10.0, unit="K")
    warm = Quantity(magnitude=300.0, unit="K")
    flow = Q("1 kg/s")
    calls = [
        lambda: moist_air_enthalpy(temperature=cold, humidity_ratio=0.01),
        lambda: adiabatic_mixing_temperature(
            mass_flow_1=flow, temperature_1=cold, mass_flow_2=flow, temperature_2=warm
        ),
        lambda: evaporative_cooler_effectiveness(
            entering_dry_bulb=warm,
            leaving_dry_bulb=Quantity(magnitude=290.0, unit="K"),
            entering_wet_bulb=cold,
        ),
        lambda: coil_bypass_factor(
            entering_temperature=warm,
            leaving_temperature=Quantity(magnitude=290.0, unit="K"),
            apparent_dew_point=cold,
        ),
    ]
    for call in calls:
        with pytest.raises(ValueError, match="above absolute zero"):
            call()
    assert moist_air_enthalpy(temperature=warm, humidity_ratio=0.01).magnitude > 0


def _k(magnitude: float) -> Quantity:
    return Quantity(magnitude=magnitude, unit="K")


# Each call is valid with its absolute temperature at 263.15 K (-10 degC), and was accepted
# with it at -10 K: every one of these formulas only subtracts its temperatures or adds an
# offset to one, so nothing downstream ever noticed the impossible input.
_ABSOLUTE_TEMPERATURE_CALLS = {
    "collector_stagnation_temperature": (
        "ambient_temperature",
        lambda t: analysis.collector_stagnation_temperature(
            optical_efficiency=0.75,
            loss_coefficient=Q("4 W/(m**2*K)"),
            ambient_temperature=t,
            irradiance=Q("800 W/m**2"),
        ),
    ),
    "flat_plate_collector_efficiency": (
        "ambient_temperature",
        lambda t: analysis.flat_plate_collector_efficiency(
            optical_efficiency=0.75,
            loss_coefficient=Q("4 W/(m**2*K)"),
            mean_fluid_temperature=_k(320.0),
            ambient_temperature=t,
            irradiance=Q("800 W/m**2"),
        ),
    ),
    "pv_cell_temperature": (
        "ambient_temperature",
        lambda t: analysis.pv_cell_temperature(
            ambient_temperature=t, irradiance=Q("800 W/m**2"), noct=_k(318.15)
        ),
    ),
    "cooling_tower_approach": (
        "wet_bulb_temperature",
        lambda t: analysis.cooling_tower_approach(
            cold_water_temperature=_k(300.0), wet_bulb_temperature=t
        ),
    ),
    "cooling_tower_range": (
        "cold_water_temperature",
        lambda t: analysis.cooling_tower_range(
            hot_water_temperature=_k(310.0), cold_water_temperature=t
        ),
    ),
    "heat_exchanger_effectiveness_from_temperatures": (
        "minimum_capacity_inlet_temperature",
        lambda t: analysis.heat_exchanger_effectiveness_from_temperatures(
            minimum_capacity_inlet_temperature=t,
            minimum_capacity_outlet_temperature=_k(280.0),
            opposite_inlet_temperature=_k(350.0),
        ),
    ),
    "shell_and_tube_lmtd_correction_factor": (
        "cold_inlet_temperature",
        lambda t: analysis.shell_and_tube_lmtd_correction_factor(
            hot_inlet_temperature=_k(350.0),
            hot_outlet_temperature=_k(320.0),
            cold_inlet_temperature=t,
            cold_outlet_temperature=_k(290.0),
        ),
    ),
    "injection_cooling_time": (
        "ejection_temperature",
        lambda t: analysis.injection_cooling_time(
            wall_thickness=Q("2 mm"),
            thermal_diffusivity=Q("1e-7 m**2/s"),
            melt_temperature=_k(500.0),
            mold_temperature=_k(250.0),
            ejection_temperature=t,
        ),
    ),
    "thermocouple_voltage": (
        "reference_temperature",
        lambda t: analysis.thermocouple_voltage(
            seebeck_coefficient=Q("41 uV/K"),
            measured_temperature=_k(373.15),
            reference_temperature=t,
        ),
    ),
    "thermocouple_temperature_from_voltage": (
        "reference_temperature",
        lambda t: analysis.thermocouple_temperature_from_voltage(
            thermocouple_voltage=Q("4 mV"),
            seebeck_coefficient=Q("41 uV/K"),
            reference_temperature=t,
        ),
    ),
}


@pytest.mark.parametrize("name", sorted(_ABSOLUTE_TEMPERATURE_CALLS))
def test_an_absolute_temperature_below_absolute_zero_is_refused(name):
    argument, call = _ABSOLUTE_TEMPERATURE_CALLS[name]
    assert call(_k(263.15)) is not None
    with pytest.raises(ValueError, match="above absolute zero") as refusal:
        call(_k(-10.0))
    assert argument in str(refusal.value)


def test_a_negative_magnitude_that_has_no_sign_convention_is_refused():
    """Three quantities that are magnitudes by definition, each of which turned a sign
    typo into a plausible negative answer: a von Mises or Tresca stress (never below
    zero) gave a yield safety factor of -1, which still reads as "below 1, fails"; a
    negative interface pressure (a clearance, not a fit) gave a negative slip torque;
    and a negative heating value gave a negative Wobbe index."""
    with pytest.raises(ValueError, match="equivalent_stress"):
        analysis.yield_safety_factor(Q("-100 MPa"), Q("250 MPa"))
    for capacity in (analysis.interference_axial_capacity, analysis.interference_torque_capacity):
        with pytest.raises(ValueError, match="contact_pressure"):
            capacity(
                Q("-20 MPa"),
                interface_diameter=Q("50 mm"),
                engagement_length=Q("40 mm"),
                friction_coefficient=0.15,
            )
    with pytest.raises(ValueError, match="higher_heating_value"):
        analysis.wobbe_index(higher_heating_value=Q("-38 MJ/m**3"), gas_specific_gravity=0.6)
    assert analysis.yield_safety_factor(Q("100 MPa"), Q("250 MPa")) == pytest.approx(2.5)
    assert analysis.wobbe_index(
        higher_heating_value=Q("38 MJ/m**3"), gas_specific_gravity=0.6
    ).magnitude == pytest.approx(38 / 0.6**0.5)


# Each is a magnitude by definition, and each turned a negative typo into an answer. The
# worst is the frequency screen: a required minimum of -10 Hz passed any fundamental at all.
_NEGATIVE_MAGNITUDE_CALLS = {
    "frequency_scorecard(min_frequency)": (
        "min_frequency",
        lambda: analysis.frequency_scorecard("x", frequency=Q("3 Hz"), min_frequency=Q("-10 Hz")),
    ),
    "frequency_scorecard(frequency)": (
        "frequency",
        lambda: analysis.frequency_scorecard("x", frequency=Q("-30 Hz"), min_frequency=Q("10 Hz")),
    ),
    "deflection_scorecard(limit)": (
        "limit",
        lambda: analysis.deflection_scorecard("x", deflection=Q("5 mm"), limit=Q("-10 mm")),
    ),
    "point_source_illuminance": (
        "luminous_intensity",
        lambda: analysis.point_source_illuminance(
            luminous_intensity=Q("-1000 cd"), distance=Q("3 m")
        ),
    ),
    "lighting_power_density": (
        "input_watts_per_luminaire",
        lambda: analysis.lighting_power_density(
            luminaire_count=10, input_watts_per_luminaire=Q("-40 W"), area=Q("100 m**2")
        ),
    ),
    "dilution_airflow": (
        "contaminant_generation_rate",
        lambda: analysis.dilution_airflow(
            contaminant_generation_rate=Q("-1 g/s"), target_concentration=Q("1 g/m**3")
        ),
    ),
    "air_changes_per_hour": (
        "airflow",
        lambda: analysis.air_changes_per_hour(airflow=Q("-1 m**3/s"), room_volume=Q("100 m**3")),
    ),
    "breathing_zone_outdoor_airflow": (
        "area_outdoor_rate",
        lambda: analysis.breathing_zone_outdoor_airflow(
            people_outdoor_rate=Q("2.5 L/s"),
            occupancy=10,
            area_outdoor_rate=Q("-0.3 L/s/m**2"),
            floor_area=Q("100 m**2"),
        ),
    ),
    "helical_spring_buckling": (
        "free_length",
        lambda: analysis.helical_spring_buckling(
            free_length=Q("-100 mm"),
            mean_coil_diameter=Q("20 mm"),
            elastic_modulus=Q("200 GPa"),
            shear_modulus=Q("79 GPa"),
        ),
    ),
}


@pytest.mark.parametrize("case", sorted(_NEGATIVE_MAGNITUDE_CALLS))
def test_a_negative_magnitude_is_refused_by_name(case):
    argument, call = _NEGATIVE_MAGNITUDE_CALLS[case]
    with pytest.raises(ValueError, match=argument):
        call()


def test_a_polytropic_efficiency_above_one_is_refused():
    """The isentropic siblings refuse an efficiency over 1 by name; the polytropic pair
    returned 12 for a compressor whose outlet barely warmed and 3.5 for a turbine whose
    outlet dropped twice as far as the reversible expansion allows."""
    with pytest.raises(ValueError, match="second law|above 1"):
        analysis.compressor_polytropic_efficiency(
            inlet_temperature=Q("300 K"), actual_outlet_temperature=Q("310 K"), pressure_ratio=4.0
        )
    with pytest.raises(ValueError, match="second law|above 1"):
        analysis.turbine_polytropic_efficiency(
            inlet_temperature=Q("1000 K"), actual_outlet_temperature=Q("500 K"), expansion_ratio=2.0
        )
    # No sweep can build a turbine stage inside the reversible limit, so its non-finite
    # inputs are checked here rather than by the guard sweep.
    for bad in (math.nan, math.inf):
        with pytest.raises(ValueError, match="expansion_ratio"):
            analysis.turbine_polytropic_efficiency(
                inlet_temperature=Q("1000 K"),
                actual_outlet_temperature=Q("800 K"),
                expansion_ratio=bad,
            )
        with pytest.raises(ValueError, match="actual_outlet_temperature"):
            analysis.turbine_polytropic_efficiency(
                inlet_temperature=Q("1000 K"),
                actual_outlet_temperature=Quantity(magnitude=bad, unit="K"),
                expansion_ratio=4.0,
            )
    # A real stage still reads back: 300 K to 480 K at r = 4 is about 0.87.
    assert analysis.compressor_polytropic_efficiency(
        inlet_temperature=Q("300 K"), actual_outlet_temperature=Q("480 K"), pressure_ratio=4.0
    ) == pytest.approx(0.2857142857 * math.log(4) / math.log(1.6), rel=1e-9)


@pytest.mark.parametrize(
    ("flue", "air", "named"),
    [
        (math.nan, 293.15, "flue_temperature"),
        (450.0, math.nan, "combustion_air_temperature"),
        (math.inf, 293.15, "flue_temperature"),
        (450.0, -math.inf, "combustion_air_temperature"),
        (450.0, -10.0, "combustion_air_temperature"),
    ],
)
def test_the_siegert_flue_loss_refuses_a_temperature_it_cannot_use(flue, air, named):
    """No sweep reaches this function (an all-ones call has the flue no hotter than the air),
    and nothing else checked its two temperatures: a NaN came back as a NaN loss, an
    infinity as an infinite one, and -10 K as an ordinary 15% loss."""
    with pytest.raises(ValueError, match=named):
        analysis.siegert_dry_flue_gas_loss(
            flue_temperature=Quantity(magnitude=flue, unit="K"),
            combustion_air_temperature=Quantity(magnitude=air, unit="K"),
            flue_oxygen_percent=3.0,
            siegert_factor=0.6,
        )


_NDS_COMBINED = {
    "compression_stress": "5 MPa",
    "adjusted_compression": "10 MPa",
    "bending_stress": "6 MPa",
    "adjusted_bending": "12 MPa",
    "euler_buckling_stress": "20 MPa",
}


@pytest.mark.parametrize("argument", sorted(_NDS_COMBINED))
@pytest.mark.parametrize("bad", [math.nan, math.inf])
def test_the_nds_combined_check_refuses_a_non_finite_stress(argument, bad):
    """The five stresses were checked for dimension and sign only. A NaN passes every
    `<= 0` test, so a NaN compression stress came back as a NaN interaction ratio, and an
    infinite Euler stress as a finite one with the P-delta amplification silently gone."""
    kwargs = {name: Q(value) for name, value in _NDS_COMBINED.items()}
    kwargs[argument] = Quantity(magnitude=bad, unit="MPa")
    with pytest.raises(ValueError, match=argument):
        analysis.nds_combined_bending_compression(**kwargs)


# These take a plain-float angle in radians, beside 91 siblings that take degrees, and
# each accepted a degree figure. A belt or a single band wraps less than one full turn;
# a polarizer angle past a full turn and a divergence half-angle past a right angle are
# not settings anyone makes. A wrap of 180 read as 180 radians, about 29 turns.
_DEGREES_IN_A_RADIAN_SLOT = {
    "belt_max_transmissible_force": lambda: analysis.belt_max_transmissible_force(
        tight_tension=Q("1 kN"), friction_coefficient=0.3, wrap_angle=180.0
    ),
    "belt_slack_tension": lambda: analysis.belt_slack_tension(
        tight_tension=Q("1 kN"), friction_coefficient=0.3, wrap_angle=180.0
    ),
    "belt_tight_tension_for_power": lambda: analysis.belt_tight_tension_for_power(
        power=Q("5 kW"), belt_speed=Q("10 m/s"), friction_coefficient=0.3, wrap_angle=180.0
    ),
    "belt_max_transmissible_force_at_speed": (
        lambda: analysis.belt_max_transmissible_force_at_speed(
            tight_tension=Q("1 kN"),
            linear_density=Q("0.2 kg/m"),
            belt_speed=Q("10 m/s"),
            friction_coefficient=0.3,
            wrap_angle=180.0,
        )
    ),
    "band_brake_torque": lambda: analysis.band_brake_torque(
        tight_tension=Q("1 kN"),
        drum_diameter=Q("300 mm"),
        friction_coefficient=0.3,
        wrap_angle=270.0,
    ),
    "band_brake_tight_tension_for_torque": lambda: analysis.band_brake_tight_tension_for_torque(
        torque=Q("100 N*m"), drum_diameter=Q("300 mm"), friction_coefficient=0.3, wrap_angle=270.0
    ),
    "differential_band_brake_is_self_locking": (
        lambda: analysis.differential_band_brake_is_self_locking(
            slack_arm=Q("100 mm"), tight_arm=Q("20 mm"), friction_coefficient=0.3, wrap_angle=270.0
        )
    ),
    "malus_transmitted_intensity": lambda: analysis.malus_transmitted_intensity(
        incident_intensity=Q("100 W/m**2"), angle=45.0
    ),
    "beam_waist_for_divergence": lambda: analysis.beam_waist_for_divergence(
        divergence_half_angle=30.0, wavelength=Q("633 nm")
    ),
}


@pytest.mark.parametrize("name", sorted(_DEGREES_IN_A_RADIAN_SLOT))
def test_a_degree_figure_in_a_radian_slot_is_refused(name):
    with pytest.raises(ValueError, match="radian"):
        _DEGREES_IN_A_RADIAN_SLOT[name]()


def test_the_radian_slots_still_take_their_own_values():
    """The bound is one full turn or a right angle, not a guess about what was meant: a
    rope's several turns on a capstan stay legal, and the in-range values still answer."""
    assert analysis.capstan_tension_ratio(
        friction_coefficient=0.3, wrap_angle=3 * 2 * math.pi
    ) == pytest.approx(math.exp(0.3 * 6 * math.pi))
    assert analysis.belt_slack_tension(
        tight_tension=Q("1 kN"), friction_coefficient=0.3, wrap_angle=math.pi
    ).to("N").magnitude == pytest.approx(1000 * math.exp(-0.3 * math.pi))
    assert analysis.malus_transmitted_intensity(
        incident_intensity=Q("100 W/m**2"), angle=math.pi / 4
    ).magnitude == pytest.approx(50.0)
    assert analysis.beam_waist_for_divergence(
        divergence_half_angle=1e-3, wavelength=Q("633 nm")
    ).to("m").magnitude == pytest.approx(633e-9 / (math.pi * 1e-3))


def test_every_plain_float_angle_says_whether_it_is_degrees_or_radians():
    """A plain-float angle carries no unit, and this library takes both: ninety-odd
    functions read degrees and ten read radians. A docstring that names neither leaves a
    caller to guess, and a wrong guess is a cosine of 30 radians, not a refusal. So each
    function taking one names the unit, in its docstring or its parameter's name."""
    import inspect
    import re

    unnamed, seen = [], 0
    for name in sorted(analysis.__all__):
        function = getattr(analysis, name)
        if not inspect.isfunction(function):
            continue
        angles = [
            p.name
            for p in inspect.signature(function).parameters.values()
            if "angle" in p.name and p.annotation in ("float", "float | None")
        ]
        if not angles:
            continue
        seen += 1
        text = (inspect.getdoc(function) or "") + " " + " ".join(angles)
        if not re.search(r"degree|°|_deg\b|radian", text, re.IGNORECASE):
            unnamed.append(f"{name}{angles}")
    assert seen >= 100, f"only {seen} functions take a plain-float angle; the scan broke"
    assert unnamed == [], f"these take an angle without saying in what unit: {unnamed}"


@pytest.mark.parametrize(
    ("chromium", "molybdenum", "nitrogen"),
    [(150.0, 0.0, 0.0), (25.0, 3.0, 80.0), (90.0, 12.0, 0.0)],
)
def test_a_composition_past_one_hundred_percent_is_refused(chromium, molybdenum, nitrogen):
    """Mass percentages of one alloy cannot sum past 100. A chromium content of 150% came
    back as a PREN of 150, a super-duplex rating for a composition that cannot exist."""
    with pytest.raises(ValueError, match="100"):
        analysis.pitting_resistance_equivalent(
            chromium_percent=chromium, molybdenum_percent=molybdenum, nitrogen_percent=nitrogen
        )
    # A real 316 still reads back: 17% Cr, 2.5% Mo, 0.05% N.
    assert analysis.pitting_resistance_equivalent(
        chromium_percent=17.0, molybdenum_percent=2.5, nitrogen_percent=0.05
    ) == pytest.approx(17.0 + 3.3 * 2.5 + 16.0 * 0.05)


# A count of bolts, leaves, luminaires, piles or electrons is a whole number, and each
# of these took 2.5 and answered as if half a bolt carried load. The answer is a smooth
# interpolation between two real designs, so nothing downstream looks wrong.
_WHOLE_COUNT_CALLS = {
    ("binding_energy_per_nucleon", "nucleon_count"): {"binding_energy": "1 J"},
    ("bohr_energy_level", "principal_quantum_number"): {},
    ("bohr_orbit_radius", "principal_quantum_number"): {},
    ("particle_in_box_energy", "quantum_number"): {
        "particle_mass": "1 kg",
        "box_length": "1 m",
    },
    ("drum_rope_capacity", "layers"): {
        "core_diameter": "300 mm",
        "rope_diameter": "10 mm",
        "wraps_per_layer": 20,
    },
    ("drum_working_radius", "layer"): {"core_diameter": "300 mm", "rope_diameter": "10 mm"},
    ("declining_balance_depreciation", "period"): {
        "initial_cost": 10000.0,
        "salvage_value": 1000.0,
        "useful_life": 10.0,
    },
    ("flange_coupling_bolt_force", "num_bolts"): {
        "torque": "1 kN*m",
        "bolt_circle_radius": "100 mm",
    },
    ("flange_coupling_torque", "num_bolts"): {
        "bolt_shear_force": "10 kN",
        "bolt_circle_radius": "100 mm",
    },
    ("grating_resolved_wavelength_separation", "illuminated_lines"): {"wavelength": "500 nm"},
    ("grating_resolving_power", "illuminated_lines"): {},
    ("leaf_spring_rate", "num_leaves"): {
        "length": "1 m",
        "leaf_width": "50 mm",
        "leaf_thickness": "8 mm",
        "elastic_modulus": "200 GPa",
    },
    ("leaf_spring_stress", "num_leaves"): {
        "load": "5 kN",
        "length": "1 m",
        "leaf_width": "50 mm",
        "leaf_thickness": "8 mm",
    },
    ("lighting_power_density", "luminaire_count"): {
        "input_watts_per_luminaire": "40 W",
        "area": "100 m**2",
    },
    ("lumen_method_illuminance", "luminaire_count"): {
        "lumens_per_luminaire": "4000 lm",
        "coefficient_of_utilization": 0.6,
        "light_loss_factor": 0.8,
        "area": "100 m**2",
    },
    ("moseley_k_alpha_wavelength", "atomic_number"): {},
    ("nernst_potential", "electrons_transferred"): {
        "standard_potential": "1 V",
        "temperature": "298 K",
        "reaction_quotient": 0.5,
    },
    ("nernst_reaction_quotient", "electrons_transferred"): {
        "standard_potential": "1 V",
        "potential": "0.9 V",
        "temperature": "298 K",
    },
    ("nernst_slope", "electrons_transferred"): {"temperature": "298 K"},
    ("net_width_staggered_holes", "hole_count"): {
        "gross_width": "200 mm",
        "hole_diameter": "20 mm",
    },
    ("nyquist_channel_capacity", "signal_levels"): {"bandwidth": "3 kHz"},
    ("parallel_ground_electrodes_resistance", "rod_count"): {
        "single_rod_resistance": "25 ohm",
        "arrangement_efficiency": 0.8,
    },
    ("pile_group_efficiency", "rows"): {"pile_diameter": "0.5 m", "spacing": "1.5 m", "columns": 3},
    ("pile_group_efficiency", "columns"): {"pile_diameter": "0.5 m", "spacing": "1.5 m", "rows": 3},
    ("tackle_mechanical_advantage", "supporting_parts"): {"sheave_efficiency": 0.96},
    ("tackle_lead_line_tension", "lead_sheaves"): {
        "load": "10 kN",
        "supporting_parts": 4,
        "sheave_efficiency": 0.96,
    },
    **{
        (function, "number_of_rolling_elements"): {
            "rotational_frequency": "1800 rpm",
            "rolling_element_diameter": "10 mm",
            "pitch_diameter": "50 mm",
        }
        for function in (
            "bearing_ball_pass_frequency_inner",
            "bearing_ball_pass_frequency_outer",
            "bearing_ball_spin_frequency",
            "bearing_fundamental_train_frequency",
        )
    },
    ("centrifugal_clutch_torque", "shoe_count"): {
        "shoe_mass": "0.5 kg",
        "center_of_gravity_radius": "80 mm",
        "angular_speed": "300 rad/s",
        "drum_radius": "100 mm",
        "friction_coefficient": 0.3,
        "spring_force": "100 N",
    },
    ("disc_clutch_torque", "surfaces"): {
        "actuating_force": "1 kN",
        "outer_radius": "100 mm",
        "inner_radius": "60 mm",
        "friction_coefficient": 0.3,
    },
    ("disc_clutch_force_for_torque", "surfaces"): {
        "torque": "100 N*m",
        "outer_radius": "100 mm",
        "inner_radius": "60 mm",
        "friction_coefficient": 0.3,
    },
    ("particle_in_box_transition_wavelength", "lower_level"): {
        "upper_level": 5,
        "particle_mass": "9.1e-31 kg",
        "box_length": "1 nm",
    },
    ("particle_in_box_transition_wavelength", "upper_level"): {
        "lower_level": 1,
        "particle_mass": "9.1e-31 kg",
        "box_length": "1 nm",
    },
    ("rydberg_transition_wavelength", "lower_level"): {"upper_level": 5},
    ("rydberg_transition_wavelength", "upper_level"): {"lower_level": 1},
    ("rydberg_transition_wavelength", "atomic_number"): {"lower_level": 1, "upper_level": 3},
}


def test_half_an_internal_mesh_is_refused():
    """The train's sign is (-1) to the external-mesh count, read from a parity: half an
    internal mesh made it odd and returned a train value of -0.5 for a one-mesh train."""
    with pytest.raises(ValueError, match="whole number"):
        analysis.gear_train_value(driver_teeth=[20], driven_teeth=[40], internal_meshes=0.5)
    assert analysis.gear_train_value(
        driver_teeth=[20], driven_teeth=[40], internal_meshes=1
    ) == pytest.approx(0.5)


def _whole_count_call(function, count, others, value):
    kwargs = {k: (Q(v) if isinstance(v, str) else v) for k, v in others.items()}
    return getattr(analysis, function)(**kwargs, **{count: value})


@pytest.mark.parametrize(("function", "count"), sorted(_WHOLE_COUNT_CALLS))
def test_a_fractional_count_is_refused(function, count):
    others = _WHOLE_COUNT_CALLS[(function, count)]
    with pytest.raises(ValueError, match="whole number"):
        _whole_count_call(function, count, others, 2.5)
    # A whole number written as a float is the same count, and still answers.
    assert _whole_count_call(function, count, others, 3.0) == _whole_count_call(
        function, count, others, 3
    )


@pytest.mark.parametrize("teeth", [1, 2])
def test_a_gear_too_few_teeth_to_have_a_root_circle_is_refused(teeth):
    """Two dedenda of 1.25 modules each take 2.5 modules off the pitch diameter, so a gear
    of two teeth or fewer has no root circle: one tooth came back with a root diameter of
    minus 1.5 modules."""
    with pytest.raises(ValueError, match="at least 3 .*no root circle"):
        analysis.gear_root_diameter(module=Q("2 mm"), teeth=teeth)
    # Three teeth have a root circle, however impractical: 6 - 5 = 1 mm.
    assert analysis.gear_root_diameter(module=Q("2 mm"), teeth=3).to(
        "mm"
    ).magnitude == pytest.approx(1.0)


@pytest.mark.parametrize("teeth", [1, 2])
def test_a_sprocket_of_fewer_than_three_teeth_is_refused(teeth):
    """A sprocket's pitch circle passes through the corners of a polygon of chain links, and
    a polygon has at least three sides. One tooth divided by sin(180 degrees) gave a pitch
    diameter of 8e18 mm, and two a chordal speed swing of 100%."""
    with pytest.raises(ValueError, match="at least 3"):
        analysis.sprocket_pitch_diameter(chain_pitch=Q("12.7 mm"), sprocket_teeth=teeth)
    with pytest.raises(ValueError, match="at least 3"):
        analysis.chordal_speed_variation(sprocket_teeth=teeth)
    with pytest.raises(ValueError, match="at least 3"):
        analysis.chain_length_in_pitches(
            small_sprocket_teeth=teeth,
            large_sprocket_teeth=40,
            center_distance=Q("500 mm"),
            chain_pitch=Q("12.7 mm"),
        )


@pytest.mark.parametrize("depth", ["1 m", "1000 mm", "39.37 inch"])
def test_the_shear_buckling_trigger_reads_the_web_in_any_length_unit(depth):
    """h_w/t_w was taken as the raw magnitudes' ratio, so a 1 m web over a 10 mm plate read
    as 1/10 and skipped a buckling check that 1000 mm over 10 mm (100 > 72) required. The
    helper's docstring said SI; it returned whatever unit the caller used."""
    assert analysis.shear_buckling_check_needed(
        web_depth=Q(depth), web_thickness=Q("10 mm"), epsilon=1.0
    )
    assert not analysis.shear_buckling_check_needed(
        web_depth=Q(depth), web_thickness=Q("0.02 m"), epsilon=1.0
    )


def test_a_doubly_reinforced_moment_is_the_same_in_either_strength_unit():
    """With far more compression steel than tension steel the quadratic for c cancelled,
    and the last digit a unit conversion moved decided its sign: the same section came back
    as -0.000216 kN*m in Pa and +0.000180 kN*m in psi."""
    section = {
        "tension_steel_area": Q("0.1 m**2"),
        "compression_steel_area": Q("10 m**2"),
        "steel_yield": Q("1 Pa"),
        "beam_width": Q("1000 m"),
        "effective_depth": Q("0.1 m"),
        "compression_steel_depth": Q("1e-6 m"),
    }
    in_pa = analysis.rc_doubly_reinforced_moment(**section, concrete_strength=Q("1e6 Pa"))
    in_psi = analysis.rc_doubly_reinforced_moment(
        **section, concrete_strength=Q("1e6 Pa").to("psi")
    )
    # A section this ill-conditioned still moves in the fifth digit; it no longer moves sign.
    assert in_pa.to("N*m").magnitude > 0 and in_psi.to("N*m").magnitude > 0
    assert in_pa.to("N*m").magnitude == pytest.approx(in_psi.to("N*m").magnitude, rel=1e-3)


@pytest.mark.parametrize(
    ("yield_strength", "curve"),
    [("355 MPa", "c"), ("355e6 Pa", "c"), ("51.5 ksi", "c"), ("460 MPa", "a"), ("460e6 Pa", "a")],
)
def test_the_s460_row_of_table_6_2_reads_the_yield_in_any_unit(yield_strength, curve):
    """The S460 test compared the yield's raw magnitude with 460, so S355 written in Pa
    (355e6) took the S460 row and buckling curve a about z-z where Table 6.2 gives c: an
    imperfection factor of 0.21 for 0.49, and a column stronger than it is."""
    assert (
        analysis.rolled_i_flexural_buckling_curve(
            height=Q("340 mm"),
            width=Q("300 mm"),
            flange_thickness=Q("21.5 mm"),
            yield_strength=Q(yield_strength),
            minor_axis=True,
        ).value
        == curve
    )


def test_an_i_section_whose_flanges_meet_is_refused():
    """Two flanges thicker than half the section leave no web, and the plastic modulus of
    the remainder is a negative area the formula reports as a positive number."""
    with pytest.raises(ValueError, match="must be below total_height"):
        i_section_plastic_section_modulus(
            flange_width=Q("100 mm"),
            total_height=Q("100 mm"),
            flange_thickness=Q("50 mm"),
            web_thickness=Q("8 mm"),
        )
    assert (
        i_section_plastic_section_modulus(
            flange_width=Q("100 mm"),
            total_height=Q("200 mm"),
            flange_thickness=Q("12 mm"),
            web_thickness=Q("8 mm"),
        )
        is not None
    )


def test_an_involute_value_no_angle_produces_is_refused():
    """inv(phi) = tan(phi) - phi is solved by Newton iteration, and a value it cannot reach
    is refused rather than returned as the last iterate."""
    with pytest.raises(ValueError, match="involute_value must be non-negative"):
        involute_angle(involute_value=-1.0)
    # inv(20 deg) = tan 20 - 20 rad = 0.014904, and the function answers in degrees.
    assert involute_angle(involute_value=0.014904) == pytest.approx(20.0, abs=1e-3)


def test_involute_angle_refuses_a_root_it_cannot_certify_rather_than_returning_ninety():
    """The residual check is reachable, and was recorded below as unreachable for a year.

    The excuse was that it "fires only if Newton fails to converge". The solver is a
    *bracketed* Newton on (0, pi/2 - 1e-12), so it cannot fail to converge — it converges
    onto whatever the bracket allows, and past a certain argument that is the bracket's own
    top end, 89.9999999999427 degrees: the same answer for every such argument, which is a
    property of the bracket rather than of the input. The residual check is what turns that
    into a refusal, and its tolerance was unpinned because nothing reached the branch.

    Where it stops is fixed by the arithmetic, not chosen. Near the pole one ulp of phi
    (2.2e-16) moves tan(phi) by sec^2(phi) times that, so the finest residual a double can
    express grows with the argument and crosses the 1e-9 relative tolerance around
    inv ~ 5e6. That makes a *band*, not an edge — measured on 2026-08-29, everything below
    4.7e6 inverts, everything above 1e9 refuses, and in between it depends on where the
    iterates happen to land. The anchors below sit outside the band on purpose; do not
    tighten them into it.

    The pair is the test. A refusal alone would also pass if the function simply declined
    large arguments — a different and wrong gate — so a value below the band is asserted to
    still invert and round-trip.
    """
    from anvilate.analysis import involute_function

    inverted = involute_angle(involute_value=1.0e6)
    assert 0.0 < inverted < 90.0
    assert involute_function(pressure_angle=inverted) == pytest.approx(1.0e6, rel=1e-9)

    for beyond in (1.0e10, 1.0e12, 1.0e20):
        with pytest.raises(ValueError, match="does not lie in"):
            involute_angle(involute_value=beyond)


def test_a_fourbar_whose_advance_stroke_is_the_whole_revolution_is_refused():
    """A time ratio needs an advance stroke under 180 deg; at or past it the mechanism is
    not a crank-rocker and the ratio is not defined."""
    with pytest.raises(ValueError, match="the coupler must be longer than"):
        fourbar_time_ratio(
            ground=Q("100 mm"), input_link=Q("100 mm"), coupler=Q("100 mm"), output_link=Q("100 mm")
        )


@pytest.mark.parametrize(
    "call",
    [
        pytest.param(
            lambda seq: compound_section_properties(rectangles=seq),
            id="compound_section_properties",
        ),
        pytest.param(
            lambda seq: compound_plastic_section_modulus(rectangles=seq),
            id="compound_plastic_section_modulus",
        ),
    ],
)
def test_a_compound_rectangle_that_is_not_three_values_is_refused(call):
    """Width, height, centroid offset — a two-tuple silently loses the offset and every
    rectangle then stacks on the same axis."""
    with pytest.raises(ValueError):
        call([(Q("100 mm"), Q("10 mm"))])
    assert call([(Q("100 mm"), Q("10 mm"), Q("0 mm"))]) is not None


def test_a_torsion_rectangle_that_is_not_two_values_is_refused():
    with pytest.raises(ValueError):
        open_section_torsion_constant(rectangles=[(Q("100 mm"), Q("10 mm"), Q("0 mm"))])
    assert open_section_torsion_constant(rectangles=[(Q("100 mm"), Q("10 mm"))]) is not None


def test_a_fastener_or_weld_coordinate_that_is_not_a_pair_is_refused():
    with pytest.raises(ValueError, match="positions must list at least two"):
        eccentric_shear_group_peak_force(
            positions=[(Q("0 mm"),)], load=Q("10 kN"), eccentricity=Q("100 mm")
        )
    with pytest.raises(ValueError):
        net_width_staggered_holes(
            gross_width=Q("200 mm"),
            hole_diameter=Q("22 mm"),
            hole_count=2,
            stagger_pitch_gauge=[(Q("50 mm"),)],
        )
    with pytest.raises(ValueError, match="endpoints must each be an"):
        eccentric_weld_group_peak_stress(
            segments=[((Q("0 mm"), Q("0 mm")), (Q("100 mm"),))],
            load=Q("10 kN"),
            eccentricity=Q("100 mm"),
            leg_size=Q("6 mm"),
        )


def test_a_flat_pattern_of_one_flange_has_no_bend_to_develop():
    with pytest.raises(ValueError, match="flat_pattern_length needs at least two flanges"):
        flat_pattern_length(
            flange_lengths=[Q("50 mm")],
            bend_angle=90.0,
            inner_radius=Q("3 mm"),
            thickness=Q("2 mm"),
            k_factor=0.44,
        )
    assert (
        flat_pattern_length(
            flange_lengths=[Q("50 mm"), Q("40 mm")],
            bend_angle=90.0,
            inner_radius=Q("3 mm"),
            thickness=Q("2 mm"),
            k_factor=0.44,
        )
        is not None
    )


# --- The same lens, second pass ---------------------------------------------------------
#
# Re-tracing after the cases above took the never-executed domain guards from 38 to 12,
# and six of those twelve turned out to be reached by a *different* guard than intended —
# a bearing whose contact angle never got as far as its own check because the rotational
# speed was refused first, a single malformed fastener position caught by the "at least
# two" rule instead. A guard reached through another guard is still unpinned, and the
# trace is what said so.


def test_the_remaining_poisson_and_angle_guards_fire_on_their_own_functions():
    from anvilate.analysis import (
        belleville_washer_force,
        rotating_annular_disc_radial_stress,
        simply_supported_circular_plate_center_load_deflection,
        worm_tangential_force,
    )

    disc = {
        "density": Q("7850 kg/m**3"),
        "outer_radius": Q("200 mm"),
        "inner_radius": Q("50 mm"),
        "radius": Q("100 mm"),
        "rotational_speed": Q("3000 rpm"),
    }
    with pytest.raises(ValueError, match="poisson must lie in"):
        rotating_annular_disc_radial_stress(**disc, poisson=0.5)
    assert rotating_annular_disc_radial_stress(**disc, poisson=0.3) is not None

    plate = {
        "force": Q("1 kN"),
        "diameter": Q("500 mm"),
        "thickness": Q("10 mm"),
        "elastic_modulus": Q("200 GPa"),
    }
    with pytest.raises(ValueError, match="poisson_ratio must lie in"):
        simply_supported_circular_plate_center_load_deflection(**plate, poisson_ratio=0.5)
    assert simply_supported_circular_plate_center_load_deflection(**plate, poisson_ratio=0.3)

    washer = {
        "deflection": Q("0.5 mm"),
        "thickness": Q("1 mm"),
        "cone_height": Q("1 mm"),
        "outer_diameter": Q("40 mm"),
        "inner_diameter": Q("20 mm"),
        "elastic_modulus": Q("200 GPa"),
    }
    with pytest.raises(ValueError, match="poisson_ratio must lie in"):
        belleville_washer_force(**washer, poisson_ratio=0.5)
    assert belleville_washer_force(**washer, poisson_ratio=0.3) is not None

    worm = {
        "gear_tangential_load": Q("1 kN"),
        "lead_angle": 10.0,
        "friction_coefficient": 0.05,
    }
    with pytest.raises(ValueError):
        worm_tangential_force(**worm, normal_pressure_angle=90.0)
    assert worm_tangential_force(**worm, normal_pressure_angle=14.5) is not None


def test_a_bearing_contact_angle_at_ninety_degrees_is_refused():
    """Reached only with a rotational speed the units layer accepts — at 90 degrees the
    rolling element runs purely axially and every defect frequency divides by zero."""
    from anvilate.analysis import bearing_ball_pass_frequency_outer

    geometry = {
        "rotational_frequency": Q("1800 rpm"),
        "number_of_rolling_elements": 8,
        "rolling_element_diameter": Q("8 mm"),
        "pitch_diameter": Q("40 mm"),
    }
    with pytest.raises(ValueError, match=r"\(-90, 90\)"):
        bearing_ball_pass_frequency_outer(**geometry, contact_angle=90.0)
    with pytest.raises(ValueError, match=r"\(-90, 90\)"):
        bearing_ball_pass_frequency_outer(**geometry, contact_angle=-90.0)
    assert bearing_ball_pass_frequency_outer(**geometry, contact_angle=15.0) is not None


def test_a_sprinkler_k_factor_of_the_wrong_dimension_is_refused():
    """The K-factor of a sprinkler is flow per square root of pressure, which is not a
    length however familiar the number looks."""
    from anvilate.analysis import sprinkler_pressure_for_flow

    with pytest.raises(ValueError, match="k_factor must be a"):
        sprinkler_pressure_for_flow(k_factor=Q("80 mm"), flow_rate=Q("100 L/min"))


def test_a_weld_segment_that_is_not_two_points_is_refused():
    """The outer check, distinct from the endpoint check above: three points is not a
    segment, and the extra one would be silently ignored."""
    with pytest.raises(ValueError, match="must be an"):
        eccentric_weld_group_peak_stress(
            segments=[((Q("0 mm"), Q("0 mm")), (Q("100 mm"), Q("0 mm")), (Q("1 mm"), Q("1 mm")))],
            load=Q("10 kN"),
            eccentricity=Q("100 mm"),
            leg_size=Q("6 mm"),
        )


def test_one_malformed_fastener_position_among_several_is_refused():
    """A single bad position used to be caught by the "at least two fasteners" rule, which
    is a different check with a different message. Two positions, one malformed, reaches
    the per-position one."""
    with pytest.raises(ValueError, match=r"positions\[1\]"):
        eccentric_shear_group_peak_force(
            positions=[(Q("0 mm"), Q("0 mm")), (Q("50 mm"),)],
            load=Q("10 kN"),
            eccentricity=Q("100 mm"),
        )
    assert (
        eccentric_shear_group_peak_force(
            positions=[(Q("0 mm"), Q("0 mm")), (Q("50 mm"), Q("0 mm"))],
            load=Q("10 kN"),
            eccentricity=Q("100 mm"),
        )
        is not None
    )


def test_a_conflict_of_one_value_is_not_a_conflict():
    """`FieldConflict` exists to stop a silent decision between two disagreeing extracted
    values. Built from one, it would report a conflict a reader has to resolve against
    nothing — and the draft would refuse to release over it."""
    from pydantic import ValidationError

    from anvilate.ingest import ExtractedValue, FieldConflict, SourceLocation

    where = SourceLocation(document="rfq.pdf", line_number=12, excerpt="design load 50 kN")
    value = ExtractedValue(field="load", quantity=Q("50 kN"), source=where)
    with pytest.raises(ValidationError, match="at least two values"):
        FieldConflict(field="load", values=(value,))
    other = ExtractedValue(
        field="load",
        quantity=Q("45 kN"),
        source=SourceLocation(document="rfq.pdf", line_number=40, excerpt="45 kN in the notes"),
    )
    assert len(FieldConflict(field="load", values=(value, other)).values) == 2


def test_an_incompressible_material_has_no_bulk_modulus():
    """K = E/(3(1 - 2nu)) has a pole at nu = 0.5, and the record refuses rather than
    returning the very large number just short of it as though it were a property."""
    from anvilate.standards import default_materials_db

    steel = default_materials_db().get("ASTM-A36")
    assert steel.bulk_modulus() is not None
    incompressible = steel.model_copy(
        update={"poisson_ratio": steel.poisson_ratio.model_copy(update={"value": 0.5})}
    )
    with pytest.raises(ValueError, match="incompressible"):
        incompressible.bulk_modulus()


def test_the_one_guard_left_unpinned_is_unreachable_by_construction():
    """Recorded rather than left as an unexplained gap in the trace.

    ``fourbar_time_ratio``'s ``advance >= 180`` cannot be reached from any input, and is a
    deliberate safety net rather than a domain limit: ``advance`` is the absolute
    difference of two toggle angles, each returned by ``acos`` and therefore in [0, 180],
    so it reaches 180 only when one is exactly 0 and the other exactly 180 — a degenerate
    linkage the Grashof check refuses first.

    **This said "the two guards" and named ``involute_angle``'s residual check as the
    second, on the grounds that it fires only when Newton fails and the one input that
    made it fail (a NaN) is refused ahead of it. That was wrong, and the reasoning stopped
    one step early.** The solver is a *bracketed* Newton, so it cannot fail to converge —
    it converges onto the bracket's own top end, 89.99999999999999 degrees, for any
    argument whose root lies above it. ``involute_value = 1e12`` is finite, non-negative,
    and reaches the check;
    ``test_involute_angle_refuses_a_root_outside_its_bracket_rather_than_returning_ninety``
    pins it. An "unreachable by construction" claim is a claim, and it is worth the same
    scrutiny as the code it excuses.
    """
    from anvilate.analysis import fourbar_time_ratio, is_grashof

    ratios = []
    for lengths in (
        (100, 40, 120, 80),
        (200, 50, 180, 150),
        (100, 30, 90, 70),
        (120, 40, 100, 110),
    ):
        links = {
            k: Quantity(magnitude=float(v), unit="mm")
            for k, v in zip(
                ("ground", "input_link", "coupler", "output_link"), lengths, strict=True
            )
        }
        assert is_grashof(**links)
        ratios.append(fourbar_time_ratio(**links))
    assert all(r >= 1.0 for r in ratios), "a time ratio is >= 1 by construction"
    assert max(ratios) < 10.0, (
        "an advance approaching 180 degrees would send the ratio to infinity; none of "
        "these is near it, which is what makes the guard a net rather than a limit"
    )


# --- the eleven that were still cold ------------------------------------------------------
#
# Re-run at HEAD, the raise-site trace says 2,400 of 4,794 sites never execute — but only
# **eleven** of those cold refusals state a number, which is the subset whose constant can be
# wrong without anything noticing. This section is those eleven. Ten are tripped; the
# eleventh is genuinely unreachable and what is pinned instead is the fact that makes it so.


def test_a_polytropic_exponent_below_one_is_refused():
    """n = 1 is isothermal and n ≈ 1.4 adiabatic; below 1 is neither, and the gas-law
    expansion the usable volume rests on has no meaning there."""
    from anvilate.analysis import accumulator_usable_volume

    sizes = {
        "total_volume": Quantity.parse("10 L"),
        "precharge_pressure": Quantity.parse("100 bar"),
        "minimum_pressure": Quantity.parse("150 bar"),
        "maximum_pressure": Quantity.parse("250 bar"),
    }
    with pytest.raises(ValueError, match="polytropic_exponent must be at least 1"):
        accumulator_usable_volume(**sizes, polytropic_exponent=0.999)
    # And the boundary itself is accepted: isothermal is a real process, not an error.
    assert accumulator_usable_volume(**sizes, polytropic_exponent=1.0).to("L").magnitude > 0


def test_a_torsional_amplification_below_one_is_refused():
    """Ax scales the accidental eccentricity *up* for a torsionally irregular building.
    Below 1 it would scale it down, which is a discount ASCE 7 does not offer."""
    from anvilate.analysis import seismic_accidental_torsional_moment

    inputs = {
        "story_shear": Quantity.parse("100 kN"),
        "building_dimension": Quantity.parse("30 m"),
    }
    with pytest.raises(ValueError, match="amplification_factor must be at least 1.0"):
        seismic_accidental_torsional_moment(**inputs, amplification_factor=0.999)
    at_one = seismic_accidental_torsional_moment(**inputs, amplification_factor=1.0)
    assert at_one.to("kN*m").magnitude == pytest.approx(100.0 * 0.05 * 30.0)


def test_a_non_wetting_contact_angle_is_refused_rather_than_returning_a_negative_time():
    """cos θ ≤ 0 is a liquid that does not wick. Washburn would return a *negative*
    penetration time for it — a number with the right units and the wrong sign."""
    from anvilate.analysis import washburn_penetration_time

    inputs = {
        "surface_tension": Quantity.parse("0.072 N/m"),
        "pore_radius": Quantity.parse("50 um"),
        "viscosity": Quantity.parse("0.001 Pa*s"),
        "length": Quantity.parse("10 mm"),
    }
    for outside in (90.001, 135.0, 179.0):
        with pytest.raises(ValueError, match="below 90 degrees"):
            washburn_penetration_time(**inputs, contact_angle=outside)
    # Just inside, and the time is positive — the property the guard exists to keep.
    assert washburn_penetration_time(**inputs, contact_angle=89.0).to("s").magnitude > 0
    # Exactly 90 is not refused, and the reason is arithmetic rather than intent:
    # `cos(radians(90.0))` is 6.1e-17, not 0. The guard tests the cosine, so the knife edge
    # falls on the accepting side and the answer is a very large but finite time.
    assert washburn_penetration_time(**inputs, contact_angle=90.0).to("s").magnitude > 1e12


def test_losses_that_exceed_the_fuel_are_refused_rather_than_reported_as_a_negative():
    """η = 100 − qA − other. Losses summing past 100 give a negative efficiency, which
    reads as a number rather than as the input error it is."""
    from anvilate.analysis import combustion_efficiency

    with pytest.raises(ValueError, match="exceed 100"):
        combustion_efficiency(dry_flue_gas_loss_percent=95.0, other_losses_percent=10.0)
    with pytest.raises(ValueError, match="exceed 100"):
        combustion_efficiency(dry_flue_gas_loss_percent=100.0)
    assert combustion_efficiency(dry_flue_gas_loss_percent=99.0) == pytest.approx(1.0)


def test_the_neuber_constant_must_be_a_quantity_and_says_so_by_name():
    """√a is a **√length**, and the one way to get it wrong is to pass the bare number off
    a table. The refusal names the dimension rather than failing inside the arithmetic."""
    from anvilate.analysis import neuber_notch_sensitivity

    with pytest.raises(ValueError, match=r"neuber_constant must be a \[length\]\*\*0.5"):
        neuber_notch_sensitivity(notch_radius=Quantity.parse("1 mm"), neuber_constant=0.25)
    with pytest.raises(ValueError, match=r"neuber_constant must be a \[length\]\*\*0.5"):
        neuber_notch_sensitivity(
            notch_radius=Quantity.parse("1 mm"), neuber_constant=Quantity.parse("0.25 mm")
        )
    q = neuber_notch_sensitivity(
        notch_radius=Quantity.parse("1 mm"), neuber_constant=Quantity.parse("0.25 mm**0.5")
    )
    assert 0.0 <= q <= 1.0


def test_a_weld_metal_shear_fraction_outside_its_band_is_refused():
    """The 0.6 in F_nw = 0.6·F_EXX is a ratio of shear strength to tensile. Above 1 it
    would make the weld metal stronger in shear than in tension."""
    from anvilate.analysis import fillet_weld_directional_strength

    inputs = {
        "leg_size": Quantity.parse("6 mm"),
        "length": Quantity.parse("100 mm"),
        "electrode_strength": Quantity.parse("70 ksi"),
        "load_angle": 0.5,
    }
    for outside in (0.0, -0.1, 1.01):
        with pytest.raises(ValueError, match=r"must lie in \(0, 1\]"):
            fillet_weld_directional_strength(**inputs, weld_metal_shear_fraction=outside)
    # 1.0 is the closed end and is accepted, which is what makes the band a band.
    assert (
        fillet_weld_directional_strength(**inputs, weld_metal_shear_fraction=1.0).to("kN").magnitude
        > 0
    )


def test_a_pressure_past_the_thin_wall_sphere_limit_is_refused():
    """ASME UG-27's sphere formula divides by 2·S·E − 0.2·P. At the limit the thickness
    goes to infinity; past it the sign flips and a *negative* thickness comes back."""
    from anvilate.analysis import asme_spherical_shell_thickness

    inputs = {"radius": Quantity.parse("500 mm"), "allowable_stress": Quantity.parse("100 MPa")}
    # 2·S·E = 200 MPa, so the limit is P = 1000 MPa.
    with pytest.raises(ValueError, match=r"2·S·E .* must exceed 0.2·P"):
        asme_spherical_shell_thickness(
            pressure=Quantity.parse("1000 MPa"), joint_efficiency=1.0, **inputs
        )
    inside = asme_spherical_shell_thickness(
        pressure=Quantity.parse("900 MPa"), joint_efficiency=1.0, **inputs
    )
    assert inside.to("mm").magnitude > 0
    # The efficiency is on the same side of the comparison, so halving it halves the limit.
    with pytest.raises(ValueError, match=r"2·S·E .* must exceed 0.2·P"):
        asme_spherical_shell_thickness(
            pressure=Quantity.parse("900 MPa"), joint_efficiency=0.5, **inputs
        )


def test_a_pressure_past_the_conical_head_limit_is_refused():
    """The cone's denominator is S·E − 0.6·P, a different constant on a different
    geometry — so it is pinned separately rather than assumed to follow the sphere."""
    from anvilate.analysis import asme_conical_head_thickness

    inputs = {
        "diameter": Quantity.parse("1000 mm"),
        "allowable_stress": Quantity.parse("100 MPa"),
        "half_apex_angle_deg": 30.0,
    }
    # S·E = 100 MPa, so the limit is P = 100/0.6 = 166.67 MPa.
    with pytest.raises(ValueError, match=r"S·E .* must exceed 0.6·P"):
        asme_conical_head_thickness(
            pressure=Quantity.parse("170 MPa"), joint_efficiency=1.0, **inputs
        )
    assert (
        asme_conical_head_thickness(
            pressure=Quantity.parse("160 MPa"), joint_efficiency=1.0, **inputs
        )
        .to("mm")
        .magnitude
        > 0
    )


def test_a_temperature_band_given_as_a_bare_number_is_named_rather_than_crashed_on():
    """The guard that checked the type read the unit off the value first.

    `unit = str(tolerance.unit)` sat one line **above** `isinstance(tolerance, Quantity)`, so
    a caller passing `25.0` never reached the refusal that names the dimension — they got
    `AttributeError: 'float' object has no attribute 'unit'` from the guard that was
    supposed to be checking them. The order is the fix; this pins it.
    """
    from anvilate.analysis.pressure_vessel import AllowableStress

    allowable = AllowableStress(
        value=Quantity.parse("100 MPa"),
        temperature=Quantity.parse("300 K"),
        material="ASTM-A36",
        source="a test fixture",
    )
    for bare in (25.0, "25 K", 0):
        with pytest.raises(ValueError, match=r"tolerance must be a \[temperature\] quantity"):
            allowable.is_valid_at(Quantity.parse("290 K"), tolerance=bare)
    # And the offset-scale refusal beside it, which had never fired at all. It tested the
    # unit's *spelling* — "degree_Celsius", "degree_Fahrenheit", "deg" — and pint renders
    # those units as "°C" and "°F", which contain none of the three. So the failure the
    # guard was written to prevent was live: a `25 degC` tolerance became a **298 K** band.
    hot = AllowableStress(
        value=Quantity.parse("100 MPa"),
        temperature=Quantity.parse("600 K"),
        material="ASTM-A36",
        source="a test fixture",
    )
    for offset in ("25 degC", "25 degF"):
        with pytest.raises(ValueError, match="temperature DIFFERENCE"):
            hot.is_valid_at(Quantity.parse("500 K"), tolerance=Quantity.parse(offset))
    # The consequence, stated: 500 K is 100 K below a value tabulated at 600 K, and every
    # unit that really is a band width says so.
    for width in ("25 K", "25 delta_degC", "25 degR"):
        assert not hot.is_valid_at(Quantity.parse("500 K"), tolerance=Quantity.parse(width))
    assert allowable.is_valid_at(Quantity.parse("290 K"), tolerance=Quantity.parse("25 K"))


def test_a_parallelogram_linkage_reaches_the_advance_angle_refusal():
    """An excuse this file already carried, and it was wrong.

    The advance-angle guard was described here as "a net rather than a limit" because no
    ordinary crank-rocker comes near 180 degrees. **200,000 random link sets never reached
    it either** — which is not evidence, because the condition is an exact one and a random
    sweep steps over exact conditions.

    Solving it instead: each toggle angle is an `acos`, so both are in [0°, 180°] and their
    difference reaches 180° only when one is 0° and the other 180°. That needs
    ``r4 = |r1 − (r2+r3)|`` and ``r4 = r1 + (r3−r2)`` at once, which gives ``r1 = r2`` and
    ``r3 = r4`` — a **parallelogram**, the linkage whose two extreme positions coincide.
    """
    from anvilate.analysis import fourbar_time_ratio

    def links(ground, crank, coupler, rocker):
        return {
            "ground": Quantity(magnitude=float(ground), unit="mm"),
            "input_link": Quantity(magnitude=float(crank), unit="mm"),
            "coupler": Quantity(magnitude=float(coupler), unit="mm"),
            "output_link": Quantity(magnitude=float(rocker), unit="mm"),
        }

    for ground, coupler in ((60, 100), (50, 80), (45, 120)):
        with pytest.raises(ValueError, match="advance angle must be below 180"):
            fourbar_time_ratio(**links(ground, ground, coupler, coupler))
    # And it really is an isolated point rather than the middle of a region. Move any one
    # link by a millimetre in either direction and the linkage leaves the crank-rocker
    # family altogether — the *toggle-existence* guard answers first, not this one. That is
    # why a random sweep finds nothing: there is no neighbourhood to land in.
    for perturbed in ((60, 60, 100, 99), (60, 60, 100, 101), (60, 61, 100, 100)):
        with pytest.raises(ValueError, match="is not a crank"):
            fourbar_time_ratio(**links(*perturbed))


def test_the_angular_tolerance_table_is_what_makes_its_last_refusal_unreachable():
    """The one cold refusal that cannot be tripped, and the fact it rests on.

    `general.py` walks the ISO 2768-1 angular ranges and raises after the loop if none
    matched. It never can, because the table's last row is open-topped — and *that* is the
    claim worth holding. A data edit closing the top would make the refusal reachable and
    the excuse false, and nothing would have noticed.
    """
    from anvilate.tolerance.general import _angular_table, general_angular_tolerance

    rows = _angular_table()["ranges"]
    assert rows, "the angular table is empty"
    assert rows[-1]["leg_up_to_mm"] is None, (
        "the last ISO 2768-1 angular range is no longer open-topped, so the refusal after "
        "the loop is now reachable and needs a case rather than a comment"
    )
    assert all(row["leg_up_to_mm"] is not None for row in rows[:-1]), (
        "an open top in the middle of the table would end the walk early"
    )
    # And the open top really does answer: a leg far past every stated range still resolves.
    huge = general_angular_tolerance(shorter_leg=Quantity.parse("1e6 mm"), tolerance_class="m")
    assert huge.deviation.to("arcminute").magnitude > 0
