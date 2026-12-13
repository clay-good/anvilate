"""T1 analytical winch-drum checks (closed-form spooling geometry).

A winch drum is a torque-to-tension converter whose lever arm grows as it spools. Rope
wound in tight layers on a core of diameter ``D`` sits, at layer ``k``, on a centreline
diameter of D + (2k−1)·d for a rope diameter ``d`` — the first layer at D + d, each
further layer two rope diameters bigger. The line pull a drive torque ``T`` can deliver
is T divided by that working radius,

    F_k = 2·T / (D + (2k−1)·d),

so a winch is strongest at the bare drum and *loses* line pull with every layer it
winds: the catalogue line-pull rating is a first-layer number, and the layer that
matters is the one on the drum at the hardest moment of the lift.

The same layer stack sets how much rope the drum stores. With ``w`` wraps per layer
(the flange-to-flange width over the rope diameter) and ``m`` layers, summing the layer
circumferences' arithmetic series gives the tight-wound capacity

    L = π · w · m · (D + m·d),

the ideal geometry; real-world loose spooling stores a few percent less, so treat the
result as an upper bound and leave margin. All three forms are exact closed-form
geometry on dimension-checked :class:`~anvilate.units.Quantity` values.

Sources: *Machinery's Handbook* (hoisting drums and wire rope) — the working radius of a drum at
a given wrap layer, the line pull a drum torque produces there, and the rope a drum will hold.
"""

from __future__ import annotations

from math import pi

from ..units import Quantity, require_count, require_finite
from ._lifting import _LiftingInputError

__all__ = [
    "drum_working_radius",
    "drum_line_pull",
    "drum_rope_capacity",
]

_SOURCES = {
    "core_diameter": "the winch drum drawing",
    "rope_diameter": "the selected wire-rope datasheet",
    "torque": "the winch drive specification and cited lifting load case",
}


def _require(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _LiftingInputError(
            f"{name} must be a {expected} quantity; got {value!r}",
            action="replace",
            subject=f"the {name} value {value!r}",
            source=_source(name),
        )
    if not value.has_dimension(expected):
        raise _LiftingInputError(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            action="replace",
            subject=f"the {name} value {value}",
            source=_source(name),
        )
    # Dimension is the easy half. A NaN magnitude passes every `<= 0` guard downstream
    # (all comparisons with NaN are False) and is then DROPPED by the max()/min() that
    # picks the governing case, so the answer comes back smaller, complete-looking, and
    # green. See units.require_finite.
    require_finite(value, name=name)


def _positive_mm(value: Quantity, name: str) -> float:
    _require(value, "[length]", name)
    magnitude = value.to("mm").magnitude
    if magnitude <= 0:
        raise _LiftingInputError(
            f"{name} must be positive; got {value}",
            action="replace",
            subject=f"the {name} value {value}",
            source=_source(name),
        )
    return magnitude


def _check_layer(layer: int, name: str = "layer") -> int:
    if not layer >= 1:
        raise _LiftingInputError(
            f"{name} must be at least 1; got {layer}",
            action="replace",
            subject=f"the {name} value {layer}",
            source="the drum drawing and spooling plan",
        )
    return layer


def drum_working_radius(
    *,
    core_diameter: Quantity,
    rope_diameter: Quantity,
    layer: int,
) -> Quantity:
    """The rope centreline radius (D + (2k−1)·d)/2 at layer k of a winding drum.

    The lever arm the drum presents at ``layer`` k: the ``core_diameter`` D plus one
    rope diameter for the first layer and two more for each layer above it, halved.
    This is the radius both the line pull and the line speed trade against — a fuller
    drum pulls less and pays out faster at the same shaft torque and speed.
    Returns the working radius in mm.
    """
    layer = require_count(layer, name="layer")
    core = _positive_mm(core_diameter, "core_diameter")
    rope = _positive_mm(rope_diameter, "rope_diameter")
    k = _check_layer(layer)
    return Quantity(magnitude=(core + (2 * k - 1) * rope) / 2, unit="mm")


def drum_line_pull(
    *,
    torque: Quantity,
    core_diameter: Quantity,
    rope_diameter: Quantity,
    layer: int,
) -> Quantity:
    """The line pull F = 2T/(D + (2k−1)·d) a drum torque delivers at layer k.

    The drive ``torque`` T divided by the working radius at ``layer`` k
    (:func:`drum_working_radius`): the tension the winch can actually put in the rope
    with that much rope already on the drum. The first layer is the catalogue rating;
    every layer above it is weaker, so screen the pull at the *highest* layer the lift
    reaches, not at the bare drum. Returns the line pull in N.
    """
    _require(torque, "[force] * [length]", "torque")
    t = torque.to("N*m").magnitude
    if t <= 0:
        raise _LiftingInputError(
            f"torque must be positive; got {torque}",
            action="replace",
            subject=f"the torque value {torque}",
            source=_source("torque"),
        )
    radius_m = (
        drum_working_radius(core_diameter=core_diameter, rope_diameter=rope_diameter, layer=layer)
        .to("m")
        .magnitude
    )
    return Quantity(magnitude=t / radius_m, unit="N")


def drum_rope_capacity(
    *,
    core_diameter: Quantity,
    rope_diameter: Quantity,
    wraps_per_layer: int,
    layers: int,
) -> Quantity:
    """The tight-wound rope length L = π·w·m·(D + m·d) a drum stores in m layers.

    ``wraps_per_layer`` w is the flange-to-flange width over the rope diameter and
    ``layers`` m the layer count the flange height allows; summing the layer
    circumferences (an arithmetic series in the layer diameter D + (2k−1)·d) gives the
    stored length in closed form. This is the ideal tight-wound geometry — real
    spooling runs a few percent looser — so treat it as an upper bound and leave
    margin. Returns the rope length in m.
    """
    layers = require_count(layers, name="layers")
    core = _positive_mm(core_diameter, "core_diameter")
    rope = _positive_mm(rope_diameter, "rope_diameter")
    if not wraps_per_layer >= 1:
        raise _LiftingInputError(
            f"wraps_per_layer must be at least 1; got {wraps_per_layer}",
            action="replace",
            subject=f"the wraps_per_layer value {wraps_per_layer}",
            source="the drum drawing and spooling plan",
        )
    m = _check_layer(layers, "layers")
    length_mm = pi * wraps_per_layer * m * (core + m * rope)
    return Quantity(magnitude=length_mm / 1000.0, unit="m")


def _source(name: str) -> str:
    return _SOURCES[name]
