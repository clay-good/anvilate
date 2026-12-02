"""Worked example: a driven pile in clay, screened by the α-method, end to end.

A single driven pile carries its load two ways: skin friction down the shaft and end bearing
at the toe. In cohesive soil the α-method sizes the shaft from the undrained shear strength
scaled by an adhesion factor, and the end bearing from the classic N_c = 9 for a deep
circular base. The model-level screen (:func:`screen_driven_pile`) takes the pile and soil as
one object, sums the two capacities, applies a geotechnical factor of safety to the ultimate
total, and returns a scorecard against the applied load — the call an agent makes, rather
than assembling the capacity primitives by hand.

This example screens a **0.4 m diameter pile, 15 m long, in a clay of s_u = 75 kPa** with an
adhesion factor α = 0.7, carrying a 350 kN axial load. The arithmetic is worth seeing: the
shaft friction α·s_u·π·D·L of 989.6 kN dominates the end bearing N_c·s_u·A_b of 84.8 kN, for
an ultimate capacity near 1,074 kN. Dividing by the standard factor of safety of 2.5 leaves
an allowable axial capacity of 429.8 kN, so against the 350 kN load the screen reports a
safety factor of **1.23** — adequate, with little room to grow the load.

Run it directly (``python examples/driven_pile_clay_capacity.py``); ``driven_pile`` is also
exercised in the test suite.
"""

from __future__ import annotations

from anvilate.packs.geotechnical import DrivenPile, screen_driven_pile
from anvilate.scorecard import CheckStatus
from anvilate.units import Quantity


def _pile() -> DrivenPile:
    return DrivenPile(
        diameter=Quantity.parse("0.4 m"),
        length=Quantity.parse("15 m"),
        undrained_shear_strength=Quantity.parse("75 kPa"),
        adhesion_factor=0.7,
        applied_load=Quantity.parse("350 kN"),
    )


def driven_pile():
    """The pile screened against its applied load by the α-method."""
    return screen_driven_pile(_pile())


def _input_magnitude(entry, symbol: str) -> float:
    for item in entry.derivation.inputs:
        if item.symbol == symbol:
            return item.value.to(item.unit).magnitude
    raise KeyError(symbol)


def driven_pile_figures() -> dict[str, float]:
    """The numbers this example's prose turns on."""
    entry = driven_pile().entries[0]
    shaft = _input_magnitude(entry, "Q_s")
    base = _input_magnitude(entry, "Q_b")
    return {
        "pile_safety_factor": entry.safety_factor,
        "shaft_friction_kn": shaft,
        "end_bearing_kn": base,
        "ultimate_capacity_kn": shaft + base,
        "allowable_capacity_kn": entry.derivation.result.value.to("kN").magnitude,
    }


def main() -> None:
    card = driven_pile()
    figures = driven_pile_figures()
    print("--- 0.4 m × 15 m driven pile, clay s_u = 75 kPa, α = 0.7, 350 kN load")
    for entry in card.entries:
        factor = f"SF {entry.safety_factor:.2f}" if entry.safety_factor else entry.status.value
        print(f"  {entry.name}: {factor}")
    state = "PASS" if card.status is CheckStatus.PASS else card.status.value
    print(f"  overall: {state}")
    print()
    print(f"shaft friction: {figures['shaft_friction_kn']:.1f} kN")
    print(f"end bearing:    {figures['end_bearing_kn']:.1f} kN")
    print(f"allowable capacity: {figures['allowable_capacity_kn']:.1f} kN")
    print(f"factor of safety: {figures['pile_safety_factor']:.2f}")


if __name__ == "__main__":
    main()
