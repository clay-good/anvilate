"""The bound a quantity's own name fixes, and the one keystroke that breaks it.

A line-trace of the whole suite at HEAD says **2,408 of the library's `raise` sites never
execute**, and 129 of those enforce a *numeric* bound. Almost all 129 are one family: a
parameter whose name already fixes its range — an efficiency, a mole fraction, a
coefficient of utilization, a heat-capacity ratio, a count of shear planes. Those guards
had never been run, so their comparisons had never been evaluated against the case they
exist for, and an inverted one reads exactly like a correct one.

They all exist for the same mistake, and it is one keystroke: **a percentage where a
fraction belongs**. `0.85` typed as `85`. The 0.6 weld factor typed as `6`. Nothing about
those values is ill-formed; they are floats in the right units, and without the guard they
travel straight through the formula and come back as a capacity a hundred times too large.

Each case here passes the slip and then passes a value just inside the bound, because a
guard that refuses everything passes a refusal test exactly as well as a correct one.
:func:`test_every_bounded_parameter_is_guarded` is the ratchet: it re-derives the census
from the source, so a new function taking one of these parameters without a guard fails
here rather than shipping.
"""

from __future__ import annotations

import ast
import dataclasses
import importlib
import inspect
import math
import pathlib
import pkgutil
import re
from collections.abc import Callable
from enum import Enum
from functools import cache
from typing import Any, get_args, get_origin

import pytest
from pydantic import BaseModel

import anvilate.analysis as analysis
import anvilate.units.quantity as quantity_module
from anvilate.analysis import (
    adiabatic_compression_power,
    asme_b313_pipe_pressure,
    asme_cylinder_thickness,
    battery_bank_capacity,
    bolt_shear_strength,
    bragg_angle,
    buck_boost_output_voltage,
    coating_dry_film_thickness,
    collector_useful_heat,
    compressor_isentropic_from_polytropic,
    counterflow_ntu_for_effectiveness,
    crossflow_both_unmixed_effectiveness,
    electroplating_mass_deposited,
    equilibrium_vapor_mole_fraction,
    fillet_weld_design_strength,
    fin_thermal_resistance,
    future_value,
    heat_engine_second_law_efficiency,
    hydraulic_pump_flow_rate,
    laser_cutting_speed,
    line_current_for_power,
    lumen_method_illuminance,
    minimum_fluidization_velocity,
    obstruction_meter_flow_rate,
    otto_cycle_efficiency,
    parallel_flow_effectiveness,
    parallel_flow_ntu_for_effectiveness,
    parallel_system_reliability,
    pv_array_power,
    radiation_heat_transfer_coefficient,
    radiation_two_surface_exchange,
    rectangular_weir_flow,
    shell_and_tube_effectiveness,
    shell_and_tube_ntu_for_effectiveness,
    stagnation_temperature_ratio,
    view_factor_reciprocity,
    weld_base_metal_shear_strength,
    weld_heat_input,
    wind_turbine_rotor_thrust,
)
from anvilate.units import Quantity, UnitError
from anvilate.units.rotation import angular_speed_rad_per_s
from conftest import parsed_source, source_text

Q = Quantity.parse


# One row per guard: what to call, the value that trips it, and a value inside the bound
# that must still be accepted. `refused` is the slip a user actually makes — a percentage
# for a fraction, a ratio taken the wrong way up, a count of none.
_CASES: tuple[tuple[str, Callable[[Any], Any], Any, Any], ...] = (
    (
        "volume_solids_fraction",
        lambda v: coating_dry_film_thickness(
            wet_film_thickness=Q("150 um"), volume_solids_fraction=v
        ),
        55,
        0.55,
    ),
    (
        "current_efficiency",
        lambda v: electroplating_mass_deposited(
            current=Q("100 A"),
            plating_time=Q("30 min"),
            equivalent_weight=32.7,
            current_efficiency=v,
        ),
        95,
        0.95,
    ),
    (
        "battery efficiency",
        lambda v: battery_bank_capacity(
            load_power=Q("500 W"),
            autonomy_time=Q("8 hour"),
            system_voltage=Q("48 V"),
            depth_of_discharge=0.5,
            efficiency=v,
        ),
        85,
        0.85,
    ),
    (
        "volumetric_efficiency",
        lambda v: hydraulic_pump_flow_rate(
            displacement=Q("50 cm**3"), rotational_speed=Q("1500 rpm"), volumetric_efficiency=v
        ),
        95,
        0.95,
    ),
    (
        "coupling_efficiency",
        lambda v: laser_cutting_speed(
            beam_power=Q("4 kW"),
            coupling_efficiency=v,
            thickness=Q("6 mm"),
            kerf_width=Q("0.3 mm"),
            density=Q("7850 kg/m**3"),
            specific_removal_energy=Q("2.0 MJ/kg"),
        ),
        40,
        0.4,
    ),
    (
        "module_efficiency",
        lambda v: pv_array_power(
            irradiance=Q("1000 W/m**2"), area=Q("1.6 m**2"), module_efficiency=v
        ),
        20,
        0.2,
    ),
    (
        "collector efficiency",
        lambda v: collector_useful_heat(
            efficiency=v, irradiance=Q("900 W/m**2"), area=Q("2.5 m**2")
        ),
        70,
        0.7,
    ),
    (
        "thermal_efficiency (arc)",
        lambda v: weld_heat_input(
            arc_voltage=Q("24 V"),
            welding_current=Q("220 A"),
            travel_speed=Q("5 mm/s"),
            thermal_efficiency=v,
        ),
        80,
        0.8,
    ),
    (
        "coefficient_of_utilization",
        lambda v: lumen_method_illuminance(
            luminaire_count=12,
            lumens_per_luminaire=Q("4000 lm"),
            coefficient_of_utilization=v,
            light_loss_factor=0.8,
            area=Q("100 m**2"),
        ),
        60,
        0.6,
    ),
    (
        "joint_efficiency",
        lambda v: asme_cylinder_thickness(
            pressure=Q("1.5 MPa"),
            radius=Q("500 mm"),
            allowable_stress=Q("138 MPa"),
            joint_efficiency=v,
        ),
        85,
        0.85,
    ),
    (
        "quality_factor",
        lambda v: asme_b313_pipe_pressure(
            wall_thickness=Q("6.02 mm"),
            outside_diameter=Q("168.3 mm"),
            allowable_stress=Q("110 MPa"),
            quality_factor=v,
        ),
        100,
        1.0,
    ),
    (
        "weld_metal_shear_fraction",
        lambda v: fillet_weld_design_strength(
            leg_size=Q("6 mm"),
            length=Q("200 mm"),
            electrode_strength=Q("490 MPa"),
            weld_metal_shear_fraction=v,
        ),
        6,
        0.6,
    ),
    (
        "base-metal shear_fraction",
        lambda v: weld_base_metal_shear_strength(
            base_thickness=Q("10 mm"),
            length=Q("200 mm"),
            base_ultimate_strength=Q("450 MPa"),
            shear_fraction=v,
        ),
        6,
        0.6,
    ),
    (
        "heat_capacity_ratio",
        lambda v: stagnation_temperature_ratio(mach_number=0.8, heat_capacity_ratio=v),
        1.0,
        1.4,
    ),
    (
        "specific_heat_ratio",
        lambda v: otto_cycle_efficiency(compression_ratio=9.0, specific_heat_ratio=v),
        1.0,
        1.4,
    ),
    (
        "thermal_efficiency (cycle)",
        lambda v: heat_engine_second_law_efficiency(thermal_efficiency=v, carnot_efficiency=0.6),
        35,
        0.35,
    ),
    (
        "power_factor",
        lambda v: line_current_for_power(
            real_power=Q("15 kW"), line_voltage=Q("400 V"), power_factor=v
        ),
        90,
        0.9,
    ),
    (
        "capacity_ratio",
        lambda v: parallel_flow_effectiveness(ntu=1.5, capacity_ratio=v),
        1.6,
        0.6,
    ),
    (
        "emissivity",
        lambda v: radiation_two_surface_exchange(
            emissivity_1=v,
            area_1=Q("2 m**2"),
            temperature_1=Q("600 K"),
            emissivity_2=0.8,
            area_2=Q("2 m**2"),
            temperature_2=Q("300 K"),
            view_factor=1.0,
        ),
        90,
        0.9,
    ),
    # --- Guards that EXIST and had never RUN -------------------------------------------
    #
    # `test_every_bounded_parameter_is_guarded` is a STATIC census: it reads the source and
    # asks whether a guard is written. It cannot ask whether one is ever evaluated, and a
    # line-trace says these eight never were — five functions share the `capacity_ratio`
    # bound and only `parallel_flow_effectiveness` above was called with a bad one; the
    # `emissivity` case passes its slip as `emissivity_1`, so the `emissivity_2` guard two
    # lines down returned before it could refuse anything.
    #
    # An unrun guard is an unevaluated comparison, and an inverted one reads exactly like a
    # correct one. All eight were checked by hand before these cases were written; the
    # cases are what keep them checked.
    (
        "capacity_ratio (crossflow, both unmixed)",
        lambda v: crossflow_both_unmixed_effectiveness(ntu=1.5, capacity_ratio=v),
        1.6,
        0.6,
    ),
    (
        "capacity_ratio (counterflow NTU inverse)",
        lambda v: counterflow_ntu_for_effectiveness(effectiveness=0.5, capacity_ratio=v),
        1.6,
        0.6,
    ),
    (
        "capacity_ratio (parallel-flow NTU inverse)",
        lambda v: parallel_flow_ntu_for_effectiveness(effectiveness=0.4, capacity_ratio=v),
        1.6,
        0.6,
    ),
    (
        "capacity_ratio (shell and tube)",
        lambda v: shell_and_tube_effectiveness(ntu=1.5, capacity_ratio=v),
        1.6,
        0.6,
    ),
    (
        "capacity_ratio (shell and tube NTU inverse)",
        lambda v: shell_and_tube_ntu_for_effectiveness(effectiveness=0.4, capacity_ratio=v),
        1.6,
        0.6,
    ),
    (
        "emissivity_2 (the second surface)",
        lambda v: radiation_two_surface_exchange(
            emissivity_1=0.8,
            area_1=Q("2 m**2"),
            temperature_1=Q("600 K"),
            emissivity_2=v,
            area_2=Q("2 m**2"),
            temperature_2=Q("300 K"),
            view_factor=1.0,
        ),
        90,
        0.9,
    ),
    (
        "emissivity (radiation film coefficient)",
        lambda v: radiation_heat_transfer_coefficient(
            emissivity=v,
            surface_temperature=Q("400 K"),
            surroundings_temperature=Q("300 K"),
        ),
        90,
        0.9,
    ),
    (
        "view_factor_1_to_2 (reciprocity)",
        lambda v: view_factor_reciprocity(
            area_1=Q("2 m**2"), view_factor_1_to_2=v, area_2=Q("1 m**2")
        ),
        50,
        0.5,
    ),
    (
        "liquid_mole_fraction",
        lambda v: equilibrium_vapor_mole_fraction(liquid_mole_fraction=v, relative_volatility=2.5),
        40,
        0.4,
    ),
    (
        "interest rate",
        lambda v: future_value(present_value=1000.0, rate=v, periods=10.0),
        -1.5,
        0.05,
    ),
    (
        "diffraction order",
        lambda v: bragg_angle(wavelength=Q("0.154 nm"), plane_spacing=Q("0.31 nm"), order=v),
        0,
        1,
    ),
    (
        "shear_planes",
        lambda v: bolt_shear_strength(
            nominal_shear_stress=Q("372 MPa"), bolt_diameter=Q("20 mm"), shear_planes=v
        ),
        0,
        1,
    ),
    (
        "pressure_ratio",
        lambda v: adiabatic_compression_power(
            volumetric_flow=Q("0.5 m**3/s"),
            inlet_pressure=Q("101.325 kPa"),
            pressure_ratio=v,
            heat_capacity_ratio=1.4,
        ),
        0.5,
        3.0,
    ),
    (
        "polytropic_efficiency",
        lambda v: compressor_isentropic_from_polytropic(
            pressure_ratio=4.0, polytropic_efficiency=v
        ),
        78,
        0.78,
    ),
    (
        "discharge_coefficient (orifice)",
        lambda v: obstruction_meter_flow_rate(
            discharge_coefficient=v,
            throat_diameter=Q("50 mm"),
            pipe_diameter=Q("100 mm"),
            pressure_drop=Q("20 kPa"),
            density=Q("998 kg/m**3"),
        ),
        61,
        0.61,
    ),
    (
        "fin_efficiency",
        lambda v: fin_thermal_resistance(
            fin_efficiency=v,
            heat_transfer_coefficient=Q("25 W/(m**2*K)"),
            fin_surface_area=Q("0.4 m**2"),
        ),
        90,
        0.9,
    ),
    (
        "void_fraction",
        lambda v: minimum_fluidization_velocity(
            particle_diameter=Q("0.5 mm"),
            particle_density=Q("2500 kg/m**3"),
            fluid_density=Q("1.2 kg/m**3"),
            fluid_viscosity=Q("1.8e-5 Pa*s"),
            void_fraction=v,
        ),
        45,
        0.45,
    ),
    (
        "component_reliabilities",
        lambda v: parallel_system_reliability(component_reliabilities=[v, 0.9]),
        99,
        0.99,
    ),
    (
        "discharge_coefficient (weir)",
        lambda v: rectangular_weir_flow(
            discharge_coefficient=v, crest_length=Q("1.2 m"), head=Q("0.15 m")
        ),
        62,
        0.62,
    ),
    (
        "duty_cycle",
        lambda v: buck_boost_output_voltage(input_voltage=Q("24 V"), duty_cycle=v),
        40,
        0.4,
    ),
    (
        "thrust_coefficient",
        lambda v: wind_turbine_rotor_thrust(
            air_density=Q("1.225 kg/m**3"),
            rotor_diameter=Q("90 m"),
            wind_speed=Q("12 m/s"),
            thrust_coefficient=v,
        ),
        80,
        0.8,
    ),
)


