"""Worked example: a brace gusset plate screened for block shear, end to end.

A gusset plate at the end of a bracing member can tear out along an L-shaped failure
path — shear rupture down one leg and tension rupture across the other — before the plate
itself yields. AISC 360-16 §J4.3 sizes this block-shear capacity as the shear term plus the
tension term, each on its net area. The model-level screen (:func:`screen_gusset_plate`)
takes the plate and load as one object and scores the capacity against the required factor
of safety — the call an agent makes.

This example screens a **brace gusset in ASTM A36 steel** (F_u = 400 MPa) with a net shear
area of 1500 mm² and a net tension area of 500 mm², carrying a 200 kN brace force. The
arithmetic is worth seeing because the screen reproduces §J4.3 exactly: the capacity
R_n = 0.6·F_u·A_nv + F_u·A_nt = 0.6·400·1500 + 400·500 = 560 kN. Against the 200 kN force
that is a safety factor of **2.80**, which clears the 2.0 minimum with room to spare.

Run it directly (``python examples/gusset_block_shear.py``); ``gusset_plate`` is also
exercised in the test suite.
"""

from __future__ import annotations

from anvilate.packs.structural import GussetPlate, screen_gusset_plate
from anvilate.scorecard import CheckStatus
from anvilate.units import Quantity


def _gusset() -> GussetPlate:
    return GussetPlate(
        name="brace_gusset",
        net_shear_area=Quantity.parse("1500 mm**2"),
        net_tension_area=Quantity.parse("500 mm**2"),
        load=Quantity.parse("200 kN"),
        material="ASTM-A36",
    )


def gusset_plate():
    """The gusset screened for block-shear rupture to AISC 360-16 §J4.3."""
    return screen_gusset_plate(_gusset(), required_safety_factor=2.0)


def gusset_plate_figures() -> dict[str, float]:
    """The numbers this example's prose turns on."""
    entry = gusset_plate().entries[0]
    return {
        "block_shear_safety_factor": entry.safety_factor,
        "block_shear_capacity_kn": entry.derivation.result.value.to("kN").magnitude,
    }


def main() -> None:
    card = gusset_plate()
    figures = gusset_plate_figures()
    print("--- brace gusset, ASTM A36, A_nv = 1500 mm², A_nt = 500 mm², 200 kN brace force")
    for entry in card.entries:
        factor = f"SF {entry.safety_factor:.2f}" if entry.safety_factor else entry.status.value
        print(f"  {entry.name}: {factor}  [{entry.reference}]")
    state = "PASS" if card.status is CheckStatus.PASS else card.status.value
    print(f"  overall: {state}")
    print()
    print(f"block-shear capacity R_n: {figures['block_shear_capacity_kn']:.0f} kN")
    print(f"factor of safety: {figures['block_shear_safety_factor']:.2f}")


if __name__ == "__main__":
    main()
