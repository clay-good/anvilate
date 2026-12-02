"""Worked example: a bolted splice under combined shear and tension, where the interaction governs.

A bolt that carries a transverse load *and* an axial pull is not safe just because each of
those passes on its own. AISC 360-16 §J3.7 screens the two together through the von Mises
equivalent stress σ′ = √(σ_t² + 3·τ²), and because any shear at all pushes σ′ above the
tension stress while any tension pushes the shear ratio past the pure-shear line, the combined
check is *always* tighter than either the bolt-shear (§J3.6) or bolt-tension (§J3.6) check read
alone. The model-level screen (:func:`screen_bolted_connection`) runs all five modes — bolt
shear, plate bearing, §J3.10 edge tear-out, bolt tension, and the §J3.7 interaction — from one
connection object and reports the governing margin, which is the call an agent makes instead of
working each clause by hand.

This example screens a **24 mm bolt in double shear through a 20 mm plate, carrying a 58 kN
transverse load and a 44 kN axial tension**, with a 50 mm edge distance, both parts ASTM-A36.
The point of the arithmetic is that the two single-mode checks look comfortable — the bolt
shear stress τ = 64.10 MPa clears at a safety factor of **2.25**, and the bolt tension stress
σ_t = 97.26 MPa clears at **2.57** — yet the §J3.7 interaction stress σ′ = 147.61 MPa lands at
a safety factor of only **1.69**, and *that* is the governing mode. Plate bearing (**2.07**)
and edge tear-out (**6.29**) carry more margin still. Every mode clears the 1.5 minimum, so the
joint passes, but it passes on an interaction that neither single-axis check would have found.

Run it directly (``python examples/bolted_connection_combined_load.py``); ``bolted_connection``
is also exercised in the test suite.
"""

from __future__ import annotations

from anvilate.packs.structural import BoltedConnection, screen_bolted_connection
from anvilate.scorecard import CheckStatus
from anvilate.units import Quantity


def _connection() -> BoltedConnection:
    return BoltedConnection(
        name="bracket splice",
        bolt_diameter=Quantity.parse("24 mm"),
        shear_planes=2,
        plate_thickness=Quantity.parse("20 mm"),
        load=Quantity.parse("58 kN"),
        tension=Quantity.parse("44 kN"),
        edge_distance=Quantity.parse("50 mm"),
        bolt_material="ASTM-A36",
        plate_material="ASTM-A36",
    )


def bolted_connection():
    """The bolted splice screened across shear, bearing, tear-out, tension, and the interaction."""
    return screen_bolted_connection(_connection(), required_safety_factor=1.5)


def _by_suffix(card, suffix: str):
    for entry in card.entries:
        if entry.name.endswith(suffix):
            return entry
    raise KeyError(suffix)


def bolted_connection_figures() -> dict[str, float]:
    """The numbers this example's prose turns on."""
    card = bolted_connection()
    shear = _by_suffix(card, "bolt shear")
    tension = _by_suffix(card, "bolt tension")
    combined = _by_suffix(card, "combined tension+shear")
    return {
        "combined_safety_factor": combined.safety_factor,
        "combined_stress_mpa": combined.derivation.result.value.to("MPa").magnitude,
        "bolt_shear_safety_factor": shear.safety_factor,
        "bolt_shear_stress_mpa": shear.derivation.result.value.to("MPa").magnitude,
        "bolt_tension_safety_factor": tension.safety_factor,
        "bolt_tension_stress_mpa": tension.derivation.result.value.to("MPa").magnitude,
        "plate_bearing_safety_factor": _by_suffix(card, "plate bearing").safety_factor,
        "edge_tear_out_safety_factor": _by_suffix(card, "edge tear-out").safety_factor,
    }


def main() -> None:
    card = bolted_connection()
    figures = bolted_connection_figures()
    print("--- 24 mm bolt, double shear, 20 mm plate, 58 kN load + 44 kN tension")
    for entry in card.entries:
        factor = f"SF {entry.safety_factor:.2f}" if entry.safety_factor else entry.status.value
        print(f"  {entry.name}: {factor}")
    state = "PASS" if card.status is CheckStatus.PASS else card.status.value
    print(f"  overall: {state}")
    print()
    sf = figures["combined_safety_factor"]
    print(f"combined tension+shear stress σ′: {figures['combined_stress_mpa']:.2f} MPa")
    print(f"governing mode: the §J3.7 interaction at a safety factor of {sf:.2f}")


if __name__ == "__main__":
    main()
