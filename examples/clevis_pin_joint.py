"""Worked example: a clevis pin joint screened across all four failure modes, end to end.

A clevis carries its load through a pin in double shear, and that one load has to survive four
ways of failing: the pin shearing across its two planes, the clevis ears crushing where the
pin bears on them, the ears tearing in net tension across the hole, and the pin tearing out
through the material ahead of it. The model-level screen (:func:`screen_clevis`) sizes all
four from one geometry-and-load object and reports the governing margin — the call an agent
makes, rather than working each Shigley mode by hand.

This example screens a **40 mm wide clevis with a 12 mm pin under a 20 kN load**, ears 30 mm
deep over a 20 mm gap, pin allowable shear 240 MPa and the ears' allowables 250 MPa. The
arithmetic is worth seeing because the modes do not rank the way the biggest number suggests:
the pin in double shear sees τ_p = 88.42 MPa, a safety factor of **2.71**, and that is the
governing mode. Ear bearing (**3.00**), tear-out (**2.90**), and net tension (**4.50**) all
carry more margin. All four clear the 2.0 minimum, so the joint passes on its weakest mode.

Run it directly (``python examples/clevis_pin_joint.py``); ``clevis`` is also exercised in
the test suite.
"""

from __future__ import annotations

from anvilate.packs.parts import Clevis, screen_clevis
from anvilate.scorecard import CheckStatus
from anvilate.units import Quantity


def _clevis() -> Clevis:
    return Clevis(
        name="clevis",
        width=Quantity.parse("40 mm"),
        gap=Quantity.parse("20 mm"),
        depth=Quantity.parse("30 mm"),
        height=Quantity.parse("50 mm"),
        base_thickness=Quantity.parse("12 mm"),
        pin_diameter=Quantity.parse("12 mm"),
        pin_height=Quantity.parse("34 mm"),
        load=Quantity.parse("20 kN"),
        pin_allowable_shear=Quantity.parse("240 MPa"),
        allowable_bearing=Quantity.parse("250 MPa"),
        allowable_tension=Quantity.parse("250 MPa"),
        allowable_shear=Quantity.parse("145 MPa"),
    )


def clevis():
    """The clevis screened across pin shear, bearing, net tension, and tear-out."""
    return screen_clevis(_clevis())


def _by_suffix(card, suffix: str):
    for entry in card.entries:
        if entry.name.endswith(suffix):
            return entry
    raise KeyError(suffix)


def clevis_figures() -> dict[str, float]:
    """The numbers this example's prose turns on."""
    card = clevis()
    pin = _by_suffix(card, "pin shear")
    return {
        "pin_shear_safety_factor": pin.safety_factor,
        "pin_shear_stress_mpa": pin.derivation.result.value.to("MPa").magnitude,
        "bearing_safety_factor": _by_suffix(card, "bearing").safety_factor,
        "net_tension_safety_factor": _by_suffix(card, "net tension").safety_factor,
        "shear_out_safety_factor": _by_suffix(card, "shear-out").safety_factor,
    }


def main() -> None:
    card = clevis()
    figures = clevis_figures()
    print("--- 40 mm clevis, 12 mm pin, 20 kN load")
    for entry in card.entries:
        factor = f"SF {entry.safety_factor:.2f}" if entry.safety_factor else entry.status.value
        print(f"  {entry.name}: {factor}")
    state = "PASS" if card.status is CheckStatus.PASS else card.status.value
    print(f"  overall: {state}")
    print()
    sf = figures["pin_shear_safety_factor"]
    print(f"pin shear stress τ_p: {figures['pin_shear_stress_mpa']:.2f} MPa")
    print(f"governing mode: pin shear at a safety factor of {sf:.2f}")


if __name__ == "__main__":
    main()