@pytest.mark.parametrize(
    ("label", "call", "refused", "accepted"), _CASES, ids=[c[0] for c in _CASES]
)
def test_a_value_outside_its_own_name_is_refused(
    label: str, call: Callable[[Any], Any], refused: Any, accepted: Any
) -> None:
    """The slip is refused, and the value inside the bound is not.

    Both halves matter. Without the second, a guard that had been written inverted — or
    one whose bound had been mutated to refuse the whole domain — would pass this test,
    since it would raise on the bad value too.
    """
    with pytest.raises(ValueError):
        call(refused)
    assert call(accepted) is not None


def test_the_weld_shear_fraction_bound_is_the_one_a_decimal_slip_crosses() -> None:
    """0.6 typed as 6 multiplied a weld's reported capacity tenfold, and did so quietly.

    The shear fraction is the ratio of the weld metal's shear strength to its tensile
    strength — 0.6 in AISC J2.4 — so a value above 1 is not a material. Positivity was
    guarded and the upper bound was not, which left the one wrong value a user actually
    produces travelling straight through. This pins the direction of the error as well as
    the refusal: what the missing guard bought was capacity, which is the unsafe way for a
    screening check to be wrong.
    """
    honest = fillet_weld_design_strength(
        leg_size=Q("6 mm"), length=Q("200 mm"), electrode_strength=Q("490 MPa")
    )
    assert honest.to("kN").magnitude == pytest.approx(249.5, rel=1e-3)
    with pytest.raises(ValueError, match=r"\(0, 1\]"):
        fillet_weld_design_strength(
            leg_size=Q("6 mm"),
            length=Q("200 mm"),
            electrode_strength=Q("490 MPa"),
            weld_metal_shear_fraction=6.0,
        )
    # And 1.0 — a weld metal as strong in shear as in tension — is still accepted, so the
    # guard rejects the slip rather than the domain.
    assert fillet_weld_design_strength(
        leg_size=Q("6 mm"),
        length=Q("200 mm"),
        electrode_strength=Q("490 MPa"),
        weld_metal_shear_fraction=1.0,
    ).to("kN").magnitude == pytest.approx(honest.to("kN").magnitude / 0.6, rel=1e-12)


# --- The ratchet -----------------------------------------------------------------

# A parameter whose name fixes its range. Matched on the whole name or its last word, so
# `module_efficiency`, `round_trip_efficiency` and `efficiency` are all one rule.
_BOUNDED_NAME = re.compile(
    r"(^|_)(efficiency|fraction|reflectivity|emissivity|absorptivity|transmissivity|"
    r"power_factor|duty_cycle|probability|reliability|utilization|humidity)$"
)

# The exceptions, each with the reason its name lies about its range. An entry here is a
# claim that the parameter is genuinely not a unit fraction — unbounded above, or not a
# scalar — and never that nobody got round to guarding it.
_NOT_A_FRACTION: dict[str, str] = {
    "bearing_cubic_mean_load.duty_cycle": (
        "not a scalar at all: a sequence of (time fraction, load) blocks, whose fractions "
        "are bound by the sum-to-1 check on their accumulator rather than one at a time"
    ),
    "shannon_minimum_eb_n0.spectral_efficiency": (
        "bits per second per hertz, not a fraction: a 64-QAM link runs at 6 and the "
        "Shannon bound has no ceiling"
    ),
    "absorbance.molar_absorptivity": (
        "the Beer-Lambert coefficient in L/(mol*cm), commonly tens of thousands"
    ),
    "concentration_from_absorbance.molar_absorptivity": (
        "the Beer-Lambert coefficient in L/(mol*cm), commonly tens of thousands"
    ),
    "degree_day_heating_energy.system_efficiency": (
        "a furnace is below 1 but a heat pump's COP is 3 to 4, and the docstring says so; "
        "capping this at 1 would refuse the heat pump the method is most used for"
    ),
    "actual_air_fuel_ratio.excess_air_fraction": (
        "excess air routinely exceeds 100%: a fraction of 1.0 is a burner running at "
        "twice stoichiometric air, which is ordinary for a kiln"
    ),
}


def _bounded_parameters_without_a_guard() -> dict[str, str]:
    """Every public parameter whose name fixes its range and whose function does not.

    A parameter counts as guarded when a `raise` in the function is reached through a
    comparison naming it against a bound in (0, 1] — or when it is handed to something
    that does, which is how the `_fraction` helpers each module carries are seen.
    Following that call is the whole difference between a census and a list of false
    positives: ten modules validate
    through a helper, and a scan that stopped at the function body would report all of
    them as holes and hide the real ones in the noise.
    """
    holes: dict[str, str] = {}
    for path in sorted(pathlib.Path(__file__).resolve().parents[1].glob("src/anvilate/**/*.py")):
        tree = parsed_source(path)
        functions = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
        for name, function in functions.items():
            if name.startswith("_"):
                continue
            for parameter in _parameters(function):
                if not _BOUNDED_NAME.search(parameter):
                    continue
                if not _guards(function, parameter, functions):
                    holes[f"{name}.{parameter}"] = f"{path.name}:{function.lineno}"
    return holes


def _parameters(function: ast.FunctionDef) -> list[str]:
    args = function.args
    return [a.arg for a in args.posonlyargs + args.args + args.kwonlyargs]


def _guards(
    function: ast.FunctionDef, parameter: str, functions: dict[str, ast.FunctionDef], depth: int = 0
) -> bool:
    for node in ast.walk(function):
        if not isinstance(node, ast.If):
            continue
        if not any(isinstance(inner, ast.Raise) for inner in ast.walk(node)):
            continue
        names = {n.id for n in ast.walk(node.test) if isinstance(n, ast.Name)}
        bounds = [
            n.value
            for n in ast.walk(node.test)
            if isinstance(n, ast.Constant)
            and isinstance(n.value, int | float)
            and not isinstance(n.value, bool)
        ]
        # Any bound in (0, 1] counts, not only 1: the trapezoidal-move guard is
        # `0 < accel_fraction <= 0.5`, and a scan that recognised only the literal 1
        # would call a correctly guarded parameter a hole.
        if parameter in names and any(0 < bound <= 1 for bound in bounds):
            return True
    if depth >= 2:
        return False
    for call in [n for n in ast.walk(function) if isinstance(n, ast.Call)]:
        callee = functions.get(call.func.id) if isinstance(call.func, ast.Name) else None
        if callee is None:
            continue
        names = _parameters(callee)
        for index, value in enumerate(call.args):
            if isinstance(value, ast.Name) and value.id == parameter and index < len(names):
                if _guards(callee, names[index], functions, depth + 1):
                    return True
        for keyword in call.keywords:
            passes = isinstance(keyword.value, ast.Name) and keyword.value.id == parameter
            if passes and keyword.arg:
                if _guards(callee, keyword.arg, functions, depth + 1):
                    return True
    return False


def test_every_bounded_parameter_is_guarded() -> None:
    """A new efficiency or fraction arrives guarded, or fails here.

    The 129 unrun bound guards were found by measuring; this keeps them from coming back
    one function at a time. The allow-list is for names that lie about their range, and
    each entry states why.
    """
    holes = _bounded_parameters_without_a_guard()
    unexplained = {k: v for k, v in holes.items() if k not in _NOT_A_FRACTION}
    assert not unexplained, (
        "these parameters are named for a bounded quantity and nothing enforces the "
        f"bound: {unexplained}. Guard it, or add it to _NOT_A_FRACTION with the reason "
        "its name lies about its range."
    )


def test_the_allow_list_is_current_and_reasoned() -> None:
    """An entry that no longer names a hole, or names one without a reason, fails.

    An allow-list nobody re-reads is a list of things that used to be true. If a parameter
    on it has since been guarded, the entry is stale and the exemption should go with it.
    """
    holes = _bounded_parameters_without_a_guard()
    stale = sorted(set(_NOT_A_FRACTION) - set(holes))
    assert not stale, f"these are guarded now; drop the exemption: {stale}"
    for parameter, reason in _NOT_A_FRACTION.items():
        assert len(reason.split()) >= 6, f"{parameter} is exempt for no stated reason"


def test_the_census_sees_a_hole_that_is_really_there() -> None:
    """The scanner, run against a function written to fail it, reports it.

    Written because the shape of this gate is one that agrees with whatever it is pointed
    at: if `_guards` returned True too easily — say, by counting any `raise` in the body —
    the census would come back empty and the ratchet would report clean forever. So the
    adversary is written out: two functions taking the same parameter, one guarding it and
    one not, and the scanner must separate them.
    """
    module = ast.parse(
        "def guarded(*, module_efficiency):\n"
        "    if not 0 < module_efficiency <= 1:\n"
        "        raise ValueError('out of range')\n"
        "    return module_efficiency\n"
        "\n"
        "def unguarded(*, module_efficiency):\n"
        "    if module_efficiency is None:\n"
        "        raise ValueError('missing')\n"
        "    return module_efficiency\n"
    )
    functions = {n.name: n for n in ast.walk(module) if isinstance(n, ast.FunctionDef)}
    assert _guards(functions["guarded"], "module_efficiency", functions)
    assert not _guards(functions["unguarded"], "module_efficiency", functions)


def test_the_census_covers_a_real_number_of_parameters() -> None:
    """The gate is looking at the library, not at an empty list.

    A scan whose regex stopped matching, or whose glob stopped resolving, would report no
    holes and no exemptions and read exactly like a clean repository. This asserts the
    census reaches the scale it is supposed to: the bounded-parameter rule applies to well
    over a hundred parameters across the analysis modules.
    """
    root = pathlib.Path(__file__).resolve().parents[1]
    seen = 0
    for path in sorted(root.glob("src/anvilate/**/*.py")):
        tree = parsed_source(path)
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                seen += sum(1 for p in _parameters(node) if _BOUNDED_NAME.search(p))
    assert seen > 100, f"the bounded-parameter census only found {seen} parameters"


def test_the_contributing_page_states_this_files_own_counts() -> None:
    """The two numbers the page quotes about this file are read back out of it.

    A count in prose has no gate on it unless someone writes one, and both of these drift
    the moment a case or an exemption is added. The page is the first thing a contributor
    reads about the rule, so it is the worst place for a number that used to be true.
    """
    page = " ".join(
        (pathlib.Path(__file__).resolve().parents[1] / "docs" / "contributing-analysis.md")
        .read_text(encoding="utf-8")
        .split()
    )
    cases = re.search(r"trips (\d+) of these guards", page)
    assert cases is not None, "the guard-count sentence on the contributing page has moved"
    assert int(cases.group(1)) == len(_CASES)

    exempt = re.search(r"\*\*(\d+) parameters are exempt\*\*", page)
    assert exempt is not None, "the exemption count on the contributing page has moved"
    assert int(exempt.group(1)) == len(_NOT_A_FRACTION) - 1, (
        "the page counts the parameters whose name lies about its range; the duty-cycle "
        "entry is a sequence rather than a name that lies, and the page says so separately"
    )


# --------------------------------------------------------------------------------------
# The bound a guard STATES, against the bound it ENFORCES.
#
# The cases above trip 40 guards one at a time, and a line-trace says the library has 240
# whose message names a closed interval. Writing a case for each is not the answer — most
# would need a fixture just to reach the guard, and the risk they carry is not "does it
# refuse" but "does it refuse the right set". An inverted comparison and an off-by-one
# bound both read exactly like a correct one, and both would sail past a refusal test.
#
# So the property is checked directly and totally: `must be in (0, 1]` has to sit above
# `if not 0 < x <= 1`. It covers every interval guard including the 32 no test reaches, it
# needs no fixtures, and it is the check that would have caught the AISC J2.4 weld-shear
# bound that was guarded below and not above.
# --------------------------------------------------------------------------------------

_INTERVAL_IN_A_MESSAGE = re.compile(
    r"must (?:lie in|be in)\s*([\[(])\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*([\])])"
)
_INCLUSIVE = {ast.LtE: True, ast.Lt: False}

# Guards whose condition is not a bare `not lo < x < hi` chain, each with the reason. Two,
# and both are compound rather than wrong.
_NOT_A_BARE_CHAIN = {
    ("analysis/embodied_carbon.py", "band_low"): (
        "one condition orders three values — band_low, the central 1.0 and band_high — so "
        "the interval is half of a wider well-formedness check"
    ),
    ("analysis/fracture.py", "poisson_ratio"): (
        "the bound applies only under plane strain, so the chain is behind an `and` and the "
        "guard is deliberately not reached in plane stress"
    ),
}


def _stated_interval(message: str) -> tuple[float, bool, float, bool] | None:
    found = _INTERVAL_IN_A_MESSAGE.search(message)
    if found is None:
        return None
    return (
        float(found.group(2)),
        found.group(1) == "[",
        float(found.group(3)),
        found.group(4) == "]",
    )


def _literal(node: ast.expr) -> float | None:
    """A float constant, including a negated one — `-1.0` is a UnaryOp, not a Constant."""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        inner = _literal(node.operand)
        return None if inner is None else -inner
    return None


def _enforced_interval(test: ast.expr) -> tuple[float, bool, float, bool] | None:
    """The interval a `if not lo < x <= hi:` guard ACCEPTS, or None if it is not that shape."""
    if not (isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not)):
        return None
    chain = test.operand
    if not isinstance(chain, ast.Compare) or len(chain.ops) != 2:
        return None
    if not all(isinstance(op, (ast.Lt, ast.LtE)) for op in chain.ops):
        return None
    low, high = _literal(chain.left), _literal(chain.comparators[1])
    if low is None or high is None:
        return None
    return (low, _INCLUSIVE[type(chain.ops[0])], high, _INCLUSIVE[type(chain.ops[1])])


