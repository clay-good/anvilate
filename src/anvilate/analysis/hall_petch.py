"""T1 analytical Hall-Petch grain-size strengthening checks (closed-form).

Finer grains make a metal stronger. Grain boundaries block the dislocations that carry plastic flow,
so the smaller the grains, the more boundaries a dislocation must pile up against, and the higher
the yield strength. The Hall-Petch relation captures this: σ_y = σ_0 + k·d^(−1/2), where σ_0 is the
friction stress (the resistance of the grain interior, extrapolated to infinite grain size), k is
the Hall-Petch slope (a material constant measuring how strongly boundaries strengthen), and d is
the average grain diameter.

The −1/2 power is the signature of dislocation pile-up: halving the grain size does not halve the
strengthening, it multiplies the grain-size term by √2. This is why grain refinement — through
controlled rolling, rapid solidification, or severe plastic deformation — is one of the few
strengthening routes that raises strength and toughness together. Inverting the relation gives the
grain size a target yield strength requires, d = [k/(σ_y − σ_0)]². The friction stress and slope are
caller-supplied material constants; all inputs and outputs are dimension-checked
:class:`~anvilate.units.Quantity` values.

Sources: Dieter, *Mechanical Metallurgy* (strengthening mechanisms) — the Hall-Petch relation
sigma_y = sigma_0 + k/sqrt(d) between grain size and yield strength, and the grain diameter a
target yield requires.
"""

from __future__ import annotations

from ..refusal import RefusalError, Remedy
from ..units import Quantity, require_finite

_HALL_PETCH_MATERIAL_SOURCE = "the material certificate or cited Hall-Petch fit"
_HALL_PETCH_GRAIN_SOURCE = "the metallography report or thermomechanical process target"


class _HallPetchInputError(RefusalError, ValueError):
    """A Hall-Petch input that cannot be used without correction."""


def _hall_petch_refusal(message: str, *, subject: str, source: str) -> _HallPetchInputError:
    return _HallPetchInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


def _hall_petch_input_source(name: str) -> str:
    if name in {"grain_diameter", "yield_strength"}:
        return _HALL_PETCH_GRAIN_SOURCE
    return _HALL_PETCH_MATERIAL_SOURCE


__all__ = [
    "hall_petch_grain_diameter_for_yield",
    "hall_petch_yield_strength",
]


def hall_petch_yield_strength(
    *,
    friction_stress: Quantity,
    strengthening_coefficient: Quantity,
    grain_diameter: Quantity,
) -> Quantity:
    """The Hall-Petch yield strength, σ_y = σ_0 + k·d^(−1/2).

    The yield strength grain refinement produces: from the ``friction_stress`` σ_0 (the grain-
    interior resistance at infinite grain size), the ``strengthening_coefficient`` k (the Hall-Petch
    slope, units of stress·√length, e.g. MPa·√m), and the average ``grain_diameter`` d,
    σ_y = σ_0 + k·d^(−1/2). Finer grains (smaller d) raise the strength through the d^(−1/2) term.
    Invert it with :func:`hall_petch_grain_diameter_for_yield`. Returns the yield strength in MPa.
    """
    _check(friction_stress, "[pressure]", "friction_stress")
    _check(strengthening_coefficient, "[pressure]*[length]**0.5", "strengthening_coefficient")
    _check(grain_diameter, "[length]", "grain_diameter")
    sigma_0 = friction_stress.to("Pa").magnitude
    k = strengthening_coefficient.to("Pa*m**0.5").magnitude
    d = grain_diameter.to("m").magnitude
    if sigma_0 < 0:
        raise _hall_petch_refusal(
            "friction_stress must be non-negative",
            subject="friction_stress",
            source=_HALL_PETCH_MATERIAL_SOURCE,
        )
    if k < 0:
        raise _hall_petch_refusal(
            "strengthening_coefficient must be non-negative",
            subject="strengthening_coefficient",
            source=_HALL_PETCH_MATERIAL_SOURCE,
        )
    if d <= 0:
        raise _hall_petch_refusal(
            "grain_diameter must be positive",
            subject="grain_diameter",
            source=_HALL_PETCH_GRAIN_SOURCE,
        )
    sigma_y = sigma_0 + k * d**-0.5
    return Quantity(magnitude=sigma_y, unit="Pa").to("MPa")


def hall_petch_grain_diameter_for_yield(
    *,
    friction_stress: Quantity,
    strengthening_coefficient: Quantity,
    yield_strength: Quantity,
) -> Quantity:
    """The grain size for a target yield, d = [k/(σ_y − σ_0)]².

    The average grain diameter needed to reach a target ``yield_strength`` σ_y, inverting the
    Hall-Petch relation (:func:`hall_petch_yield_strength`): from the ``friction_stress`` σ_0 and
    the ``strengthening_coefficient`` k, d = [k/(σ_y − σ_0)]². The target must exceed the friction
    stress (no grain refinement can drop the strength below the grain-interior resistance σ_0). It
    sizes the grain refinement a thermomechanical process must achieve. Returns the grain diameter
    in µm.
    """
    _check(friction_stress, "[pressure]", "friction_stress")
    _check(strengthening_coefficient, "[pressure]*[length]**0.5", "strengthening_coefficient")
    _check(yield_strength, "[pressure]", "yield_strength")
    sigma_0 = friction_stress.to("Pa").magnitude
    k = strengthening_coefficient.to("Pa*m**0.5").magnitude
    sigma_y = yield_strength.to("Pa").magnitude
    # `hall_petch_yield_strength`, the forward relation this inverts, refuses a negative
    # friction stress. The inverse did not, and a negative sigma_0 widens the gap it divides
    # the strengthening coefficient by: the grain diameter came back SMALLER than the truth,
    # which is a finer grain than the process must actually reach.
    if sigma_0 < 0:
        raise _hall_petch_refusal(
            "friction_stress must be non-negative",
            subject="friction_stress",
            source=_HALL_PETCH_MATERIAL_SOURCE,
        )
    if k <= 0:
        raise _hall_petch_refusal(
            "strengthening_coefficient must be positive",
            subject="strengthening_coefficient",
            source=_HALL_PETCH_MATERIAL_SOURCE,
        )
    if sigma_y <= sigma_0:
        raise _hall_petch_refusal(
            "yield_strength must exceed friction_stress (grain refinement adds to σ_0)",
            subject="yield_strength and friction_stress",
            source=_HALL_PETCH_GRAIN_SOURCE,
        )
    d = (k / (sigma_y - sigma_0)) ** 2
    return Quantity(magnitude=d, unit="m").to("um")


def _check(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _hall_petch_refusal(
            f"{name} must be a {expected} quantity; got {value!r}",
            subject=name,
            source=_hall_petch_input_source(name),
        )
    if not value.has_dimension(expected):
        raise _hall_petch_refusal(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            subject=name,
            source=_hall_petch_input_source(name),
        )
    # The dimension is the easy half. Every comparison with NaN is False, so a NaN walks
    # past whatever `<= 0` guard follows; an infinity passes it too and then divides to
    # zero or overflows an `int()`. The `_require` helper in forty-eight sibling modules
    # has called this since it was written and this one, in a hundred and sixty-four, did
    # not — the same helper in two generations.
    require_finite(value, name=name)
