"""T1 analytical cooling-tower performance checks (closed-form).

A cooling tower rejects heat by evaporating a little of the water it cools, and the hard floor on
how cold it can get is not the air temperature but the *wet-bulb* temperature — the coldest a wetted
surface reaches as water evaporates into the passing air. Every tower's performance is described in
two temperature differences measured against that floor, and one ratio built from them.

The *range* is how much the tower actually cools the water: R = T_hot − T_cold, the drop from the
hot water entering to the cold water leaving. It is set by the heat load and the water flow, not by
the tower — a bigger load over the same flow means a wider range. The *approach* is how close the
leaving water gets to the wet-bulb floor: A = T_cold − T_wb. The approach is the true measure of
tower size and capability: a tower can never reach the wet-bulb (that would need infinite size), and
pushing the approach from 5 °C down to 3 °C costs a disproportionately larger tower.

Together they give the tower *effectiveness* ε = R/(R + A): the fraction of the maximum possible
cooling — the full drop from the hot water down to the wet-bulb, R + A = T_hot − T_wb — that the
tower achieves. It pairs with :mod:`anvilate.analysis.psychrometrics` (which supplies the wet-bulb
and the air-side loads) and :mod:`anvilate.analysis.refrigeration` (whose condensers it cools).

Sources: ASHRAE *Handbook - HVAC Systems and Equipment* and the Cooling
Technology Institute practice for the range, approach and evaporation relations.
"""

from __future__ import annotations

from ..refusal import RefusalError, Remedy
from ..units import Quantity, require_finite
from ..units.temperature import temperature_difference_kelvin

_THERMAL_SOURCE = "the tower's design or measured water and wet-bulb temperatures"
_WATER_BALANCE_SOURCE = "the tower's water balance (evaporation, blowdown, drift, and cycles)"
_FLOW_SOURCE = "the circulating-water flow and its cited specific and latent heats"


class _CoolingTowerInputError(RefusalError, ValueError):
    """A cooling-tower input that cannot be used without correction."""


def _cooling_tower_refusal(message: str, *, subject: str, source: str) -> _CoolingTowerInputError:
    return _CoolingTowerInputError(
        message,
        remedies=(Remedy(action="replace", subject=subject, source=source),),
    )


def _cooling_tower_input_source(name: str) -> str:
    if name in {"blowdown_rate", "cycles_of_concentration", "drift_rate", "evaporation_rate"}:
        return _WATER_BALANCE_SOURCE
    if name in {"circulating_flow", "latent_heat", "specific_heat"}:
        return _FLOW_SOURCE
    return _THERMAL_SOURCE


__all__ = [
    "cooling_tower_approach",
    "cooling_tower_blowdown_rate",
    "cooling_tower_effectiveness",
    "cooling_tower_evaporation_rate",
    "cooling_tower_makeup_rate",
    "cooling_tower_range",
]


def cooling_tower_range(
    *,
    hot_water_temperature: Quantity,
    cold_water_temperature: Quantity,
) -> Quantity:
    """The cooling-tower range, R = T_hot − T_cold.

    How far the tower cools the circulating water: the drop from the ``hot_water_temperature`` T_hot
    entering the tower to the ``cold_water_temperature`` T_cold leaving it, R = T_hot − T_cold. The
    range is fixed by the heat load and the water flow (Q = ṁ·c·R), not by the tower itself — the
    same tower shows a wider range under a heavier load. Feeds
    :func:`cooling_tower_effectiveness`. Returns the range as a temperature difference in K.
    """
    _absolute(hot_water_temperature, "[temperature]", "hot_water_temperature")
    _absolute(cold_water_temperature, "[temperature]", "cold_water_temperature")
    t_hot = hot_water_temperature.to("K").magnitude
    t_cold = cold_water_temperature.to("K").magnitude
    if t_hot <= t_cold:
        raise _cooling_tower_refusal(
            "hot_water_temperature must exceed cold_water_temperature",
            subject="hot_water_temperature and cold_water_temperature",
            source=_THERMAL_SOURCE,
        )
    return Quantity(magnitude=t_hot - t_cold, unit="K")


def cooling_tower_approach(
    *,
    cold_water_temperature: Quantity,
    wet_bulb_temperature: Quantity,
) -> Quantity:
    """The cooling-tower approach, A = T_cold − T_wb.

    How close the leaving water gets to the thermodynamic floor: the gap from the
    ``cold_water_temperature`` T_cold down to the entering-air ``wet_bulb_temperature`` T_wb,
    A = T_cold − T_wb. The wet-bulb is the coldest evaporation can reach, so the approach can never
    fall to zero — and squeezing it smaller costs a disproportionately larger tower, which is why
    the approach, not the range, is the real measure of tower capability. Raises if the cold water
    is at or below the wet-bulb (physically impossible for an evaporative tower). Returns the
    approach as a temperature difference in K.
    """
    _absolute(cold_water_temperature, "[temperature]", "cold_water_temperature")
    _absolute(wet_bulb_temperature, "[temperature]", "wet_bulb_temperature")
    t_cold = cold_water_temperature.to("K").magnitude
    t_wb = wet_bulb_temperature.to("K").magnitude
    if t_cold <= t_wb:
        raise _cooling_tower_refusal(
            "cold_water_temperature must exceed wet_bulb_temperature "
            "(a tower cannot cool below the wet-bulb)",
            subject="cold_water_temperature and wet_bulb_temperature",
            source=_THERMAL_SOURCE,
        )
    return Quantity(magnitude=t_cold - t_wb, unit="K")