@cache
def _interval_guards() -> tuple[tuple[str, int, str, ast.If, ast.Raise], ...]:
    """Every guard whose message names a closed interval, swept once per session.

    Cached, and reading its message through `conftest.source_text` rather than
    `ast.get_source_segment`. Two tests call this, and the segment reader re-splits the whole
    file on every call — between them that was 24 of the 81 seconds `tests/test_contract.py`
    and this file took, in a gate CONTRIBUTING tells every contributor to run before pushing.
    """
    root = pathlib.Path(__file__).resolve().parents[1] / "src" / "anvilate"
    found = []
    for path in sorted(root.rglob("*.py")):
        tree = parsed_source(path)
        for parent in ast.walk(tree):
            for node in ast.iter_child_nodes(parent):
                if not isinstance(node, ast.If):
                    continue
                for statement in node.body:
                    if not isinstance(statement, ast.Raise):
                        continue
                    message = " ".join(source_text(path, statement).split())
                    if _INTERVAL_IN_A_MESSAGE.search(message) is None:
                        continue
                    found.append(
                        (str(path.relative_to(root)), statement.lineno, message, node, statement)
                    )
    return tuple(found)


def test_every_guard_enforces_the_interval_its_own_message_states() -> None:
    """`must be in (0, 1]` sits above `if not 0 < x <= 1`, and nothing else.

    A refusal test cannot see this. A guard written `not 0 <= x <= 1` under a message
    saying `(0, 1]` refuses 85 exactly as well as the correct one does, and accepts 0 —
    a zero efficiency, a zero joint efficiency, a zero discharge coefficient — which is
    the case the open bound exists to exclude. Same for an inverted chain: it refuses
    everything, which passes a refusal test and fails every real call.
    """
    guards = _interval_guards()
    assert len(guards) >= 200, (
        f"only {len(guards)} interval guards were found; the message wording moved and this "
        "gate is reading a fraction of the library"
    )

    wrong: list[str] = []
    unparsed: list[str] = []
    for module, line, message, node, _statement in guards:
        stated = _stated_interval(message)
        enforced = _enforced_interval(node.test)
        if enforced is None:
            unparsed.append(f"{module}:{line} — {message[:90]}")
            continue
        if enforced != stated:
            wrong.append(
                f"{module}:{line} states {message[:70]!r} and its condition accepts "
                f"{enforced} rather than {stated}"
            )

    assert not wrong, (
        "these guards do not enforce the interval they name. The message and the "
        "comparison have to say the same thing — a reader trusts the message and the "
        "caller gets the comparison:\n  " + "\n  ".join(wrong)
    )
    excused = {
        f"{module}"
        for module, _line, message, _node, _statement in guards
        for (excused_module, parameter), _reason in _NOT_A_BARE_CHAIN.items()
        if module == excused_module and parameter in message
    }
    for entry in unparsed:
        module = entry.split(":", 1)[0]
        assert module in excused, (
            f"{entry} names an interval and its condition is not a bare comparison chain, "
            "so nothing here checks that the two agree. Rewrite it as `if not lo < x <= hi:` "
            "or add it to _NOT_A_BARE_CHAIN with the reason it cannot be."
        )


def test_the_compound_guard_exemptions_are_current_and_reasoned() -> None:
    """An exemption whose guard has since become a bare chain is a stale line."""
    guards = _interval_guards()
    for (module, parameter), reason in _NOT_A_BARE_CHAIN.items():
        assert len(reason.split()) >= 8, f"{module}/{parameter} is exempt for no stated reason"
        matching = [
            node
            for found_module, _line, message, node, _statement in guards
            if found_module == module and parameter in message
        ]
        assert matching, (
            f"_NOT_A_BARE_CHAIN names {module}/{parameter}, which no longer has an interval "
            "guard; strike the exemption"
        )
        assert all(_enforced_interval(node.test) is None for node in matching), (
            f"{module}/{parameter} is a bare comparison chain now and the gate can read it; "
            "strike the exemption so it is checked like the rest"
        )


# --- a docstring's own promise of positivity -----------------------------------------------

# The subject of "must be positive" is read a CLAUSE at a time. A gap that could cross
# another ``name`` walked straight past the parameter the sentence is about:
# "``shear_force`` must be a force and ``area`` an area; ``form_factor`` must be positive"
# was recorded as a promise about `shear_force`. **37 of the 73 that reader produced were
# about a different parameter than the one it named.**
#
# Blocking the gap at a backtick was the wrong repair: "``width`` b and ``height`` h ...
# must be positive" is one promise about two parameters, and it dropped `width` — the
# founding case of this whole gate. So: split on `.` and `;`, take the clause that carries
# the phrase, and attribute it to every backticked name after the clause's LAST other
# predicate. That keeps conjunctions ("b and h must be positive") and refuses the
# list-then-a-different-claim shape ("``load`` is a force, ``allowable_shear`` a stress,
# and both SF and τ_allow must be positive" -> `allowable_shear`, which is τ_allow).
#
# And the phrasing has to be a REQUIREMENT. "``moment`` M is positive when it opens the
# curve" is a sign convention and "``force`` is a force, L and A are positive geometry" is
# about the other two; neither is a promise, and both read as one under an `is positive`
# alternative. `must be` is the word the library uses when it means the constraint.
_PROMISE_CLAUSE = re.compile(r"[^.;]+")
_PROMISE_PHRASE = re.compile(r"\bmust be (?:an? )?(?:strictly )?positive\b")
_PROMISE_NAME = re.compile(r"``([a-z_]+)``")
_PROMISE_OTHER_PREDICATE = re.compile(r"\bmust be\b|\bis\b|\bare\b")


def _positivity_promises(docstring: str) -> set[str]:
    """The parameters a docstring requires to be positive, one clause at a time."""
    promised: set[str] = set()
    for clause in _PROMISE_CLAUSE.finditer(" ".join(docstring.split())):
        text = clause.group(0)
        phrase = _PROMISE_PHRASE.search(text)
        if phrase is None:
            continue
        head = text[: phrase.start()]
        others = [found.end() for found in _PROMISE_OTHER_PREDICATE.finditer(head)]
        promised |= {
            found.group(1) for found in _PROMISE_NAME.finditer(head[others[-1] if others else 0 :])
        }
    return promised


@cache
def _promised_positive() -> list[tuple[str, str, object, dict, bool]]:
    """Every public analysis function whose docstring names a parameter it calls positive.

    Returned with the call to make it on, **taken from the one binder this file already
    has**. It used to build its own, binding every ``Quantity`` to 1.0 m — the bug recorded
    against the non-finite probe and left standing here. A pressure parameter poisoned with
    a metre is refused for its DIMENSION, and the loop below reads a ValueError as the guard
    working, so five functions were reported clean without ever being reached. Two bugs that
    cancelled: the false attribution to `beam.max_transverse_shear_stress(shear_force)`
    passed only because the gate was handing a length to something that wanted a force.

    A promise naming something that is not a parameter of the function is a reading error,
    not a claim, and the gate below asserts there are none rather than skipping them.
    """
    found = []
    bound = {label: arguments for label, _, arguments in _uniformly_callable()}
    for info in pkgutil.iter_modules(analysis.__path__):
        if info.name.startswith("_"):
            continue
        module = importlib.import_module(f"anvilate.analysis.{info.name}")
        for name in getattr(module, "__all__", ()):
            function = getattr(module, name, None)
            if not inspect.isfunction(function) or not function.__doc__:
                continue
            claimed = _positivity_promises(function.__doc__)
            if not claimed:
                continue
            label = f"{info.name}.{name}"
            arguments = bound.get(label, {})
            signature = set(inspect.signature(function).parameters)
            for target in sorted(claimed):
                found.append((label, target, function, arguments, target in signature))
    return found


def test_a_parameter_a_docstring_calls_positive_is_one_the_function_refuses_to_take_negative():
    """The promise is in the prose and the enforcement is a *name* in a frozenset.

    `anvilate.analysis.beam._POSITIVE_DEFINITE` is how that module holds a parameter above
    zero, and it is a set of names — a thing to be one entry short of. It was three short:
    `width`, `height` and `diameter` were missing while two docstrings right beneath it said
    the lengths "must be positive". So `rectangular_second_moment(width=-100 mm)` returned a
    negative second moment, and `circular_second_moment(diameter=-1 m)` returned a
    **positive** one — d⁴ is an even power, so the wrong answer is the shape of a right one.
    `column.slenderness_ratio` took a negative length and a zero radius of gyration the same
    way.

    Found by binding every public analysis function's parameters to 1.0 and substituting a
    negative one at a time; 42 functions accepted it, and these were the ones whose own
    docstring said they should not.

    **The reader had been reading the wrong sentence.** Its gap between the parameter name
    and "must be positive" could run across another ``name``, so it attributed the promise
    to whichever backticked word came first: "``shear_force`` must be a force and ``area``
    an area; ``form_factor`` must be positive" was recorded as a promise about
    `shear_force`. 37 of the 73 it produced were about a parameter the docstring was not
    talking about, and it swallowed as many real ones by matching an early name and
    stopping there. It now reads a clause at a time (see `_positivity_promises`), finds 88,
    and every one names a parameter of the function it sits on.

    **And it had never reached several of the functions it reported clean**, because it
    built its own call with every ``Quantity`` bound to one metre. A pressure poisoned with
    a length is refused for its DIMENSION, and the loop below reads a ValueError as the
    guard working. The two bugs cancelled: the false claim about
    `max_transverse_shear_stress(shear_force)` passed only because the gate was handing a
    length to a parameter that wanted a force. The bindings come from `_uniformly_callable`
    now — one binder for the whole file.

    Both halves are mutated: reverting the reader fails, and so does reverting the
    bindings. So does dropping `width` from `beam._POSITIVE_DEFINITE`, which is the defect
    this gate was written for and which the first repair of the reader had stopped seeing —
    "``width`` b and ``height`` h ... must be positive" is one promise about two
    parameters, and a rule that will not cross a backtick loses the first of them.
    """
    promises = _promised_positive()
    # Attack the gate: a regex that stopped matching the prose would report nothing wrong.
    assert len(promises) >= 60, f"only {len(promises)} docstring promises of positivity found"
    # And the premise: a promise is about a PARAMETER. One naming something else means the
    # reader has drifted off the sentence it is reading, which is how 37 of the 73 it used
    # to find were attributed to a parameter the docstring was not talking about.
    astray = sorted(
        f"{label}({target})" for label, target, _, _, is_parameter in promises if not is_parameter
    )
    assert not astray, f"these promises name something that is not a parameter: {astray}"

    accepted, unprobed = [], []
    for label, target, function, arguments, _ in promises:
        if target not in arguments:
            unprobed.append(f"{label}({target})")
            continue
        bound = arguments[target]
        quantity = isinstance(bound, Quantity)
        # Zero as well as a negative: "positive" excludes zero, and the difference between
        # `<= 0` and `< 0` is one keystroke no negative probe can see. All 65 promises this
        # reaches refuse both today, so what this pins is that they go on doing it.
        for spelled, value in (
            ("-1", Quantity(magnitude=-1.0, unit=bound.unit) if quantity else -1.0),
            ("0", Quantity(magnitude=0.0, unit=bound.unit) if quantity else 0.0),
        ):
            try:
                function(**{**arguments, target: value})
            except ValueError:
                continue
            except Exception as unexpected:  # noqa: BLE001 - the type is the finding
                accepted.append(f"{label}({target}={spelled}) answered {type(unexpected).__name__}")
                continue
            accepted.append(f"{label}({target}={spelled}) returned a value")

    # The unprobed are named and counted, not skipped in silence: a binder that stopped
    # reaching these functions would empty `accepted` and read as a clean run. Floored as
    # a share and as a count of promises actually exercised, because a cap on the misses
    # is satisfied by finding fewer promises.
    probed = len(promises) - len(unprobed)
    assert probed >= 70, f"only {probed} of {len(promises)} promises were exercised"
    assert probed / len(promises) >= 0.84, (
        f"{len(unprobed)} of {len(promises)} promises could not be probed: {unprobed}"
    )
    assert accepted == [], (
        "these docstrings promise a positive parameter and the function takes a "
        f"non-positive one: {accepted}"
    )


# --- a NaN is not an answer ----------------------------------------------------------------


_BASE_UNIT = {
    "[length]": "m",
    "[mass]": "kg",
    "[time]": "s",
    "[temperature]": "K",
    "[current]": "A",
    "[substance]": "mol",
    "[luminosity]": "cd",
}


@cache
def _unit_for(dimension: str) -> str | None:
    """A base-unit expression for a dimension string, or ``None`` if it cannot be built.

    `pint` reduces `"[force] * [length]"` to `{[mass]: 1, [length]: 2, [time]: -2}`, which
    is a unit expression once each base dimension is given its SI symbol. That is the whole
    trick behind the population below.
    """
    try:
        dimensionality = quantity_module.UREG.get_dimensionality(dimension)
    except Exception:  # noqa: BLE001 - an expression pint cannot read is not a dimension
        return None
    parts = []
    for base, power in dimensionality.items():
        symbol = _BASE_UNIT.get(base)
        if symbol is None:
            return None
        parts.append(symbol if power == 1 else f"{symbol} ** {power}")
    return " * ".join(parts) or None


_ANGLE = "angle"

_RECORDS = re.compile(r"(?:tuple\[(\w+), \.\.\.\]|(\w+))")


#: A sequence of quantities or of plain numbers, as a required parameter spells one. The
#: three spellings are one declaration: a function asking for a list of band levels, a
#: tuple of ply angles and a sequence of segment lengths all want several of one thing.
_SEQUENCE = re.compile(r"(?:Sequence|list|tuple)\[(Quantity|float|int)(?:, \.\.\.)?\]")


def _probe_sequence(spelled: str, dimension: str | None, count: int) -> tuple | None:
    """``count`` items for a required sequence parameter, or ``None`` if it is not one.

    22 functions took a `Sequence[Quantity]` and 13 a `Sequence[float]`, and every one of
    them stood outside this population: the binder bound a single Quantity and a single
    float and nothing that held several. `count` is the binder's own 2-or-3, so a function
    refusing two of something is tried again with three.
    """
    found = _SEQUENCE.fullmatch(spelled)
    if found is None:
        return None
    if found.group(1) == "Quantity":
        unit = "rad" if dimension == _ANGLE else (_unit_for(dimension or "[length]") or "m")
        return tuple(Quantity(magnitude=1.0, unit=unit) for _ in range(count))
    return tuple(1.0 for _ in range(count))


