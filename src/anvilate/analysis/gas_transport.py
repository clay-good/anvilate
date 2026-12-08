"""T1 analytical gas transport properties (closed-form).

Every convection, pipe-flow, and boundary-layer check in Anvilate asks the caller to supply the
gas's viscosity, thermal conductivity, and Prandtl number — but those properties are not constants:
they climb steeply with temperature. This module computes them from temperature so a hot-air or
combustion-gas calc need not stop to read a property table. It is the front end that feeds the
Reynolds, Nusselt, and Rayleigh correlations of :mod:`anvilate.analysis.thermal` and the pipe and
boundary-layer checks of :mod:`anvilate.analysis.pipe_flow` and
:mod:`anvilate.analysis.boundary_layer`.

Sutherland's law models a dilute gas as rigid attracting molecules: both the dynamic viscosity
µ = µ_ref·(T/T_ref)^1.5·(T_ref+S)/(T+S) and the thermal conductivity k = k_ref·(T/T_ref)^1.5·
(T_ref+S_k)/(T+S_k) rise with the three-halves power of absolute temperature, tempered by a
Sutherland constant S that captures intermolecular attraction. The Prandtl number Pr = µ·c_p/k then
ties the two transport rates together — how fast momentum diffuses versus heat — and is the
dimensionless group the convection correlations actually consume. Temperatures must be absolute
(kelvin or rankine); inputs and outputs are dimension-checked :class:`~anvilate.units.Quantity`
values, and the Prandtl number is a plain dimensionless float.
"""

from __future__ import annotations

from ..refusal import RefusalError, Remedy
from ..units import Quantity, require_finite

_OPERATING_STATE_SOURCE = "the gas's absolute operating temperature from the operating case"
_REFERENCE_DATA_SOURCE = "the cited Sutherland reference values and constant for the gas"
_PROPERTY_SOURCE = "the cited gas property table at the operating state"


class _GasTransportInputError(RefusalError, ValueError):
    """A gas transport-property input that cannot be used without correction."""


def _gas_transport_refusal(message: str, *, subject: str, source: str) -> _GasTransportInputError:
    return _GasTransportInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


def _gas_transport_input_source(name: str) -> str:
    if name == "temperature":
        return _OPERATING_STATE_SOURCE
    if name in {
        "reference_conductivity",
        "reference_temperature",
        "reference_viscosity",
        "sutherland_constant",
    }:
        return _REFERENCE_DATA_SOURCE
    return _PROPERTY_SOURCE


__all__ = [
    "sutherland_viscosity",
    "sutherland_thermal_conductivity",
    "prandtl_number",
]


def sutherland_viscosity(
    *,
    temperature: Quantity,
    reference_viscosity: Quantity,
    reference_temperature: Quantity,
    sutherland_constant: Quantity,
) -> Quantity:
    """A gas's dynamic viscosity by Sutherland's law, µ = µ_ref·(T/T_ref)^1.5·(T_ref+S)/(T+S).

    The dynamic viscosity of a dilute gas rises with temperature (unlike a liquid, which thins):
    µ = µ_ref·(T/T_ref)^1.5·(T_ref+S)/(T+S), from the ``temperature`` T, a reference point
    (``reference_viscosity`` µ_ref at ``reference_temperature`` T_ref), and the
    ``sutherland_constant`` S. For air µ_ref ≈ 1.716e-5 Pa·s at T_ref = 273.15 K with S ≈ 110.4 K.
    All temperatures must be absolute. Returns the viscosity in the ``reference_viscosity`` units.
    """
    _check(temperature, "[temperature]", "temperature")
    _check(reference_viscosity, "[pressure] * [time]", "reference_viscosity")
    _require_positive(reference_viscosity, "reference_viscosity")
    _check(reference_temperature, "[temperature]", "reference_temperature")
    _check(sutherland_constant, "[temperature]", "sutherland_constant")
    t = temperature.to("K").magnitude
    t_ref = reference_temperature.to("K").magnitude
    s = sutherland_constant.to("K").magnitude
    for subject, magnitude in (("temperature", t), ("reference_temperature", t_ref)):
        if magnitude <= 0:
            raise _gas_transport_refusal(
                "temperatures must be positive absolute (kelvin) values",
                subject=subject,
                source=_gas_transport_input_source(subject),
            )
    if s < 0:
        raise _gas_transport_refusal(
            "sutherland_constant must be non-negative",
            subject="sutherland_constant",
            source=_REFERENCE_DATA_SOURCE,
        )
    factor = (t / t_ref) ** 1.5 * (t_ref + s) / (t + s)
    mu_ref = reference_viscosity.to("Pa*s").magnitude
    return Quantity(magnitude=mu_ref * factor, unit="Pa*s")