def cooling_tower_effectiveness(*, range_: Quantity, approach: Quantity) -> float:
    """The cooling-tower effectiveness, ε = R/(R + A).

    The fraction of the maximum possible cooling the tower achieves: the actual ``range_`` R (from
    :func:`cooling_tower_range`) over the largest drop thermodynamically available — from the hot
    water all the way down to the wet-bulb, R + A, where the ``approach`` A comes from
    :func:`cooling_tower_approach`. A small approach relative to the range means ε near 1 (the water
    leaves close to the wet-bulb floor); a large approach means the tower is leaving much of the
    available cooling on the table. Returns the dimensionless effectiveness (0 to 1).
    """
    _check(range_, "[temperature]", "range_")
    _check(approach, "[temperature]", "approach")
    r = temperature_difference_kelvin(range_, name="range_")
    a = temperature_difference_kelvin(approach, name="approach")
    if r <= 0:
        raise _cooling_tower_refusal(
            "range_ must be a positive temperature difference",
            subject="range_",
            source=_THERMAL_SOURCE,
        )
    if a < 0:
        raise _cooling_tower_refusal(
            "approach must be a non-negative temperature difference",
            subject="approach",
            source=_THERMAL_SOURCE,
        )
    return r / (r + a)


def cooling_tower_blowdown_rate(
    *,
    evaporation_rate: Quantity,
    cycles_of_concentration: float,
) -> Quantity:
    """The cooling-tower blowdown rate, B = E/(COC − 1).

    Evaporation leaves dissolved solids behind, so their concentration climbs until a bleed stream
    (blowdown) carries them out. At steady state the salt balance fixes the blowdown from the
    ``evaporation_rate`` E and the ``cycles_of_concentration`` COC (the ratio of circulating- to
    makeup-water salt concentration): B = E/(COC − 1), drift neglected. Running more cycles (higher
    COC) saves water by shrinking the blowdown, but only until scaling or corrosion limits force a
    ceiling — which is why COC is the central water-treatment lever. COC must exceed 1 (you cannot
    concentrate less than the makeup). Returns the blowdown rate in the evaporation rate's flow
    units.
    """
    require_finite(cycles_of_concentration, name="cycles_of_concentration")
    _check(evaporation_rate, "[volume]/[time]", "evaporation_rate")
    e = evaporation_rate.to("m**3/s").magnitude
    if e < 0:
        raise _cooling_tower_refusal(
            "evaporation_rate must be non-negative",
            subject="evaporation_rate",
            source=_WATER_BALANCE_SOURCE,
        )
    if cycles_of_concentration <= 1.0:
        raise _cooling_tower_refusal(
            "cycles_of_concentration must be greater than 1",
            subject="cycles_of_concentration",
            source=_WATER_BALANCE_SOURCE,
        )
    return Quantity(magnitude=e / (cycles_of_concentration - 1.0), unit="m**3/s")