@dataclasses.dataclass
class _Blueprint:
    """How a bound record was built, so its own refusals can rebuild it.

    A record is a declaration, and the probe writes the smallest one its fields allow: a
    metre for every `Quantity`, 1 for every number, the first member of every enum, and
    one sub-record for a `tuple[SubRecord, ...]`. That first draft is usually refused, and
    the refusal is the instruction — the same way the function binder treats a refused
    call. Two readings are acted on:

    - a dimension ("temperature must be a [temperature] quantity"), which names the field
      and the dimension; it may name a field of a SUB-record, so the search recurses.
    - a number the record will not take at 1. A permissible strain is a fraction in (0, 1)
      and a count of plies wants more than one, so a short ladder is tried rather than a
      message read: no phrasing to keep up with, and the record itself says which works.

    Without this, every record holding a Quantity was unbuildable and its reader dropped
    out of the probe population silently — a permissible strain by temperature and a
    creep-modulus curve were both outside every probe here.
    """

    cls: type
    fields: dict
    quantity_fields: tuple[str, ...]
    number_fields: tuple[str, ...]
    nested: dict
    as_tuple: bool
    pinned: frozenset = frozenset()

    def _raw(self) -> object:
        """This record, or the exception it refuses with."""
        fields = dict(self.fields)
        for name, blueprint in self.nested.items():
            built = blueprint._raw()
            if isinstance(built, Exception):
                return built
            fields[name] = (built,)
        try:
            return self.cls(**fields)
        except Exception as refused:  # noqa: BLE001 - the refusal is the instruction
            return refused

    def build(self) -> object | None:
        """This record as the probe will pass it, after taking its refusals at their word."""
        current = self
        for _attempt in range(8):
            built = current._raw()
            if not isinstance(built, Exception):
                self.fields, self.nested, self.pinned = (
                    current.fields,
                    current.nested,
                    current.pinned,
                )
                return (built,) if self.as_tuple else built
            if not isinstance(built, ValueError):
                return None
            following = current._following(str(built))
            if following is None:
                return None
            current = following
        return None

    def _following(self, message: str) -> _Blueprint | None:
        """This blueprint with one field moved, from what ``message`` said about it."""
        wanted = _which_dimension_it_wanted(message)
        if wanted is not None:
            named, dimension = wanted
            unit = "rad" if dimension == _ANGLE else _unit_for(dimension)
            if unit is not None:
                moved = self._with_quantity(named, Quantity(magnitude=1.0, unit=unit))
                if moved is not None:
                    return moved
        return self._next_number()

    def _with_quantity(self, named: str, value: object) -> _Blueprint | None:
        """This blueprint with Quantity field ``named`` set, searching sub-records too."""
        if named in self.quantity_fields and named not in self.pinned:
            return dataclasses.replace(
                self, fields=dict(self.fields) | {named: value}, pinned=self.pinned | {named}
            )
        for field_name, blueprint in self.nested.items():
            moved = blueprint._with_quantity(named, value)
            if moved is not None:
                return dataclasses.replace(self, nested=dict(self.nested) | {field_name: moved})
        return None

    def _next_number(self) -> _Blueprint | None:
        """This blueprint with its next number field moved one rung down the ladder.

        1 first, because a count, a layer and a cycle all want at least one. Then 0.5 for
        a fraction in (0, 1), then 2 for the records that want more than one of something.
        """
        for name in self.number_fields:
            held = self.fields[name]
            rung = {1: 0.5, 0.5: 2.0}.get(held)
            if rung is None:
                continue
            # A 0.5 handed to an int field is refused, and the next attempt moves on.
            return dataclasses.replace(self, fields=dict(self.fields) | {name: rung})
        for field_name, blueprint in self.nested.items():
            moved = blueprint._next_number()
            if moved is not None:
                return dataclasses.replace(self, nested=dict(self.nested) | {field_name: moved})
        return None

    def rebuilt(self, dimension: str) -> tuple[_Blueprint, object] | None:
        """This record with its next unpinned Quantity field on ``dimension``.

        For a refusal raised by the FUNCTION rather than by the record: the module passes
        the parameter's own name to its check, so "records must be a [temperature] quantity"
        gives the dimension and not the field. They are tried in declaration order.
        """
        unit = "rad" if dimension == _ANGLE else _unit_for(dimension)
        if unit is None:
            return None
        for name in self.quantity_fields + tuple(self.nested):
            value = Quantity(magnitude=1.0, unit=unit)
            moved = (
                dataclasses.replace(
                    self, fields=dict(self.fields) | {name: value}, pinned=self.pinned | {name}
                )
                if name in self.quantity_fields
                else self._with_quantity_anywhere(name, value)
            )
            if moved is None or name in self.pinned:
                continue
            built = moved.build()
            if built is not None:
                return moved, built
        return None

    def _with_quantity_anywhere(self, field_name: str, value: object) -> _Blueprint | None:
        """This blueprint with the next unpinned Quantity inside sub-record ``field_name``."""
        blueprint = self.nested[field_name]
        for name in blueprint.quantity_fields:
            if name in blueprint.pinned:
                continue
            moved = blueprint._with_quantity(name, value)
            if moved is not None:
                return dataclasses.replace(self, nested=dict(self.nested) | {field_name: moved})
        return None


def _probe_record(module: object, spelled: str) -> tuple[object, _Blueprint] | None:
    """A record the function takes, built from its required fields alone, or ``None``.

    Screens that take declared records — a harness crossing, a surface's ratings, an
    outgassing record — were unbuildable to this probe, so their own guards went
    unexercised. Every optional field is left at its default, which is the record a user
    writes first. ``tuple[Record, ...]`` gets a one-record tuple.
    """
    found = _RECORDS.fullmatch(spelled)
    if found is None:
        return None
    cls = getattr(module, found.group(1) or found.group(2), None)
    return _blueprint(cls, as_tuple=bool(found.group(1)), depth=0)


def _blueprint(cls: object, *, as_tuple: bool, depth: int) -> tuple[object, _Blueprint] | None:
    """`cls` built from its required fields alone, with the blueprint that made it."""
    if not (isinstance(cls, type) and issubclass(cls, BaseModel)):
        return None
    fields, quantities, numbers, nested = {}, [], [], {}
    for field_name, field in cls.model_fields.items():
        if not field.is_required():
            continue
        annotation = field.annotation
        if isinstance(annotation, type) and issubclass(annotation, Enum):
            fields[field_name] = next(iter(annotation))
        elif annotation is str:
            fields[field_name] = "probe"
        elif annotation in (float, int):
            fields[field_name] = annotation(1)
            numbers.append(field_name)
        elif annotation is Quantity:
            fields[field_name] = Quantity(magnitude=1.0, unit="m")
            quantities.append(field_name)
        elif (sub := _sub_blueprint(annotation, depth)) is not None:
            nested[field_name] = sub
        else:
            return None
    blueprint = _Blueprint(
        cls=cls,
        fields=fields,
        quantity_fields=tuple(quantities),
        number_fields=tuple(numbers),
        nested=nested,
        as_tuple=as_tuple,
    )
    built = blueprint.build()
    return None if built is None else (built, blueprint)


def _sub_blueprint(annotation: object, depth: int) -> _Blueprint | None:
    """The blueprint for a required ``tuple[SubRecord, ...]`` field, or ``None``.

    One level only: a record that needs a record that needs a record is a declaration no
    probe should be inventing, and the bound keeps a self-referential model from hanging
    the sweep.
    """
    if depth >= 1 or get_origin(annotation) is not tuple:
        return None
    arguments = get_args(annotation)
    if len(arguments) != 2 or arguments[1] is not Ellipsis:
        return None
    built = _blueprint(arguments[0], as_tuple=False, depth=depth + 1)
    return None if built is None else built[1]


@cache
def _declared_dimensions() -> dict[str, dict[str, str]]:
    """Each analysis module's ``_check(x, "[dimension]", "x")`` calls, by parameter name.

    211 of the 238 modules state the dimension they want in the source, giving 1,795
    (module, parameter) pairs — which is what lets the probe hand a pressure parameter a
    pressure instead of a metre.
    """
    found: dict[str, dict[str, str]] = {}
    for path in sorted(
        pathlib.Path(__file__).resolve().parents[1].glob("src/anvilate/analysis/*.py")
    ):
        wanted = found.setdefault(path.stem, {})
        for node in ast.walk(parsed_source(path)):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)):
                continue
            if len(node.args) < 2:
                continue
            first, second = node.args[0], node.args[1]
            # `"[" in ...`, not `startswith`. A frequency is declared `"1/[time]"` and a
            # `startswith("[")` test skipped every one of them, so those parameters fell
            # back to the default metre and their functions dropped out of the population
            # for a dimension mismatch — the same failure this whole binder exists to fix,
            # one level up.
            if (
                isinstance(first, ast.Name)
                and isinstance(second, ast.Constant)
                and isinstance(second.value, str)
                and "[" in second.value
            ):
                wanted.setdefault(first.id, second.value)
            # An angle is dimensionless to pint, so it has no bracketed dimension to state.
            # A module that reads one through `_radians(x, "x")` is declaring it all the same,
            # and a metre handed to it is refused before any guard the probe is looking for.
            elif node.func.id == "_radians" and isinstance(first, ast.Name):
                wanted.setdefault(first.id, _ANGLE)
    return found


# What a refusal says it wants, in the four shapes the library writes it. Reading the
# complaint and trying again reaches 108 functions that a fixed binding cannot: a Mach cone
# needs M > 1, an absorption coefficient lies in (0, 1), a reliability factor in [0.01, 1).
_ASKS = (
    (
        re.compile(
            r"\b([a-z_][a-z_0-9]{2,})\b[^.;]{0,40}?(?:must (?:lie|be) (?:in|within)|in) "
            r"[\[(]\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*[\])]"
        ),
        lambda m: (m.group(1), (float(m.group(2)) + float(m.group(3))) / 2.0),
    ),
    (
        re.compile(
            r"\b([a-z_][a-z_0-9]{2,})\b[^.;]{0,30}?"
            r"must (?:exceed|be (?:greater|more) than|be above) (-?[\d.]+)"
        ),
        lambda m: (m.group(1), float(m.group(2)) + 1.0),
    ),
    (
        re.compile(r"\b([a-z_][a-z_0-9]{2,})\b[^.;]{0,30}?must be at least (-?[\d.]+)"),
        lambda m: (m.group(1), float(m.group(2))),
    ),
    (
        re.compile(
            r"\b([a-z_][a-z_0-9]{2,})\b[^.;]{0,30}?must be (?:below|less than|under) (-?[\d.]+)"
        ),
        lambda m: (m.group(1), float(m.group(2)) - 0.5),
    ),
)


# Two more shapes the retry can act on. A relational guard names *two* parameters and no
# number ("outer_radius must exceed inner_radius"), and a dimension guard names the
# dimension it wanted, which is the one thing the AST extractor can miss.
_RELATIONS = (
    (
        re.compile(
            r"\b([a-z_][a-z_0-9]{2,})\b[^.;]{0,30}?"
            r"must (?:exceed|be (?:greater|more) than|be above) \b([a-z_][a-z_0-9]{2,})\b"
        ),
        True,
    ),
    (
        re.compile(
            r"\b([a-z_][a-z_0-9]{2,})\b[^.;]{0,40}?must be (?:less than|below|under) (?:the )?"
            r"\b([a-z_][a-z_0-9]{2,})\b"
        ),
        False,
    ),
    (
        re.compile(
            r"\b([a-z_][a-z_0-9]{2,})\b[^.;]{0,50}?and below (?:the )?\b([a-z_][a-z_0-9]{2,})\b"
        ),
        False,
    ),
)
_WANTED_DIMENSION = re.compile(r"\b([a-z_][a-z_0-9]{2,})\b must be an? (\S*\[[^;]*?\S) quantity")
# The parameter named by anvilate.units.rotation's refusal of a bare inverse time. The
# message is one sentence and then the remedy, so the anchor is the remedy: a message
# that merely mentions rpm in passing is not this refusal.
_AMBIGUOUS_SPEED = re.compile(
    r"\b([a-z_][a-z_0-9]{2,})\b was given as .*?cannot tell.*?apart from rad/s", re.S
)


def _which_to_scale(message: str, arguments: dict) -> str | None:
    """The parameter to make ten times larger so a relational guard is satisfied."""
    for pattern, raise_the_first in _RELATIONS:
        found = pattern.search(message)
        if found is None:
            continue
        first, second = found.group(1), found.group(2)
        if first in arguments and second in arguments:
            return first if raise_the_first else second
    return None


def _which_speed_needs_an_angle(message: str) -> str | None:
    """The rotational-speed parameter an ``AmbiguousRotationalSpeedError`` names.

    ``UnitError`` is a ``ValueError``, so this refusal arrived in the handler above and
    none of the three readers there could make anything of it — the function fell out of
    the population with nothing recorded. That silently excluded **38 functions**, the
    whole rotating half of the library: every bearing defect frequency, every flywheel
    stress, the gear mesh frequencies, the pump and motor displacements, the cutting
    speeds. Not one of them was reached by the non-finite, junk, or positivity probes,
    and the gates' own attack — a floor on the population size — cannot see a hole of any
    size, because 1,431 is comfortably over 1,400.

    The refusal names the parameter and says what to pass ("use 'rpm'"), which is the
    same contract the other readers work under: take the refusal at its word.
    """
    found = _AMBIGUOUS_SPEED.search(message)
    return found.group(1) if found else None


def _which_dimension_it_wanted(message: str) -> tuple[str, str] | None:
    """The parameter and the dimension a "must be a [pressure] quantity" refusal names."""
    found = _WANTED_DIMENSION.search(message)
    return (found.group(1), found.group(2)) if found else None


# A bound with a unit on it, which the readers above cannot act on: they return a bare
# number, and the binder substitutes it into the unit the argument already holds. "at most
# 1 inch" set against a metre is still a metre, so the function went on refusing and fell
# out of the population. This reader carries the unit across with the number.
_AT_MOST_WITH_UNIT = re.compile(
    r"\b([a-z_][a-z_0-9]{2,})\b[^.;]{0,30}?must be at most ([\d.]+) ([a-zA-Z_]+)\b"
)