def sutherland_thermal_conductivity(
    *,
    temperature: Quantity,
    reference_conductivity: Quantity,
    reference_temperature: Quantity,
    sutherland_constant: Quantity,
) -> Quantity:
    """A gas's thermal conductivity by Sutherland's law, k = k_ref·(T/T_ref)^1.5·(T_ref+S)/(T+S).

    The same three-halves law as :func:`sutherland_viscosity`, applied to conduction: a gas carries
    heat better as it heats up. k = k_ref·(T/T_ref)^1.5·(T_ref+S)/(T+S), from the ``temperature`` T,
    a reference point (``reference_conductivity`` k_ref at ``reference_temperature`` T_ref), and the
    ``sutherland_constant`` S — which differs from the viscosity's (for air k_ref ≈ 0.0241 W/m·K at
    273.15 K with S ≈ 194 K). All temperatures must be absolute. Returns the conductivity in the
    units of ``reference_conductivity``.
    """
    _check(temperature, "[temperature]", "temperature")
    _check(reference_conductivity, "[power] / [length] / [temperature]", "reference_conductivity")
    _require_positive(reference_conductivity, "reference_conductivity")
    _check(reference_temperature, "[temperature]", "reference_temperature")
    _check(sutherland_constant, "[temperature]", "sutherland_constant")
    t = temperature.to("K").magnitude
    t_ref = reference_temperature.to("K").magnitude
    s = sutherland_constant.to("K").magnitude
    for subject, magnitude in (("temperature", t), ("reference_temperature", t_ref)):
        if magnitude <= 0:
            raise _gas_transport_refusal(
                "temperatures must be positive absolute (kelvin) values",
                subject=subject,
                source=_gas_transport_input_source(subject),
            )
    if s < 0:
        raise _gas_transport_refusal(
            "sutherland_constant must be non-negative",
            subject="sutherland_constant",
            source=_REFERENCE_DATA_SOURCE,
        )
    factor = (t / t_ref) ** 1.5 * (t_ref + s) / (t + s)
    k_ref = reference_conductivity.to("W/(m*K)").magnitude
    return Quantity(magnitude=k_ref * factor, unit="W/(m*K)")


def prandtl_number(
    *,
    dynamic_viscosity: Quantity,
    specific_heat: Quantity,
    thermal_conductivity: Quantity,
) -> float:
    """The Prandtl number of a fluid, Pr = µ·c_p/k.

    The ratio of how fast momentum diffuses to how fast heat diffuses: Pr = µ·c_p/k, from the
    ``dynamic_viscosity`` µ, the ``specific_heat`` c_p at constant pressure, and the
    ``thermal_conductivity`` k. It is the dimensionless property the convection correlations
    consume, setting the relative thickness of the velocity and thermal boundary layers. For gases
    Pr ≈ 0.7 (air ≈ 0.71); for water ≈ 7, for oils in the hundreds, for liquid metals far below 1.
    Returns the dimensionless Prandtl number as a plain float.

    Source: Incropera & DeWitt / Bergman, *Fundamentals of Heat and Mass Transfer*.
    """
    _check(dynamic_viscosity, "[pressure] * [time]", "dynamic_viscosity")
    _check(specific_heat, "[energy]/[mass]/[temperature]", "specific_heat")
    _check(thermal_conductivity, "[power] / [length] / [temperature]", "thermal_conductivity")
    mu = dynamic_viscosity.to("Pa*s").magnitude
    cp = specific_heat.to("J/(kg*K)").magnitude
    k = thermal_conductivity.to("W/(m*K)").magnitude
    for subject, magnitude in (("dynamic_viscosity", mu), ("specific_heat", cp)):
        if magnitude < 0:
            raise _gas_transport_refusal(
                "dynamic_viscosity and specific_heat must be non-negative",
                subject=subject,
                source=_PROPERTY_SOURCE,
            )
    if k <= 0:
        raise _gas_transport_refusal(
            "thermal_conductivity must be positive",
            subject="thermal_conductivity",
            source=_PROPERTY_SOURCE,
        )
    return mu * cp / k


def _check(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _gas_transport_refusal(
            f"{name} must be a {expected} quantity; got {value!r}",
            subject=name,
            source=_gas_transport_input_source(name),
        )
    if not value.has_dimension(expected):
        raise _gas_transport_refusal(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            subject=name,
            source=_gas_transport_input_source(name),
        )
    # The dimension is the easy half. Every comparison with NaN is False, so a NaN walks
    # past whatever `<= 0` guard follows; an infinity passes it too and then divides to
    # zero or overflows an `int()`. The `_require` helper in forty-eight sibling modules
    # has called this since it was written and this one, in a hundred and sixty-four, did
    # not — the same helper in two generations.
    require_finite(value, name=name)


def _require_positive(value: Quantity, name: str) -> None:
    """A material property has no sign convention, and zero is not a material.

    A negative modulus or strength is not a softer material: it carries straight through
    the formula and comes back as a negative critical load, a negative margin, or — where
    the property is squared or rooted — the *same* answer as the positive value, with the
    sign silently gone. Keyed on the parameter name so a new call site inherits it,
    following the fix torsion.py and beam.py took for their geometry operands.
    """
    if value.magnitude <= 0:
        raise _gas_transport_refusal(
            f"{name} is a material property and must be positive; got {value}",
            subject=name,
            source=_gas_transport_input_source(name),
        )