def cooling_tower_evaporation_rate(
    *,
    circulating_flow: Quantity,
    cooling_range: Quantity,
    specific_heat: Quantity,
    latent_heat: Quantity,
) -> Quantity:
    """The evaporation loss that does the cooling, E = V·c·R/h_fg.

    The first term of the whole water balance, and the one the module could not previously
    produce: both :func:`cooling_tower_blowdown_rate` and :func:`cooling_tower_makeup_rate`
    *consume* an evaporation rate, so without this the chain had to start with a guess.

    A tower cools by boiling off a little of what it circulates. Setting the heat removed equal to
    the latent heat carried away, ṁ_water·c·R = ṁ_evap·h_fg, and dividing through by the water
    density — which cancels, since both flows are the same liquid — gives E = V·c·R/h_fg from the
    ``circulating_flow`` V, the ``cooling_range`` R (see :func:`cooling_tower_range`), the water
    ``specific_heat`` c, and the ``latent_heat`` of vaporisation h_fg at the operating temperature.

    500 m³/h over a 5.5 K range loses 4.735 m³/h, or 0.95% of the circulating flow — the origin of
    the "about 1% per 10 °F of range" rule of thumb every tower vendor quotes. Using the rule
    directly bakes in a fixed c and h_fg, which is why this takes both as inputs rather than
    assuming ambient water. Returns the evaporation rate in m³/s.
    """
    _check(circulating_flow, "[volume]/[time]", "circulating_flow")
    _check(cooling_range, "[temperature]", "cooling_range")
    _check(specific_heat, "[energy]/[mass]/[temperature]", "specific_heat")
    _check(latent_heat, "[energy]/[mass]", "latent_heat")
    v = circulating_flow.to("m**3/s").magnitude
    # A range is a temperature DIFFERENCE: "5.5 degC" would convert to 278.65 K. That check now
    # lives in units.temperature, which every difference-taking function in the library shares.
    r = temperature_difference_kelvin(cooling_range, name="cooling_range")
    c = specific_heat.to("J/kg/K").magnitude
    h_fg = latent_heat.to("J/kg").magnitude
    if v < 0:
        raise _cooling_tower_refusal(
            f"circulating_flow must be non-negative; got {circulating_flow}",
            subject="circulating_flow",
            source=_FLOW_SOURCE,
        )
    if r < 0:
        raise _cooling_tower_refusal(
            f"cooling_range must be non-negative; got {cooling_range}",
            subject="cooling_range",
            source=_THERMAL_SOURCE,
        )
    for subject, magnitude in (("specific_heat", c), ("latent_heat", h_fg)):
        if magnitude <= 0:
            raise _cooling_tower_refusal(
                "specific_heat and latent_heat must be positive",
                subject=subject,
                source=_FLOW_SOURCE,
            )
    return Quantity(magnitude=v * c * r / h_fg, unit="m**3/s")


def cooling_tower_makeup_rate(
    *,
    evaporation_rate: Quantity,
    blowdown_rate: Quantity,
    drift_rate: Quantity | None = None,
) -> Quantity:
    """The cooling-tower makeup water rate, M = E + B + D.

    A tower must replace every drop it loses, so the makeup equals the sum of the losses: the
    ``evaporation_rate`` E (the useful loss that does the cooling), the ``blowdown_rate`` B (the
    bleed that controls dissolved solids, see :func:`cooling_tower_blowdown_rate`), and the small
    windage/``drift_rate`` D of entrained droplets (taken as zero if omitted). M = E + B + D is the
    number that sizes the makeup supply and the water bill. Evaporation dominates, but blowdown is
    the part water treatment can shrink. Returns the makeup rate in m³/s.
    """
    _check(evaporation_rate, "[volume]/[time]", "evaporation_rate")
    _check(blowdown_rate, "[volume]/[time]", "blowdown_rate")
    e = evaporation_rate.to("m**3/s").magnitude
    b = blowdown_rate.to("m**3/s").magnitude
    d = 0.0
    if drift_rate is not None:
        _check(drift_rate, "[volume]/[time]", "drift_rate")
        d = drift_rate.to("m**3/s").magnitude
        if d < 0:
            raise _cooling_tower_refusal(
                "drift_rate must be non-negative",
                subject="drift_rate",
                source=_WATER_BALANCE_SOURCE,
            )
    for subject, magnitude in (("evaporation_rate", e), ("blowdown_rate", b)):
        if magnitude < 0:
            raise _cooling_tower_refusal(
                "evaporation_rate and blowdown_rate must be non-negative",
                subject=subject,
                source=_WATER_BALANCE_SOURCE,
            )
    return Quantity(magnitude=e + b + d, unit="m**3/s")


def _absolute(value: Quantity, expected: str, name: str) -> None:
    """An absolute temperature: a temperature quantity strictly above 0 K.

    A Celsius reading typed with a kelvin unit (-10 K for -10 degC) is the ordinary way to get
    one wrong, and a formula that only subtracts temperatures carries it on without complaint.
    """
    _check(value, expected, name)
    if value.to("K").magnitude <= 0:
        raise _cooling_tower_refusal(
            f"{name} must be above absolute zero; got {value}",
            subject=name,
            source=_cooling_tower_input_source(name),
        )


def _check(value: Quantity, expected: str, name: str) -> None:
    if not isinstance(value, Quantity):
        raise _cooling_tower_refusal(
            f"{name} must be a {expected} quantity; got {value!r}",
            subject=name,
            source=_cooling_tower_input_source(name),
        )
    if not value.has_dimension(expected):
        raise _cooling_tower_refusal(
            f"{name} must be a {expected} quantity; got {value.dimensionality} ({value})",
            subject=name,
            source=_cooling_tower_input_source(name),
        )
    # The dimension is the easy half. Every comparison with NaN is False, so a NaN walks
    # past whatever `<= 0` guard follows; an infinity passes it too and then divides to
    # zero or overflows an `int()`. The `_require` helper in forty-eight sibling modules
    # has called this since it was written and this one, in a hundred and sixty-four, did
    # not — the same helper in two generations.
    require_finite(value, name=name)