# An interval whose ENDS CARRY A UNIT: "load_position must lie strictly inside the span
# (0, 1 m)". `_ASKS` reads a bare interval and cannot read this one, because the unit sits
# between the upper bound and the closing bracket — so the three simply-supported offset-load
# functions sat outside the probe population on a guard that was telling the binder exactly
# what to pass. The only way past it is a SMALLER value, and no other reader goes down.
_WITHIN_WITH_UNIT = re.compile(
    r"\b([a-z_][a-z_0-9]{2,})\b[^.;]{0,40}?must (?:lie|be)[^.;\[(]{0,40}?"
    r"[\[(]\s*(-?[\d.]+)\s*,\s*(-?[\d.]+)\s*([a-zA-Z_]+)\s*[\])]"
)


def _where_in_the_interval_it_wants(message: str) -> tuple[str, float, str] | None:
    """The parameter, a value inside the interval a refusal names, and its unit."""
    found = _WITHIN_WITH_UNIT.search(message)
    if found is None:
        return None
    middle = (float(found.group(2)) + float(found.group(3))) / 2.0
    return found.group(1), middle, found.group(4)


def _what_it_asked_for_with_a_unit(message: str) -> tuple[str, float, str] | None:
    """The parameter, value and unit a refusal naming a unit-bearing upper bound states."""
    found = _AT_MOST_WITH_UNIT.search(message)
    return (found.group(1), float(found.group(2)), found.group(3)) if found else None


def _what_it_asked_for(message: str) -> tuple[str, float] | None:
    """The parameter a refusal names and a value that would satisfy it, or ``None``."""
    for pattern, pick in _ASKS:
        found = pattern.search(message)
        if found is not None:
            return pick(found)
    return None


@cache
def _uniformly_callable() -> list[tuple[str, object, dict]]:
    """Every public analysis function that accepts a call built from its own declarations.

    **Every `Quantity` gets a quantity of the dimension the function asks for.** Binding
    them all to one metre — which is what this did — meant a pressure parameter failed on
    dimension and the function never ran, so the probes below entered 289 functions out of
    1,673. Reading the dimension out of each module's own `_check` calls reaches 1,083, and
    the 23 further defects that widening found are in the commit that made it.

    A function that still refuses refuses for a reason of its own and says nothing about a
    poisoned input, so it is not in the population.
    """
    found = []
    for info in pkgutil.iter_modules(analysis.__path__):
        if info.name.startswith("_"):
            continue
        module = importlib.import_module(f"anvilate.analysis.{info.name}")
        for name in getattr(module, "__all__", ()):
            function = getattr(module, name, None)
            if not inspect.isfunction(function):
                continue
            parameters = list(inspect.signature(function).parameters.values())
            if any(p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD) for p in parameters):
                continue
            # Two counts, because neither dominates: a Geneva mechanism needs at least three
            # slots and refuses 2, while four other functions want a count of 2 and refuse
            # 3. Taking whichever binds reaches 289 functions where either alone reaches
            # 284 or 285 — and a guard outside the population is a guard this gate cannot
            # see, which is how the Geneva slot check was added without being exercised.
            wanted = _declared_dimensions().get(info.name, {})
            for count in (2, 3):
                arguments, bindable = {}, True
                blueprints: dict[str, _Blueprint] = {}
                for parameter in parameters:
                    annotation = parameter.annotation
                    spelled = (
                        annotation
                        if isinstance(annotation, str)
                        else getattr(annotation, "__name__", "")
                    )
                    if spelled == "Quantity":
                        dimension = wanted.get(parameter.name, "[length]")
                        unit = "rad" if dimension == _ANGLE else _unit_for(dimension) or "m"
                        value = Quantity(magnitude=1.0, unit=unit)
                    elif spelled == "str" and parameter.name == "name":
                        # A scorecard's display label: any text is a valid one, and leaving
                        # it unbound kept every scorecard out of the probe population.
                        value = "probe"
                    elif (
                        sequence := _probe_sequence(spelled, wanted.get(parameter.name), count)
                    ) is not None:
                        value = sequence
                    elif (record := _probe_record(module, spelled)) is not None:
                        value, blueprints[parameter.name] = record
                    elif isinstance(member := getattr(module, spelled, None), type) and issubclass(
                        member, Enum
                    ):
                        # A required choice is a declaration too; its first member is the one
                        # a user meets first. Unbound, every function taking an enum — a
                        # loading case, a tightening method, a section family — stood outside
                        # every probe.
                        value = next(iter(member))
                    else:
                        # A required flag is a declared fact, and False is the one a user
                        # states first; leaving it unbound kept its function out.
                        value = {"float": 1.0, "int": count, "bool": False}.get(spelled)
                    if value is not None:
                        arguments[parameter.name] = value
                    elif parameter.default is inspect.Parameter.empty:
                        bindable = False
                        break
                if not bindable or not arguments:
                    continue
                # Six attempts, each one taking the refusal at its word. A guard that names
                # its interval is telling the probe what to pass, and a fixed binding cannot
                # satisfy "M > 1" and "0 < alpha < 1" with the same number.
                for _attempt in range(8):
                    try:
                        function(**arguments)
                    except ValueError as refused:
                        message = str(refused)
                        asked = _what_it_asked_for(message)
                        if asked is not None and asked[0] in arguments:
                            target, number = asked
                            held = arguments[target]
                            arguments[target] = (
                                Quantity(magnitude=number, unit=held.unit)
                                if isinstance(held, Quantity)
                                else number
                            )
                            continue
                        bounded = _what_it_asked_for_with_a_unit(message)
                        if bounded is not None and bounded[0] in arguments:
                            target, number, unit = bounded
                            arguments[target] = Quantity(magnitude=number, unit=unit)
                            continue
                        inside = _where_in_the_interval_it_wants(message)
                        if inside is not None and inside[0] in arguments:
                            target, number, unit = inside
                            arguments[target] = Quantity(magnitude=number, unit=unit)
                            continue
                        spinning = _which_speed_needs_an_angle(message)
                        if spinning is not None and spinning in arguments:
                            arguments[spinning] = Quantity(magnitude=100.0, unit="rpm")
                            continue
                        wanted_dimension = _which_dimension_it_wanted(message)
                        if wanted_dimension is not None and wanted_dimension[0] in blueprints:
                            # The argument is a RECORD, so the dimension belongs to one of
                            # its fields. Replacing the record with a quantity would answer
                            # the message and destroy the call.
                            target, dimension = wanted_dimension
                            again = blueprints[target].rebuilt(dimension)
                            if again is None:
                                break
                            blueprints[target], arguments[target] = again
                            continue
                        if wanted_dimension is not None and wanted_dimension[0] in arguments:
                            target, dimension = wanted_dimension
                            unit = _unit_for(dimension)
                            if unit is None:
                                break
                            arguments[target] = Quantity(magnitude=1.0, unit=unit)
                            continue
                        scale = _which_to_scale(message, arguments)
                        if scale is None:
                            break
                        held = arguments[scale]
                        bigger = (held.magnitude if isinstance(held, Quantity) else held) * 10.0
                        arguments[scale] = (
                            Quantity(magnitude=bigger, unit=held.unit)
                            if isinstance(held, Quantity)
                            else bigger
                        )
                        continue
                    except Exception:  # noqa: BLE001 - a refusal is not this gate's subject
                        break
                    found.append((f"{info.name}.{name}", function, arguments))
                    break
                else:
                    continue
                break
    return found


def test_no_analysis_function_answers_a_non_finite_input_with_a_number_or_a_crash():
    """Every comparison with NaN is False, so `if x < 0: raise` is a no-op against one.

    That is not a curiosity — it is the defect `units.require_finite` was written for, and
    seventeen public functions still had it. The worst were the four `is_self_locking`
    predicates: `short_shoe_is_self_locking(friction_coefficient=nan)` came back **False**,
    a definite statement that a brake does not grab, about a friction coefficient nobody
    supplied. `is_grashof` said False the same way, and
    `service_class_for_cycles(load_cycles=nan)` matched no band and hit a bare
    `AssertionError` — a refusal `python -O` deletes.

    Two more were the `1.0 ** nan == 1.0` trap, where the NaN disappears rather than
    propagating: a tackle's mechanical advantage came back as the frictionless part count,
    and a building's fundamental period as exactly one second.

    Propagating a NaN out is fine — the caller's own guard sees it. Answering with a finite
    number or a bool is not.
    """
    population = _uniformly_callable()
    # Attack the gate: a binder that stopped reaching these would report nothing wrong.
    assert len(population) >= 1400, f"the probe reached only {len(population)} functions"

    answered, crashed = [], []
    probes = 0
    for label, function, arguments in population:
        for name, value in arguments.items():
            probes += 1
            for spelled, number in (
                ("nan", float("nan")),
                # The infinities crash rather than lie, and they crash with the wrong type:
                # a count validator's `int(count)` runs *before* the check that would have
                # refused it in words, so `int(inf)` raised `OverflowError` — which is not
                # the ValueError these functions document. Nine validators had that order.
                ("+inf", float("inf")),
                ("-inf", float("-inf")),
            ):
                # In the parameter's OWN unit. Poisoning every quantity with a *metre*
                # meant a pressure or a viscosity was refused for a dimension mismatch —
                # a ValueError, which this loop treats as the guard working — so the whole
                # widened population reported clean while the crashes were still there.
                poison = (
                    Quantity(magnitude=number, unit=value.unit)
                    if isinstance(value, Quantity)
                    else number
                )
                try:
                    result = function(**{**arguments, name: poison})
                except ValueError:
                    continue
                except Exception as unexpected:  # noqa: BLE001 - the type is the finding
                    crashed.append(f"{label}({name}={spelled}) raised {type(unexpected).__name__}")
                    continue
                if spelled != "nan":
                    # An infinity may legitimately have a finite limit — an infinite
                    # wavelength really does give zero path loss — so only the NaN case
                    # asks what came back.
                    continue
                magnitude = result.magnitude if isinstance(result, Quantity) else result
                if isinstance(magnitude, bool) or (
                    isinstance(magnitude, (int, float)) and math.isfinite(magnitude)
                ):
                    answered.append(f"{label}({name}=nan) -> {result}")

    assert probes >= 4000, f"only {probes} non-finite probes were made"
    assert crashed == [], f"a NaN reached these as something other than a refusal: {crashed}"
    assert answered == [], (
        "these answered a NaN with a definite value; the guard is a comparison and every "
        f"comparison with NaN is False: {answered}"
    )


def _refused_baseline(function) -> dict | None:
    """A call the function refuses for a reason of its own, not for a wrong dimension.

    Starts every quantity as a metre and, while a refusal names one parameter as the
    wrong kind of quantity, moves that parameter to its next candidate unit. It stops at
    the first refusal that is about something else: that call is dimensionally right and
    refused on the function's own terms, which is exactly the call a poison should not
    be able to talk its way past.
    """
    from anvilate.refusal import RefusalError
    from test_guard_sweep import _CANDIDATE_UNITS

    arguments: dict = {}
    quantities: list[str] = []
    for parameter in inspect.signature(function).parameters.values():
        if parameter.default is not inspect.Parameter.empty:
            continue
        if parameter.kind in (parameter.VAR_POSITIONAL, parameter.VAR_KEYWORD):
            return None
        if parameter.annotation in ("Quantity", "Quantity | None"):
            quantities.append(parameter.name)
            arguments[parameter.name] = Quantity(magnitude=1.0, unit="m")
        elif parameter.annotation in ("float", "int"):
            arguments[parameter.name] = 1.0 if parameter.annotation == "float" else 2
        elif parameter.annotation == "str":
            arguments[parameter.name] = "probe"
        else:
            return None
    tried = dict.fromkeys(quantities, 0)
    for _ in range(len(quantities) * len(_CANDIDATE_UNITS) + 1):
        try:
            function(**arguments)
        except RefusalError as refusal:
            named = re.findall(r"\w+", " ".join(r.subject for r in refusal.remedies))
            if not (
                len(named) == 1
                and named[0] in tried
                and re.search(r"quantity|dimension|\[", str(refusal))
            ):
                return arguments
            tried[named[0]] += 1
            if tried[named[0]] >= len(_CANDIDATE_UNITS):
                return None
            arguments[named[0]] = Quantity(magnitude=1.0, unit=_CANDIDATE_UNITS[tried[named[0]]])
        except Exception:  # noqa: BLE001 - a function this cannot bind is left out
            return None
        else:
            return None  # it accepted: the binder above already covers it
    return None


def test_a_function_the_binder_cannot_call_still_refuses_a_non_finite_input():
    """The gate above reaches only the functions that accept a uniform call, and a NaN
    is most dangerous exactly where that call is refused: the refusal is a comparison,
    and every comparison with NaN is False. `siegert_dry_flue_gas_loss` refused an
    all-ones call (the flue no hotter than the air), so no gate ever poisoned it, and a
    NaN flue temperature walked past that same ordering check into a NaN loss.
    `nds_combined_bending_compression` did the same through its `<= 0` checks.

    Here the baseline is a call the function refuses on its own terms, so the bar is
    higher than above: with one argument poisoned it must STILL refuse. Anything it
    returns came through the gap the poison opened.
    """
    bound = {label for label, *_ in _uniformly_callable()}
    leaks: list[str] = []
    probed = 0
    for name in sorted(analysis.__all__):
        function = getattr(analysis, name)
        if not inspect.isfunction(function):
            continue
        label = f"{function.__module__.rsplit('.', 1)[-1]}.{name}"
        if label in bound:
            continue
        arguments = _refused_baseline(function)
        if arguments is None:
            continue
        probed += 1
        for argument, value in arguments.items():
            if isinstance(value, bool) or not isinstance(value, (Quantity, float, int)):
                continue
            for number in (float("nan"), float("inf"), float("-inf")):
                poison = (
                    Quantity(magnitude=number, unit=value.unit)
                    if isinstance(value, Quantity)
                    else number
                )
                try:
                    result = function(**{**arguments, argument: poison})
                except Exception:  # noqa: BLE001 - any refusal, or a crash the gate above owns
                    continue
                leaks.append(f"{label}({argument}={number}) -> {result}")
    # Attack the gate: a builder that stopped binding would report nothing wrong.
    assert probed >= 150, f"only {probed} refused-baseline functions were probed"
    assert leaks == [], f"a non-finite argument got past a refusal: {leaks}"


