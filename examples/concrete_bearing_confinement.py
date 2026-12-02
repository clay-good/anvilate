"""Worked example: a column base plate bearing on a concrete pedestal, end to end.

Where a steel column's base plate presses on a concrete pedestal, the concrete can carry
more than its unconfined strength because the surrounding material confines the loaded
patch. ACI 318-19 §22.8.3 credits this with a factor √(A₂/A₁) — the square root of the
support area over the bearing area — but caps it at 2. The model-level screen
(:func:`screen_concrete_bearing`) takes the plate, the pedestal, and the load as one object,
applies the cap, and scores the bearing strength against the required factor of safety.

This example screens a **200 × 200 mm plate (A₁ = 40000 mm²) on a 500 × 500 mm pedestal
(A₂ = 250000 mm²)** of 25 MPa concrete, under an 800 kN column load. The arithmetic is worth
seeing because the cap is the whole point: the area ratio A₂/A₁ = 6.25 would give a
confinement factor √6.25 = 2.50, but §22.8.3 holds it to 2, so the nominal bearing strength
(the ACI bearing coefficient times f′c times A₁, lifted by the capped factor) is 1700 kN.
Against the 800 kN load that is a safety factor of **2.12** — the plate would be undersized
if the screen had trusted the uncapped 2.50.

Run it directly (``python examples/concrete_bearing_confinement.py``); ``concrete_bearing``
is also exercised in the test suite.
"""

from __future__ import annotations

from anvilate.packs.structural import ConcreteBearing, screen_concrete_bearing
from anvilate.scorecard import CheckStatus
from anvilate.units import Quantity


def _bearing() -> ConcreteBearing:
    return ConcreteBearing(
        name="pedestal",
        bearing_area=Quantity.parse("40000 mm**2"),
        support_area=Quantity.parse("250000 mm**2"),
        concrete_strength=Quantity.parse("25 MPa"),
        load=Quantity.parse("800 kN"),
    )


def concrete_bearing():
    """The pedestal screened for bearing to ACI 318-19 §22.8.3."""
    return screen_concrete_bearing(_bearing(), required_safety_factor=2.0)


def concrete_bearing_figures() -> dict[str, float]:
    """The numbers this example's prose turns on."""
    entry = concrete_bearing().entries[0]
    bearing = _bearing()
    ratio = bearing.support_area.to("mm**2").magnitude / bearing.bearing_area.to("mm**2").magnitude
    return {
        "bearing_safety_factor": entry.safety_factor,
        "bearing_capacity_kn": entry.derivation.result.value.to("kN").magnitude,
        "area_ratio": ratio,
        "uncapped_confinement_factor": ratio**0.5,
    }


def main() -> None:
    card = concrete_bearing()
    figures = concrete_bearing_figures()
    print("--- 200×200 plate on 500×500 pedestal, 25 MPa concrete, 800 kN column load")
    for entry in card.entries:
        factor = f"SF {entry.safety_factor:.2f}" if entry.safety_factor else entry.status.value
        print(f"  {entry.name}: {factor}  [{entry.reference}]")
    state = "PASS" if card.status is CheckStatus.PASS else card.status.value
    print(f"  overall: {state}")
    print()
    print(f"area ratio A2/A1: {figures['area_ratio']:.2f}")
    print(f"confinement factor: uncapped {figures['uncapped_confinement_factor']:.2f}, capped at 2")
    print(f"bearing capacity B_n: {figures['bearing_capacity_kn']:.0f} kN")
    print(f"factor of safety: {figures['bearing_safety_factor']:.2f}")


if __name__ == "__main__":
    main()
