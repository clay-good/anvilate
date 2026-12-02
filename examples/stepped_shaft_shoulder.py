"""Worked example: a stepped drive shaft screened at its shoulder, end to end.

A shaft that steps down from one diameter to another carries torque and a bending moment
through the fillet at the shoulder, where both stresses are raised by a concentration factor.
The model-level screen (:func:`screen_stepped_shaft`) checks three things at the smallest
diameter: the shear from torsion, the bending stress, and the von Mises combination of the
two — because a shaft can pass each stress on its own and still fail where they add. It is
the call an agent makes, following Shigley's round-shaft treatment.

This example screens a **drive shaft stepping 20 → 30 → 25 mm** under a 40 N·m torque and a
30 N·m bending moment, with shoulder concentration factors K_ts = 1.6 (torsion) and K_t = 1.9
(bending), in ASTM A36 (allowables 145 MPa shear, 250 MPa bending). The arithmetic is worth
seeing because the combined mode is the one that governs. At the 20 mm step the torsional
shear is τ = K_ts·16T/(πd³) = 40.74 MPa (a safety factor of **3.56**) and the bending stress
is σ = K_t·32M/(πd³) = 72.57 MPa (**3.44**). Neither alone is close to the limit — but the
von Mises stress σ′ = √(σ² + 3τ²) = 101.23 MPa brings the margin down to **2.47**, the
governing check. It still clears the 2.0 minimum, so the shoulder passes.

Run it directly (``python examples/stepped_shaft_shoulder.py``); ``stepped_shaft`` is also
exercised in the test suite.
"""

from __future__ import annotations

from anvilate.packs.parts import SteppedShaft, screen_stepped_shaft
from anvilate.scorecard import CheckStatus


def _step(diameter_mm: float, length_mm: float) -> dict:
    return {
        "diameter": {"magnitude": diameter_mm, "unit": "mm"},
        "length": {"magnitude": length_mm, "unit": "mm"},
    }


#: A drive shaft stepping 20 → 30 → 25 mm, loaded in torsion and bending.
_SHAFT = {
    "name": "drive-shaft",
    "material": "ASTM-A36",
    "steps": [_step(20.0, 40.0), _step(30.0, 60.0), _step(25.0, 30.0)],
    "torque": {"magnitude": 40.0, "unit": "N*m"},
    "bending_moment": {"magnitude": 30.0, "unit": "N*m"},
    "shoulder_stress_concentration": 1.6,
    "shoulder_bending_stress_concentration": 1.9,
    "allowable_shear": {"magnitude": 145.0, "unit": "MPa"},
    "allowable_bending": {"magnitude": 250.0, "unit": "MPa"},
}


def stepped_shaft():
    """The shaft screened at its shoulder for torsion, bending, and their combination."""
    return screen_stepped_shaft(SteppedShaft.model_validate(_SHAFT))


def _by_suffix(card, suffix: str):
    for entry in card.entries:
        if entry.name.endswith(suffix):
            return entry
    raise KeyError(suffix)


def stepped_shaft_figures() -> dict[str, float]:
    """The numbers this example's prose turns on."""
    card = stepped_shaft()
    torsion = _by_suffix(card, "torsion")
    bending = _by_suffix(card, "bending")
    combined = _by_suffix(card, "combined")
    return {
        "torsion_safety_factor": torsion.safety_factor,
        "bending_safety_factor": bending.safety_factor,
        "combined_safety_factor": combined.safety_factor,
        "torsion_stress_mpa": torsion.derivation.result.value.to("MPa").magnitude,
        "bending_stress_mpa": bending.derivation.result.value.to("MPa").magnitude,
        "von_mises_stress_mpa": combined.derivation.result.value.to("MPa").magnitude,
    }


def main() -> None:
    card = stepped_shaft()
    figures = stepped_shaft_figures()
    print("--- drive shaft 20 → 30 → 25 mm, 40 N·m torque, 30 N·m bending")
    for entry in card.entries:
        factor = f"SF {entry.safety_factor:.2f}" if entry.safety_factor else entry.status.value
        print(f"  {entry.name}: {factor}")
    state = "PASS" if card.status is CheckStatus.PASS else card.status.value
    print(f"  overall: {state}")
    print()
    print(f"torsional shear τ:  {figures['torsion_stress_mpa']:.2f} MPa")
    print(f"bending stress σ:   {figures['bending_stress_mpa']:.2f} MPa")
    print(f"von Mises σ′:       {figures['von_mises_stress_mpa']:.2f} MPa")
    print(f"combined governs at a safety factor of {figures['combined_safety_factor']:.2f}")


if __name__ == "__main__":
    main()