def test_no_analysis_function_answers_junk_with_pythons_own_attribute_error():
    """`None`, a string and a list where a number belongs.

    A `TypeError` is a fair answer to a type violation — it is what the violation *is*, and
    Python raises it before the body runs for most of these. An `AttributeError` is not: it
    means the function reached into whatever it was handed, which tells a caller nothing
    about their input and reads like a bug in this library rather than in their call.

    Two functions did. Both had the `isinstance(..., Quantity)` check for one parameter and
    not for the neighbour beside it: `seismic_load_effect` checked `horizontal_effect` on
    the line above and then called `.has_dimension` on an unchecked `dead_load_effect`, and
    `standard_uncertainty_of_mean` went straight to `.to(...)` in a module that does the
    check everywhere else.

    **The junk has to be junk for the parameter it is handed to.** `[1.0]` was junk for
    every parameter here while every parameter held one thing. Once the binder reached
    `Sequence[float]`, five functions "answered junk" by correctly answering a list of one
    level — a valid input wearing the detector's label. A sequence parameter gets a junk
    ELEMENT instead, which is the mistake that shape actually invites: a `None` or a piece
    of text among the numbers, where the function reads the list and not its contents.
    """
    population = _uniformly_callable()
    assert len(population) >= 1400, f"the probe reached only {len(population)} functions"

    leaked, probes = [], 0
    for label, function, arguments in population:
        for name in arguments:
            held = arguments[name]
            # A parameter already holding several things is not surprised by a list.
            sequence = isinstance(held, tuple) and not isinstance(held, str)
            poisons = (
                (("None", [None]), ("str", ["12 mm"]), ("list", [[1.0]]))
                if sequence
                else (("None", None), ("str", "12 mm"), ("list", [1.0]))
            )
            for spelled, junk in poisons:
                if spelled == "str" and isinstance(held, str):
                    continue  # a text parameter — a scorecard's label — takes any string
                probes += 1
                try:
                    function(**{**arguments, name: junk})
                except (ValueError, TypeError):
                    continue
                except Exception as unexpected:  # noqa: BLE001 - the type is the finding
                    leaked.append(f"{label}({name}={spelled}) raised {type(unexpected).__name__}")
                    continue
                leaked.append(f"{label}({name}={spelled}) returned a value")

    assert probes >= 4000, f"only {probes} junk probes were made"
    assert leaked == [], (
        "these answered ordinary junk with something other than a ValueError or a "
        f"TypeError: {leaked}"
    )


def test_the_contributing_pages_non_finite_promise_is_the_gates_own():
    """The page tells a contributor the whole surface refuses a NaN, and quotes three
    numbers doing it: how many functions the gate binds, and how many modules carry each of
    the two helpers that call `require_finite` for them.

    Every one of those moves the moment the binder reaches further or a module changes its
    helper, and a contributor reading a stale number would size the guarantee wrong. The
    named test has to exist too — a page pointing at a gate that was renamed is worse than a
    page pointing at none.
    """
    page = " ".join(
        (pathlib.Path(__file__).resolve().parents[1] / "docs" / "contributing-analysis.md")
        .read_text(encoding="utf-8")
        .split()
    )

    named = re.search(r"held by `(test_[a-z_]+)`", page)
    assert named is not None, "the non-finite section no longer names the gate that holds it"
    # Every test the page names, not only the first: the section grew a second gate — the
    # one holding the COVERAGE — and a regex that reads one name cannot see the other go
    # stale. Both of these live in this module; a name from elsewhere belongs to its own
    # page's gate, so this is scoped to the ones this file owns.
    quoted = {
        name
        for name in re.findall(r"`(test_[a-z_]+)`", page)
        if name.startswith("test_the_probe") or name == named.group(1)
    }
    assert len(quoted) >= 2, f"the section names only {sorted(quoted)}"
    missing = sorted(name for name in quoted if name not in globals())
    assert not missing, f"named on the page and does not exist: {missing}"

    bound = re.search(r"binds ([\d,]+) of the library's ([\d,]+) public functions", page)
    assert bound is not None, "the section's function counts have moved"
    reached, total = (int(n.replace(",", "")) for n in bound.groups())
    assert reached == len(_uniformly_callable()), (
        f"the page says the gate binds {reached:,} functions; it binds "
        f"{len(_uniformly_callable()):,}"
    )

    public = sum(
        1
        for info in pkgutil.iter_modules(analysis.__path__)
        if not info.name.startswith("_")
        for name in getattr(
            importlib.import_module(f"anvilate.analysis.{info.name}"), "__all__", ()
        )
        if inspect.isfunction(
            getattr(importlib.import_module(f"anvilate.analysis.{info.name}"), name, None)
        )
    )
    assert total == public, f"the page says {total:,} public functions; there are {public:,}"

    # The page also states the difference in words — "the remaining 266 are not exempt" —
    # and a number a reader can arrive at by subtraction is still a number nothing holds.
    remaining = re.search(r"remaining ([\d,]+) are not exempt", page)
    assert remaining is not None, "the section no longer states how many it does not reach"
    assert int(remaining.group(1).replace(",", "")) == public - reached, (
        f"the page says {remaining.group(1)} functions are unreached; {public - reached:,} are"
    )

    helpers = re.search(r"`_require` \((\d+) modules\) and `_check` \((\d+)\)", page)
    assert helpers is not None, "the helper counts on the page have moved"
    counted = {"_require": 0, "_check": 0}
    for path in sorted(
        pathlib.Path(__file__).resolve().parents[1].glob("src/anvilate/analysis/*.py")
    ):
        for node in parsed_source(path).body:
            if isinstance(node, ast.FunctionDef) and node.name in counted:
                if "require_finite" in ast.unparse(node):
                    counted[node.name] += 1
    assert (int(helpers.group(1)), int(helpers.group(2))) == (
        counted["_require"],
        counted["_check"],
    ), f"the page says {helpers.groups()} modules; the tree has {tuple(counted.values())}"


# --- one physical constant, seventy-six declarations ----------------------------------------

# The SI value of each constant this library writes down. Nine of the thirteen are *exactly*
# defined by the 2019 SI redefinition — the speed of light, Planck, Boltzmann, elementary
# charge, Avogadro, the gas constant that follows from k·N_A, and standard gravity, which is
# a defined conventional value rather than a measurement. The other three are CODATA 2018.
_SI_VALUE = {
    "AVOGADRO": 6.02214076e23,
    "BOLTZMANN": 1.380649e-23,
    "ELEMENTARY_CHARGE": 1.602176634e-19,
    "GAS_CONSTANT": 8.314462618,
    "GRAVITY": 9.80665,
    "PLANCK": 6.62607015e-34,
    "PLANCK_CONSTANT": 6.62607015e-34,
    "SPEED_OF_LIGHT": 299792458.0,
    "STANDARD_GRAVITY": 9.80665,
    "STEFAN_BOLTZMANN": 5.670374419e-8,
    "UNIVERSAL_GAS_CONSTANT": 8.314462618,
    "VACUUM_PERMEABILITY": 1.25663706212e-6,
    "VACUUM_PERMITTIVITY": 8.8541878128e-12,
}

# Suffixes a module may put on the name to say which units it holds the value in.
_UNIT_SUFFIX = re.compile(
    r"_(?:M_PER_S2|M_PER_S|J_PER_K|J_S|F_PER_M|PER_MOL|W_PER_M2_K4|C|K|PA|W)$"
)


def test_every_copy_of_a_physical_constant_is_the_si_value():
    """Standard gravity is written down in 26 modules and the speed of light in 11.

    Nothing holds them equal. There is no canonical definition to import — the one the
    tests reach for, `dynamics.STANDARD_GRAVITY`, is simply one of the copies — so a module
    that quietly acquired 9.81 would be caught only where that module's own numbers are
    pinned, and in a module whose results are checked against its own constant, not at all.

    This does not ask them to agree with each other, which two matching typos would satisfy.
    It asks each to be the value SI publishes.
    """
    declarations = []
    for path in sorted(pathlib.Path(__file__).resolve().parents[1].glob("src/anvilate/**/*.py")):
        for node in parsed_source(path).body:
            if not isinstance(node, ast.Assign) or len(node.targets) != 1:
                continue
            target = node.targets[0]
            if not (isinstance(target, ast.Name) and target.id.isupper()):
                continue
            value = node.value
            if not (
                isinstance(value, ast.Constant)
                and isinstance(value.value, (int, float))
                and not isinstance(value.value, bool)
            ):
                continue
            name = _UNIT_SUFFIX.sub("", target.id.lstrip("_"))
            if name in _SI_VALUE:
                declarations.append((path.name, target.id, name, float(value.value)))

    # Attack the gate: a scan that stopped matching would report nothing wrong, and the
    # names are the only thing it keys on.
    assert len(declarations) >= 70, f"the scan found only {len(declarations)} declarations"
    assert len({name for _f, _t, name, _v in declarations}) >= 12, "it found few distinct constants"

    wrong = [
        f"{module}: {spelled} = {held!r}, SI says {_SI_VALUE[name]!r}"
        for module, spelled, name, held in declarations
        if held != _SI_VALUE[name]
    ]
    assert wrong == [], f"these are not the SI value: {wrong}"


def _names_an_angle(value: object) -> bool:
    """Whether a bound argument is a rotational speed the rotation guard would accept.

    Asked of the library rather than spelled here: the first draft matched the substring
    "rev", and `Quantity(unit="rpm").unit` is "rpm" — no "rev" in it — so the marker read
    zero while the reader was working perfectly. The unit the binder passes is an
    implementation choice (rpm today, rad/s or turn/s are as valid), and what this is
    actually asserting is that the argument got past the ambiguous-speed refusal.
    """
    if not isinstance(value, Quantity) or not value.has_dimension("1/[time]"):
        return False
    try:
        angular_speed_rad_per_s(value, name="probe")
    except UnitError:
        return False
    return True


