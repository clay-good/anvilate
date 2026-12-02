"""Worked example: an NDS sawn-lumber joist, screened by hand-worked numbers.

A rectangular sawn-lumber beam on two supports is screened to the NDS (National Design
Specification for Wood Construction): its bending stress against the reference bending design
value, its shear against the reference shear value, and — when a deflection limit is given —
its mid-span deflection against that limit. Each reference value carries the adjustment-factor
chain the NDS applies to it (C_D for load duration, C_F for size, and so on), checked against
NDS Table 4.3.1 when the beam is built.

This example screens a **2x10 Douglas Fir-Larch No. 2 joist** (a 1.5 x 9.25 in dressed
section) spanning **12 ft** under an **80 lb/ft** distributed load, the textbook case. The
arithmetic is worth seeing because the screen reproduces it exactly: the bending moment
w·L²/8 over the section modulus S = b·d²/6 = 21.4 in³ gives a bending stress of
f_b = 807.9 psi. The reference F_b = 900 psi lifted by the size factor C_F = 1.1 gives an
adjusted F'_b = 990 psi, for a bending safety factor of **1.23**. Shear is far less critical at
a safety factor of **3.47**, and the mid-span deflection clears its 0.4 in limit. All three
checks pass.

Run it directly (``python examples/timber_beam_nds.py``); ``timber_beam`` is also exercised in
the test suite.
"""

from __future__ import annotations

from anvilate.packs.timber import TimberBeam, screen_timber_beam
from anvilate.scorecard import CheckStatus

_DESIGN_VALUE = {
    "standard": "NDS",
    "edition": "2018",
    "table": "Supplement Table 4A",
    "species": "Douglas Fir-Larch",
    "grade": "No. 2",
    "size_classification": "dimension lumber",
}

#: A 2x10 Douglas Fir-Larch No. 2 joist, 12 ft, 80 lb/ft.
_JOIST = {
    "name": "joist",
    "width": {"magnitude": 1.5, "unit": "inch"},
    "depth": {"magnitude": 9.25, "unit": "inch"},
    "span": {"magnitude": 12.0, "unit": "ft"},
    "load": {"magnitude": 80.0, "unit": "lbf/ft"},
    "bending": {**_DESIGN_VALUE, "property": "F_b", "value": {"magnitude": 900.0, "unit": "psi"}},
    "shear": {**_DESIGN_VALUE, "property": "F_v", "value": {"magnitude": 180.0, "unit": "psi"}},
    "modulus": {
        **_DESIGN_VALUE,
        "property": "E",
        "value": {"magnitude": 1_600_000.0, "unit": "psi"},
    },
    "bending_factors": {"C_D": 1.0, "C_F": 1.1},
    "shear_factors": {"C_D": 1.0},
    "deflection_limit": {"magnitude": 0.4, "unit": "inch"},
}


def nds_joist():
    """The joist screened to the NDS: bending, shear and deflection."""
    return screen_timber_beam(TimberBeam.model_validate(_JOIST))


def timber_beam() -> dict[str, float]:
    """The safety factors this example's prose turns on."""
    entries = {e.name.removeprefix("joist "): e for e in nds_joist().entries}
    return {
        "bending_safety_factor": entries["bending"].safety_factor,
        "shear_safety_factor": entries["shear"].safety_factor,
    }


def main() -> None:
    card = nds_joist()
    print("--- 2x10 Douglas Fir-Larch No. 2 joist, 12 ft span, 80 lb/ft")
    for entry in card.entries:
        factor = f"SF {entry.safety_factor:.2f}" if entry.safety_factor else entry.status.value
        print(f"  {entry.name}: {factor}")
    state = "PASS" if card.status is CheckStatus.PASS else card.status.value
    print(f"  overall: {state}")
    print()
    figures = timber_beam()
    print(f"bending governs at a safety factor of {figures['bending_safety_factor']:.2f}")
    print(f"shear is comfortable at {figures['shear_safety_factor']:.2f}")


if __name__ == "__main__":
    main()
