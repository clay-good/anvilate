"""T1 analytical light-polarization (Malus's law) checks (closed-form).

A polarizer only passes the component of a light wave aligned with its transmission axis, so
rotating one sheet in front of another dims the beam by an amount that depends on the angle between
their axes. This is the transmission side of polarization optics — how much light gets *through* a
polarizer pair — as opposed to how reflection polarizes light at the Brewster angle of
:mod:`anvilate.analysis.fresnel`.

For light already polarized, an analyzer at angle θ to the polarization passes the fraction cos²θ of
the intensity: Malus's law, I = I₀·cos²θ. Crossed axes (θ = 90°) block the beam; aligned axes pass
it all. Inverting the law gives the analyzer angle for a target attenuation, θ = arccos(√(I/I₀)),
the basis of a variable optical attenuator. Unpolarized light is different: an ideal polarizer
passes exactly half of it, I = I₀/2, regardless of orientation, because random polarization averages
cos²θ to ½. The **angle is a plain float in radians**. Intensities are dimension-checked
:class:`~anvilate.units.Quantity` values.

Sources: Hecht, *Optics* (polarization) — Malus's law I = I0·cos²θ for light already polarized,
the analyser angle a target transmission needs, and the one-half an ideal polarizer passes from
unpolarized light.
"""

from __future__ import annotations

from math import acos, cos, pi, sqrt

from ..refusal import RefusalError, Remedy
from ..units import Quantity, require_finite

_POLARIZATION_INTENSITY_SOURCE = (
    "the optical attenuation requirement or calibrated photometer record"
)


class _PolarizationInputError(RefusalError, ValueError):
    """A polarization input that cannot be used without correction."""


def _polarization_refusal(message: str, *, subject: str) -> _PolarizationInputError:
    return _PolarizationInputError(
        message,
        remedies=(
            Remedy(action="replace", subject=subject, source=_POLARIZATION_INTENSITY_SOURCE),
        ),
    )


__all__ = [
    "malus_angle_for_intensity",
    "malus_transmitted_intensity",
    "unpolarized_transmitted_intensity",
]


def malus_transmitted_intensity(*, incident_intensity: Quantity, angle: float) -> Quantity:
    """The Malus's-law transmitted intensity, I = I₀*cos²θ.

    The intensity of polarized light passed by an analyzer at ``angle`` θ (a plain float in radians)
    to the polarization, from the ``incident_intensity`` I₀: I = I₀*cos²θ. Aligned axes (θ = 0) pass
    everything; crossed axes (θ = π/2) block the beam. Returns the transmitted intensity in W/m**2.
    """
    require_finite(angle, name="angle")
    _check(incident_intensity, "[power]/[area]", "incident_intensity")
    # cos^2 is periodic, so any number answers; past a full turn it is a degree figure in a
    # radian slot, and 45 read as radians transmits 27% where 45 degrees transmits 50%.
    if abs(angle) > 2 * pi:
        raise _polarization_refusal(
            f"angle is in radians and an analyzer setting lies within one full turn "
            f"(|angle| <= 2*pi = 6.283); got {angle:g}. An angle in degrees converts with "
            "math.radians",
            subject="angle",
        )
    i0 = incident_intensity.to("W/m**2").magnitude
    if i0 < 0:
        raise _polarization_refusal(
            "incident_intensity must be non-negative", subject="incident_intensity"
        )
    c = cos(angle)
    return Quantity(magnitude=i0 * c * c, unit="W/m**2")


def malus_angle_for_intensity(
    *, incident_intensity: Quantity, transmitted_intensity: Quantity
) -> float:
    """The analyzer angle for a target attenuation, θ = arccos(√(I/I₀)).

    The angle between polarizer and analyzer that passes the ``transmitted_intensity`` I from the
    ``incident_intensity`` I₀ under Malus's law: θ = arccos(√(I/I₀)), the setting of a variable
    optical attenuator. Requires 0 <= I <= I₀. Returns the angle as a plain float in radians (in
    [0, π/2]).
    """
    _check(incident_intensity, "[power]/[area]", "incident_intensity")
    _check(transmitted_intensity, "[power]/[area]", "transmitted_intensity")
    i0 = incident_intensity.to("W/m**2").magnitude
    i = transmitted_intensity.to("W/m**2").magnitude
    if i0 <= 0:
        raise _polarization_refusal(
            "incident_intensity must be positive", subject="incident_intensity"
        )
    if i < 0:
        raise _polarization_refusal(
            "transmitted_intensity must be non-negative", subject="transmitted_intensity"
        )
    if i > i0:
        raise _polarization_refusal(
            "transmitted_intensity must not exceed incident_intensity",
            subject="incident_intensity and transmitted_intensity",
        )
    return acos(sqrt(i / i0))


def unpolarized_transmitted_intensity(*, incident_intensity: Quantity) -> Quantity:
    """The unpolarized transmission through an ideal polarizer, I = I₀/2.

    The intensity of initially unpolarized light passed by an ideal polarizer, from the
    ``incident_intensity`` I₀: I = I₀/2, independent of the polarizer's orientation because the
    random polarization averages cos²θ to ½. Returns the transmitted intensity in W/m**2.
    """
    _check(incident_intensity, "[power]/[area]", "incident_intensity")
    i0 = incident_intensity.to("W/m**2").magnitude
    if i0 < 0:
        raise _polarization_refusal(
            "incident_intensity must be non-negative", subject="incident_intensity"
        )
    return Quantity(magnitude=0.5 * i0, unit="W/m**2")


def _check(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _polarization_refusal(
            f"{name} must be a {expected} quantity; got {value!r}", subject=name
        )
    if not value.has_dimension(expected):
        raise _polarization_refusal(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            subject=name,
        )
    # The dimension is the easy half. Every comparison with NaN is False, so a NaN walks
    # past whatever `<= 0` guard follows; an infinity passes it too and then divides to
    # zero or overflows an `int()`. The `_require` helper in forty-eight sibling modules
    # has called this since it was written and this one, in a hundred and sixty-four, did
    # not — the same helper in two generations.
    require_finite(value, name=name)