def test_the_probe_population_covers_the_share_of_the_surface_it_claims_to():
    """A floor on the SHARE of the public surface, and a census of what is left out.

    Each of the three probe gates above attacks itself with a floor on the population
    size. A floor on an absolute count cannot see a hole. Thirty-eight functions — the
    whole rotating half of the library, every bearing defect frequency, every flywheel
    stress, the gear mesh frequencies, the pump and motor displacements, the cutting
    speeds — sat outside the population because ``UnitError`` is a ``ValueError``, so the
    ambiguous-rotational-speed refusal arrived in the binder's handler and none of its
    three message-readers could make anything of it. The function fell out with nothing
    recorded, and 1,431 is comfortably over the floor of 1,400.

    So the coverage is stated as a fraction, the exclusions are censused by cause, and
    the reader added for that refusal has to still be doing something: a regex that
    stopped matching would put those 38 back outside every probe and every count here
    would go on passing. The first draft of it silently matched nothing — it required two
    spaces where the message has one — and the whole file stayed green.
    """
    population = _uniformly_callable()
    reached = {label for label, _, _ in population}

    surface = []
    for info in pkgutil.iter_modules(analysis.__path__):
        if info.name.startswith("_"):
            continue
        module = importlib.import_module(f"anvilate.analysis.{info.name}")
        for name in getattr(module, "__all__", ()):
            if inspect.isfunction(getattr(module, name, None)):
                surface.append(f"{info.name}.{name}")

    assert len(surface) >= 1700, f"the surface scan found only {len(surface)} functions"
    share = len(reached) / len(surface)
    # 0.840 -> 0.839 on 2026-11-15, for one function and with its cause:
    # `anchor_pattern_demand` takes a sequence of `AnchorPosition`, and the binder builds a
    # ONE-record tuple (see `_probe_record`). The function refuses fewer than two anchors —
    # one anchor resists no moment about any axis through it — so even built, it falls out
    # of the population on its own guard rather than on the binder's reach. Its inputs are
    # each refused non-finite and by name in tests/test_anchorage.py. Lower this again only
    # with the same kind of reason written here.
    # 0.839 -> 0.841 on 2026-11-26: the nonstructural-component force module's five
    # quantity-and-number functions are all reached, including the two that take
    # TabulatedCoefficient models — the binder builds those. A reader that only ever
    # ratchets down is a reader that stops being a claim about the surface.
    # 0.841 -> 0.839 on 2026-11-26, for three functions and with their cause: the EN 1993
    # beam-column module's `interaction_factor_kyy`, `interaction_factor_kzy` and
    # `hollow_section_kzy_allowance` each take an enum-typed REQUIRED parameter — the
    # interaction method, the torsional susceptibility, the section class — and the binder
    # builds a call out of numbers and quantities, not out of enum members. These are not
    # incidental signatures that could be widened to suit the probe: EN 1993-1-1 gives two
    # alternative sets of interaction factors that disagree, so which one applies is a
    # declaration with no default, and that declaration is the reason the module exists.
    # Their non-finite inputs are each refused by name in tests/test_en1993_interaction.py
    # (`test_a_non_finite_input_refuses_rather_than_poisoning_a_utilisation`). Lower this
    # again only with the same kind of reason written here.
    # 0.839 -> 0.838 on 2026-11-26, for the EN 1993-1-8 bolt module and with the same cause
    # as the line above it: ten of its thirteen functions take an enum-typed REQUIRED
    # parameter — the bolt class, the category, the friction class, the hole type, the shear
    # plane, the bolt position. Every one of those is a DECLARATION the standard itself
    # demands: a connection has no resistance until its category is named, and a slip factor
    # belongs to a surface preparation that nothing in a bolt can imply. Widening these
    # signatures so the binder could reach them would delete the module's whole point. Their
    # non-finite inputs are refused by name in tests/test_en1993_bolts.py.
    # 0.838 -> 0.837 on 2026-12-01, for two functions and the same cause as the 2026-11-26
    # line above: the EN 1993 beam-column module gained the biaxial factors
    # `interaction_factor_kzz` and `interaction_factor_kyz`, each taking the same enum-typed
    # REQUIRED declarations — the section class and the interaction method — that the binder
    # builds no call out of. These are the module's reason to exist, not incidental, exactly
    # as k_yy and k_zy before them. Their non-finite inputs are refused by name in
    # tests/test_en1993_interaction.py (the same non-finite test as k_yy).
    # 0.837 -> 0.834 on 2026-12-07, for six of the lug module's seven functions and with
    # their cause: four of them take a `LugChartValue` — a coefficient read off a design
    # curve, carrying the abscissa it was read at — and the screen refuses one read at any
    # ratio but this lug's own, which is the point of the model and not a signature that
    # could be widened. The probe builds the record but cannot know the ratio to read it
    # at, so the call never succeeds and the function stays out of the population. The
    # other two take a `LugAllowable`, which another of these functions produces. Every
    # one of their non-finite inputs is refused by name in tests/test_lugs.py.
    # 0.834 -> 0.833 on 2026-12-07, for two of the concrete anchorage module's shear
    # additions and the same cause as the lug line above it: `pry_out_shear_resistance`
    # takes a `ConcreteAnchorResistance` as its `cone`, because ETAG 001 Annex C (5.6)
    # reads pry-out off the tension cone and nothing else, and
    # `concrete_anchor_interaction_scorecard` takes two tuples of them, one per load
    # direction. Both are produced by other functions in the same module, so the probe has
    # nothing to bind them to. The third addition, `concrete_edge_shear_resistance`, takes
    # quantities and is in the population. Every non-finite input of all three is refused
    # by name in tests/test_concrete_anchorage.py.
    assert share >= 0.833, (
        f"the probes reach {len(reached):,} of {len(surface):,} public analysis functions "
        f"({share:.1%}); the gates above are written as claims about the whole surface, so "
        "a drop here is a claim quietly narrowing"
    )

    # The exclusions by cause. `unbuildable` is a signature the binder cannot make a call
    # out of at all — a Sequence, a model, a string discriminator — and is decided by
    # reading the signature rather than by counting. `unpersuaded` is the bucket the
    # rotational-speed hole lived in: a call the binder CAN build and a guard it could not
    # talk its way past. That one is capped, and the cap only ever ratchets down.
    # `text_readers` take nothing but text: a declaration's JSON, a web page's dispersion
    # formula. Their numbers arrive inside that text, where no poison value the probes bind
    # can reach, so each one's own tests have to put NaN and infinity inside the text.
    unbuildable, unpersuaded, text_readers = [], [], []
    for label in sorted(set(surface) - reached):
        module_name, function_name = label.split(".", 1)
        module = importlib.import_module(f"anvilate.analysis.{module_name}")
        parameters = list(inspect.signature(getattr(module, function_name)).parameters.values())
        if any(p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD) for p in parameters):
            unbuildable.append(label)
            continue
        # A function with NO parameters is in none of these buckets. `all()` over an empty
        # sequence is True, so without this it falls into `text_readers` — "reads everything
        # from text" said of a function that reads nothing at all, and the fix a reader would
        # then be told to make is a test putting a NaN inside text there is none of. The
        # vacuous path went unexercised until the first such function existed
        # (`en1993_resistance.recommended_annex`, which returns a bundled constant), which is
        # why it is only being closed now. Such a function has no input to poison, so the
        # non-finite probes have nothing to say about it.
        if not parameters:
            continue
        if all(
            str(p.annotation).replace(" | None", "") in ("str", "<class 'str'>") for p in parameters
        ):
            text_readers.append(label)
            continue
        exotic = [
            p
            for p in parameters
            if p.default is inspect.Parameter.empty
            and (
                p.annotation
                if isinstance(p.annotation, str)
                else getattr(p.annotation, "__name__", "")
            )
            not in ("Quantity", "float", "int")
            and not (p.name == "name" and p.annotation in ("str", str))
        ]
        (unbuildable if exotic else unpersuaded).append(label)

    # 190 -> 191 on 2026-12-01: `i_section_minor_axis_plastic_section_modulus` joins its
    # strong-axis sibling `i_section_plastic_section_modulus` here. Both refuse an all-ones
    # call on the same geometric guard — flanges cannot be thicker than half the depth
    # (2·t_f < h) and the web cannot be wider than the flange — which is correct, not a hole:
    # a section with those proportions is not an I-section. Its non-finite inputs are refused
    # by `_require` and exercised in tests/test_analysis.py. Raise this only with such a cause.
    # 191 -> 192 on 2026-12-12: `turbine_polytropic_efficiency` now refuses an efficiency
    # above 1, and every stage the binder can form (temperatures a decade apart) is past the
    # reversible limit, so it is correct, not a hole. Its non-finite inputs are refused by
    # `require_finite` and `_check`, exercised in tests/test_domain_guards.py.
    assert len(unpersuaded) <= 192, (
        f"{len(unpersuaded)} functions take an all-quantity/number call the binder can "
        "build and still refuse it — the bucket the rotational-speed hole was in. Teach "
        f"the binder to read the new refusal rather than raising this cap: {unpersuaded[:10]}"
    )
    assert len(text_readers) <= 2, (
        f"{len(text_readers)} functions read everything from text ({text_readers}); a new one "
        "has to show in its own tests that a NaN or an infinity inside the text is refused, "
        "and then raise this with that test named"
    )
    # 80 -> 97 on 2026-10-17. The structural hand methods added functions that take ply
    # models, preload bounds, fastener patterns, panels, curves and load histories; each
    # module's own tests refuse NaN and infinity inside those (tests/test_laminate.py,
    # test_preloaded_joint.py, test_fastener_group.py, test_sandwich.py, test_plasticity.py,
    # test_random_vibration.py, test_rainflow.py, test_duty_cycle.py). The same day the
    # binder learned to bind an enum parameter to its first member, which brought seven
    # functions back inside the probes and found two real defects (an AttributeError on a
    # NaN BTH-1 category, and an aluminium edge support whose `else` accepted `None`).
    # 97 -> 98: o_ring_seal_screen takes its limits' source as text; tests/test_o_ring_seal.py
    # refuses a NaN or infinite expansion coefficient and a non-temperature extreme.
    # 98 -> 99: embedding_preload_loss takes its source as text; tests/test_preloaded_joint.py
    # refuses a NaN embedding.
    # 99 -> 100: retention_after_creep takes creep records; tests/test_plastic_retention.py
    # refuses NaN hours.
    # 100 -> 101: dowel_yield_capacity takes a DowelConnection; every field of it is
    # refused non-finite in tests/test_dowel_yield.py
    # (test_no_field_of_a_connection_takes_a_non_finite_value).
    # 101 -> 102: anchor_pattern_demand takes a sequence of AnchorPosition; each of its
    # own inputs is refused non-finite in tests/test_anchorage.py
    # (test_each_force_input_is_refused_by_name, test_an_anchor_position_is_a_pair_of_
    # finite_lengths).
    # 102 -> 103: governing_anchor_direction sweeps the same pattern, so it takes the same
    # sequence of AnchorPosition and is refused for the same reason.
    # 103 -> 104: governing_lateral_load_case takes a sequence of LateralLoadCase, and the
    # comparison it makes is a `max` — which drops a NaN candidate rather than propagating
    # it, so an unguarded force would have made the governing case silently the wrong one.
    # Every field of a case is refused non-finite in tests/test_nonstructural_seismic.py
    # (test_no_field_of_a_load_case_takes_a_non_finite_value), and
    # test_a_governing_case_is_chosen_even_though_max_drops_a_nan states that the
    # constructor is the only route to the comparison.
    # 104 -> 105: en1993_resistance.bending_resistance takes a SectionClass, and the
    # modulus each class needs is a DEFAULTED parameter — so a bound call arrives with every
    # modulus None and is refused before any value is examined, which is the behaviour
    # clause 6.2.5(2) asks for (one class, one modulus) and not something to relax for the
    # binder. Each of its three inputs is refused non-finite in
    # tests/test_en1993_resistance.py
    # (test_no_input_of_the_bending_resistance_takes_a_non_finite_value), and
    # test_a_bound_call_with_no_modulus_is_refused_rather_than_answered pins the reason the
    # binder cannot reach it.
    # 105 -> 106: anchorage.frame_anchor_demand takes a Frame and a FrameSolution, the same
    # shape as anchor_pattern_demand's sequence of AnchorPosition two entries above. Every
    # component of every reaction it reads is refused non-finite BY NAME in
    # tests/test_anchorage.py (test_a_non_finite_reaction_is_refused_by_name), and that guard
    # exists because `max(0.0, -nan)` returns 0,0 rather than a NaN — asserted beside it in
    # test_max_really_does_drop_a_nan_which_is_why_that_guard_exists.
    # Raise this only with the test that refuses the new function's non-finite input named.
    # 106 -> 109: the EN 1993 beam-column module's three interaction-factor functions each
    # take an enum-typed required parameter. EN 1993-1-1 gives two alternative sets of these
    # factors which disagree with each other, and Annex B reads a different table depending
    # on whether the member is susceptible to torsional deformation — so the method and the
    # susceptibility are declarations with no default, and a signature that let the binder
    # omit them would be a worse module with a better number here.
    # 109 -> 119: the EN 1993-1-8 bolt module's ten enum-taking functions, for the reason
    # given at the share floor above.
    # 119 -> 120: the lug module's six functions that take something the binder cannot
    # construct — a `LugChartValue` (a coefficient read off a design curve, which the screen
    # refuses unless it was read at this lug's own ratio), a `LugAllowable` that another of
    # them produces, or the four areas around the hole as a tuple. Each is a declaration the
    # method cannot default: AFFDL-TR-69-42 plots K, K_n and K_tru rather than tabulating
    # them. Every quantity and number input of all seven is refused non-finite by name in
    # tests/test_lugs.py (test_no_input_of_a_lug_screen_takes_a_non_finite_value), and the
    # chart record's own fields in the test beside it.
    # 120 -> 121: concrete_anchor_scorecard, whose `resistances` is the tuple of
    # concrete failures another function in the module produces. ETAG 001 Annex C screens a
    # demand against each failure in turn and the smallest governs, so a signature taking
    # one resistance would be a screen that cannot report which failure governed. Its own
    # inputs, and every input of the other three functions in the module, are refused
    # non-finite by name in tests/test_concrete_anchorage.py
    # (test_no_input_of_a_concrete_anchor_screen_takes_a_non_finite_value).
    # 121 -> 123: the same module's shear half. `pry_out_shear_resistance` takes the
    # tension cone itself, because Annex C (5.6) multiplies N_Rk,c and defines pry-out no
    # other way, and `concrete_anchor_interaction_scorecard` takes a tuple of resistances
    # per load direction, because (5.9) is an interaction between the two governing
    # failures and has no meaning given one number. Both are produced by other functions
    # in the module. Their own quantity inputs, and those of
    # `concrete_edge_shear_resistance` which the binder does reach, are refused non-finite
    # by name in tests/test_concrete_anchorage.py.
    # 123 -> 119, the piece of work the note here used to defer. `_probe_record` built a
    # record only out of enum, string and plain-number fields, so every record holding a
    # `Quantity` was unbuildable and its reader dropped out of this population silently.
    # The fix is not a dimension table: the record's own refusal names the dimension it
    # wants ("temperature must be a [temperature] quantity"), the same reading the function
    # binder already does on a refused call. So `_Blueprint` takes its record's refusals
    # at their word -- a metre first, then whatever it is told, and a short ladder of
    # numbers for a field that will not take 1. It reaches one level of
    # `tuple[SubRecord, ...]` too, because a table of points is how a record states a
    # curve.
    # It bound five more functions, and the probes found three real defects in them:
    # `surface_flaw_reference_stress` had no isinstance check on `flaw` where its own
    # sibling `surface_flaw_stress_intensity` has one, so junk there came back as
    # Python's AttributeError; `aluminum_compression_strength` read `welded` by
    # truthiness, so `welded="no"` screened the member on heat-affected properties nobody
    # asked for; and `snap_fit_strain_screen` had the first defect's shape in its own
    # `record`.
    # 119 -> 108: the binder learned the sequence shapes. 22 functions took a
    # `Sequence[Quantity]` and 13 a `Sequence[float]`, and every one stood outside this
    # population because the binder bound one quantity and one number and nothing that
    # held several. Eleven came in, bringing the first 18 sequence parameters with them.
    # No new defects: all 18 already refuse a junk element and an empty sequence. What it
    # did find was a flaw in the DETECTOR beside it -- the junk sweep handed every
    # parameter `[1.0]`, which is junk only while no parameter wants a list of numbers,
    # and five functions were about to be reported for correctly answering a list of one
    # level. A sequence parameter now gets a junk ELEMENT instead.
    assert len(unbuildable) <= 108, (
        f"{len(unbuildable)} functions have a parameter the binder cannot construct; if "
        "this is growing, the probes are covering less of each new module"
    )

    # And the reader that closed the rotational hole is still closing it. Nothing else in
    # this file can tell a working regex from a dead one.
    spinning = [
        label
        for label, _, arguments in population
        if any(_names_an_angle(value) for value in arguments.values())
    ]
    assert len(spinning) >= 35, (
        f"only {len(spinning)} functions in the population were bound through the "
        "ambiguous-rotational-speed refusal; the reader that answers it has stopped "
        "matching, and the rotating half of the library is outside every probe again"
    )


