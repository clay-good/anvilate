"""T1 analytical roller-chain drive geometry (closed-form).

A roller chain wraps two sprockets like a belt, but it is a *polygon*, not a
smooth loop, and that shows up in two numbers the designer needs before anything
else: how long the chain must be, and how roughly it runs.

The chain length is counted in pitches (whole links), and for a centre distance C
(also in pitches) between an N₁- and N₂-tooth sprocket it is

    L_p = 2·C_p + (N₁ + N₂)/2 + ((N₂ − N₁)/(2π))² / C_p

which is rounded up to a whole — preferably even — number of links, since an odd
count needs an offset link. The roughness is *chordal action*: because the chain
sits on the flats of a polygon, the pitch-line radius rises and falls as each
tooth engages, so even at constant sprocket speed the chain's linear speed swings
between ω·R and ω·R·cos(π/N). The fractional swing 1 − cos(π/N) shrinks fast with
tooth count, which is why small sprockets run rough and 17+ teeth are preferred.

Lengths are dimension-checked :class:`~anvilate.units.Quantity` values; tooth
counts are whole numbers of at least three.

Sources: ANSI/ASME B29.1 roller-chain dimensions and the standard chain-drive
rating practice given in *Machinery's Handbook*.
"""

from __future__ import annotations

from math import acos, cos, pi, sin

from ..units import Quantity, require_finite
from ..units.rotation import angular_speed_rad_per_s
from ._counting import whole_count_ceil
from ._power_transmission import _drive_refusal

__all__ = [
    "chain_length_in_pitches",
    "chordal_speed_variation",
    "minimum_sprocket_teeth_for_chordal_variation",
    "sprocket_pitch_diameter",
    "chain_speed",
    "chain_working_tension",
]

_CHAIN_INPUT_SOURCE = "the chain-drive drawing, operating duty, or selected chain catalogue"


