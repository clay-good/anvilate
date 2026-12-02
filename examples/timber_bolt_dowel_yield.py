"""Worked example: an NDS bolted timber connection, screened by dowel yield, end to end.

A bolt through two wood members can fail several ways — the main or side member crushing
under the dowel, or the dowel forming one or two plastic hinges as it bends. The NDS yield-
limit model computes a lateral capacity for each of these modes and takes the smallest, then
divides it by the reduction term NDS Table 12.3.1B assigns that mode. The model-level screen
(:func:`screen_timber_connection`) does this across every mode and scores the governing
design value against the demand — the call an agent makes.

This example screens a **1/2 in bolt in single shear**, a 0.6 in main member against a 2 in
side member, both in a wood whose dowel-bearing strength the caller supplies, carrying a
300 lbf lateral load. It is worth seeing because of a subtlety the screen gets right and a
shortcut gets
wrong: the mode with the smallest *unreduced* capacity (IIIm, the dowel hinging in the main
member) is **not** the mode with the smallest *design* value (Im, the main member crushing),
because their reduction terms differ — 3.2 for the hinge, 4.0 for the bearing. The screen
divides every mode before ranking, so it returns the reference lateral design value Z' = 420
lbf per fastener from mode Im, for a safety factor of **1.40** against the 300 lbf demand.

Run it directly (``python examples/timber_bolt_dowel_yield.py``); ``timber_connection`` is
also exercised in the test suite.
"""

from __future__ import annotations

from anvilate.packs.timber import TimberConnection, screen_timber_connection
from anvilate.scorecard import CheckStatus

#: A 1/2 in bolt, 0.6 in main member against a 2 in side member, single shear.
_DOWEL = {
    "diameter": {"magnitude": 0.5, "unit": "inch"},
    "bending_yield_strength": {"magnitude": 45000.0, "unit": "psi"},
    "main_bearing_length": {"magnitude": 0.6, "unit": "inch"},
    "side_bearing_length": {"magnitude": 2.0, "unit": "inch"},
    "main_bearing_strength": {"magnitude": 5600.0, "unit": "psi"},
    "side_bearing_strength": {"magnitude": 5600.0, "unit": "psi"},
}
#: NDS Table 12.3.1B reduction terms at an angle to grain of zero, which the caller cites.
_REDUCTION_TERMS = {"Im": 4.0, "Is": 4.0, "II": 3.6, "IIIm": 3.2, "IIIs": 3.2, "IV": 3.2}


def _connection() -> TimberConnection:
    return TimberConnection.model_validate(
        {
            "name": "chord splice",
            "edition": "2018",
            "connection": dict(_DOWEL),
            "reduction_terms": dict(_REDUCTION_TERMS),
            "demand": {"magnitude": 300.0, "unit": "lbf"},
        }
    )


def timber_connection():
    """The bolted connection screened by the NDS yield-limit modes."""
    return screen_timber_connection(_connection())


def timber_connection_figures() -> dict[str, float]:
    """The numbers this example's prose turns on."""
    entry = timber_connection().entries[0]
    return {
        "connection_safety_factor": entry.safety_factor,
        "design_value_lbf": entry.derivation.result.value.to("lbf").magnitude,
    }


def main() -> None:
    card = timber_connection()
    figures = timber_connection_figures()
    print("--- 1/2 in bolt, single shear, 0.6 in main / 2 in side member, 300 lbf load")
    for entry in card.entries:
        factor = f"SF {entry.safety_factor:.2f}" if entry.safety_factor else entry.status.value
        print(f"  {entry.name}: {factor}")
    state = "PASS" if card.status is CheckStatus.PASS else card.status.value
    print(f"  overall: {state}")
    print()
    print(f"governing design value Z': {figures['design_value_lbf']:.0f} lbf per fastener")
    print(f"factor of safety: {figures['connection_safety_factor']:.2f}")


if __name__ == "__main__":
    main()