def _exponent_sites() -> tuple[dict[str, list[str]], int]:
    """Every public analysis function using a float or int parameter as an exponent
    without ``require_finite`` on it, as ``{"module.function": [parameter, ...]}``.

    Returned with the number of functions examined — every public one whose float or int
    parameter reaches an exponent at all, guarded or not — because a census that stopped
    finding its subject would report nothing wrong.

    Resolved one hop through the module's own private helpers: a parameter handed to a
    ``_check``-style function that calls ``require_finite`` on the matching argument is
    guarded, and a detector that could not see that would report sites the library had
    already closed at the shared helper, which is the fix pattern this repo prefers.
    """
    root = pathlib.Path(analysis.__path__[0])
    unguarded: dict[str, list[str]] = {}
    examined = 0
    for path in sorted(root.glob("*.py")):
        if path.name.startswith("_"):
            continue
        tree = parsed_source(path)
        helpers = {}
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name.startswith("_"):
                names = _require_finite_arguments(node)
                parameters = [a.arg for a in node.args.args + node.args.kwonlyargs]
                helpers[node.name] = (parameters, {p for p in parameters if p in names})
        for node in ast.walk(tree):
            if not isinstance(node, ast.FunctionDef) or node.name.startswith("_"):
                continue
            numbers = {
                a.arg
                for a in node.args.kwonlyargs + node.args.args
                if isinstance(a.annotation, ast.Name) and a.annotation.id in ("float", "int")
            }
            if not numbers:
                continue
            finite = _require_finite_arguments(node) | _type_checked_integers(node)
            for call in ast.walk(node):
                if not isinstance(call, ast.Call) or getattr(call.func, "id", "") not in helpers:
                    continue
                order, guarded = helpers[call.func.id]
                for index, argument in enumerate(call.args):
                    if (
                        isinstance(argument, ast.Name)
                        and index < len(order)
                        and order[index] in guarded
                    ):
                        finite.add(argument.id)
                # Positional only, and deliberately: nothing in the package hands a
                # helper its guarded parameter by keyword today, so a keyword branch here
                # would be a claim no run evaluates. A future one fails loudly as a false
                # positive rather than sitting unexercised.
            derived: dict[str, set[str]] = {}
            for statement in ast.walk(node):
                if (
                    isinstance(statement, ast.Assign)
                    and len(statement.targets) == 1
                    and isinstance(statement.targets[0], ast.Name)
                ):
                    names = {n.id for n in ast.walk(statement.value) if isinstance(n, ast.Name)}
                    if names & numbers:
                        derived[statement.targets[0].id] = names & numbers

            def reaching(
                side: ast.AST, numbers: set[str] = numbers, derived: dict = derived
            ) -> set[str]:
                found: set[str] = set()
                for name in ast.walk(side):
                    if isinstance(name, ast.Name):
                        if name.id in numbers:
                            found.add(name.id)
                        elif name.id in derived:
                            found |= derived[name.id]
                return found

            roots: set[str] = set()
            for expression in ast.walk(node):
                if isinstance(expression, ast.BinOp) and isinstance(expression.op, ast.Pow):
                    exponent = reaching(expression.right)
                    roots |= exponent
                    # The mirror, and it needs the exponent to be parameter-borne: `nan ** 0`
                    # is 1.0, so a base carrying a NaN is DELETED wherever the exponent can
                    # reach zero. A literal exponent cannot, so a base under `x ** 2` is left
                    # alone — it propagates its NaN correctly and 194 parameters do.
                    if exponent:
                        roots |= reaching(expression.left)
            if not roots:
                continue
            examined += 1
            if roots - finite:
                unguarded[f"{path.stem}.{node.name}"] = sorted(roots - finite)
    return unguarded, examined


def _type_checked_integers(node: ast.FunctionDef) -> set[str]:
    """The names this function body checks with ``isinstance(name, int)``.

    A Python ``int`` cannot hold a NaN or an infinity, so a parameter the function refuses
    unless it *is* an int is already stronger than ``require_finite`` — and adding that
    call would be a guard no input can reach, which this repo treats as debt rather than
    safety. The detector could not see the stronger check and reported it as the weaker
    one missing, so it reads it here.
    """
    found: set[str] = set()
    for call in ast.walk(node):
        if not (isinstance(call, ast.Call) and getattr(call.func, "id", "") == "isinstance"):
            continue
        if len(call.args) != 2 or not isinstance(call.args[0], ast.Name):
            continue
        wanted = call.args[1]
        names = (
            [wanted]
            if isinstance(wanted, ast.Name)
            else list(wanted.elts)
            if isinstance(wanted, ast.Tuple)
            else []
        )
        if any(isinstance(n, ast.Name) and n.id == "int" for n in names):
            found.add(call.args[0].id)
    return found


def _require_finite_arguments(node: ast.FunctionDef) -> set[str]:
    """The names this function body passes to ``require_finite``."""
    return {
        argument.id
        for call in ast.walk(node)
        if isinstance(call, ast.Call)
        and (
            getattr(call.func, "id", "") == "require_finite"
            or getattr(call.func, "attr", "") == "require_finite"
        )
        for argument in call.args
        if isinstance(argument, ast.Name)
    }


def test_a_number_used_as_an_exponent_is_one_the_function_refuses_as_a_nan():
    """``base ** nan`` is exactly ``1.0`` when the base is ``1.0``: the NaN VANISHES.

    Every other trap in this file leaves a NaN somewhere a later guard can see. This one
    deletes it, and what comes back is an ordinary number wearing the shape of an answer.
    The probes above cannot find it, because they bind each parameter at one value and the
    trap only springs where the base lands exactly on one — a point you have to *solve*
    for, not sample. Eight did, and every one of them is a number an engineer would act on:

    - `weibull_life_for_reliability(reliability=1/e, shape=nan)` returned the characteristic
      life — 8,000 hours quoted as a B37 life, from a Weibull slope nobody supplied. R = 1/e
      is not an obscure corner; it is the anchor the function's own docstring advertises.
    - `basquin_stress_for_life(life_cycles=1, exponent=nan)` returned the fatigue-strength
      coefficient itself, 1,200 MPa, as an allowable amplitude.
    - `basquin_cycles_to_failure` at σ_a = a returned a life of exactly 1 cycle, and
      `coffin_manson_reversals` at Δε_p/2 = εf' exactly 1 reversal.
    - `weld_size_effect_factor` at the reference thickness returned 1.0 — no size penalty.
    - `strain_life_total_amplitude` at one reversal, `paris_law_crack_growth_rate` at a
      unit stress-intensity range, and `present_value` at a zero rate: all finite, all
      wrong.

    **And the mirror: `nan ** 0` is 1.0 too**, so wherever the exponent can reach zero the
    NaN in the BASE is deleted instead. Zero is an ordinary input at four of these — a
    present value discounted over no periods, a perfectly plastic strain-hardening exponent,
    a frictionless soil — and each returned a number from a poisoned one:
    `present_value` and `future_value` handed back the amount they were given, from a NaN
    interest rate; `flow_stress_power_law` the strength coefficient, from a NaN true strain;
    `overconsolidated_at_rest_coefficient` exactly 1.0, from a NaN OCR.

    So the gate is static and total rather than a probe: a float or int parameter that
    reaches an exponent must be handed to `require_finite`, in the function or through one
    of its module's own helpers, **and so must one reaching the base under a
    parameter-borne exponent**. A base under a *literal* exponent is left alone: `x ** 2`
    cannot eat a NaN, and 194 parameters sit under one propagating theirs correctly. That
    covers all 1,751 public functions, including the 259 no binder can build a call for.
    """
    unguarded, examined = _exponent_sites()
    assert examined >= 45, (
        f"the census found only {examined} functions raising something to a parameter-borne "
        "power; it used to find 53, and a census that stops finding its subject passes"
    )
    assert unguarded == {}, (
        "these use a number as an exponent without refusing a non-finite one first, and "
        "`base ** nan` is 1.0 wherever the base is 1.0:\n  "
        + "\n  ".join(f"{where}: {', '.join(names)}" for where, names in sorted(unguarded.items()))
    )


_SIGNED_LENGTHS = "docs/api/signed-length-parameters.txt"


def _signed_length_exclusions() -> dict[str, str]:
    from pathlib import Path

    text = (Path(__file__).parents[1] / _SIGNED_LENGTHS).read_text(encoding="utf-8")
    excused = {}
    for line in text.splitlines():
        if line.strip() and not line.startswith("#"):
            site, cause = (part.strip() for part in line.split("|", 1))
            excused[site] = cause
    return excused


#: The dimensions whose values are sizes: a length, an area, a volume, a second moment, a
#: density. Both spellings of each, because a module writes the dimension its own way.
_SIZE_DIMENSIONS = frozenset(
    {
        "[length]",
        "[length]**2",
        "[length]**3",
        "[length]**4",
        "[mass]/[length]**3",
        "[mass] / [length]**3",
    }
)


def _accepts_a_negative_length() -> tuple[list[str], int]:
    """Every size parameter that takes a negative and still returns, and the population.

    Poisoned one parameter at a time, in the dimension the function itself asks for, through
    the binder this file already has — a length bound to a pressure parameter is refused for
    its dimension and says nothing about the sign.
    """
    from anvilate.units import Quantity

    accepted, probed = [], 0
    for label, function, arguments in _uniformly_callable():
        dimensions = _declared_dimensions().get(label.split(".")[0], {})
        for name, value in arguments.items():
            if not isinstance(value, Quantity) or dimensions.get(name) not in _SIZE_DIMENSIONS:
                continue
            probed += 1
            poisoned = dict(arguments)
            poisoned[name] = Quantity(magnitude=-abs(value.magnitude), unit=str(value.unit))
            try:
                function(**poisoned)
            except Exception:  # noqa: BLE001 - any refusal is the guard doing its work
                continue
            accepted.append(f"{label}({name})")
    return accepted, probed


def test_a_length_that_is_a_size_refuses_a_negative_one() -> None:
    """A negative size is not a smaller part.

    `euler_buckling_load` returned the same load for a column of length −L as for +L, and
    `CrossSection.rectangular` returned a negative second moment, which divides into a
    deflection that clears every limit. Forty-two sites took one and answered — lengths
    first, then the areas, section properties and densities this sweep reaches with them.

    A length that measures a position or a displacement is signed and is listed with the
    case it describes, so the gate cannot be satisfied by excusing a size.
    """
    accepted, probed = _accepts_a_negative_length()
    assert probed >= 500, f"only {probed} size parameters were poisoned"
    excused = _signed_length_exclusions()
    assert all(cause for cause in excused.values()), "every exclusion states its cause"
    unguarded = sorted(set(accepted) - set(excused))
    assert not unguarded, (
        f"these accept a negative length and are not listed in {_SIGNED_LENGTHS}: "
        f"{unguarded}. Guard the size, or record what a negative value means there"
    )
    stale = sorted(set(excused) - set(accepted))
    assert not stale, f"these lines in {_SIGNED_LENGTHS} name a parameter that now refuses: {stale}"


def test_the_unit_bearing_bound_reader_actually_reads_one():
    """Attack on the reader added above, which a passing population count cannot make.

    The three readers beside it return a bare number, and the binder puts that number into
    the unit the argument already holds — so "at most 1 inch" against a metre stayed a
    metre and the function went on refusing. A reader that silently matched nothing would
    leave the population exactly where it was and every count here would pass.
    """
    read = _what_it_asked_for_with_a_unit(
        "diameter must be at most 1 inch: NDS 11.3.6.1 gives the group action factor for "
        "dowels of that size or less, and this one is 1 m."
    )
    assert read == ("diameter", 1.0, "inch")
    # It does not fire on a bound with no unit, which the readers beside it already take.
    assert _what_it_asked_for_with_a_unit("count must be at most 12") is None
    assert _what_it_asked_for_with_a_unit("") is None
    # And the function it was added for is in the population because of it.
    assert "nds_timber.nds_group_action_factor" in {label for label, _, _ in _uniformly_callable()}


def test_the_unit_bearing_interval_reader_actually_reads_one():
    """Attack on `_where_in_the_interval_it_wants`, which a passing count cannot make.

    The interval reader beside it in `_ASKS` takes a BARE interval — "must lie in (0, 1)" —
    and cannot read one whose ends carry a unit, because the unit sits between the upper
    bound and the closing bracket. Every other reader goes UP; this guard needs a smaller
    value, so without this one the three simply-supported offset-load functions stood
    outside every probe on a guard that was naming exactly what to pass.
    """
    read = _where_in_the_interval_it_wants(
        "load_position must lie strictly inside the span (0, 1 m); got 1 m"
    )
    assert read == ("load_position", 0.5, "m")
    # A closed interval and a different phrasing read too; the midpoint is what it returns.
    assert _where_in_the_interval_it_wants(
        "position must lie within [100, 300 mm]; got 500 mm"
    ) == ("position", 200.0, "mm")
    # It does not fire on a bare interval, which the reader beside it already takes, nor on
    # prose with no interval in it at all.
    assert _where_in_the_interval_it_wants("alpha must lie in (0, 1)") is None
    assert _where_in_the_interval_it_wants("force must be positive; got 0 N") is None
    assert _where_in_the_interval_it_wants("") is None
    # And the three functions it was added for are in the population because of it.
    reached = {label for label, _, _ in _uniformly_callable()}
    assert {
        "beam.simply_supported_offset_load",
        "beam.simply_supported_offset_load_deflection_at",
        "beam.simply_supported_offset_load_slope_at",
    } <= reached


def test_the_leftover_classifier_does_not_call_a_no_argument_function_a_text_reader():
    """The gate's own premise, on the shape that exposed it.

    `all(... for p in parameters)` is True over an empty sequence, so a function with no
    parameters at all was being classified as one that "reads everything from text" — and
    the remedy that classification prescribes is a test putting a NaN inside text the
    function never takes. Attacking the gate rather than the code it flagged is what this
    asserts: the two readings of an empty parameter list, side by side.
    """
    empty: list[str] = []
    assert all(annotation == "str" for annotation in empty), "the vacuous truth that caused it"
    # And the live surface: the classifier's own input, so this cannot pass on a fixture
    # while the real one drifts.
    import importlib
    import inspect
    import pathlib as _pathlib

    from anvilate import analysis as _analysis

    root = _pathlib.Path(_analysis.__path__[0])
    no_arguments = []
    for path in sorted(root.glob("*.py")):
        if path.name.startswith("_"):
            continue
        module = importlib.import_module(f"anvilate.analysis.{path.stem}")
        for name in getattr(module, "__all__", ()):
            found = getattr(module, name, None)
            if inspect.isfunction(found) and not inspect.signature(found).parameters:
                no_arguments.append(f"{path.stem}.{name}")
    assert no_arguments, "no zero-argument function left, so this gate guards nothing"
    _unguarded, _examined = _exponent_sites()
    assert "en1993_resistance.recommended_annex" in no_arguments
