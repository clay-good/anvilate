"""T1 analytical rigid flange-coupling torque capacity (closed-form).

A rigid flange coupling joins two shafts by bolting their flanges together on a
bolt circle. The torque passes through the bolts in shear: n bolts, each carrying a
shear force F at the bolt-circle radius R, transmit

    T = n · F · R

so the torque a coupling can carry is set by the bolt shear capacity, and the shear
each bolt must resist for a given torque inverts to F = T/(n·R). Sizing the bolts
is then the ordinary shear check (:func:`~anvilate.analysis.bolt_shear_stress`)
against that force.

These are the rigid-coupling forms (the bolts share the torque equally on a true
rigid flange). Force, torque, and radius inputs are dimension-checked
:class:`~anvilate.units.Quantity` values.

Sources: Shigley's *Mechanical Engineering Design* (rigid couplings) — the torque a flange
coupling's bolt circle transmits, the shear force per bolt it implies, and the bolt count a
torque requires.
"""

from __future__ import annotations

from ..refusal import RefusalError, Remedy
from ..units import Quantity, require_count, require_finite
from ._counting import whole_count_ceil

_COUPLING_DRAWING_SOURCE = "the coupling drawing (bolt count and bolt-circle radius)"
_BOLT_RATING_SOURCE = "the bolt's rated or allowable shear capacity from its grade record"
_DUTY_SOURCE = "the shaft duty load case"


class _CouplingInputError(RefusalError, ValueError):
    """A flange-coupling input that cannot be used without correction."""


def _coupling_refusal(message: str, *, subject: str, source: str) -> _CouplingInputError:
    return _CouplingInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


def _coupling_input_source(name: str) -> str:
    if name in {"bolt_circle_radius", "num_bolts"}:
        return _COUPLING_DRAWING_SOURCE
    if name in {"allowable_bolt_force", "bolt_shear_force"}:
        return _BOLT_RATING_SOURCE
    return _DUTY_SOURCE


__all__ = [
    "flange_coupling_torque",
    "flange_coupling_bolt_force",
    "flange_coupling_bolt_count",
]


def _require(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _coupling_refusal(
            f"{name} must be a {expected} quantity; got {value!r}",
            subject=name,
            source=_coupling_input_source(name),
        )
    if not value.has_dimension(expected):
        raise _coupling_refusal(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            subject=name,
            source=_coupling_input_source(name),
        )
    # Dimension is the easy half. A NaN magnitude passes every `<= 0` guard downstream
    # (all comparisons with NaN are False) and is then DROPPED by the max()/min() that
    # picks the governing case, so the answer comes back smaller, complete-looking, and
    # green. See units.require_finite.
    require_finite(value, name=name)


def flange_coupling_torque(
    *,
    bolt_shear_force: Quantity,
    bolt_circle_radius: Quantity,
    num_bolts: int,
) -> Quantity:
    """The torque a rigid flange coupling transmits, T = n·F·R.

    ``bolt_shear_force`` F is the shear each bolt carries, ``bolt_circle_radius`` R
    the radius of the bolt circle, and ``num_bolts`` n the number of bolts sharing
    the torque. F must be a force, R a positive length, and n a positive integer.
    Returns the torque in N·m.
    """
    num_bolts = require_count(num_bolts, name="num_bolts")
    _require(bolt_shear_force, "[force]", "bolt_shear_force")
    _require(bolt_circle_radius, "[length]", "bolt_circle_radius")
    if num_bolts < 1:
        raise _coupling_refusal(
            f"num_bolts must be a positive integer; got {num_bolts}",
            subject="num_bolts",
            source=_COUPLING_DRAWING_SOURCE,
        )
    if bolt_circle_radius.to("mm").magnitude <= 0:
        raise _coupling_refusal(
            f"bolt_circle_radius must be positive; got {bolt_circle_radius}",
            subject="bolt_circle_radius",
            source=_COUPLING_DRAWING_SOURCE,
        )
    torque = num_bolts * bolt_shear_force.pint * bolt_circle_radius.pint
    return Quantity(magnitude=float(torque.to("N*m").magnitude), unit="N*m")


def flange_coupling_bolt_force(
    *,
    torque: Quantity,
    bolt_circle_radius: Quantity,
    num_bolts: int,
) -> Quantity:
    """The shear force per bolt for a target torque, F = T/(n·R).

    The inverse of :func:`flange_coupling_torque`: the shear each of ``num_bolts`` n
    bolts on a ``bolt_circle_radius`` R must carry to transmit ``torque`` T — the
    load to feed a bolt shear-stress check when sizing the coupling. T must be a
    torque, R a positive length, and n a positive integer. Returns the force in
    newtons.
    """
    num_bolts = require_count(num_bolts, name="num_bolts")
    _require(torque, "[force] * [length]", "torque")
    _require(bolt_circle_radius, "[length]", "bolt_circle_radius")
    if num_bolts < 1:
        raise _coupling_refusal(
            f"num_bolts must be a positive integer; got {num_bolts}",
            subject="num_bolts",
            source=_COUPLING_DRAWING_SOURCE,
        )
    if bolt_circle_radius.to("mm").magnitude <= 0:
        raise _coupling_refusal(
            f"bolt_circle_radius must be positive; got {bolt_circle_radius}",
            subject="bolt_circle_radius",
            source=_COUPLING_DRAWING_SOURCE,
        )
    force = torque.pint / (num_bolts * bolt_circle_radius.pint)
    return Quantity(magnitude=float(force.to("N").magnitude), unit="N")


def flange_coupling_bolt_count(
    *,
    torque: Quantity,
    bolt_circle_radius: Quantity,
    allowable_bolt_force: Quantity,
) -> int:
    """The fewest bolts n = ceil(T/(F_allow·R)) a flange coupling needs for a torque.

    The bolt-selection inverse of :func:`flange_coupling_torque`: having chosen a bolt size
    (hence an ``allowable_bolt_force`` F_allow from its shear capacity), the number of bolts
    on a ``bolt_circle_radius`` R that share the ``torque`` T is n = ceil(T/(F_allow·R)) --
    rounded up to a whole bolt, and in practice to an even number for a symmetric pattern.
    Fewer, bigger bolts or a larger bolt circle both cut the count. T must be a torque, R a
    positive length, and F_allow a positive force. Returns the minimum bolt count as an int.
    """
    _require(torque, "[force] * [length]", "torque")
    _require(bolt_circle_radius, "[length]", "bolt_circle_radius")
    _require(allowable_bolt_force, "[force]", "allowable_bolt_force")
    r = bolt_circle_radius.to("m").magnitude
    f = allowable_bolt_force.to("N").magnitude
    if r <= 0:
        raise _coupling_refusal(
            f"bolt_circle_radius must be positive; got {bolt_circle_radius}",
            subject="bolt_circle_radius",
            source=_COUPLING_DRAWING_SOURCE,
        )
    if f <= 0:
        raise _coupling_refusal(
            f"allowable_bolt_force must be positive; got {allowable_bolt_force}",
            subject="allowable_bolt_force",
            source=_BOLT_RATING_SOURCE,
        )
    t = torque.to("N*m").magnitude
    return whole_count_ceil(t / (f * r))