def _require(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _drive_refusal(
            f"{name} must be a {expected} quantity; got {value!r}",
            subject=f"the {name} value {value!r}",
            source=_CHAIN_INPUT_SOURCE,
        )
    if not value.has_dimension(expected):
        raise _drive_refusal(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            subject=f"the {name} value {value}",
            source=_CHAIN_INPUT_SOURCE,
        )
    # Dimension is the easy half. A NaN magnitude passes every `<= 0` guard downstream
    # (all comparisons with NaN are False) and is then DROPPED by the max()/min() that
    # picks the governing case, so the answer comes back smaller, complete-looking, and
    # green. See units.require_finite.
    require_finite(value, name=name)


def _check_teeth(count: int, name: str) -> int:
    # Before the coercion, not after: `int(inf)` raises `OverflowError`, so the refusal
    # below — which is the right answer and says so in words — was unreachable for exactly
    # the input it describes, and the caller got an exception their contract does not name.
    require_finite(count, name=name)
    whole = int(count)
    if whole != count or whole <= 0:
        raise _drive_refusal(
            f"{name} must be a positive whole number of teeth; got {count}",
            subject=f"the {name} count {count}",
            source="the chain-drive drawing or selected sprocket catalogue",
        )
    # The chain wraps a sprocket as a polygon of links, and a polygon has at least three
    # sides: one tooth over sin(180 degrees) gave a pitch diameter of 8e18 mm.
    if whole < 3:
        raise _drive_refusal(
            f"{name} must be at least 3: the chain wraps the sprocket as a polygon of links, "
            f"and a polygon has three sides or more; got {whole}",
            subject=f"the {name} count {count}",
            source="the chain-drive drawing or selected sprocket catalogue",
        )
    return whole


def chain_length_in_pitches(
    *,
    small_sprocket_teeth: int,
    large_sprocket_teeth: int,
    center_distance: Quantity,
    chain_pitch: Quantity,
) -> float:
    """The roller-chain length in pitches (links) for a two-sprocket drive.

    Counts the whole links a chain needs to wrap an ``small_sprocket_teeth`` N₁
    and ``large_sprocket_teeth`` N₂ sprocket pair at a given ``center_distance`` C:

        L_p = 2·C_p + (N₁ + N₂)/2 + ((N₂ − N₁)/(2π))² / C_p

    where C_p = C/pitch is the centre distance expressed in pitches. ``chain_pitch``
    is the pitch (roller spacing) of the chain, and both it and ``center_distance``
    are positive lengths. The returned value is the exact (fractional) pitch count;
    round it *up* to a whole — preferably even — number of links for the build, and
    trim the centre distance to suit. Returns the dimensionless pitch count.
    """
    n1 = _check_teeth(small_sprocket_teeth, "small_sprocket_teeth")
    n2 = _check_teeth(large_sprocket_teeth, "large_sprocket_teeth")
    _require(center_distance, "[length]", "center_distance")
    _require(chain_pitch, "[length]", "chain_pitch")
    c = center_distance.to("mm").magnitude
    p = chain_pitch.to("mm").magnitude
    if p <= 0:
        raise _drive_refusal(
            f"chain_pitch must be positive; got {chain_pitch}",
            subject=f"the chain_pitch value {chain_pitch}",
            source="the selected roller-chain catalogue",
        )
    if c <= 0:
        raise _drive_refusal(
            f"center_distance must be positive; got {center_distance}",
            subject=f"the center_distance value {center_distance}",
            source="the chain-drive shaft-center drawing",
        )
    cp = c / p
    return 2.0 * cp + (n1 + n2) / 2.0 + ((n2 - n1) / (2.0 * pi)) ** 2 / cp


def chordal_speed_variation(*, sprocket_teeth: int) -> float:
    """The fractional chordal speed variation 1 − cos(π/N) of a chain sprocket.

    A chain rides the flats of a polygon, so its linear speed swings between ω·R
    at a tooth and ω·R·cos(π/N) at a flat as each of the ``sprocket_teeth`` N teeth
    engages — a fractional swing of 1 − cos(π/N) even at constant sprocket speed.
    The variation falls quickly with tooth count (about 4% at 11 teeth, 1.7% at
    17, under 1% past 23), which is why small sprockets run rough and drives avoid
    them. ``sprocket_teeth`` is a whole number of at least three. Returns the dimensionless
    peak-to-flat fraction of the chain speed.
    """
    n = _check_teeth(sprocket_teeth, "sprocket_teeth")
    return 1.0 - cos(pi / n)


def sprocket_pitch_diameter(*, chain_pitch: Quantity, sprocket_teeth: int) -> Quantity:
    """The pitch diameter of a chain sprocket, D = p/sin(π/N).

    The diameter of the pitch circle the chain rollers ride on: because the ``sprocket_teeth`` N
    rollers sit on a regular polygon of side equal to the ``chain_pitch`` p, the circumscribed
    circle has D = p/sin(π/N). It is the diameter that sets a chain drive's speed ratio and centre
    distance (and, with the pitch, the chordal action of :func:`chordal_speed_variation`). More
    teeth pack the same pitch onto a larger, smoother circle — D grows nearly linearly with N once
    past a dozen teeth. ``sprocket_teeth`` is a whole number of at least three. Returns the pitch
    diameter in millimetres.
    """
    _require(chain_pitch, "[length]", "chain_pitch")
    n = _check_teeth(sprocket_teeth, "sprocket_teeth")
    p = chain_pitch.to("mm").magnitude
    if p <= 0:
        raise _drive_refusal(
            "chain_pitch must be positive",
            subject=f"the chain_pitch value {chain_pitch}",
            source="the selected roller-chain catalogue",
        )
    return Quantity(magnitude=p / sin(pi / n), unit="mm")


def minimum_sprocket_teeth_for_chordal_variation(*, max_variation: float) -> int:
    """The fewest sprocket teeth N that hold the chordal speed variation below a limit.

    The sizing inverse of :func:`chordal_speed_variation`: solving 1 − cos(π/N) ≤
    ``max_variation`` for N gives N ≥ π/acos(1 − max_variation), rounded up to a whole
    tooth — the smallest sprocket a smoothness target allows. Tightening the target from
    2 % (16 teeth) to 1 % (23 teeth) forces a markedly bigger sprocket, the reason smooth
    drives avoid small sprockets. ``max_variation`` must be in (0, 1). Returns the minimum
    tooth count as an int.
    """
    require_finite(max_variation, name="max_variation")
    if not 0 < max_variation < 1:
        raise _drive_refusal(
            f"max_variation must be in (0, 1); got {max_variation}",
            subject=f"the max_variation value {max_variation}",
            source="the chain-drive smoothness requirement",
        )
    return whole_count_ceil(pi / acos(1.0 - max_variation))


def chain_speed(
    *, sprocket_teeth: int, chain_pitch: Quantity, rotational_speed: Quantity
) -> Quantity:
    """The mean linear chain speed v = N·p·n.

    A sprocket's pitch circle carries N·p of chain per revolution, so the chain's
    mean linear speed is v = N·p·n for a sprocket turning at speed n — the
    velocity that turns a tension into transmitted power (P = F·v). ``sprocket_teeth``
    N and ``chain_pitch`` p describe the sprocket, and ``rotational_speed`` n is its
    speed (rpm or rad/s — a rotational frequency). All must be positive. Returns
    the mean speed in m/s (the chordal action swings the instantaneous speed about
    it by :func:`chordal_speed_variation`).
    """
    n = _check_teeth(sprocket_teeth, "sprocket_teeth")
    _require(chain_pitch, "[length]", "chain_pitch")
    if not isinstance(rotational_speed, Quantity):
        raise _drive_refusal(
            f"rotational_speed must be a [frequency] quantity; got {rotational_speed!r}",
            subject=f"the rotational_speed value {rotational_speed!r}",
            source="the driving-shaft speed declaration",
        )
    if not rotational_speed.has_dimension("[frequency]"):
        raise _drive_refusal(
            f"rotational_speed must be a rotational-speed ([frequency]) quantity; got "
            f"{rotational_speed.dimensionality} ({rotational_speed})",
            subject=f"the rotational_speed value {rotational_speed}",
            source="the driving-shaft speed declaration",
        )
    p = chain_pitch.to("m").magnitude
    if p <= 0:
        raise _drive_refusal(
            f"chain_pitch must be positive; got {chain_pitch}",
            subject=f"the chain_pitch value {chain_pitch}",
            source="the selected roller-chain catalogue",
        )
    omega = angular_speed_rad_per_s(rotational_speed, name="rotational_speed")
    if omega <= 0:
        raise _drive_refusal(
            f"rotational_speed must be positive; got {rotational_speed}",
            subject=f"the rotational_speed value {rotational_speed}",
            source="the driving-shaft speed declaration",
        )
    rev_per_second = omega / (2.0 * pi)
    return Quantity(magnitude=n * p * rev_per_second, unit="m/s")


def chain_working_tension(*, power: Quantity, chain_speed: Quantity) -> Quantity:
    """The working (tight-side) tension F = P/v a roller chain carries.

    A chain drive transmits power as a tension on its tight strand pulling the driven
    sprocket, so the working tension is simply F = P/v for a transmitted ``power`` P
    at the mean ``chain_speed`` v (:func:`chain_speed`). Unlike a belt the chain has
    no meaningful slack-side pull to subtract — it does not rely on friction — so this
    single tension is the load to compare against the chain's rated tensile strength
    (through a service factor and a generous margin for fatigue and the chordal
    pulsation). ``power`` must be a power and ``chain_speed`` a positive velocity.
    Returns the tension in newtons.
    """
    _require(power, "[power]", "power")
    _require(chain_speed, "[velocity]", "chain_speed")
    p = power.to("W").magnitude
    v = chain_speed.to("m/s").magnitude
    if p <= 0:
        raise _drive_refusal(
            f"power must be positive; got {power}",
            subject=f"the transmitted power {power}",
            source="the chain-drive operating duty",
        )
    if v <= 0:
        raise _drive_refusal(
            f"chain_speed must be positive; got {chain_speed}",
            subject=f"the chain_speed value {chain_speed}",
            source="the sprocket geometry and driving-shaft speed",
        )
    return Quantity(magnitude=p / v, unit="N")
